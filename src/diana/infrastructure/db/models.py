"""SQLAlchemy 2.0 ORM models for F1 + F2 knowledge + F3 proactivity tables."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    func,
    text,
)
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base for Diana ORM models."""


class Vip(Base):
    __tablename__ = "vips"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    paused_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    frozen_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    auto_send: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class VipLink(Base):
    """Owner-declared link: ``secondary_vip_id`` is the same person as ``primary_vip_id``.

    Migration 039. One level only (a primary is never a secondary).
    """

    __tablename__ = "vip_links"
    __table_args__ = (
        CheckConstraint("secondary_vip_id <> primary_vip_id", name="ck_vip_links_distinct"),
        Index("ix_vip_links_primary_vip_id", "primary_vip_id"),
    )

    secondary_vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), primary_key=True
    )
    primary_vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MessageHistory(Base):
    __tablename__ = "message_history"
    __table_args__ = (
        Index("ix_message_history_chat_id_timestamp", "chat_id", text("timestamp DESC")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    role: Mapped[str] = mapped_column(Text, nullable=False)  # vip | owner | bot
    text: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Turn(Base):
    __tablename__ = "turns"
    __table_args__ = (
        Index("ix_turns_chat_id_status", "chat_id", "status"),
        Index("ix_turns_chat_id_created_at", "chat_id", text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("vips.id"),
        nullable=True,
    )
    # F4 channel tag ("vip" | "atencion"); default 'vip' keeps pre-F4 rows/behavior.
    channel_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'vip'")
    )
    # Domain values live in diana.cognitive.models.TurnStatus (TEXT in DB per plan R7).
    status: Mapped[str] = mapped_column(Text, nullable=False)
    trigger_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    superseded_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    # Failure reason (e.g. analista_schema_invalido). Nullable; set on mark_failed.
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migration 037: frozen at creation from SandboxService.is_active(chat_id).
    # Metric/learning readers exclude these rows (repositories.real_vip_turn).
    is_sandbox: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PipelineTrace(Base):
    __tablename__ = "pipeline_traces"
    __table_args__ = (
        Index("ix_pipeline_traces_turn_id", "turn_id"),
        Index("ix_pipeline_traces_vip_id_created_at", "vip_id", text("created_at DESC")),
        Index("ix_pipeline_traces_chat_id_created_at", "chat_id", text("created_at DESC")),
        Index("pipeline_traces_created_at_idx", text("created_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("turns.id"),
        nullable=False,
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("vips.id"),
        nullable=True,
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # F4 channel tag ("vip" | "atencion"); default 'vip' keeps pre-F4 rows/behavior.
    channel_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'vip'")
    )
    comprehension: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    retrieved: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    decision: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    delivery_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    timings: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PendingDelivery(Base):
    __tablename__ = "pending_deliveries"
    __table_args__ = (Index("ix_pending_deliveries_status_scheduled_at", "status", "scheduled_at"),)

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("vips.id"),
        nullable=True,
    )
    business_connection_id: Mapped[str] = mapped_column(Text, nullable=False)
    texts: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    decision: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'pending'"))
    # Referential integrity to turns (F1 foundation integrity).
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("turns.id"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PendingApproval(Base):
    __tablename__ = "pending_approvals"
    __table_args__ = (Index("ix_pending_approvals_status_created_at", "status", "created_at"),)

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("turns.id"),
        unique=True,
        nullable=False,
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("vips.id"),
        nullable=True,
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    business_connection_id: Mapped[str] = mapped_column(Text, nullable=False)
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    cognitive_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    evaluation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Image vision (migration 035): Telegram file_id to attach the photo to the
    # owner approval DM. NULL = plain text approval (pre-vision behavior).
    photo_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Audio transcription (migration 040): Telegram file_id and kind
    # ("voice" | "audio" | "video_note") to attach audio to the owner approval DM.
    audio_file_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    audio_kind: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'waiting'"))
    owner_message_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EscalationEvent(Base):
    __tablename__ = "escalation_events"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("turns.id"),
        nullable=False,
    )
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Owner escalation reply needs the chat's business connection at deliver
    # time (migration 032); the turn/approval rows do not carry it.
    business_connection_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    notificado: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("false"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class SystemConfig(Base):
    __tablename__ = "system_config"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Profile(Base):
    """VIP profile vector store — one embedding row per VIP."""

    __tablename__ = "profiles"

    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), primary_key=True,
    )
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    tipo: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class Memory(Base):
    """VIP-scoped episodic memory with embedding (BR-15: always filter by vip_id)."""

    __tablename__ = "memories"

    # Fix round (L3): the visibility gate depends on `status` — the vocabulary
    # is enforced at the schema level (mirrors migration 022 CheckConstraint).
    __table_args__ = (
        CheckConstraint(
            "status IN ('auto', 'pending_owner', 'approved', 'discarded')",
            name="ck_memories_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=False,
    )
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    # F5-09 (REQ-MEM-09): visibility lifecycle. auto | pending_owner | approved | discarded.
    # Server default keeps existing (pre-022) rows readable as 'auto'.
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'auto'"))
    # Soft reference to the turn that originated the fact (backfill rows: NULL).
    # Intentionally no FK — same loose coupling as Policy.source_query_id.
    source_turn_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class BackfillQueue(Base):
    """Persistent per-VIP memory backfill job (REQ-MEM-05, F5 Pool 2).

    Durable queue: one job per VIP (partial unique index on active rows),
    lifecycle ``pending → processing → done | failed``. ``window_index``
    tracks the next transcript window to extract and ``state`` (jsonb)
    carries the facts accumulated from previous windows, so a crash mid-run
    is resumable (recover_stale requeues orphans on job start).
    """

    __tablename__ = "backfill_queue"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','processing','done','failed')",
            name="ck_backfill_queue_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), nullable=False,
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    window_index: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class Context(Base):
    """Chat-scoped context window (short-lived, expires)."""

    __tablename__ = "contexts"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class Policy(Base):
    """Vector-indexed business policy (active + scope-filtered at query time)."""

    __tablename__ = "policies"
    __table_args__ = (
        Index("ix_policies_vip_id", "vip_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    trigger_description: Mapped[str] = mapped_column(Text, nullable=False)
    rule: Mapped[str] = mapped_column(Text, nullable=False)
    # Migración 038: temas heredados del turno que originó la doctrina (los
    # mismos que emite el Analista). Permiten el match determinista por tema,
    # igual que las políticas del panel — el embedding solo acierta con
    # repeticiones casi literales. Vacío = doctrina previa a la migración o
    # nacida de un turno sin temas (solo retrieval por similitud).
    temas: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    scope: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'all'"))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"),
    )
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_query_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True,
        # Intentionally no FK: gray_zone_queries may be cleaned independently.
        # Loose coupling avoids circular deletion constraints during staging.
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class Example(Base):
    """Curated example pool (never populated from memory — staging bridge only)."""

    __tablename__ = "examples"
    __table_args__ = (
        Index("ix_examples_vip_id", "vip_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    embedding: Mapped[Any] = mapped_column(Vector(384), nullable=False)
    turn_text: Mapped[str] = mapped_column(Text, nullable=False)
    draft_text: Mapped[str] = mapped_column(Text, nullable=False)
    corrected_text: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_counter_example: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"),
    )
    quality: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="standard",
        server_default=text("'standard'"),
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class StagingCandidate(Base):
    """Unverified learning artifact awaiting promotion (staging bridge)."""

    __tablename__ = "staging_candidates"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    candidate_type: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("turns.id"), nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class GrayZoneQuery(Base):
    """Open doctrinal question awaiting owner resolution."""

    __tablename__ = "gray_zone_queries"
    __table_args__ = (
        Index("ix_gray_zone_queries_chat_id", "chat_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    # F4: atencion chat freeze resolves by chat_id (vip_id is NULL there).
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # F4: source business connection for supervised-delivery reconstruction.
    business_connection_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("turns.id"), nullable=False,
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    draft: Mapped[str] = mapped_column(Text, nullable=False)
    # FEATURE_GRAY_ZONE_PROPOSAL_ENABLED (migración 033): system-generated RULE
    # proposal persisted on the open query for audit + dp: callback recovery.
    # Audit-only — never a knowledge-bank write.
    proposed_rule: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposal_source: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Migración 038: temas (`comprehension.topics`, sin la intención) que el
    # Analista asignó al turno que abrió la consulta, sin normalizar. Al
    # guardar la regla viva se copian a `policies.temas` pasados por
    # `normalize_tags`.
    topics: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'open'"),
    )
    freeze_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LearningMetric(Base):
    """Post-turn learning metrics (F3+). Schema completeness only."""

    __tablename__ = "learning_metrics"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    metric_name: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class RecontactSchedule(Base):
    """Scheduled recontact for a VIP after inactivity (F3 proactivity)."""

    __tablename__ = "recontact_schedules"
    __table_args__ = (
        Index("ix_recontact_schedules_next_status", "next_contact_at", "status"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("vips.id", ondelete="CASCADE"),
        nullable=False,
    )
    last_contact_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
    )
    next_contact_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class PromoTrigger(Base):
    """Exact-match promo trigger with multi-message sequence (F3 proactivity)."""

    __tablename__ = "promo_triggers"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    trigger_text: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    response_sequence: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
    repeat_first_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class PromoExecution(Base):
    """Record of a promo sequence delivery to a chat (F3 proactivity)."""

    __tablename__ = "promo_executions"
    __table_args__ = (
        Index(
            "ix_promo_executions_chat_trigger_sent",
            "chat_id",
            "trigger_id",
            text("sent_at DESC"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    trigger_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("promo_triggers.id"), nullable=False,
    )
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    sequence_sent: Mapped[list[Any] | None] = mapped_column(JSONB, nullable=True)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'sent'"),
    )


class OwnerMark(Base):
    """Owner feedback on a turn (e.g. false_positive escalation mark)."""

    __tablename__ = "owner_marks"
    __table_args__ = (
        Index("ix_owner_marks_kind_created", "kind", "created_at"),
    )

    turn_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    kind: Mapped[str] = mapped_column(Text, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class PersonaVersion(Base):
    """Versioned persona catalog snapshot (owner admin, Item 1).

    Each row stores a complete validated persona catalog dict
    (voz_configurada, persona_facts, voice_patterns, policies, schedule).
    At most one row per channel is active (enforced by the partial unique
    index ``uq_persona_versions_active`` over ``(channel_type, is_active)``).
    ``channel_type`` is ``vip`` | ``atencion``; the version counter is a
    global sequence shared across channels.
    """

    __tablename__ = "persona_versions"
    __table_args__ = (
        Index("ix_persona_versions_created_at", text("created_at DESC")),
        Index(
            "uq_persona_versions_active",
            "channel_type",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
        Index("uq_persona_versions_version", "version", unique=True),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    channel_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'vip'")
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )


class EphemeralEvent(Base):
    """Time-bounded context the owner injects (eventos temporales).

    Active when ``not is_paused AND start_at <= now < end_at``. Past its
    ``end_at`` the row is ignored by the augmenter; no manual cleanup needed.
    """

    __tablename__ = "ephemeral_events"

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class DailyMessageLimit(Base):
    """Per-chat daily client-message counter (F4-02, atencion channel).

    Keyed by ``(chat_id, fecha_local)`` so the count resets when the local day
    (``America/Mexico_City``) changes. The increment/enforce logic is Item 2;
    this item only creates the schema.
    """

    __tablename__ = "daily_message_limits"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fecha_local: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )


class AtencionCycle(Base):
    """Chat-level atencion lifecycle (F4): starts on first promo delivery.

    The cycle is what enables the atencion pipeline for a non-VIP chat:
    ``started_at`` anchors a 1-day linear window via ATENCION_CYCLE_WINDOW_DAYS
    (started once, never extended by re-triggers), and ``closed_at``/
    ``close_reason`` terminate the cycle early when payment intent is
    confirmed (owner delivers manually afterwards).
    """

    __tablename__ = "atencion_cycles"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class VipProfile(Base):
    """LLM-synthesized per-VIP profile (Fase 1 writer).

    DISTINTO de ``profiles`` (tabla vector, memories.py) y de ``/vip_profile``
    (comando legacy admin que opera sobre esa tabla vector). ``synthesis_trigger``
    vocab: volume | session_close | strong_signal | emotional_signal (Text + CHECK,
    never a native PG enum). Fase 0 = schema-only (no writer yet).
    """

    __tablename__ = "vip_profile"
    __table_args__ = (
        CheckConstraint(
            "synthesis_trigger IS NULL OR synthesis_trigger IN "
            "('volume','session_close','strong_signal','emotional_signal')",
            name="ck_vip_profile_synthesis_trigger",
        ),
    )

    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), primary_key=True,
    )
    stable_traits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    recent_trend: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    sensitivities: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_synthesized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    synthesis_trigger: Mapped[str | None] = mapped_column(Text, nullable=True)


class VipProfileHistory(Base):
    """Snapshot of each prior synthesized profile version (drift audit, Fase 1)."""

    __tablename__ = "vip_profile_history"
    __table_args__ = (
        Index(
            "ix_vip_profile_history_vip_id_created_at",
            "vip_id",
            text("created_at DESC"),
        ),
        Index("ix_vip_profile_history_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    diff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class VipMoodState(Base):
    """Current 3-axis mood vector per VIP (Fase 3 writer; schema-only here)."""

    __tablename__ = "vip_mood_state"

    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), primary_key=True,
    )
    axis_playful_serious: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    axis_warm_distant: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    axis_energy: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class VipTrustBudget(Base):
    """Trust score per (VIP, turn_category) (Fase 5 writer; schema-only here).

    ``turn_category`` vocab: fatico | informativo | emocional | sensible
    (Text + CHECK, never a native PG enum). ``trust_score`` in [0, 1].
    """

    __tablename__ = "vip_trust_budget"
    __table_args__ = (
        CheckConstraint(
            "turn_category IN ('fatico','informativo','emocional','sensible')",
            name="ck_vip_trust_budget_turn_category",
        ),
    )

    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), primary_key=True,
    )
    turn_category: Mapped[str] = mapped_column(Text, primary_key=True)
    trust_score: Mapped[float] = mapped_column(
        Float, nullable=False, server_default=text("0.0")
    )
    correction_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    autonomous_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_correction_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class TurnCategoryLog(Base):
    """Per-turn category classification (Fase 2 writer; schema-only here).

    ``category`` vocab: fatico | informativo | emocional | sensible
    (Text + CHECK). One row per turn (unique ``turn_id``).

    Fase 2 shadow writer: ``would_autonomous`` (fast-lane habría autoenviado)
    y ``confidence`` (modo "no estoy seguro") NULL por defecto.
    """

    __tablename__ = "turn_category_log"
    __table_args__ = (
        CheckConstraint(
            "category IN ('fatico','informativo','emocional','sensible')",
            name="ck_turn_category_log_category",
        ),
        Index(
            "ix_turn_category_log_chat_id_created_at",
            "chat_id",
            text("created_at DESC"),
        ),
        Index("ix_turn_category_log_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("turns.id"), nullable=False, unique=True,
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    # Fase 2 shadow measurement (migración 026). ``would_autonomous`` is a
    # SHADOW proxy — "the fast-lane WOULD have auto-sent in shadow" (F2
    # measurement), NOT a promise of real auto-send; it ignores vip_trust_budget
    # (EA-01) and the EA-02(3) draft-safety check, both Fase 5. NULL by default.
    # Columns only — the CHECK ``ck_turn_category_log_category`` is NOT extended
    # ("no estoy seguro" is expressed via confidence < classifier_confidence_min).
    would_autonomous: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class EmotionalSignalLog(Base):
    """Emotional signal per turn (componente transversal, Fase 0 writer: detector).

    ``signal_type`` vocab: vulnerabilidad | angustia | revelacion_de_vida |
    ruptura_de_patron (Text + CHECK). ``pipeline_would_have_escalated`` is NULL
    for fast-lane turns that skipped the Decider (Fase 2).
    """

    __tablename__ = "emotional_signal_log"
    __table_args__ = (
        CheckConstraint(
            "signal_type IN "
            "('vulnerabilidad','angustia','revelacion_de_vida','ruptura_de_patron')",
            name="ck_emotional_signal_log_signal_type",
        ),
        Index(
            "ix_emotional_signal_log_vip_id_created_at",
            "vip_id",
            text("created_at DESC"),
        ),
        Index("ix_emotional_signal_log_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    vip_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=True,
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("turns.id"), nullable=False, unique=True,
    )
    signal_type: Mapped[str] = mapped_column(Text, nullable=False)
    intensity: Mapped[float] = mapped_column(Float, nullable=False)
    should_trigger_synthesis: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    should_escalate_to_owner: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    # NULL for fast-lane turns without a Decider — Fase 2.
    pipeline_would_have_escalated: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class TurnOutcomeLog(Base):
    """Per-turn learning-circle ledger (Fila 4, migration 030).

    The Fila 4 ledger: written post-turn (shadow verdict + draft score),
    updated when the owner resolves (outcome + sent score + quality delta) and
    when the VIP reaction window closes (vip_signal). Vocabularies are TEXT +
    CHECK (never native PG enums), mirroring the other agent-evolution tables.

    ANTI-CONTAMINATION: this table is a pure calibration metric — it must
    never feed ``memories``, ``examples`` or ``vip_profile``.
    """

    __tablename__ = "turn_outcome_log"
    __table_args__ = (
        CheckConstraint(
            "shadow_verdict IN ('send','blocked','escalate','doctrine')",
            name="ck_turn_outcome_log_shadow_verdict",
        ),
        CheckConstraint(
            "owner_outcome IS NULL OR owner_outcome IN "
            "('approved_as_is','corrected','escalated')",
            name="ck_turn_outcome_log_owner_outcome",
        ),
        CheckConstraint(
            "vip_signal IS NULL OR vip_signal IN "
            "('positive','neutral','negative','silence')",
            name="ck_turn_outcome_log_vip_signal",
        ),
        CheckConstraint(
            "correction_severity IS NULL OR correction_severity "
            "IN ('minor','moderate','major')",
            name="ck_turn_outcome_log_correction_severity",
        ),
        Index(
            "ix_turn_outcome_log_vip_id_created_at",
            "vip_id",
            text("created_at DESC"),
        ),
        Index("ix_turn_outcome_log_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"),
    )
    turn_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("turns.id"), nullable=False, unique=True,
    )
    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id"), nullable=False,
    )
    shadow_verdict: Mapped[str] = mapped_column(Text, nullable=False)
    shadow_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    draft_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    sent_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    quality_delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    blocked_dims: Mapped[list[Any] | None] = mapped_column(
        JSONB, nullable=True, server_default=text("'[]'::jsonb")
    )
    vip_signal: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SPEC-EA-07: severity tag of the owner's correction (minor/moderate/major).
    # Pure calibration metadata shadow — never feeds memories/examples/vip_profile,
    # and never touches the trust score while FEATURE_SEVERITY_TRUST_DECREMENT is OFF.
    correction_severity: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )


class ProfileSynthesisQueue(Base):
    """Durable profile-synthesis queue (Fila 4 C4, migration 031).

    Persists the in-memory synthesis guard (``ProfileSynthesisTriggerService``)
    so pending/processing resynthesis survives restarts: ``pending`` → claimed
    atomically to ``processing`` by the job's drain; ``recover_stale`` resets
    abandoned ``processing`` rows back to ``pending`` at job start (pattern
    ``backfill_queue.recover_stale``).

    ``trigger`` vocab: volume | session_close | strong_signal | emotional_signal
    (Text + CHECK, never a native PG enum).
    """

    __tablename__ = "profile_synthesis_queue"
    __table_args__ = (
        CheckConstraint(
            "trigger IN "
            "('volume','session_close','strong_signal','emotional_signal')",
            name="ck_profile_synthesis_queue_trigger",
        ),
        CheckConstraint(
            "status IN ('pending','processing')",
            name="ck_profile_synthesis_queue_status",
        ),
    )

    vip_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("vips.id", ondelete="CASCADE"), primary_key=True,
    )
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(),
    )
