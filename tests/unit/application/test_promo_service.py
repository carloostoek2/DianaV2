"""PromoService — exact match, re-intro sequence, deliver + record (no LLM)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from diana.application.memory import InMemoryTurnStore
from diana.application.ports import (
    DeliveryContext,
    DeliveryResult,
    PromoExecutionRecord,
    PromoTriggerRecord,
    TurnRecord,
)
from diana.application.promo_service import PromoService
from diana.behavior.fake import ImmediateClock

APPLICATION_ROOT = Path(__file__).resolve().parents[3] / "src" / "diana" / "application"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


class FakeTriggerStore:
    """Dict-backed PromoTriggerStore (exact strip+lower match, active only)."""

    def __init__(self, triggers: list[PromoTriggerRecord] | None = None) -> None:
        self._by_key: dict[str, PromoTriggerRecord] = {}
        for t in triggers or []:
            self._by_key[t.trigger_text.strip().lower()] = t

    async def get_active_by_trigger_text(
        self, text: str
    ) -> PromoTriggerRecord | None:
        key = text.strip().lower()
        rec = self._by_key.get(key)
        if rec is None or not rec.is_active:
            return None
        return rec

    async def list_active(self) -> list[PromoTriggerRecord]:
        return [t for t in self._by_key.values() if t.is_active]


class FakeExecutionStore:
    """List-backed PromoExecutionStore."""

    def __init__(self) -> None:
        self.rows: list[PromoExecutionRecord] = []
        self._now: datetime | None = None

    def set_clock(self, now: datetime) -> None:
        """Optional: stamp insert/try_claim sent_at from test clock."""
        self._now = now

    def _stamp(self) -> datetime:
        return self._now if self._now is not None else datetime.now(UTC)

    async def insert(
        self,
        chat_id: int,
        trigger_id: UUID,
        sequence_sent: list[str] | None,
        status: str = "sent",
    ) -> PromoExecutionRecord:
        rec = PromoExecutionRecord(
            id=uuid4(),
            chat_id=chat_id,
            trigger_id=trigger_id,
            sent_at=self._stamp(),
            sequence_sent=sequence_sent,
            status=status,
        )
        self.rows.append(rec)
        return rec

    async def latest_for_chat_trigger(
        self, chat_id: int, trigger_id: UUID
    ) -> PromoExecutionRecord | None:
        matches = [
            r
            for r in self.rows
            if r.chat_id == chat_id and r.trigger_id == trigger_id
        ]
        return matches[-1] if matches else None

    async def was_sent_since(
        self, chat_id: int, trigger_id: UUID, since: datetime
    ) -> bool:
        since_cmp = since if since.tzinfo else since.replace(tzinfo=UTC)
        for r in self.rows:
            if (
                r.chat_id == chat_id
                and r.trigger_id == trigger_id
                and r.status == "sent"
                and r.sent_at >= since_cmp
            ):
                return True
        return False

    async def has_claim_since(
        self, chat_id: int, trigger_id: UUID, since: datetime
    ) -> bool:
        since_cmp = since if since.tzinfo else since.replace(tzinfo=UTC)
        for r in self.rows:
            if (
                r.chat_id == chat_id
                and r.trigger_id == trigger_id
                and r.status in ("sent", "pending")
                and r.sent_at >= since_cmp
            ):
                return True
        return False

    async def try_claim(
        self,
        chat_id: int,
        trigger_id: UUID,
        sequence_sent: list[str] | None,
        since: datetime,
    ) -> PromoExecutionRecord | None:
        if await self.has_claim_since(chat_id, trigger_id, since):
            return None
        return await self.insert(
            chat_id, trigger_id, sequence_sent, status="pending"
        )

    async def update_execution(
        self,
        execution_id: UUID,
        *,
        status: str,
        sequence_sent: list[str] | None = None,
    ) -> PromoExecutionRecord | None:
        for i, r in enumerate(self.rows):
            if r.id == execution_id:
                updates: dict[str, Any] = {"status": status}
                if sequence_sent is not None:
                    updates["sequence_sent"] = sequence_sent
                new = r.model_copy(update=updates)
                self.rows[i] = new
                return new
        return None


class FakePromoConfig:
    def __init__(self, data: dict[str, Any] | None = None) -> None:
        self._data = dict(data or {"repeat_days": 30, "cooldown_hours": 24})

    async def get_promo_config(self) -> dict[str, Any]:
        return dict(self._data)


class FakeSequenceDeliverer:
    def __init__(
        self,
        *,
        success: bool = True,
        raise_exc: Exception | None = None,
    ) -> None:
        self.success = success
        self.raise_exc = raise_exc
        self.calls: list[dict[str, Any]] = []

    async def deliver_with_sequence(
        self,
        texts: list[str],
        ctx: DeliveryContext,
        turn_id: UUID,
        decision: Any | None = None,
    ) -> DeliveryResult:
        self.calls.append(
            {
                "texts": list(texts),
                "ctx": ctx,
                "turn_id": turn_id,
                "decision": decision,
            }
        )
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.success:
            return DeliveryResult(success=True, message_ids=[1] * len(texts))
        return DeliveryResult(success=False, error="actuator_failed")


def _trigger(
    *,
    text: str = "promos",
    sequence: list[str] | None = None,
    repeat: str | None = "Holis de nuevo",
    active: bool = True,
    trigger_id: UUID | None = None,
) -> PromoTriggerRecord:
    return PromoTriggerRecord(
        id=trigger_id or uuid4(),
        trigger_text=text,
        response_sequence=sequence
        if sequence is not None
        else ["msg1", "msg2", "msg3"],
        repeat_first_message=repeat,
        is_active=active,
    )


def _svc(
    *,
    feature: bool = True,
    triggers: FakeTriggerStore | None = None,
    executions: FakeExecutionStore | None = None,
    config: FakePromoConfig | None = None,
    behavior: FakeSequenceDeliverer | None = None,
    turns: InMemoryTurnStore | None = None,
    clock: ImmediateClock | None = None,
    delivery_mode: str = "supervised",
    general_mode: bool = False,
    history: Any | None = None,
) -> tuple[
    PromoService,
    FakeTriggerStore,
    FakeExecutionStore,
    FakeSequenceDeliverer,
    InMemoryTurnStore,
    ImmediateClock,
]:
    tstore = triggers or FakeTriggerStore()
    estore = executions or FakeExecutionStore()
    beh = behavior or FakeSequenceDeliverer()
    turn_store = turns or InMemoryTurnStore()
    ck = clock or ImmediateClock(now=datetime(2026, 7, 1, 12, 0, tzinfo=UTC))
    svc = PromoService(
        feature_promo_enabled=feature,
        triggers=tstore,
        executions=estore,
        config=config or FakePromoConfig(),
        behavior=beh,
        turns=turn_store,
        clock=ck,
        delivery_mode=delivery_mode,  # type: ignore[arg-type]
        feature_general_mode_enabled=general_mode,
        history=history,
    )
    return svc, tstore, estore, beh, turn_store, ck


# ---------------------------------------------------------------------------
# match_trigger
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_match_trigger_case_insensitive_exact() -> None:
    trig = _trigger(text="Quiero Info")
    svc, *_ = _svc(triggers=FakeTriggerStore([trig]))
    found = await svc.match_trigger("  QUIERO INFO  ")
    assert found is not None
    assert found.id == trig.id


@pytest.mark.asyncio
async def test_match_trigger_empty_or_whitespace_returns_none() -> None:
    trig = _trigger(text="promos")
    svc, *_ = _svc(triggers=FakeTriggerStore([trig]))
    assert await svc.match_trigger("") is None
    assert await svc.match_trigger("   ") is None


@pytest.mark.asyncio
async def test_match_trigger_inactive_ignored() -> None:
    trig = _trigger(text="promos", active=False)
    svc, *_ = _svc(triggers=FakeTriggerStore([trig]))
    assert await svc.match_trigger("promos") is None


@pytest.mark.asyncio
async def test_match_trigger_no_fuzzy() -> None:
    trig = _trigger(text="promos")
    svc, *_ = _svc(triggers=FakeTriggerStore([trig]))
    assert await svc.match_trigger("promo") is None
    assert await svc.match_trigger("mis promos por favor") is None


# ---------------------------------------------------------------------------
# has_recent_execution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_has_recent_execution_true_within_window() -> None:
    trig = _trigger()
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=99,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=10),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, *_rest = _svc(
        executions=estore,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30}),
    )
    assert await svc.has_recent_execution(99, trig.id) is True


@pytest.mark.asyncio
async def test_has_recent_execution_false_outside_window() -> None:
    trig = _trigger()
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=99,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=45),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, *_ = _svc(
        executions=estore,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30}),
    )
    assert await svc.has_recent_execution(99, trig.id) is False


@pytest.mark.asyncio
async def test_has_recent_execution_uses_explicit_days() -> None:
    trig = _trigger()
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=99,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=5),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, *_ = _svc(
        executions=estore,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30}),
    )
    assert await svc.has_recent_execution(99, trig.id, days=3) is False
    assert await svc.has_recent_execution(99, trig.id, days=7) is True


@pytest.mark.asyncio
async def test_has_recent_execution_ignores_failed_status() -> None:
    trig = _trigger()
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=99,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=1),
            sequence_sent=["a"],
            status="failed",
        )
    )
    svc, *_ = _svc(executions=estore, clock=ImmediateClock(now=now))
    assert await svc.has_recent_execution(99, trig.id) is False


# ---------------------------------------------------------------------------
# build_sequence
# ---------------------------------------------------------------------------


def test_build_sequence_first_send_uses_full_response() -> None:
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro")
    svc, *_ = _svc()
    assert svc.build_sequence(trig, recent=False) == ["a", "b", "c"]


def test_build_sequence_recent_with_repeat_replaces_first() -> None:
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro")
    svc, *_ = _svc()
    assert svc.build_sequence(trig, recent=True) == ["reintro", "b", "c"]


def test_build_sequence_recent_null_repeat_uses_full() -> None:
    trig = _trigger(sequence=["a", "b"], repeat=None)
    svc, *_ = _svc()
    assert svc.build_sequence(trig, recent=True) == ["a", "b"]


def test_build_sequence_recent_empty_repeat_uses_full() -> None:
    trig = _trigger(sequence=["a", "b"], repeat="   ")
    svc, *_ = _svc()
    assert svc.build_sequence(trig, recent=True) == ["a", "b"]


# ---------------------------------------------------------------------------
# execute_promo
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_execute_flag_off_disabled_no_side_effects() -> None:
    trig = _trigger()
    svc, _, estore, beh, turns, _ = _svc(
        feature=False, triggers=FakeTriggerStore([trig])
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "disabled"
    assert beh.calls == []
    assert estore.rows == []
    assert turns._turns == {}  # noqa: SLF001


@pytest.mark.asyncio
async def test_execute_first_send_delivers_original_and_records_sent() -> None:
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro")
    svc, _, estore, beh, turns, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    assert len(beh.calls) == 1
    assert beh.calls[0]["texts"] == ["a", "b", "c"]
    ctx: DeliveryContext = beh.calls[0]["ctx"]
    assert ctx.chat_id == 42
    assert ctx.business_connection_id == "bc-1"
    assert ctx.vip_id is None
    assert ctx.mode == "supervised"
    assert ctx.is_frozen is False
    assert len(estore.rows) == 1
    assert estore.rows[0].status == "sent"
    assert estore.rows[0].sequence_sent == ["a", "b", "c"]
    assert estore.rows[0].chat_id == 42
    assert estore.rows[0].trigger_id == trig.id
    # synthetic turn ended delivered
    turn_id = beh.calls[0]["turn_id"]
    turn = await turns.get(turn_id)
    assert turn is not None
    assert turn.status == "delivered"
    assert turn.vip_id is None


@pytest.mark.asyncio
async def test_execute_general_mode_mints_atencion_channel_turn() -> None:
    """F17: under general mode the promo turn is channel_type='atencion'."""
    trig = _trigger(sequence=["a", "b"], repeat=None)
    svc, _, _, beh, turns, _ = _svc(
        triggers=FakeTriggerStore([trig]), general_mode=True
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    turn_id = beh.calls[0]["turn_id"]
    turn = await turns.get(turn_id)
    assert turn is not None
    assert turn.channel_type == "atencion"


@pytest.mark.asyncio
async def test_execute_flag_off_keeps_legacy_vip_channel_turn() -> None:
    """F17: general mode OFF keeps the legacy default (vip) byte-identical."""
    trig = _trigger(sequence=["a", "b"], repeat=None)
    svc, _, _, beh, turns, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    turn_id = beh.calls[0]["turn_id"]
    turn = await turns.get(turn_id)
    assert turn is not None
    assert turn.channel_type == "vip"


@pytest.mark.asyncio
async def test_execute_forwards_telegram_message_id_to_context() -> None:
    trig = _trigger(sequence=["a", "b"], repeat=None)
    svc, _, _, beh, _, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=777,
    )
    assert status == "sent"
    ctx: DeliveryContext = beh.calls[0]["ctx"]
    assert ctx.telegram_message_id == 777


@pytest.mark.asyncio
async def test_execute_telegram_message_id_defaults_to_none() -> None:
    trig = _trigger(sequence=["a", "b"], repeat=None)
    svc, _, _, beh, _, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    ctx: DeliveryContext = beh.calls[0]["ctx"]
    assert ctx.telegram_message_id is None


@pytest.mark.asyncio
async def test_execute_recent_uses_reintro_first_message() -> None:
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro holis")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=2),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, _, new_estore, beh, _, _ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        clock=ImmediateClock(now=now),
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    assert beh.calls[0]["texts"] == ["reintro holis", "b", "c"]
    # second execution row appended
    assert len(new_estore.rows) == 2
    assert new_estore.rows[-1].status == "sent"
    assert new_estore.rows[-1].sequence_sent == ["reintro holis", "b", "c"]


@pytest.mark.asyncio
async def test_execute_deliver_fails_records_failed() -> None:
    trig = _trigger()
    beh = FakeSequenceDeliverer(success=False)
    svc, _, estore, _, turns, _ = _svc(
        triggers=FakeTriggerStore([trig]), behavior=beh
    )
    status = await svc.execute_promo(7, trig, business_connection_id="bc-1")
    assert status == "failed"
    assert len(estore.rows) == 1
    assert estore.rows[0].status == "failed"
    turn_id = beh.calls[0]["turn_id"]
    turn = await turns.get(turn_id)
    assert turn is not None
    assert turn.status == "failed"


@pytest.mark.asyncio
async def test_execute_deliver_raises_records_failed() -> None:
    trig = _trigger()
    beh = FakeSequenceDeliverer(raise_exc=RuntimeError("boom"))
    svc, _, estore, _, turns, _ = _svc(
        triggers=FakeTriggerStore([trig]), behavior=beh
    )
    status = await svc.execute_promo(7, trig, business_connection_id="bc-1")
    assert status == "failed"
    assert len(estore.rows) == 1
    assert estore.rows[0].status == "failed"
    # turn created and marked failed
    all_turns = list(turns._turns.values())  # noqa: SLF001
    assert len(all_turns) == 1
    assert all_turns[0].status == "failed"


@pytest.mark.asyncio
async def test_execute_empty_sequence_no_deliver() -> None:
    trig = _trigger(sequence=[], repeat=None)
    svc, _, estore, beh, _, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(7, trig, business_connection_id="bc-1")
    assert status == "empty_sequence"
    assert beh.calls == []
    assert estore.rows == []


@pytest.mark.asyncio
async def test_execute_whitespace_only_sequence_empty() -> None:
    trig = _trigger(sequence=["  ", ""], repeat=None)
    svc, _, estore, beh, _, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(7, trig, business_connection_id="bc-1")
    assert status == "empty_sequence"
    assert beh.calls == []
    assert estore.rows == []


@pytest.mark.asyncio
async def test_execute_missing_business_connection_failed() -> None:
    trig = _trigger()
    svc, _, estore, beh, _, _ = _svc(triggers=FakeTriggerStore([trig]))
    status = await svc.execute_promo(7, trig, business_connection_id="  ")
    assert status == "failed"
    assert beh.calls == []
    assert estore.rows == []


@pytest.mark.asyncio
async def test_execute_does_not_write_pipeline_traces() -> None:
    """Promo never touches trace writer — only deliver + executions + turns."""
    trig = _trigger()
    svc, _, estore, beh, turns, _ = _svc(triggers=FakeTriggerStore([trig]))
    await svc.execute_promo(1, trig, business_connection_id="bc")
    assert len(beh.calls) == 1
    assert len(estore.rows) == 1
    assert len(turns._turns) == 1  # noqa: SLF001



# ---------------------------------------------------------------------------
# cooldown + early claim
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_execute_within_cooldown_after_sent_suppressed() -> None:
    """Silence within promo.cooldown_hours (default 24) after a successful send."""
    trig = _trigger(sequence=["a", "b"], repeat="reintro")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(hours=6),
            sequence_sent=["a"],
            status="sent",
        )
    )
    beh = FakeSequenceDeliverer()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        behavior=beh,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30, "cooldown_hours": 24}),
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "suppressed"
    assert beh.calls == []
    assert len(estore.rows) == 1  # no new claim


@pytest.mark.asyncio
async def test_execute_after_cooldown_within_repeat_uses_variant() -> None:
    """After cooldown but within repeat_days → reintro first message."""
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro holis")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.set_clock(now)
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(hours=25),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, _, new_estore, beh, _, _ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30, "cooldown_hours": 24}),
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    assert beh.calls[0]["texts"] == ["reintro holis", "b", "c"]
    assert len(new_estore.rows) == 2
    assert new_estore.rows[-1].status == "sent"


@pytest.mark.asyncio
async def test_execute_outside_repeat_days_full_sequence() -> None:
    """Outside repeat_days → full first-send sequence + new claim."""
    trig = _trigger(sequence=["a", "b", "c"], repeat="reintro")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.set_clock(now)
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(days=45),
            sequence_sent=["a"],
            status="sent",
        )
    )
    svc, _, _, beh, _, _ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        clock=ImmediateClock(now=now),
        config=FakePromoConfig({"repeat_days": 30, "cooldown_hours": 24}),
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "sent"
    assert beh.calls[0]["texts"] == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_execute_pending_claim_suppresses_second_call() -> None:
    """In-flight pending claim within cooldown → second trigger suppressed."""
    trig = _trigger(sequence=["a", "b"], repeat=None)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(minutes=1),
            sequence_sent=["a", "b"],
            status="pending",
        )
    )
    beh = FakeSequenceDeliverer()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        behavior=beh,
        clock=ImmediateClock(now=now),
    )
    status = await svc.execute_promo(42, trig, business_connection_id="bc-1")
    assert status == "suppressed"
    assert beh.calls == []


@pytest.mark.asyncio
async def test_execute_failed_pending_releases_for_retry() -> None:
    """Failed delivery marks claim failed so the user can retry."""
    trig = _trigger(sequence=["a", "b"], repeat=None)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.set_clock(now)
    beh = FakeSequenceDeliverer(success=False)
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        behavior=beh,
        clock=ImmediateClock(now=now),
    )
    status = await svc.execute_promo(7, trig, business_connection_id="bc-1")
    assert status == "failed"
    assert len(estore.rows) == 1
    assert estore.rows[0].status == "failed"

    # Retry after failure must not be silenced by the failed row.
    beh2 = FakeSequenceDeliverer(success=True)
    svc2, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        behavior=beh2,
        clock=ImmediateClock(now=now),
    )
    status2 = await svc2.execute_promo(7, trig, business_connection_id="bc-1")
    assert status2 == "sent"
    assert len(beh2.calls) == 1
    assert len(estore.rows) == 2
    assert estore.rows[-1].status == "sent"


@pytest.mark.asyncio
async def test_execute_claims_before_deliver() -> None:
    """Early claim: pending row exists before deliver_with_sequence runs."""
    trig = _trigger(sequence=["a"], repeat=None)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.set_clock(now)
    seen: dict[str, Any] = {}

    class ClaimingDeliverer(FakeSequenceDeliverer):
        async def deliver_with_sequence(self, texts, ctx, turn_id, decision=None):
            # During deliver the claim must already be pending.
            pending = [r for r in estore.rows if r.status == "pending"]
            seen["pending_during_deliver"] = len(pending)
            seen["decision"] = decision
            return await super().deliver_with_sequence(
                texts, ctx, turn_id, decision=decision
            )

    beh = ClaimingDeliverer()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        behavior=beh,
        clock=ImmediateClock(now=now),
    )
    status = await svc.execute_promo(1, trig, business_connection_id="bc")
    assert status == "sent"
    assert seen["pending_during_deliver"] == 1
    assert seen["decision"]["execution_id"]
    assert estore.rows[0].status == "sent"


# ---------------------------------------------------------------------------
# History persistence (Adjustment 2)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_execute_persists_trigger_then_owner_sequence_history() -> None:
    """First send persists role=vip trigger strictly before role=owner rows 1:1."""
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(text="promos", sequence=["Hola!", "Precios: 100", "Avisame"])
    history = InMemoryMessageHistoryWriter()
    seen_during_deliver: list[dict[str, Any]] = []

    class TrackingDeliverer(FakeSequenceDeliverer):
        async def deliver_with_sequence(self, texts, ctx, turn_id, decision=None):
            seen_during_deliver.extend(await history.get_recent(ctx.chat_id, limit=20))
            return DeliveryResult(
                success=True,
                message_ids=[201, 202, 203],
                texts=list(texts),
            )

    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=TrackingDeliverer(),
        history=history,
    )
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=100,
        trigger_text="  PROMOS  ",
    )
    assert status == "sent"
    # Trigger was already persisted before deliver_with_sequence ran.
    assert [
        (r["role"], r["text"], r["telegram_message_id"]) for r in seen_during_deliver
    ] == [("vip", "PROMOS", 100)]

    rows = await history.get_recent(42, limit=20)
    assert [(r["role"], r["text"], r["telegram_message_id"]) for r in rows] == [
        ("vip", "PROMOS", 100),
        ("owner", "Hola!", 201),
        ("owner", "Precios: 100", 202),
        ("owner", "Avisame", 203),
    ]


@pytest.mark.asyncio
async def test_execute_suppressed_cooldown_does_not_append_history() -> None:
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(sequence=["a", "b"], repeat="reintro")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    estore = FakeExecutionStore()
    estore.rows.append(
        PromoExecutionRecord(
            id=uuid4(),
            chat_id=42,
            trigger_id=trig.id,
            sent_at=now - timedelta(hours=2),
            sequence_sent=["a", "b"],
            status="sent",
        )
    )
    history = InMemoryMessageHistoryWriter()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=estore,
        clock=ImmediateClock(now=now),
        history=history,
    )
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=10,
        trigger_text="promos",
    )
    assert status == "suppressed"
    assert await history.get_recent(42, limit=20) == []


@pytest.mark.asyncio
async def test_execute_suppressed_claim_lost_does_not_append_history() -> None:
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(sequence=["a", "b"])
    history = InMemoryMessageHistoryWriter()

    class LostClaimStore(FakeExecutionStore):
        async def has_claim_since(self, chat_id, trigger_id, since):
            return False

        async def try_claim(self, chat_id, trigger_id, sequence_sent, since):
            return None

    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        executions=LostClaimStore(),
        history=history,
    )
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=11,
        trigger_text="promos",
    )
    assert status == "suppressed"
    assert await history.get_recent(42, limit=20) == []


@pytest.mark.asyncio
async def test_execute_failed_delivery_does_not_append_owner_history() -> None:
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(sequence=["a", "b"])
    history = InMemoryMessageHistoryWriter()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=FakeSequenceDeliverer(success=False),
        history=history,
    )
    status = await svc.execute_promo(
        7,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=50,
        trigger_text="promos",
    )
    assert status == "failed"
    rows = await history.get_recent(7, limit=20)
    assert [r["role"] for r in rows] == ["vip"]


@pytest.mark.asyncio
async def test_execute_raised_delivery_does_not_append_owner_history() -> None:
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(sequence=["a", "b"])
    history = InMemoryMessageHistoryWriter()
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=FakeSequenceDeliverer(raise_exc=RuntimeError("boom")),
        history=history,
    )
    status = await svc.execute_promo(
        7,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=51,
        trigger_text="promos",
    )
    assert status == "failed"
    rows = await history.get_recent(7, limit=20)
    assert [r["role"] for r in rows] == ["vip"]


@pytest.mark.asyncio
async def test_execute_fake_delivery_appends_owner_fallback_text() -> None:
    """FakeDelivery returns empty message_ids/texts → single fallback owner row."""
    from diana.application.memory import InMemoryMessageHistoryWriter

    trig = _trigger(sequence=["uno", "dos"])
    history = InMemoryMessageHistoryWriter()

    class FakeModeDeliverer(FakeSequenceDeliverer):
        async def deliver_with_sequence(self, texts, ctx, turn_id, decision=None):
            return DeliveryResult(success=True, message_ids=[])

    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=FakeModeDeliverer(),
        history=history,
    )
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=88,
        trigger_text="promos",
    )
    assert status == "sent"
    rows = await history.get_recent(42, limit=20)
    assert [(r["role"], r["text"], r["telegram_message_id"]) for r in rows] == [
        ("vip", "promos", 88),
        ("owner", "uno\ndos", None),
    ]


@pytest.mark.asyncio
async def test_execute_history_exception_does_not_fail_promo() -> None:
    trig = _trigger(sequence=["uno", "dos"])

    class BrokenHistory:
        async def upsert_vip_message(self, chat_id, *, text, telegram_message_id, timestamp=None):
            raise RuntimeError("db down on trigger")

        async def append(self, chat_id, *, role, text, telegram_message_id=None, timestamp=None):
            raise RuntimeError("db down on append")

        async def get_recent(self, chat_id, *, limit=20):
            return []

    svc, _, estore, beh, _, _ = _svc(
        triggers=FakeTriggerStore([trig]),
        history=BrokenHistory(),
    )
    status = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=99,
        trigger_text="promos",
    )
    assert status == "sent"
    assert len(beh.calls) == 1
    assert estore.rows[0].status == "sent"


@pytest.mark.asyncio
async def test_execute_trigger_prefers_upsert_vip_message_and_falls_back_to_append() -> None:
    trig = _trigger(text="promos", sequence=["ok"])
    calls: list[tuple[str, int, str, int | None]] = []

    class SpyHistory:
        async def upsert_vip_message(
            self, chat_id, *, text, telegram_message_id, timestamp=None
        ):
            calls.append(("upsert", chat_id, text, telegram_message_id))
            return "inserted"

        async def append(
            self, chat_id, *, role, text, telegram_message_id=None, timestamp=None
        ):
            calls.append((f"append:{role}", chat_id, text, telegram_message_id))

        async def get_recent(self, chat_id, *, limit=20):
            return []

    class OneIdDeliverer(FakeSequenceDeliverer):
        async def deliver_with_sequence(self, texts, ctx, turn_id, decision=None):
            return DeliveryResult(success=True, message_ids=[501], texts=list(texts))

    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=OneIdDeliverer(),
        history=SpyHistory(),
    )
    # With telegram_message_id → upsert_vip_message
    status1 = await svc.execute_promo(
        42,
        trig,
        business_connection_id="bc-1",
        telegram_message_id=123,
        trigger_text="Promos",
    )
    assert status1 == "sent"
    assert calls == [
        ("upsert", 42, "Promos", 123),
        ("append:owner", 42, "ok", 501),
    ]

    # Without telegram_message_id → append(role="vip") and trigger_text defaults to trigger.trigger_text
    calls.clear()
    svc2, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        behavior=OneIdDeliverer(),
        history=SpyHistory(),
    )
    status2 = await svc2.execute_promo(
        43,
        trig,
        business_connection_id="bc-1",
    )
    assert status2 == "sent"
    assert calls == [
        ("append:vip", 43, "promos", None),
        ("append:owner", 43, "ok", 501),
    ]


@pytest.mark.asyncio
async def test_finalize_recovered_delivery_appends_owner_history() -> None:
    from diana.application.memory import InMemoryMessageHistoryWriter
    from diana.application.promo_service import PROMO_DECISION_KIND

    trig = _trigger(sequence=["seg1", "seg2"])
    history = InMemoryMessageHistoryWriter()
    turns = InMemoryTurnStore()
    turn_id = uuid4()
    await turns.create(
        TurnRecord(id=turn_id, chat_id=42, status="promo_pending", vip_id=None)
    )
    svc, *_ = _svc(
        triggers=FakeTriggerStore([trig]),
        turns=turns,
        history=history,
    )
    await svc.finalize_recovered_delivery(
        chat_id=42,
        turn_id=turn_id,
        texts=["seg1", "seg2"],
        decision={"kind": PROMO_DECISION_KIND, "trigger_id": str(trig.id)},
        result=DeliveryResult(
            success=True,
            message_ids=[301, 302],
            texts=["seg1", "seg2"],
        ),
    )
    rows = await history.get_recent(42, limit=20)
    assert [(r["role"], r["text"], r["telegram_message_id"]) for r in rows] == [
        ("owner", "seg1", 301),
        ("owner", "seg2", 302),
    ]

    # Failed recovery does NOT append owner rows.
    turn_id_fail = uuid4()
    await turns.create(
        TurnRecord(id=turn_id_fail, chat_id=43, status="promo_pending", vip_id=None)
    )
    await svc.finalize_recovered_delivery(
        chat_id=43,
        turn_id=turn_id_fail,
        texts=["seg1"],
        decision={"kind": PROMO_DECISION_KIND, "trigger_id": str(trig.id)},
        result=DeliveryResult(success=False, error="send_failed"),
    )
    assert await history.get_recent(43, limit=20) == []

    # Missing trigger_id fallback with success=True still appends owner rows.
    turn_id_missing = uuid4()
    await turns.create(
        TurnRecord(id=turn_id_missing, chat_id=44, status="promo_pending", vip_id=None)
    )
    await svc.finalize_recovered_delivery(
        chat_id=44,
        turn_id=turn_id_missing,
        texts=["fallback seg"],
        decision={"kind": PROMO_DECISION_KIND},
        result=DeliveryResult(
            success=True,
            message_ids=[401],
            texts=["fallback seg"],
        ),
    )
    rows_missing = await history.get_recent(44, limit=20)
    assert [(r["role"], r["text"], r["telegram_message_id"]) for r in rows_missing] == [
        ("owner", "fallback seg", 401),
    ]


def test_promo_service_module_has_no_llm_imports() -> None:
    path = APPLICATION_ROOT / "promo_service.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    forbidden = ("diana.llm", "openai", "httpx", "aiogram")
    for mod in modules:
        for prefix in forbidden:
            assert not (mod == prefix or mod.startswith(prefix + ".")), mod
