"""Owner-facing Spanish labels and tipo mapping for escalation reasons.

Machine `tipo` / `reason` stay stable English/snake_case for stores and parsers.
Spanish strings are display-only (owner DM).
"""

from __future__ import annotations

# Deterministic / Decider / J.4 reasons that are themselves a tipo.
SYSTEM_ESCALATION_TIPOS = frozenset(
    {
        "frustracion_directa",
        "pregunta_repetida",
        "pago_precio",
        "compromiso_real",
        "identidad_ia",
        "palabra_prohibida",
    }
)

_LABELS_ES: dict[str, str] = {
    "frustracion_directa": "Frustración directa (VIP molesta)",
    "pregunta_repetida": "Pregunta repetida",
    "pago_precio": "Pago / precio",
    "compromiso_real": "Compromiso real",
    "identidad_ia": "Identidad IA",
    "palabra_prohibida": "Palabra prohibida",
    "semantica": "Semántica",
}

# Owner-facing message per false-positive resume key (AGENTS §4.21). One source
# for both entry points (the escalation DM button and the /fp command), so the
# same fact is never written twice with different wording. Keys are the
# ``FpResumeKey`` vocabulary; ``marked`` is the neutral fallback.
FP_RESUME_MESSAGES_ES: dict[str, str] = {
    "draft_sent": (
        "Falso positivo marcado ✅\nTe envié el borrador para aprobar."
    ),
    "opened_gray_zone": (
        "Falso positivo marcado ✅\nTe envié la consulta de doctrina (zona gris) para que definas la regla."
    ),
    "blocked_safety": (
        "Falso positivo marcado ✅\nNo generé borrador: ese turno se frenó por "
        "seguridad. Puedes responder manualmente al suscriptor."
    ),
    "skipped_new_turn": (
        "Falso positivo marcado ✅\nEl suscriptor ya escribió algo nuevo: ese "
        "mensaje quedó reemplazado. Atiende el turno nuevo."
    ),
    "skipped_owner_wrote": (
        "Falso positivo marcado ✅\nYa escribiste tú en ese chat después de la "
        "escalación, así que no generé borrador para no duplicar tu respuesta."
    ),
    "skipped_no_vip_text": (
        "Falso positivo marcado ✅\nNo pude recuperar el mensaje original para "
        "generar el borrador. Puedes responderle a mano."
    ),
    "skipped_no_draft_generated": (
        "Falso positivo marcado ✅\nNo pude preparar un borrador usable para "
        "ese turno. Puedes responderle a mano."
    ),
    "skipped_no_connection": (
        "Falso positivo marcado ✅\nNo pude preparar el borrador: falta la "
        "conexión de negocio de ese chat. Puedes responderle a mano."
    ),
    "skipped_unavailable": (
        "Falso positivo marcado ✅\nNo pude preparar el borrador porque el "
        "generador no está disponible en este momento. Puedes responderle a mano."
    ),
    "skipped_in_progress": (
        "Falso positivo marcado ✅\nYa estaba preparando el borrador de ese "
        "turno; te llega en un momento."
    ),
    "skipped_error": (
        "Falso positivo marcado ✅\nNo pude preparar el borrador. Puedes "
        "responderle a mano."
    ),
    "stale": (
        "Falso positivo marcado ✅\nEse turno ya no aplica: se resolvió, lo "
        "reemplazó otro más reciente o el suscriptor ya recibió respuesta."
    ),
    "marked": "Falso positivo marcado ✅",
    "failed": "No se pudo marcar",
}


_ESCALATION_REASON_LABELS_ES: dict[str, str] = {
    "frustracion_directa": "Frustración directa (VIP molesta)",
    "pregunta_repetida": "Pregunta repetida",
    "pago_precio": "Pago / precio",
    "compromiso_real": "Compromiso real",
    "identidad_ia": "Identidad IA",
    "palabra_prohibida": "Palabra prohibida",
    "risk_high": "Riesgo alto en la conversación",
    "safety_below_threshold": "El contenido no pasó el control de seguridad",
    "safety": "El contenido no pasó el control de seguridad",
    "doctrine_not_found": "Falta una regla de negocio para responder",
    "recordatorio_zona_gris": "Recordatorio: la consulta sigue pendiente",
    "cierre_sin_respuesta": "El suscriptor cerró o solo acusó recibo",
    "escalation_false_positive_resume": "Revisión tras marcar un falso positivo",
    "plantilla_deteccion_ia": "Detectó una pregunta sobre si es una IA",
    "forbidden": "Palabra prohibida",
    "autonomous_ok": "Diana habría enviado sola, pero este VIP aún no está activado",
    "autonomous_below_threshold": (
        "Diana no envió sola: el borrador no alcanzó los mínimos de autonomía"
    ),
    "ok_for_human_review": "Diana no envió sola: el turno pasa por tu revisión",
}

_DOCTRINE_REASON_LABELS_ES: dict[str, str] = {
    "doctrine_not_found": "Falta una regla de negocio para responder",
    "recordatorio_zona_gris": "Recordatorio: la consulta sigue pendiente",
    "escalation_false_positive_resume": (
        "Revisión tras marcar un falso positivo"
    ),
}

_DEFAULT_ESCALATION_REASON = "Requiere tu revisión"
_DEFAULT_DOCTRINE_REASON = (
    "Diana necesita una regla de negocio para este caso"
)


def _split_sandbox_prefix(text: str) -> tuple[str, str]:
    if " | " not in text:
        return "", text
    prefix, _, tail = text.rpartition(" | ")
    return prefix.strip(), tail.strip()


def _format_prefix(prefix: str) -> str:
    if not prefix:
        return ""
    p = prefix.strip()
    if p.upper().startswith("SANDBOX"):
        rest = p.split("—", 1)[1].strip() if "—" in p else ""
        rest = rest.replace("profile:", "perfil").strip()
        return f"Sandbox ({rest}) · " if rest else "Sandbox · "
    return f"{p} · "


def _readable_keyword_detail(detail: str) -> str:
    parts = [
        part.strip()
        for part in detail.replace(";", ",").split(",")
        if part.strip()
    ]
    if not parts:
        return ""
    quoted = ", ".join(f"«{part}»" for part in parts)
    return f" (coincidió: {quoted})"


def localize_escalation_reason(reason: str, tipo: str = "semantica") -> str:
    """Machine escalation reason → clear Spanish for the owner DM.

    Never exposes snake_case tokens or ``reason=`` prefixes; unknown values
    fall back to the localized tipo or a neutral review message.
    """
    text = (reason or "").strip()
    prefix, text = _split_sandbox_prefix(text)
    rendered_prefix = _format_prefix(prefix)
    if not text:
        fallback = _ESCALATION_REASON_LABELS_ES.get(tipo)
        if fallback is None and tipo and tipo != "semantica":
            label = label_es_for_tipo(tipo)
            if label and label != tipo:
                fallback = label
        return rendered_prefix + (fallback or _DEFAULT_ESCALATION_REASON)
    if text in _ESCALATION_REASON_LABELS_ES:
        return rendered_prefix + _ESCALATION_REASON_LABELS_ES[text]
    if ":" in text:
        head, _, tail = text.partition(":")
        head_label = _ESCALATION_REASON_LABELS_ES.get(head.strip())
        if head_label is not None:
            detail = _readable_keyword_detail(tail.strip())
            return rendered_prefix + f"{head_label}{detail}"
    if text != "semantica":
        tipo_label = _ESCALATION_REASON_LABELS_ES.get(tipo)
        if tipo_label is not None:
            return rendered_prefix + tipo_label
        if tipo and tipo != "semantica":
            label = label_es_for_tipo(tipo)
            if label and label != tipo:
                return rendered_prefix + label
    return rendered_prefix + _DEFAULT_ESCALATION_REASON


def localize_doctrine_reason(reason: str) -> str:
    """Machine doctrine reason → clear Spanish for the owner DM."""
    text = (reason or "").strip()
    prefix, text = _split_sandbox_prefix(text)
    rendered_prefix = _format_prefix(prefix)
    label = _DOCTRINE_REASON_LABELS_ES.get(text)
    if label is None:
        label = _ESCALATION_REASON_LABELS_ES.get(text)
    if label is None and ":" in text:
        head, _, tail = text.partition(":")
        head = head.strip()
        head_label = _DOCTRINE_REASON_LABELS_ES.get(head) or _ESCALATION_REASON_LABELS_ES.get(head)
        if head_label is not None:
            label = head_label + _readable_keyword_detail(tail.strip())
    return rendered_prefix + (label or _DEFAULT_DOCTRINE_REASON)


def tipo_from_reason(reason: str) -> str:
    """Map decision.reason to escalation tipo; default semantica."""
    if reason in SYSTEM_ESCALATION_TIPOS:
        return reason
    return "semantica"


def label_es_for_tipo(tipo: str) -> str:
    """Human Spanish label for owner DM; falls back to raw tipo."""
    return _LABELS_ES.get(tipo, tipo)


def fp_resume_message(key: str) -> str:
    """Owner-facing message for a resume key; neutral fallback when unknown."""
    return FP_RESUME_MESSAGES_ES.get(key) or FP_RESUME_MESSAGES_ES["marked"]


__all__ = [
    "FP_RESUME_MESSAGES_ES",
    "SYSTEM_ESCALATION_TIPOS",
    "fp_resume_message",
    "label_es_for_tipo",
    "localize_doctrine_reason",
    "localize_escalation_reason",
    "tipo_from_reason",
]
