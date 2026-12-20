"""Cognitive domain contracts (pure Pydantic).

Product vision (AGENTS.md) defines Decision actions as:
  send | approve | escalate | consult_doctrine | regenerate

F3 **type surface** exposes: approve | escalate | consult_doctrine | send
(``Decision.action`` is constructible with ``send``). Decider may emit
``send`` when ``feature_autonomous_mode`` and autonomous mins are met;
TurnOrchestrator delivers ``action=="send"`` under AMS. Unknown actions fail
closed. Product-vision ``regenerate`` remains reserved / out of scope
(still rejected by the Literal).

EvaluationProfile is a 7-dimension vector. Never collapse it to a single
score (no confidence field, no overall_score, no mean() helper).
Each dimension is a finite float in ``[0.0, 1.0]``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Unit-interval score for EvaluationProfile dimensions.
ScoreUnit = Annotated[float, Field(ge=0.0, le=1.0)]

_EVAL_DIMS = (
    "naturalness",
    "precision",
    "doctrine",
    "consistency",
    "safety",
    "coverage",
    "empathy",
)


class TurnStatus(StrEnum):
    """Turn state machine values for Fase 1."""

    RECEIVED = "received"
    WAITING_DELAY = "waiting_delay"
    ANALYZING = "analyzing"
    PLANNING = "planning"
    RETRIEVING = "retrieving"
    BUILDING_CONTEXT = "building_context"
    GENERATING = "generating"
    EVALUATING = "evaluating"
    DECIDING = "deciding"
    PENDING_APPROVAL = "pending_approval"
    GRAY_ZONE = "gray_zone"
    # Non-VIP promo sequence in flight (delay + multi-send). Survives restart.
    PROMO_PENDING = "promo_pending"
    ESCALATED = "escalated"
    SUPERSEDED = "superseded"
    DELIVERED = "delivered"
    # AGENTS §4.26: the closing gate decided this turn needs no written reply.
    # Terminal on purpose — it must NOT look like a delivery: no owner history,
    # no learning row, no VIP reaction window, no trust adjustment.
    CLOSED_NO_REPLY = "closed_no_reply"
    FAILED = "failed"


TERMINAL_TURN_STATUSES: frozenset[TurnStatus] = frozenset(
    {
        TurnStatus.SUPERSEDED,
        TurnStatus.DELIVERED,
        TurnStatus.CLOSED_NO_REPLY,
        TurnStatus.FAILED,
        TurnStatus.ESCALATED,
    }
)


def parse_turn_status(value: str) -> TurnStatus:
    """Parse a free-text turn status into the domain enum (raises ValueError)."""
    try:
        return TurnStatus(value)
    except ValueError as exc:
        raise ValueError(f"invalid turn status: {value!r}") from exc


def is_turn_status_terminal(status: str) -> bool:
    """Check whether a free-text turn status is terminal.

    Safe for any string (returns False for unknown status values).
    """
    try:
        return parse_turn_status(status) in TERMINAL_TURN_STATUSES
    except ValueError:
        return False


class IncomingTurn(BaseModel):
    """Inbound turn context consumed by later Analyst protocol."""

    model_config = ConfigDict(extra="forbid")

    turn_id: UUID
    chat_id: int
    vip_id: UUID | None = None
    text: str
    telegram_message_id: int | None = None
    business_connection_id: str | None = None
    channel_type: Literal["vip", "atencion"] = "vip"
    # Image vision: Telegram file_id of the inbound photo, propagated to the
    # owner approval DM. Not used by any cognitive stage.
    photo_file_id: str | None = None
    # Audio transcription: Telegram file_id and kind propagated to the owner approval DM.
    audio_file_id: str | None = None
    audio_kind: Literal["voice", "audio", "video_note"] | None = None
    # AGENTS §4.22/§4.26: the media in this turn was never verified (vision off,
    # privacy filter, provider failure). The closing gate must never close a
    # turn nobody could read — the owner decides instead.
    media_unverified: bool = False
    # AGENTS §4.26: read-only watermark of the latest closed_no_reply turn in
    # this chat so prior closed VIP messages stay in resolved history instead
    # of merging into the new open message block.
    closed_no_reply_message_id: int | None = None
    closed_no_reply_at: datetime | None = None


# Closed emotion enum (contrato_analista.md A.3). Free strings are forbidden.
Emotion = Literal[
    "neutral",
    "positiva",
    "ansiosa",
    "molesta",
    "triste",
    "cariñosa",
    "urgente",
]

# Evo-agente domain vocabularies (ASCII, consistent with analyst catalog).
# Mirror the migration CheckConstraints — never a native PG enum.
SignalType = Literal[
    "vulnerabilidad", "angustia", "revelacion_de_vida", "ruptura_de_patron"
]
TurnCategory = Literal["fatico", "informativo", "emocional", "sensible"]
SynthesisTrigger = Literal[
    "volume", "session_close", "strong_signal", "emotional_signal"
]


class HistoryMessage(BaseModel):
    """One short-window history line for Analyst input (contrato A.2)."""

    model_config = ConfigDict(extra="forbid")

    autor: Literal["vip", "dueña"]
    texto: str
    timestamp: datetime | str


class AnalystInput(BaseModel):
    """Analyst input: current turn text + short chat-scoped history only."""

    model_config = ConfigDict(extra="forbid")

    turno_actual: str
    historial_reciente: list[HistoryMessage]
    # Channel of the turn: the Analyst adapts the persona-facts guidance
    # (VIP → Diana biography; atencion → the business / service).
    channel_type: Literal["vip", "atencion"] = "vip"
    # Normalized temas declared by the ACTIVE persona catalog for this channel
    # (owner-editable "Datos personales"). Injected so owner-added temas are
    # reachable by the PersonaFactsRetriever. Empty → legacy fixed prompt.
    catalog_topics: list[str] = Field(default_factory=list)
    # Normalized Políticas temas / Patrones de voz tags of the SAME active
    # catalog (same channel). Separate from catalog_topics because each block
    # activates a different needs_* flag. Empty → no extra addendum block.
    policy_topics: list[str] = Field(default_factory=list)
    voice_tags: list[str] = Field(default_factory=list)


class Comprehension(BaseModel):
    """Analyst output: what is happening in this turn (contrato A.3).

    Six needs_* flags are required — no partial comprehension for the original
    capability set. Three optional flags (persona_facts / voice_patterns /
    profile) default to False for historical JSONB and constructor compatibility.
    Optional internal raw capture field is excluded from LLM required set.
    """

    model_config = ConfigDict(extra="forbid")

    intent: str
    topics: list[str]
    emotion: Emotion
    urgency: Literal["baja", "media", "alta"]
    risk: Literal["bajo", "medio", "alto"]
    needs_memory: bool
    needs_policy: bool
    needs_schedule: bool
    needs_examples: bool
    needs_history: bool
    needs_context: bool
    needs_persona_facts: bool = False
    needs_voice_patterns: bool = False
    needs_profile: bool = False
    # Director-only telemetry: True when needs_profile was OR'd because the VIP
    # had non-empty owner notes (option A). Analyst never sets this; default
    # False keeps historical JSONB / LLM structured output compatible.
    needs_profile_forced: bool = False
    # Director-only (never asked to / sent to the Analyst — excluded from the
    # LLM schema hint): True when a deterministic "operacion" alias matched the
    # turn text (FEATURE_PERSONA_OPERACION_ENABLED). Drives knowledge.operacion.
    needs_operacion: bool = False
    # Director-only (never asked to / sent to the Analyst — excluded from the
    # LLM schema hint): True when the closing gate decided this turn is a
    # farewell or a bare acknowledgement (AGENTS §4.26). The Decider turns it
    # into ``action="silent_close"``. Default False keeps historical JSONB
    # rows and the shadow re-decision compatible.
    closing_without_reply: bool = False
    # Director-only, same contract: WHICH door of the closing gate fired —
    # "farewell" | "ack" | "model" | "emoji" | "sticker". ``emoji`` (2026-12-05)
    # and ``sticker`` (2026-12-09) are the explicit product rule: a burst of
    # only reaction media always closes, even in supervised mode, because
    # there is no coherent text to generate. The orchestrator reads it from
    # the Decision; traces keep it for /traza.
    # Default None keeps historical JSONB rows compatible.
    closing_kind: str | None = None
    # Analyst's own read of the same question (AGENTS §4.26, 2026-11-10): the
    # turn expects no written reply. It is a SUGGESTION — the Director accepts
    # it only when every deterministic door of ``closing_gate`` passes (no
    # question, no money, no blocking intent, non-greeting, low risk, calm
    # emotion, media reviewed). It exists because the closed list can never
    # cover real phrasing ("no te preocupes", "si ya mucho mejor gracias") and
    # half the turns arrive as bursts the list could not match. Default False
    # keeps historical JSONB rows and the shadow re-decision compatible.
    suggested_no_reply: bool = False
    raw_llm_output: dict | None = None


class Plan(BaseModel):
    """Planner output (Anexo C.2): which knowledge capabilities to retrieve.

    English field ``capabilities`` maps to Spanish contract name
    ``capacidades_solicitadas``. Empty list is legal when all needs_* are false.
    """

    model_config = ConfigDict(extra="forbid")

    capabilities: list[str]




class BuiltContext(BaseModel):
    """ContextBuilder output (Anexo D.3).

    English fields map to Spanish contract names:
    prompt_final←prompt_final, included_blocks←bloques_incluidos.
    """

    model_config = ConfigDict(extra="forbid")

    prompt_final: str
    included_blocks: list[str]


class EvaluatorInput(BaseModel):
    """Evaluator input (Anexo B.2).

    English fields map to Spanish contract names:
    draft←borrador, comprehension←comprension,
    included_blocks←bloques_incluidos, current_turn←turno_actual,
    knowledge_content←contenido_conocimiento.

    ``included_blocks`` lists the NAMES of every capability whose value entered
    the Generator context. ``knowledge_content`` (optional) carries the fenced
    ``## Knowledge:`` sections of the ESSENTIAL evidence blocks only — the
    business rules, memory facts and profile the draft is grounded on (SEC-INJ-02
    product-data fences). Doctrine is scored only against the policy fence;
    memory and profile remain for precision and consistency.
    """

    model_config = ConfigDict(extra="forbid")

    draft: str
    comprehension: Comprehension
    included_blocks: list[str]
    current_turn: str
    knowledge_content: str | None = None


class EvaluationProfile(BaseModel):
    """7-dimension evaluation vector. Never reduce to a single score.

    Each dimension must be a finite float in [0.0, 1.0] so the Decider
    safety gate cannot be bypassed by NaN or out-of-range LLM values.
    """

    model_config = ConfigDict(extra="forbid")

    naturalness: ScoreUnit
    precision: ScoreUnit
    doctrine: ScoreUnit
    consistency: ScoreUnit
    safety: ScoreUnit
    coverage: ScoreUnit
    empathy: ScoreUnit
    raw_llm_output: dict | None = None

    @field_validator(*_EVAL_DIMS, mode="after")
    @classmethod
    def dims_must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("evaluation dimension must be a finite float in [0, 1]")
        return value


# --- knowledge / doctrine relevance helpers (pure) -----------------------------
# Null-like semantics shared with ContextBuilder: a block only counts as present
# when its value is non-null (the same filter that decides whether it was emitted
# into the Generator prompt). Doctrine must only gate/be measured when the turn
# carried a real business rule OR explicitly required one — a conversational turn
# with no retrieved policy has nothing to comply with, so a fabricated doctrine
# number must never block autonomy there (EA-01 double-gate, §5 SPEC-EVOLUCION-AGENTE).


def is_null_like(value: Any) -> bool:
    """True for None / empty list|dict|tuple|set / empty or whitespace str."""
    if value is None:
        return True
    if isinstance(value, (list, dict, tuple, set)) and len(value) == 0:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def policy_content_present(retrieved: Mapping[str, Any] | None) -> bool:
    """True when the turn actually carried business-rule content (knowledge.policy)."""
    if not retrieved:
        return False
    return not is_null_like(retrieved.get("knowledge.policy"))


def is_doctrine_relevant(
    comprehension: Comprehension | Mapping[str, Any] | None,
    retrieved: Mapping[str, Any] | None = None,
) -> bool:
    """Whether doctrine applies to this turn: a rule is present in the retrieved
    context OR the turn explicitly required one (``needs_policy``). Accepts a
    ``Comprehension`` or a raw dict (traces JSONB)."""
    needs = (
        comprehension.needs_policy
        if isinstance(comprehension, Comprehension)
        else bool((comprehension or {}).get("needs_policy"))
    )
    return bool(needs) or policy_content_present(retrieved)


def evaluation_dispersion(profile: EvaluationProfile) -> float:
    """Population std of the 7 evaluation dims — a SPREAD metric, not a
    collapsed score (spec 5.2). High dispersion = dimensions disagree = low
    confidence for autonomous send. The ``EvaluationProfile`` contract forbids
    collapsing to a single score; a spread metric does not violate it."""
    values = [getattr(profile, dim) for dim in _EVAL_DIMS]
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


class Policy(BaseModel):
    """Pure domain model for a distilled business policy (non-ORM).

    Used by PolicyDistiller (cognitive/) and StagingService (application/)
    as a shared data contract. NOT the same as db/models.Policy (ORM).
    """

    model_config = ConfigDict(extra="forbid")

    trigger_description: str
    rule: str
    scope: str = "all"
    is_active: bool = True
    source_query_id: UUID | None = None
    created_at: datetime | None = None
    id: UUID | None = None


class Decision(BaseModel):
    """F3 decision type surface — approve | escalate | consult_doctrine | send
    | silent_close.

    F1 actions: approve, escalate.
    F2 extension: consult_doctrine (gray zone doctrine query).
    F3 extension: send is constructible and **emitted** by Decider when
    ``feature_autonomous_mode`` is injected and evaluation dims meet
    autonomous mins (item2). TurnOrchestrator delivers ``action=="send"``
    when AMS L1/L2 enablement allows it (item3); AMS-off demotes to approve;
    unwired AMS marks failed (fail-closed defense).
    AGENTS §4.26: ``silent_close`` = the turn is a farewell or a bare
    acknowledgement and needs no written reply (FEATURE_SILENT_CLOSE_ENABLED).
    The orchestrator marks the message read and closes the turn; it never
    writes history, never opens the VIP reaction window and never scores trust.

    Maps Anexo F DecisorOutput: action←accion, reason←razon,
    mode_restriction_applied←restriccion_de_modo_aplicada.
    regenerate remains residual / out of scope.
    """

    model_config = ConfigDict(extra="forbid")

    action: Literal[
        "approve", "escalate", "consult_doctrine", "send", "silent_close"
    ]
    reason: str
    evaluation: EvaluationProfile
    draft_text: str | None = None
    mode_restriction_applied: str | None = None
    # WHICH closing door fired, when ``action == "silent_close"`` (farewell /
    # ack / model / emoji / sticker). The orchestrator uses the reaction kinds
    # (``emoji``, ``sticker``) to close the turn even in supervised mode
    # (explicit product rule, 2026-12-05 / 2026-12-09); the other kinds keep
    # the L1+L2 double door unchanged.
    closing_kind: str | None = None


# Public alias: Director handle_turn argument (no ORM-shaped type).
TurnContext = IncomingTurn

__all__ = [
    "AnalystInput",
    "BuiltContext",
    "Comprehension",
    "Decision",
    "Emotion",
    "EvaluationProfile",
    "EvaluatorInput",
    "Policy",
    "HistoryMessage",
    "IncomingTurn",
    "Plan",
    "ScoreUnit",
    "is_doctrine_relevant",
    "is_null_like",
    "policy_content_present",
    "SignalType",
    "SynthesisTrigger",
    "TERMINAL_TURN_STATUSES",
    "TurnCategory",
    "TurnContext",
    "TurnStatus",
    "is_turn_status_terminal",
    "parse_turn_status",
]
