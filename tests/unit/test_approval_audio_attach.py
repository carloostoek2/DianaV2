"""Persistence, DTO contracts, migration, and owner-DM attach for audio media."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from diana.application.admin_service import AdminService
from diana.application.memory import (
    InMemoryEscalationStore,
    InMemoryPendingApprovalStore,
    InMemoryTurnStore,
)
from diana.application.turn_coordinator import TurnCoordinator
from diana.application.ports import (
    ApprovalRecord,
    DraftNotification,
    VipInboundMessage,
)
from diana.cognitive.models import Decision, EvaluationProfile, IncomingTurn
from diana.infrastructure.db.models import PendingApproval
from diana.infrastructure.db.repositories.approvals import approval_orm_to_record
from diana.telegram.notifier import AiogramOwnerNotifier

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = REPO_ROOT / "alembic" / "versions" / "040_approval_audio_file_id.py"


def _load_migration_040():
    spec = importlib.util.spec_from_file_location(
        "migration_040_approval_audio_file_id", MIGRATION_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _approval_row(**overrides) -> SimpleNamespace:
    base = dict(
        id=uuid4(),
        turn_id=uuid4(),
        chat_id=42,
        business_connection_id="bc",
        draft_text="draft",
        status="waiting",
        vip_id=None,
        cognitive_summary=None,
        evaluation=None,
        owner_message_id=None,
        photo_file_id=None,
        audio_file_id=None,
        audio_kind=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("audio_kind", "method_name", "expected_kwargs"),
    [
        (
            "voice",
            "send_voice",
            {"chat_id": 999, "voice": "aud-1", "caption": "🎤 Nota de voz del VIP"},
        ),
        (
            "audio",
            "send_audio",
            {"chat_id": 999, "audio": "aud-1", "caption": "🎵 Audio del VIP"},
        ),
        (
            "video_note",
            "send_video_note",
            {"chat_id": 999, "video_note": "aud-1"},
        ),
        (
            None,
            "send_audio",
            {"chat_id": 999, "audio": "aud-1", "caption": "🎵 Audio del VIP"},
        ),
    ],
)
async def test_notify_draft_attaches_audio_by_kind(
    audio_kind: str | None,
    method_name: str,
    expected_kwargs: dict,
) -> None:
    bot = MagicMock()
    bot.send_voice = AsyncMock(return_value=SimpleNamespace(message_id=1))
    bot.send_audio = AsyncMock(return_value=SimpleNamespace(message_id=1))
    bot.send_video_note = AsyncMock(return_value=SimpleNamespace(message_id=1))
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=2))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)

    mid = await notifier.notify_draft(
        DraftNotification(
            turn_id=uuid4(),
            chat_id=42,
            vip_text="[nota de voz: hola]",
            draft_text="hola",
            reason="ok",
            business_connection_id="bc",
            audio_file_id="aud-1",
            audio_kind=audio_kind,  # type: ignore[arg-type]
        )
    )

    assert mid == 2
    getattr(bot, method_name).assert_awaited_once_with(**expected_kwargs)
    for other in {"send_voice", "send_audio", "send_video_note"} - {method_name}:
        getattr(bot, other).assert_not_awaited()
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_draft_audio_failure_is_best_effort(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bot = MagicMock()
    bot.send_voice = AsyncMock(side_effect=RuntimeError("expired file_id"))
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=7))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()

    with caplog.at_level(logging.WARNING, logger="diana.telegram"):
        mid = await notifier.notify_draft(
            DraftNotification(
                turn_id=turn_id,
                chat_id=42,
                vip_text="[nota de voz]",
                draft_text="draft",
                reason="ok",
                business_connection_id="bc",
                audio_file_id="stale-aud",
                audio_kind="voice",
            )
        )

    assert mid == 7
    bot.send_message.assert_awaited_once()
    warnings = [r for r in caplog.records if r.message == "draft_audio_attach_failed"]
    assert len(warnings) == 1
    assert warnings[0].turn_id == str(turn_id)  # type: ignore[attr-defined]
    assert warnings[0].chat_id == 42  # type: ignore[attr-defined]
    assert warnings[0].audio_kind == "voice"  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_notify_draft_without_audio_sends_no_audio() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=9))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)

    await notifier.notify_draft(
        DraftNotification(
            turn_id=uuid4(),
            chat_id=42,
            vip_text="hola",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
        )
    )

    bot.send_voice.assert_not_called()
    bot.send_audio.assert_not_called()
    bot.send_video_note.assert_not_called()


@pytest.mark.parametrize("kind", ["voice", "audio", "video_note", None])
def test_dtos_accept_valid_audio_fields(kind: str | None) -> None:
    tid = uuid4()
    aid = uuid4()

    approval = ApprovalRecord(
        id=aid,
        turn_id=tid,
        chat_id=42,
        business_connection_id="bc",
        draft_text="d",
        audio_file_id="file-1",
        audio_kind=kind,  # type: ignore[arg-type]
    )
    assert approval.audio_file_id == "file-1"
    assert approval.audio_kind == kind
    assert ApprovalRecord.model_validate(approval.model_dump()) == approval

    notif = DraftNotification(
        turn_id=tid,
        chat_id=42,
        vip_text="hi",
        draft_text="d",
        reason="ok",
        business_connection_id="bc",
        audio_file_id="file-1",
        audio_kind=kind,  # type: ignore[arg-type]
    )
    assert notif.audio_file_id == "file-1"
    assert notif.audio_kind == kind
    assert DraftNotification.model_validate(notif.model_dump()) == notif

    inbound = VipInboundMessage(
        chat_id=42,
        text="hi",
        audio_file_id="file-1",
        audio_kind=kind,  # type: ignore[arg-type]
    )
    assert inbound.audio_file_id == "file-1"
    assert inbound.audio_kind == kind
    assert VipInboundMessage.model_validate(inbound.model_dump()) == inbound

    turn = IncomingTurn(
        turn_id=tid,
        chat_id=42,
        text="hi",
        audio_file_id="file-1",
        audio_kind=kind,  # type: ignore[arg-type]
    )
    assert turn.audio_file_id == "file-1"
    assert turn.audio_kind == kind
    assert IncomingTurn.model_validate(turn.model_dump()) == turn


def test_dtos_reject_invalid_audio_kind() -> None:
    tid = uuid4()
    with pytest.raises(ValidationError):
        ApprovalRecord(
            id=uuid4(),
            turn_id=tid,
            chat_id=42,
            business_connection_id="bc",
            draft_text="d",
            audio_kind="podcast",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        DraftNotification(
            turn_id=tid,
            chat_id=42,
            vip_text="hi",
            draft_text="d",
            reason="ok",
            business_connection_id="bc",
            audio_kind="podcast",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        VipInboundMessage(
            chat_id=42,
            text="hi",
            audio_kind="podcast",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        IncomingTurn(
            turn_id=tid,
            chat_id=42,
            text="hi",
            audio_kind="podcast",  # type: ignore[arg-type]
        )


def test_orm_model_and_mapper_carry_audio_fields() -> None:
    assert "audio_file_id" in PendingApproval.__table__.c
    assert "audio_kind" in PendingApproval.__table__.c
    assert PendingApproval.__table__.c["audio_file_id"].nullable is True
    assert PendingApproval.__table__.c["audio_kind"].nullable is True

    rec = approval_orm_to_record(
        _approval_row(audio_file_id="voice-123", audio_kind="voice")
    )
    assert rec.audio_file_id == "voice-123"
    assert rec.audio_kind == "voice"

    empty = approval_orm_to_record(_approval_row())
    assert empty.audio_file_id is None
    assert empty.audio_kind is None


def test_migration_040_chains_from_039_and_manages_columns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = _load_migration_040()
    assert mod.revision == "040_approval_audio_file_id"
    assert mod.down_revision == "039_vip_links"

    ops: list[tuple] = []
    fake_op = SimpleNamespace(
        execute=lambda sql: ops.append(("execute", sql)),
        add_column=lambda table, col: ops.append(("add_column", table, col.name, col.nullable)),
        drop_column=lambda table, name: ops.append(("drop_column", table, name)),
    )
    monkeypatch.setattr(mod, "op", fake_op)

    mod.upgrade()
    assert ops[0] == ("execute", "SET lock_timeout = '5s'")
    assert ("add_column", "pending_approvals", "audio_file_id", True) in ops
    assert ("add_column", "pending_approvals", "audio_kind", True) in ops

    ops.clear()
    mod.downgrade()
    assert ops[0] == ("execute", "SET lock_timeout = '5s'")
    assert ops[1:] == [
        ("drop_column", "pending_approvals", "audio_kind"),
        ("drop_column", "pending_approvals", "audio_file_id"),
    ]


@pytest.mark.asyncio
async def test_admin_service_forwards_audio_fields_to_approval_and_notifier() -> None:
    approvals = InMemoryPendingApprovalStore()
    turns = InMemoryTurnStore()
    coordinator = TurnCoordinator(turns=turns, approvals=approvals, behavior=MagicMock())
    sent_drafts: list[DraftNotification] = []

    class _FakeNotifier:
        async def notify_draft(self, payload: DraftNotification) -> int:
            sent_drafts.append(payload)
            return 101

    admin = AdminService(
        approvals=approvals,
        escalations=InMemoryEscalationStore(),
        notifier=_FakeNotifier(),  # type: ignore[arg-type]
        coordinator=coordinator,
        behavior=MagicMock(),
        traces=MagicMock(),
        turns=turns,
        owner_telegram_id=999,
    )
    turn_record = await coordinator.begin_turn(chat_id=42, trigger_message_id=7)
    turn_id = turn_record.id
    turn = IncomingTurn(
        turn_id=turn_id,
        chat_id=42,
        text="[nota de voz: hola]",
        telegram_message_id=7,
        business_connection_id="bc",
        audio_file_id="aud-99",
        audio_kind="video_note",
    )
    decision = Decision(
        action="approve",
        draft_text="hola!",
        reason="manual_review",
        evaluation=EvaluationProfile(
            naturalness=0.9,
            precision=0.9,
            doctrine=0.9,
            consistency=0.9,
            safety=0.95,
            coverage=0.9,
            empathy=0.9,
        ),
    )

    await admin.send_draft_for_approval(turn, decision, turn_id)

    assert len(sent_drafts) == 1
    assert sent_drafts[0].audio_file_id == "aud-99"
    assert sent_drafts[0].audio_kind == "video_note"
    saved = await approvals.get_by_turn(turn_id)
    assert saved is not None
    assert saved.audio_file_id == "aud-99"
    assert saved.audio_kind == "video_note"
