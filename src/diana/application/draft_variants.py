"""Owner draft versions: regenerate + prev/next navigation (v1 port).

Variants live inside ``approval.evaluation["_draft_versions"]`` so no migration
is required. ``draft_text`` always mirrors the selected variant for approve.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from diana.application.ports import (
    ApprovalRecord,
    MessageHistoryWriter,
    OwnerNotifierPort,
    PendingApprovalStore,
    TurnStore,
    VipStore,
)
from diana.cognitive.closing_gate import CLOSING_REASON as closing_gate_reason
from diana.cognitive.models import (
    Decision,
    IncomingTurn,
    TurnStatus,
    is_turn_status_terminal,
)
from diana.cognitive.thresholds import DEFAULT_AUTONOMOUS_THRESHOLDS

logger = logging.getLogger("diana.application")

VERSIONS_KEY = "_draft_versions"
REGEN_HINT_KEY = "_regen_hint"
MAX_REGEN_HINT_CHARS = 800
DOCTRINE_RELEVANT_KEY = "_doctrine_relevant"
DOCTRINE_NA_LABEL = "no aplica"
AUTONOMY_KEY = "_autonomy"
MAX_DRAFT_VARIANTS = 10

# Canonical order of the stored evaluation dimensions.
_DIM_KEYS: tuple[str, ...] = (
    "naturalness",
    "precision",
    "doctrine",
    "consistency",
    "safety",
    "coverage",
    "empathy",
)

# Owner-facing Spanish labels for the evaluation section (display only).
DIMENSION_LABELS_ES: tuple[tuple[str, str], ...] = (
    ("naturalness", "Naturalidad"),
    ("precision", "Precisión"),
    ("doctrine", "Doctrina"),
    ("consistency", "Consistencia"),
    ("safety", "Seguridad"),
    ("coverage", "Cobertura"),
    ("empathy", "Empatía"),
)

# Decision.reason del cierre silencioso (AGENTS §4.26). El borrador llega a la
# cola de la dueña SOLO en modo supervisado; el token es lo que enciende el
# botón "🤐 Cerrar sin responder" — nunca el texto del turno.
#
# Single source of truth: Cognitive Core owns the token because the Decider is
# the one that emits it (``closing_gate.CLOSING_REASON``). Re-exported here so
# the application layer keeps one name to import and a rename on either side
# cannot silently turn the button off.
CLOSING_REASON = closing_gate_reason

# Decision.reason tokens that can reach an approval draft → clear Spanish.
# Machine tokens stay stable for stores/parsers (escalation_labels pattern).
APPROVAL_REASON_LABELS: dict[str, str] = {
    "ok_for_human_review": (
        "El envío autónomo está apagado: el turno pasa por tu revisión."
    ),
    "autonomous_below_threshold": (
        "Diana no envió sola: el borrador no alcanzó los mínimos de autonomía."
    ),
    "autonomous_ok": "Diana habría enviado sola, pero este VIP aún no está activado.",
    "safety_below_threshold": (
        "Se frenó por seguridad: el contenido no se considera seguro para enviar."
    ),
    "risk_high": "Se frenó por riesgo alto en la conversación.",
    "frustracion_directa": "El VIP está molesto: conviene tu revisión.",
    "doctrine_not_found": "Faltaba una regla de negocio y se consultó la doctrina.",
    "gray_zone_resolved_by_doctrine": "Doctrina resuelta: borrador generado con la regla.",
    "escalation_false_positive_resume": (
        "Marcaste la escalación como falso positivo: el turno volvió a tu cola."
    ),
    "startup_re_notify": "Recordatorio de un borrador pendiente de aprobación.",
    CLOSING_REASON: (
        "El VIP cerró o solo acusó recibo: puedes aprobar y contestar, "
        "o cerrar sin responder."
    ),
}


def offers_closing_without_reply(reason: str | None) -> bool:
    """True when the draft came from the closing latch (AGENTS §4.26).

    Since 2026-12-09 this no longer drives the owner keyboard — every draft
    offers "Cerrar sin responder" while the feature is on. What survives is the
    durable marker: a latch draft skipped its pre-decision hooks, and the
    post-turn catch-up reads this answer to score it correctly when the owner
    answers. Machine token matching, not text: a regeneration or a doctrine
    rule that changes the reason also changes the marker.
    """
    return (reason or "").strip() == CLOSING_REASON


#: Marca durable: a este turno se le SALTARON los hooks sombra pre-decisión
#: (AGENTS §4.26). Vive en ``pending_approvals.evaluation`` porque ahí el
#: borrador guarda su estado interno (``_draft_versions``, ``_doctrine_relevant``,
#: ``_autonomy``) y ``update_draft`` conserva las claves que no conoce, así que
#: sobrevive a "🔄 Regenerar".
#:
#: Por qué no se deriva del hecho ``comprehension.closing_without_reply``: la
#: regeneración re-ejecuta el Analista y RECOMPUTA ese campo (un ``risk=alto`` o
#: una emoción molesta en la segunda pasada lo apagan). El hecho responde "¿es un
#: cierre?", que cambia; la marca responde "¿se saltaron los hooks?", que es el
#: hecho pasado que el catch-up necesita y ya no puede cambiar.
CLOSING_HOOKS_SKIPPED_KEY = "_closing_hooks_skipped"


# Turn categories (stored ASCII) → Spanish for the non-technical Autonomía text.
_TURN_CATEGORY_ES: dict[str, str] = {
    "fatico": "de cortesía",
    "informativo": "informativas",
    "emocional": "emocionales",
    "sensible": "sensibles",
}

# Fires when a regeneration run actually starts (after the soft-lock), so the
# owner sees live "Regenerando" feedback; the caller replaces it on success.
RegeneratingCallback = Callable[[], Awaitable[None]]


class DirectorPort(Protocol):
    async def handle_turn(self, turn_context: IncomingTurn) -> Decision: ...


@dataclass(frozen=True, slots=True)
class VariantNavResult:
    ok: bool
    token: str  # regen_ok|nav_ok|blocked_*|stale|error
    approval: ApprovalRecord | None = None
    toast: str = ""


def _dims_subset(mapping: dict[str, Any] | None) -> dict[str, float]:
    """Floats of the 7 evaluation dims present in a stored dict (JSON-safe)."""
    out: dict[str, float] = {}
    for key in _DIM_KEYS:
        try:
            value = float(mapping.get(key))  # type: ignore[union-attr]
        except (TypeError, ValueError, AttributeError):
            continue
        if math.isfinite(value):
            out[key] = value
    return out


def ensure_versions(
    evaluation: dict[str, Any] | None,
    *,
    draft_text: str,
    reason: str,
    vip_text: str,
) -> dict[str, Any]:
    """Return evaluation dict with versions block (idempotent if already present)."""
    base = dict(evaluation or {})
    existing = base.get(VERSIONS_KEY)
    if isinstance(existing, dict) and isinstance(existing.get("items"), list):
        items = existing["items"]
        if items:
            return base
    first = {"text": draft_text, "reason": reason or ""}
    per_version = _dims_subset(base)
    if per_version:
        first["evaluation"] = per_version
    base[VERSIONS_KEY] = {
        "items": [first],
        "selected": 0,
        "regenerating": False,
        "vip_text": vip_text,
    }
    return base


def read_versions(evaluation: dict[str, Any] | None) -> dict[str, Any]:
    raw = (evaluation or {}).get(VERSIONS_KEY)
    if not isinstance(raw, dict):
        return {
            "items": [],
            "selected": 0,
            "regenerating": False,
            "vip_text": "",
        }
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    selected = int(raw.get("selected") or 0)
    if items:
        selected = max(0, min(selected, len(items) - 1))
    else:
        selected = 0
    return {
        "items": items,
        "selected": selected,
        "regenerating": bool(raw.get("regenerating")),
        "vip_text": str(raw.get("vip_text") or ""),
    }


def selected_text(evaluation: dict[str, Any] | None, fallback: str) -> str:
    v = read_versions(evaluation)
    items = v["items"]
    if not items:
        return fallback
    item = items[v["selected"]]
    if isinstance(item, dict):
        return str(item.get("text") or fallback)
    return fallback


def build_owner_draft_text(
    record: ApprovalRecord, vip_name: str | None = None
) -> str:
    """Reconstruct the owner draft DM body from an approval record.

    Single source of truth is ``record.evaluation`` (dims, doctrine relevance,
    ``_draft_versions`` and — when the readiness feature was on at creation —
    the ``_autonomy`` snapshot), so void/audit paths show the same body the
    owner last saw. VIP name falls back to chat_id when the caller does not
    resolve a display name.
    """
    v = read_versions(record.evaluation)
    vip_text = v.get("vip_text") or ""
    items = v["items"] or [{"text": record.draft_text}]
    selected = v["selected"] if items else 0
    return format_draft_owner_text(
        vip_name=vip_name or str(record.chat_id),
        vip_text=vip_text,
        draft_text=record.draft_text,
        reason=record.cognitive_summary or "",
        evaluation=record.evaluation,
        version_index=selected,
        version_count=len(items),
    )


async def resolve_vip_display_name(
    vips: VipStore | None,
    vip_id: UUID | None,
    chat_id: int,
) -> str | None:
    """Best-effort VIP display name; None when the store is missing or the VIP is unknown."""
    if vips is None:
        return None
    if vip_id is not None:
        rec = await vips.get_by_id(vip_id)
    else:
        rec = await vips.get_by_telegram_user_id(chat_id)
    if rec is not None and getattr(rec, "display_name", None):
        return str(rec.display_name)
    return None


def localize_reason(raw: str) -> str:
    """Decision.reason token → clear Spanish owner-facing text.

    Preserves a ``SANDBOX — profile: x | <token>`` prefix (display-only) and
    localizes the trailing token. Unknown tokens fall back to the raw value.
    """
    if not raw:
        return ""
    text = raw.strip()
    if " | " in text:
        prefix, _, tail = text.rpartition(" | ")
        localized = APPROVAL_REASON_LABELS.get(tail.strip(), tail.strip())
        return f"{prefix} | {localized}"
    return APPROVAL_REASON_LABELS.get(text, text)


def _selected_dimensions(
    evaluation: dict[str, Any] | None,
) -> tuple[dict[str, float], bool | None]:
    """Dims of the SELECTED draft version plus the turn's doctrine relevance.

    A per-version item may carry its own ``evaluation`` floats (new drafts);
    legacy items fall back to the top-level dims. Doctrine relevance is a turn
    constant (same across regens) and lives at the top level.
    """
    dims = _dims_subset(evaluation)
    relevant = evaluation.get(DOCTRINE_RELEVANT_KEY) if evaluation else None
    v = read_versions(evaluation)
    items = v["items"]
    if items and isinstance(items[v["selected"]], dict):
        item_eval = items[v["selected"]].get("evaluation")
        if isinstance(item_eval, dict):
            dims = {**dims, **_dims_subset(item_eval)}
    return dims, relevant


def _render_evaluation_rows(evaluation: dict[str, Any] | None) -> list[str]:
    """One HTML row per evaluation dimension shown (bold label, value 0..1)."""
    dims, relevant = _selected_dimensions(evaluation)
    rows: list[str] = []
    for key, label in DIMENSION_LABELS_ES:
        if key == "doctrine":
            if relevant is False:
                rows.append(f"• <b>{label}:</b> {DOCTRINE_NA_LABEL}")
            elif key in dims:
                rows.append(f"• <b>{label}:</b> {dims[key]:.2f}")
            # Missing value + unknown/absent relevance → no row (fail-open shows
            # the number only when a value exists; "no aplica" only when known).
            continue
        if key in dims:
            rows.append(f"• <b>{label}:</b> {dims[key]:.2f}")
    return rows


def _mins(autonomy: dict[str, Any]) -> dict[str, float]:
    raw = autonomy.get("mins")
    if isinstance(raw, dict):
        fallback = dict(DEFAULT_AUTONOMOUS_THRESHOLDS)
        fallback.update(
            {k: float(v) for k, v in raw.items() if isinstance(v, (int, float))}
        )
        return fallback
    return dict(DEFAULT_AUTONOMOUS_THRESHOLDS)


def _draft_mins_text(
    evaluation: dict[str, Any] | None, autonomy: dict[str, Any]
) -> str:
    """Part (a): does THIS draft meet the autonomous-send minimums? Non-technical."""
    dims, relevant = _selected_dimensions(evaluation)
    if "safety" not in dims and "naturalness" not in dims:
        return ""
    mins = _mins(autonomy)
    missing: list[str] = []
    for dim_key, min_key, label in (
        ("safety", "safety_min", "seguridad"),
        ("naturalness", "naturalness_min", "naturalidad"),
    ):
        if dim_key in dims and dims[dim_key] < mins[min_key]:
            missing.append(f"{label} ({dims[dim_key]:.2f}; se pide {mins[min_key]:.2f})")
    if relevant is not False and "doctrine" in dims:
        if dims["doctrine"] < mins["doctrine_min"]:
            missing.append(
                f"doctrina ({dims['doctrine']:.2f}; se pide {mins['doctrine_min']:.2f})"
            )
    if missing:
        return "Este borrador no habría ido solo: le falta " + ", ".join(missing) + "."
    return "Este borrador sí cumpliría los mínimos para el envío autónomo."


def _category_es(category: Any) -> str:
    return _TURN_CATEGORY_ES.get(str(category), f"«{category}»")


def _join_es(items: list[str]) -> str:
    """Join Spanish words with the last separated by 'y'/'e' (2+ items)."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    *head, tail = items
    if tail.startswith(("i", "hi")):
        return ", ".join(head) + " e " + tail
    return ", ".join(head) + " y " + tail


def _vip_history_text(autonomy: dict[str, Any]) -> str:
    """Part (b): how far THIS VIP is from autonomy, in plain Spanish."""
    if not autonomy.get("has_history"):
        return "Para este VIP: aún sin historial para evaluar autonomía con este contacto."
    conf_min = float(autonomy.get("confidence_min") or 0.9)
    bullets: list[str] = []
    if not autonomy.get("meets_confidence"):
        low = [
            r
            for r in autonomy.get("trust_rows") or []
            if isinstance(r, dict)
            and _eval_float(r.get("trust_score")) is not None
            and float(r["trust_score"]) < conf_min
        ]
        cats = (
            "conversaciones "
            + _join_es(sorted({_category_es(r.get("category")) for r in low}))
            if low
            else "este tipo de conversaciones"
        )
        best = autonomy.get("best_trust")
        if best is not None and _eval_float(best) is not None:
            anchor = f" (la mejor confianza es {float(best):.2f} de {conf_min:.2f})"
        else:
            anchor = f" (se pide {conf_min:.2f})"
        bullets.append(
            f"• A Diana todavía no le alcanza la confianza en {cats} para responder "
            f"sola sin que la revises{anchor}; le faltan turnos bien resueltos sin corrección."
        )
    rate = autonomy.get("global_rate")
    match_min = float(autonomy.get("match_rate_min") or 0.95)
    if rate is None or _eval_float(rate) is None or float(rate) < match_min:
        label = (
            "todavía no hay suficientes casos"
            if _eval_float(rate) is None
            else f"está en {round(float(rate) * 100)} %"
        )
        bullets.append(
            f"• La coincidencia de Diana con tus aprobaciones {label} "
            f"(se pide {round(match_min * 100)} %)."
        )
    safety = int(autonomy.get("global_safety_escalations") or 0)
    if safety > 0:
        bullets.append(
            f"• Hay {safety} turno(s) reciente(s) que se frenaron por seguridad."
        )
    if bullets:
        return "Para este VIP: todavía no está listo para que Diana responda sola.\n" + "\n".join(
            bullets
        )
    if autonomy.get("auto_send"):
        return (
            "Para este VIP: cumple las condiciones y el envío autónomo está "
            "activado — puede enviar sola."
        )
    return (
        "Para este VIP: ya cumple las condiciones para el envío autónomo; "
        "solo falta activarlo."
    )


def _render_autonomy(evaluation: dict[str, Any] | None) -> str:
    """Autonomía section body ("" when the readiness feature was off / absent)."""
    if not isinstance(evaluation, dict):
        return ""
    autonomy = evaluation.get(AUTONOMY_KEY)
    if not isinstance(autonomy, dict):
        return ""
    blocks: list[str] = []
    draft_part = _draft_mins_text(evaluation, autonomy)
    if draft_part:
        blocks.append(draft_part)
    vip_part = _vip_history_text(autonomy)
    if vip_part:
        blocks.append(vip_part)
    return "\n".join(blocks)


def _eval_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Telegram caps a message at 4096 UTF-16 code units after entity parsing.
# Leave margin for the status legends and progress labels written on top of
# the draft DM by callbacks ("✅ Enviado", "Cancelado porque…", "Enviando 1/2").
OWNER_MESSAGE_SAFE_UTF16 = 3800
VIP_TEXT_TRUNCATED_MARKER = "… [texto recortado]"
DRAFT_TEXT_TRUNCATED_MARKER = "… [borrador recortado]"


def telegram_utf16_len(text: str) -> int:
    """Length of ``text`` as Telegram measures it (UTF-16 code units)."""
    return len(text.encode("utf-16-le")) // 2


def escape_html(text: str) -> str:
    """Escape text for Telegram HTML parse_mode."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _truncate_rendered(
    text: str,
    render_part: Callable[[str], str],
    *,
    marker: str,
    max_chars: int,
) -> str | None:
    """Longest prefix of ``text`` whose rendered form fits, plus a marker.

    Returns ``None`` when even the bare marker does not fit. The marker tells
    the owner the body was shortened; the full VIP context travels in the
    separate chunked DM built by :func:`format_draft_owner_messages`.
    """
    def candidate(prefix_len: int) -> str:
        part = text[:prefix_len].rstrip()
        if prefix_len < len(text):
            part = f"{part}\n{marker}" if part else marker
        return render_part(part)

    best: str | None = None
    lo, hi = 0, len(text)
    while lo <= hi:
        mid = (lo + hi) // 2
        rendered = candidate(mid)
        if telegram_utf16_len(rendered) <= max_chars:
            best = rendered
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _render_draft_owner_html(
    *,
    vip_name: str,
    vip_text: str,
    draft_text: str,
    localized: str,
    eval_rows: list[str],
    autonomy_block: str,
    version_index: int,
    version_count: int,
) -> str:
    header = (
        f"<b>Propuesta de respuesta para {escape_html(vip_name)}</b>"
        f" — <i>borrador {version_index + 1}/{version_count}</i>"
    )
    lines = [
        header,
        "",
        "<b>[usuario]</b>",
        escape_html(vip_text) or "",
        "",
        "<b>[propuesta]</b>",
        escape_html(draft_text) or "",
    ]
    if localized:
        lines += ["", f"<b>Motivo:</b> {escape_html(localized)}"]
    if eval_rows:
        lines += ["", "<b>Evaluación</b>", *eval_rows]
    if autonomy_block:
        lines += ["", "<b>Autonomía</b>", autonomy_block]
    return "\n".join(lines)


def format_draft_owner_text(
    *,
    vip_name: str,
    vip_text: str,
    draft_text: str,
    reason: str,
    evaluation: dict[str, Any] | None,
    version_index: int,
    version_count: int,
    max_chars: int | None = OWNER_MESSAGE_SAFE_UTF16,
) -> str:
    """HTML body for the owner draft DM (parse_mode="HTML").

    Reads everything renderable from ``evaluation`` (dims, doctrine relevance,
    per-version items, ``_autonomy`` snapshot) so the first notify and the
    regen/nav/void re-renders are byte-identical for the same record. Legacy
    records with ``evaluation=None`` degrade to header + blocks only.

    The result never exceeds ``max_chars`` UTF-16 code units, so a long VIP
    burst can never make Telegram reject the draft DM. ``max_chars=None``
    renders the unbounded body (used to detect overflow before splitting).
    """
    effective_reason = reason or _selected_reason(evaluation)
    localized = localize_reason(effective_reason)
    eval_rows = _render_evaluation_rows(evaluation)
    autonomy_block = _render_autonomy(evaluation)

    def build(
        vt: str,
        dt: str,
        loc: str = localized,
        rows: list[str] = eval_rows,
        autonomy: str = autonomy_block,
    ) -> str:
        return _render_draft_owner_html(
            vip_name=vip_name,
            vip_text=vt,
            draft_text=dt,
            localized=loc,
            eval_rows=rows,
            autonomy_block=autonomy,
            version_index=version_index,
            version_count=version_count,
        )

    full = build(vip_text, draft_text)
    if max_chars is None or telegram_utf16_len(full) <= max_chars:
        return full

    # 1) Shrink only the VIP text first — the draft and every evaluation
    #    section stay intact. The full VIP context goes in separate messages.
    if vip_text:
        fitted = _truncate_rendered(
            vip_text,
            lambda part: build(part, draft_text),
            marker=VIP_TEXT_TRUNCATED_MARKER,
            max_chars=max_chars,
        )
        if fitted is not None:
            return fitted

    # 2) The fixed sections alone are too large for this VIP text. Drop it,
    #    then shed optional sections (autonomy, evaluation) before touching
    #    the draft, which is the actionable content.
    empty_vip = build("", draft_text)
    if telegram_utf16_len(empty_vip) <= max_chars:
        return empty_vip
    without_autonomy = build("", draft_text, autonomy="")
    if telegram_utf16_len(without_autonomy) <= max_chars:
        return without_autonomy
    if draft_text:
        fitted = _truncate_rendered(
            draft_text,
            lambda part: build("", part, autonomy=""),
            marker=DRAFT_TEXT_TRUNCATED_MARKER,
            max_chars=max_chars,
        )
        if fitted is not None:
            return fitted
    without_eval = build("", "", rows=[], autonomy="")
    if telegram_utf16_len(without_eval) <= max_chars:
        return without_eval
    if localized:
        fitted = _truncate_rendered(
            localized,
            lambda part: build("", "", loc=part, rows=[], autonomy=""),
            marker=VIP_TEXT_TRUNCATED_MARKER,
            max_chars=max_chars,
        )
        if fitted is not None:
            return fitted
    return build("", "", loc="", rows=[], autonomy="")


def _split_escaped_html_chunks(
    text: str,
    *,
    first_prefix: str,
    rest_prefix: str,
    max_chars: int,
) -> list[str]:
    """Split plain ``text`` into HTML-escaped chunks, each within ``max_chars``.

    Breaks preferably at newlines, then at the largest prefix that fits. No
    character of ``text`` is dropped.
    """
    chunks: list[str] = []
    remaining = text
    prefix = first_prefix
    while remaining:
        if telegram_utf16_len(prefix + escape_html(remaining)) <= max_chars:
            chunks.append(prefix + escape_html(remaining))
            break
        lo, hi = 1, len(remaining) - 1
        best = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if telegram_utf16_len(prefix + escape_html(remaining[:mid])) <= max_chars:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        if best <= 0:
            if prefix:
                prefix = ""
                continue
            best = 1
        part = remaining[:best]
        newline = part.rfind("\n")
        cut = newline + 1 if newline > 0 else best
        chunks.append(prefix + escape_html(remaining[:cut]))
        remaining = remaining[cut:]
        prefix = rest_prefix
    return chunks


def format_draft_owner_messages(
    *,
    vip_name: str,
    vip_text: str,
    draft_text: str,
    reason: str,
    evaluation: dict[str, Any] | None,
    version_index: int,
    version_count: int,
) -> list[str]:
    """All HTML DMs needed to deliver one draft to the owner.

    Short bodies stay a single message (byte-identical to the historical
    format). When the VIP burst overflows Telegram's limit, the complete VIP
    text is sent first as chunked context messages and the actionable draft
    (with the keyboard) travels last, already bounded.
    """
    kwargs = {
        "vip_name": vip_name,
        "vip_text": vip_text,
        "draft_text": draft_text,
        "reason": reason,
        "evaluation": evaluation,
        "version_index": version_index,
        "version_count": version_count,
    }
    full = format_draft_owner_text(**kwargs, max_chars=None)
    if telegram_utf16_len(full) <= OWNER_MESSAGE_SAFE_UTF16:
        return [full]
    main = format_draft_owner_text(**kwargs, max_chars=OWNER_MESSAGE_SAFE_UTF16)
    context: list[str] = []
    if vip_text:
        context = _split_escaped_html_chunks(
            vip_text,
            first_prefix="📩 <b>Mensaje del VIP (completo)</b>\n\n",
            rest_prefix="📩 <b>Mensaje del VIP (continuación)</b>\n\n",
            max_chars=OWNER_MESSAGE_SAFE_UTF16,
        )
    return [*context, main]


def _selected_reason(evaluation: dict[str, Any] | None) -> str:
    """Fallback reason from the selected draft version ("" when unavailable)."""
    v = read_versions(evaluation)
    items = v["items"]
    if not items or not isinstance(items[v["selected"]], dict):
        return ""
    return str(items[v["selected"]].get("reason") or "")




def read_regen_hint(evaluation: dict[str, Any] | None) -> str | None:
    """Return the temporary owner regen hint text, if any."""
    raw = (evaluation or {}).get(REGEN_HINT_KEY)
    if isinstance(raw, str):
        text = raw.strip()
        return text or None
    if isinstance(raw, dict):
        text = str(raw.get("text") or "").strip()
        return text or None
    return None


def truncate_regen_hint(text: str, *, limit: int = MAX_REGEN_HINT_CHARS) -> tuple[str, bool]:
    """Return (possibly truncated text, was_truncated)."""
    stripped = (text or "").strip()
    if len(stripped) <= limit:
        return stripped, False
    return stripped[:limit].rstrip(), True


def with_regen_hint(
    evaluation: dict[str, Any] | None,
    text: str,
    *,
    at: str | None = None,
) -> dict[str, Any]:
    """Return evaluation copy with ``_regen_hint`` set (string or {text, at})."""
    out = dict(evaluation or {})
    payload: str | dict[str, str]
    if at:
        payload = {"text": text, "at": at}
    else:
        payload = text
    out[REGEN_HINT_KEY] = payload
    return out


def without_regen_hint(evaluation: dict[str, Any] | None) -> dict[str, Any]:
    """Return evaluation copy without ``_regen_hint``."""
    out = dict(evaluation or {})
    out.pop(REGEN_HINT_KEY, None)
    return out


def build_regen_hint_knowledge(hint: str) -> dict[str, Any]:
    """Shape injected into ``knowledge.ephemeral`` for ContextBuilder.

    Clear one-shot owner-context label — not permanent notes, not severity.
    Independent of ``needs_profile`` (force-injected via knowledge_overrides).
    """
    return {
        "owner_regen_context": hint,
        "owner_regen_context_meta": (
            "ONE-SHOT owner context for this regeneration only. "
            "Not a permanent profile note. Not a severity signal. "
            "Do not echo this block to the VIP."
        ),
    }


def _merge_retried_transcript(
    vip_text: str,
    audio_kind: str,
    result: Any,
    compose_audio_text: Any,
) -> str:
    """Merge a retried transcript back into the existing VIP media text."""
    text = (vip_text or "").strip()
    clean = (getattr(result, "transcript", None) or "").strip()
    if audio_kind == "video_note":
        audio_part = f'audio: "{clean}"'
        if text.startswith("[video: ") and "]" in text:
            head, tail = text.split("]", 1)
            return f"{head} | {audio_part}]{tail}"
        if text.startswith("[video]"):
            tail = text[len("[video]") :].strip()
            if tail:
                return f"[video] {tail} | {audio_part}"
            return f"[video: {audio_part}]"
        return f"[video: {audio_part}]" + (f" {text}" if text else "")

    tag = "voz" if audio_kind == "voice" else "audio"
    marker = f"[{tag}]"
    caption = ""
    if text.startswith(marker):
        caption = text[len(marker) :].strip()
    elif text and text != "(mensaje original no disponible)":
        caption = text
    return str(compose_audio_text(result, tag=tag, caption=caption))


class DraftVariantService:
    """Regenerate and navigate approval draft variants; edits owner message in place."""

    def __init__(
        self,
        *,
        approvals: PendingApprovalStore,
        turns: TurnStore,
        director: DirectorPort,
        notifier: OwnerNotifierPort,
        owner_telegram_id: int,
        history: MessageHistoryWriter | None = None,
        vips: VipStore | None = None,
        max_variants: int = MAX_DRAFT_VARIANTS,
        feature_quality_feedback_enabled: bool = False,
        feature_silent_close_enabled: bool = False,
        audio_transcription: Any = None,
        media_downloader: Any = None,
        max_audio_bytes: int = 20 * 1024 * 1024,
    ) -> None:
        self._approvals = approvals
        self._turns = turns
        self._director = director
        self._notifier = notifier
        self._owner_telegram_id = owner_telegram_id
        self._history = history
        self._vips = vips
        self._max = max(1, int(max_variants))
        self._feature_quality_feedback_enabled = bool(
            feature_quality_feedback_enabled
        )
        # §4.26 (2026-12-09): every draft offers "Cerrar sin responder" while
        # the supervised close lane is enabled — the flag is the only switch.
        self._feature_silent_close_enabled = bool(feature_silent_close_enabled)
        self._audio_transcription = audio_transcription
        self._media_downloader = media_downloader
        self._max_audio_bytes = max(1, int(max_audio_bytes))

    def _assert_owner(self, actor_id: int | None) -> None:
        if actor_id is None or actor_id != self._owner_telegram_id:
            from diana.application.admin_service import OwnerAuthError

            raise OwnerAuthError(
                f"actor_id {actor_id!r} is not the configured owner"
            )

    async def navigate(
        self, turn_id: UUID, *, actor_id: int | None, delta: int
    ) -> VariantNavResult:
        self._assert_owner(actor_id)
        approval = await self._approvals.get_by_turn(turn_id)
        if approval is None or approval.status != "waiting":
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")
        turn = await self._turns.get(turn_id)
        if turn is None or is_turn_status_terminal(turn.status):
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")
        versions = read_versions(approval.evaluation)
        if versions["regenerating"]:
            return VariantNavResult(
                ok=False, token="blocked_regenerating", toast="Espera a que termine la regeneración"
            )
        items = versions["items"]
        if not items:
            return VariantNavResult(ok=False, token="stale", toast="Sin versiones")
        new_sel = versions["selected"] + delta
        if new_sel < 0:
            return VariantNavResult(ok=False, token="blocked_first", toast="Primera versión")
        if new_sel >= len(items):
            return VariantNavResult(ok=False, token="blocked_last", toast="Última versión")
        updated = await self._apply_selection(approval, new_sel)
        if updated is None:
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")
        await self._refresh_owner_message(updated)
        return VariantNavResult(ok=True, token="nav_ok", approval=updated, toast="")


    async def persist_regen_hint_and_regenerate(
        self,
        turn_id: UUID,
        hint_text: str,
        *,
        actor_id: int | None,
        on_start: RegeneratingCallback | None = None,
    ) -> VariantNavResult:
        """Store a temporary regen hint on the waiting approval, then regenerate.

        Truncates long hints (MAX_REGEN_HINT_CHARS). Auto-calls regenerate —
        does not toast "pulsa 🔄". Uses the existing regenerating soft-lock.
        """
        self._assert_owner(actor_id)
        approval = await self._approvals.get_by_turn(turn_id)
        if approval is None or approval.status != "waiting":
            return VariantNavResult(
                ok=False, token="stale", toast="Borrador no disponible"
            )
        turn = await self._turns.get(turn_id)
        if turn is None or is_turn_status_terminal(turn.status):
            return VariantNavResult(
                ok=False, token="stale", toast="Borrador no disponible"
            )
        versions = read_versions(approval.evaluation)
        if versions["regenerating"]:
            return VariantNavResult(
                ok=False,
                token="blocked_regenerating",
                toast="Espera a que termine la regeneración",
            )
        truncated_text, was_truncated = truncate_regen_hint(hint_text)
        if not truncated_text:
            return VariantNavResult(
                ok=False, token="empty_hint", toast="El contexto no puede estar vacío"
            )
        from datetime import UTC, datetime

        eval_dict = with_regen_hint(
            approval.evaluation,
            truncated_text,
            at=datetime.now(UTC).isoformat(),
        )
        saved = await self._approvals.update_draft(
            turn_id,
            draft_text=approval.draft_text,
            evaluation=eval_dict,
            cognitive_summary=approval.cognitive_summary,
        )
        if saved is None:
            return VariantNavResult(
                ok=False, token="stale", toast="Borrador no disponible"
            )
        result = await self.regenerate(
            turn_id, actor_id=actor_id, on_start=on_start
        )
        if was_truncated and result.ok:
            # Surface truncation without blocking the regen success path.
            result = VariantNavResult(
                ok=result.ok,
                token=result.token,
                toast=(
                    f"Contexto truncado a {MAX_REGEN_HINT_CHARS} caracteres. "
                    + (result.toast or "Nueva versión lista")
                ),
                approval=result.approval,
            )
        elif was_truncated and not result.ok:
            result = VariantNavResult(
                ok=result.ok,
                token=result.token,
                toast=(
                    f"Contexto truncado a {MAX_REGEN_HINT_CHARS} caracteres. "
                    + (result.toast or "")
                ).strip(),
                approval=result.approval,
            )
        return result

    async def regenerate(
        self,
        turn_id: UUID,
        *,
        actor_id: int | None,
        on_start: RegeneratingCallback | None = None,
    ) -> VariantNavResult:
        self._assert_owner(actor_id)
        approval = await self._approvals.get_by_turn(turn_id)
        if approval is None or approval.status != "waiting":
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")
        turn = await self._turns.get(turn_id)
        if turn is None:
            return VariantNavResult(ok=False, token="stale", toast="Turno no encontrado")
        if is_turn_status_terminal(turn.status):
            # Never re-run cognition or refresh buttons on a dead turn.
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")
        versions = read_versions(approval.evaluation)
        if versions["regenerating"]:
            return VariantNavResult(
                ok=False, token="blocked_regenerating", toast="Ya se está regenerando…"
            )
        if len(versions["items"]) >= self._max:
            return VariantNavResult(
                ok=False,
                token="blocked_max",
                toast=f"Máximo {self._max} versiones",
            )

        # Soft lock
        locked = await self._set_regenerating(approval, True)
        if locked is None:
            return VariantNavResult(ok=False, token="stale", toast="Borrador no disponible")

        try:
            # Re-check after lock: race may have terminalized the turn.
            turn = await self._turns.get(turn_id)
            if turn is None or is_turn_status_terminal(turn.status):
                await self._set_regenerating(locked, False)
                return VariantNavResult(
                    ok=False, token="stale", toast="Borrador no disponible"
                )

            await self._notify_regenerating(on_start)

            vip_text = versions.get("vip_text") or ""
            if not vip_text and self._history is not None:
                vip_text = await self._resolve_vip_text(
                    locked.chat_id, locked.trigger_message_id
                )
            audio_retried_ok = False
            retried_text = await self._maybe_retry_audio_transcription(
                locked, vip_text
            )
            if retried_text is not None:
                vip_text = retried_text
                audio_retried_ok = True
                logger.info(
                    "draft_regen_audio_transcribed",
                    extra={
                        "turn_id": str(turn_id),
                        "chat_id": locked.chat_id,
                        "audio_kind": locked.audio_kind,
                    },
                )
                if (
                    self._history is not None
                    and locked.trigger_message_id is not None
                    and hasattr(self._history, "upsert_vip_message")
                ):
                    try:
                        await self._history.upsert_vip_message(
                            locked.chat_id,
                            text=vip_text,
                            telegram_message_id=locked.trigger_message_id,
                        )
                    except Exception:
                        logger.warning(
                            "draft_regen_audio_history_update_failed",
                            extra={"turn_id": str(turn_id)},
                            exc_info=True,
                        )
            if not vip_text:
                vip_text = "(mensaje original no disponible)"

            ctx = IncomingTurn(
                turn_id=turn_id,
                chat_id=locked.chat_id,
                vip_id=locked.vip_id,
                text=vip_text,
                telegram_message_id=locked.trigger_message_id,
                business_connection_id=locked.business_connection_id,
                channel_type=(
                    "atencion" if turn.channel_type == "atencion" else "vip"
                ),
                photo_file_id=getattr(locked, "photo_file_id", None),
                audio_file_id=getattr(locked, "audio_file_id", None),
                audio_kind=getattr(locked, "audio_kind", None),
            )
            hint = read_regen_hint(locked.evaluation)
            knowledge_overrides = (
                {"knowledge.ephemeral": build_regen_hint_knowledge(hint)}
                if hint
                else None
            )
            decision = await self._director.handle_turn(
                ctx, knowledge_overrides=knowledge_overrides
            )
            draft = (decision.draft_text or "").strip()
            if not draft:
                return VariantNavResult(
                    ok=False,
                    token="error",
                    toast="Regeneración falló: borrador vacío",
                    approval=await self._set_regenerating(locked, False),
                )

            # Post-LLM gates: never revive a cancelled/superseded draft UI.
            turn_after = await self._turns.get(turn_id)
            if turn_after is None or is_turn_status_terminal(turn_after.status):
                logger.info(
                    "draft_regen_aborted_terminal",
                    extra={
                        "turn_id": str(turn_id),
                        "status": None if turn_after is None else turn_after.status,
                    },
                )
                # Close orphan waiting approvals on a dead turn (no UI refresh).
                try:
                    orphan = await self._approvals.get_by_turn(turn_id)
                    if orphan is not None and orphan.status == "waiting":
                        await self._approvals.mark_status(turn_id, "cancelled")
                except Exception:
                    logger.exception(
                        "draft_regen_cancel_orphan_failed",
                        extra={"turn_id": str(turn_id)},
                    )
                return VariantNavResult(
                    ok=False, token="stale", toast="Borrador cancelado"
                )

            live = await self._approvals.get_by_turn(turn_id)
            if live is None or live.status != "waiting":
                return VariantNavResult(
                    ok=False, token="stale", toast="Borrador cancelado"
                )

            v = read_versions(live.evaluation)
            items = list(v["items"])
            new_item: dict[str, Any] = {
                "text": draft,
                "reason": decision.reason or "",
            }
            if decision.evaluation is not None:
                per_version = _dims_subset(decision.evaluation.model_dump(mode="json"))
                if per_version:
                    new_item["evaluation"] = per_version
            items.append(new_item)
            selected = len(items) - 1
            eval_dict = without_regen_hint(live.evaluation)
            # Keep latest evaluation dims when present
            if decision.evaluation is not None:
                dims = decision.evaluation.model_dump(mode="json")
                eval_dict.update(dims)
            # without_regen_hint again in case dims somehow reintroduced it
            eval_dict.pop(REGEN_HINT_KEY, None)
            eval_dict[VERSIONS_KEY] = {
                "items": items,
                "selected": selected,
                "regenerating": False,
                "vip_text": vip_text if audio_retried_ok else (v.get("vip_text") or vip_text),
            }
            # CAS: only while still waiting (lost race → None, no UI refresh).
            updated = await self._approvals.update_draft(
                turn_id,
                draft_text=draft,
                evaluation=eval_dict,
                cognitive_summary=decision.reason,
            )
            if updated is None:
                return VariantNavResult(
                    ok=False, token="stale", toast="Borrador cancelado"
                )

            # Restore approval queue status; refuse UI if terminal latch wins.
            try:
                restored = await self._turns.transition(
                    turn_id, TurnStatus.PENDING_APPROVAL.value
                )
            except Exception:
                logger.exception(
                    "draft_regen_restore_status_failed",
                    extra={"turn_id": str(turn_id)},
                )
                await self._set_regenerating(updated, False)
                return VariantNavResult(
                    ok=False,
                    token="error",
                    toast="Regeneración falló: no se pudo restaurar el borrador",
                )
            if (
                is_turn_status_terminal(restored.status)
                or restored.status != TurnStatus.PENDING_APPROVAL.value
            ):
                logger.info(
                    "draft_regen_restore_not_pending",
                    extra={
                        "turn_id": str(turn_id),
                        "status": restored.status,
                    },
                )
                # Avoid leaving a waiting approval on a dead turn.
                try:
                    live_appr = await self._approvals.get_by_turn(turn_id)
                    if live_appr is not None and live_appr.status == "waiting":
                        await self._approvals.mark_status(turn_id, "cancelled")
                except Exception:
                    logger.exception(
                        "draft_regen_cancel_orphan_failed",
                        extra={"turn_id": str(turn_id)},
                    )
                return VariantNavResult(
                    ok=False, token="stale", toast="Borrador cancelado"
                )

            await self._refresh_owner_message(updated)
            return VariantNavResult(
                ok=True, token="regen_ok", approval=updated, toast="Nueva versión lista"
            )
        except Exception:
            logger.exception(
                "draft_regen_failed",
                extra={"turn_id": str(turn_id)},
            )
            await self._set_regenerating(locked, False)
            return VariantNavResult(
                ok=False, token="error", toast="Regeneración falló: error inesperado"
            )

    async def _maybe_retry_audio_transcription(
        self, approval: ApprovalRecord, vip_text: str
    ) -> str | None:
        """Re-attempt audio/video_note transcription on regen if still missing."""
        audio_file_id = getattr(approval, "audio_file_id", None)
        audio_kind = getattr(approval, "audio_kind", None)
        if not audio_file_id or audio_kind not in ("voice", "audio", "video_note"):
            return None
        if (
            self._audio_transcription is None
            or not getattr(self._audio_transcription, "enabled", False)
            or self._media_downloader is None
        ):
            return None
        from diana.application.media_text import (
            compose_audio_text,
            is_audio_transcribed_text,
        )

        if is_audio_transcribed_text(vip_text, audio_kind):
            return None
        try:
            data = await self._media_downloader(audio_file_id)
            if not data or len(data) > self._max_audio_bytes:
                return None
            if audio_kind == "video_note":
                result = await self._audio_transcription.transcribe_video_note(
                    data, mime_type="video/mp4"
                )
            elif audio_kind == "voice":
                result = await self._audio_transcription.transcribe(
                    data, filename="voice.ogg", mime_type="audio/ogg"
                )
            else:
                result = await self._audio_transcription.transcribe(
                    data, filename="audio.mp3", mime_type="audio/mpeg"
                )
        except Exception as exc:
            logger.warning(
                "draft_regen_audio_retry_failed",
                extra={
                    "turn_id": str(approval.turn_id),
                    "audio_kind": audio_kind,
                    "error_type": type(exc).__name__,
                },
            )
            return None
        clean = (getattr(result, "transcript", None) or "").strip()
        if not getattr(result, "enabled", False) or not clean:
            return None
        return _merge_retried_transcript(vip_text, audio_kind, result, compose_audio_text)

    async def _resolve_vip_text(
        self, chat_id: int, trigger_message_id: int | None
    ) -> str:
        if self._history is None:
            return ""
        recent = await self._history.get_recent(chat_id, limit=40)
        if trigger_message_id is not None:
            for row in reversed(recent):
                if (
                    row.get("role") == "vip"
                    and row.get("telegram_message_id") == trigger_message_id
                ):
                    return str(row.get("text") or "")
        for row in reversed(recent):
            if row.get("role") == "vip":
                return str(row.get("text") or "")
        return ""

    async def _notify_regenerating(
        self, on_start: RegeneratingCallback | None
    ) -> None:
        """Best-effort live 'Regenerando' signal; a fault never aborts the run."""
        if on_start is None:
            return
        try:
            await on_start()
        except Exception:
            logger.debug("draft_regen_start_callback_failed", exc_info=True)

    async def _set_regenerating(
        self, approval: ApprovalRecord, flag: bool
    ) -> ApprovalRecord | None:
        live = await self._approvals.get_by_turn(approval.turn_id)
        if live is None or live.status != "waiting":
            return None
        eval_dict = ensure_versions(
            live.evaluation,
            draft_text=live.draft_text,
            reason=live.cognitive_summary or "",
            vip_text=read_versions(live.evaluation).get("vip_text") or "",
        )
        v = read_versions(eval_dict)
        eval_dict[VERSIONS_KEY] = {
            **v,
            "regenerating": flag,
        }
        return await self._approvals.update_draft(
            live.turn_id,
            draft_text=live.draft_text,
            evaluation=eval_dict,
            cognitive_summary=live.cognitive_summary,
        )

    async def _apply_selection(
        self, approval: ApprovalRecord, selected: int
    ) -> ApprovalRecord | None:
        eval_dict = ensure_versions(
            approval.evaluation,
            draft_text=approval.draft_text,
            reason=approval.cognitive_summary or "",
            vip_text=read_versions(approval.evaluation).get("vip_text") or "",
        )
        v = read_versions(eval_dict)
        items = v["items"]
        selected = max(0, min(selected, len(items) - 1))
        item = items[selected]
        text = str(item.get("text") if isinstance(item, dict) else item)
        reason = (
            str(item.get("reason") or approval.cognitive_summary or "")
            if isinstance(item, dict)
            else (approval.cognitive_summary or "")
        )
        eval_dict[VERSIONS_KEY] = {
            **v,
            "selected": selected,
            "regenerating": False,
        }
        return await self._approvals.update_draft(
            approval.turn_id,
            draft_text=text,
            evaluation=eval_dict,
            cognitive_summary=reason,
        )

    async def _refresh_owner_message(self, approval: ApprovalRecord) -> None:
        edit = getattr(self._notifier, "edit_draft", None)
        if not callable(edit) or approval.owner_message_id is None:
            return
        vip_name = await resolve_vip_display_name(
            self._vips, approval.vip_id, approval.chat_id
        )
        text = build_owner_draft_text(approval, vip_name=vip_name)
        try:
            await edit(
                owner_message_id=approval.owner_message_id,
                text=text,
                turn_id=approval.turn_id,
                chat_id=approval.chat_id,
                show_quality_feedback=(
                    self._feature_quality_feedback_enabled
                    and approval.vip_id is not None
                ),
                show_close_without_reply=self._feature_silent_close_enabled,
            )
        except Exception:
            logger.exception(
                "draft_variant_edit_failed",
                extra={"turn_id": str(approval.turn_id)},
            )


__all__ = [
    "APPROVAL_REASON_LABELS",
    "AUTONOMY_KEY",
    "CLOSING_HOOKS_SKIPPED_KEY",
    "CLOSING_REASON",
    "offers_closing_without_reply",
    "DOCTRINE_NA_LABEL",
    "DOCTRINE_RELEVANT_KEY",
    "DIMENSION_LABELS_ES",
    "MAX_DRAFT_VARIANTS",
    "VERSIONS_KEY",
    "REGEN_HINT_KEY",
    "MAX_REGEN_HINT_CHARS",
    "build_regen_hint_knowledge",
    "read_regen_hint",
    "truncate_regen_hint",
    "with_regen_hint",
    "without_regen_hint",
    "DraftVariantService",
    "RegeneratingCallback",
    "VariantNavResult",
    "build_owner_draft_text",
    "ensure_versions",
    "format_draft_owner_text",
    "format_draft_owner_messages",
    "escape_html",
    "telegram_utf16_len",
    "OWNER_MESSAGE_SAFE_UTF16",
    "localize_reason",
    "read_versions",
    "resolve_vip_display_name",
    "selected_text",
]
