"""In-memory repository doubles: create/get/transition/cancel semantics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from diana.application.memory import (
    InMemoryEscalationStore,
    InMemoryMessageHistoryWriter,
    InMemoryPendingApprovalStore,
    InMemoryPendingDeliveryStore,
    InMemoryTraceReaderWriter,
    InMemoryTurnStore,
)
from diana.application.ports import (
    ApprovalRecord,
    DeliveryRecord,
    TurnRecord,
)
from diana.cognitive.models import TERMINAL_TURN_STATUSES, TurnStatus


@pytest.mark.asyncio
async def test_turn_store_create_get_list_non_terminal() -> None:
    store = InMemoryTurnStore()
    t1 = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.RECEIVED.value)
    t2 = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.PENDING_APPROVAL.value)
    await store.create(t1)
    await store.create(t2)

    assert (await store.get(t1.id)).status == "received"
    non_term = await store.list_non_terminal(1)
    assert {r.id for r in non_term} == {t1.id, t2.id}


@pytest.mark.asyncio
async def test_turn_store_transition_and_supersede_meta() -> None:
    store = InMemoryTurnStore()
    old_id = uuid4()
    new_id = uuid4()
    await store.create(TurnRecord(id=old_id, chat_id=7, status="pending_approval"))
    updated = await store.transition(
        old_id, TurnStatus.SUPERSEDED.value, superseded_by=new_id
    )
    assert updated.status == "superseded"
    assert updated.superseded_by == new_id
    assert old_id not in {r.id for r in await store.list_non_terminal(7)}


@pytest.mark.asyncio
async def test_approval_store_waiting_cancel_for_chat() -> None:
    store = InMemoryPendingApprovalStore()
    a_id = uuid4()
    b_id = uuid4()
    await store.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=a_id,
            chat_id=1,
            business_connection_id="bc",
            draft_text="draft-a",
            status="waiting",
        )
    )
    await store.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=b_id,
            chat_id=2,
            business_connection_id="bc",
            draft_text="draft-b",
            status="waiting",
        )
    )
    n = await store.cancel_waiting_for_chat(1)
    assert n == 1
    a = await store.get_by_turn(a_id)
    b = await store.get_by_turn(b_id)
    assert a is not None and a.status == "cancelled"
    assert b is not None and b.status == "waiting"


@pytest.mark.asyncio
async def test_delivery_store_insert_cancel_list() -> None:
    store = InMemoryPendingDeliveryStore()
    turn_id = uuid4()
    rec = DeliveryRecord(
        id=uuid4(),
        chat_id=9,
        business_connection_id="bc",
        texts=["hola"],
        decision={},
        scheduled_at=datetime.now(UTC),
        status="pending",
        turn_id=turn_id,
    )
    await store.insert_pending(rec)
    assert len(await store.list_pending()) == 1
    n = await store.cancel_for_chat(9)
    assert n == 1
    # cancelled is sticky — cannot re-write or promote to done
    assert await store.update_status(rec.id, "cancelled") is False
    assert await store.update_status(rec.id, "done") is False
    assert (await store.list_pending()) == []
    stuck = await store.get(rec.id)
    assert stuck is not None and stuck.status == "cancelled"


@pytest.mark.asyncio
async def test_escalation_and_history_and_trace_writer() -> None:
    esc = InMemoryEscalationStore()
    hist = InMemoryMessageHistoryWriter()
    traces = InMemoryTraceReaderWriter()
    tid = uuid4()

    await esc.create(tid, tipo="semantica", motivo="risk")
    await esc.mark_notified(tid)
    assert esc.events[0]["notificado"] is True
    assert await esc.get_motivo(tid) == "risk"
    assert await esc.get_motivo(uuid4()) is None

    await hist.append(42, role="vip", text="hi", telegram_message_id=1)
    recent = await hist.get_recent(42, limit=5)
    assert recent[0]["role"] == "vip"
    assert recent[0]["text"] == "hi"

    await traces.store(tid, "comprehension", {"intent": "x"})
    await traces.set_delivery_result(tid, {"success": True})
    keys = await traces.get_trace_keys(tid)
    assert "comprehension" in keys
    assert traces.get_delivery_result(tid) == {"success": True}


@pytest.mark.asyncio
async def test_terminal_statuses_match_domain() -> None:
    """Non-terminal listing uses the same terminal set as cognitive models."""
    store = InMemoryTurnStore()
    for status in TERMINAL_TURN_STATUSES:
        await store.create(
            TurnRecord(id=uuid4(), chat_id=1, status=status.value)
        )
    await store.create(TurnRecord(id=uuid4(), chat_id=1, status="analyzing"))
    non_term = await store.list_non_terminal(1)
    assert len(non_term) == 1
    assert non_term[0].status == "analyzing"


@pytest.mark.asyncio
async def test_list_open_includes_waiting_and_claimed() -> None:
    """R1: open approvals are waiting + claimed (not approved/cancelled)."""
    store = InMemoryPendingApprovalStore()
    waiting_id = uuid4()
    claimed_id = uuid4()
    approved_id = uuid4()
    await store.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=waiting_id,
            chat_id=1,
            business_connection_id="bc",
            draft_text="w",
            status="waiting",
            vip_id=uuid4(),
        )
    )
    await store.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=claimed_id,
            chat_id=1,
            business_connection_id="bc",
            draft_text="c",
            status="waiting",
            vip_id=uuid4(),
        )
    )
    await store.claim_waiting(claimed_id)
    await store.create_waiting(
        ApprovalRecord(
            id=uuid4(),
            turn_id=approved_id,
            chat_id=1,
            business_connection_id="bc",
            draft_text="a",
            status="waiting",
        )
    )
    await store.mark_status(approved_id, "approved")

    open_rows = await store.list_open()
    open_ids = {r.turn_id for r in open_rows}
    assert waiting_id in open_ids
    assert claimed_id in open_ids
    assert approved_id not in open_ids

    waiting = await store.list_waiting()
    waiting_ids = {r.turn_id for r in waiting}
    assert waiting_id in waiting_ids
    assert claimed_id not in waiting_ids


@pytest.mark.asyncio
async def test_in_memory_runtime_timer_store_crud() -> None:
    """InMemoryRuntimeTimerStore CRUD operations work correctly."""
    from diana.application.memory import InMemoryRuntimeTimerStore
    from diana.application.ports import RuntimeTimerRecord

    store = InMemoryRuntimeTimerStore()
    now = datetime.now(UTC)
    rec = RuntimeTimerRecord(
        id=uuid4(),
        chat_id=1,
        turn_id=uuid4(),
        delivery_id=uuid4(),
        scheduled_at=now,
        initial_delay_seconds=30.0,
        status="active",
        created_at=now,
    )
    stored = await store.create_active(rec)
    assert stored.id == rec.id
    assert stored.status == "active"

    # list_active returns it
    active = await store.list_active()
    assert len(active) == 1
    assert active[0].id == rec.id

    # mark_completed on existing returns True and removes from active
    assert await store.mark_completed(rec.id) is True
    assert await store.list_active() == []

    # mark_completed on unknown returns False
    assert await store.mark_completed(uuid4()) is False

    # delete_for_turn
    rec2 = RuntimeTimerRecord(
        id=uuid4(),
        chat_id=2,
        turn_id=uuid4(),
        delivery_id=uuid4(),
        scheduled_at=now,
        initial_delay_seconds=10.0,
        status="active",
        created_at=now,
    )
    await store.create_active(rec2)
    assert len(await store.list_active()) == 1
    await store.delete_for_turn(rec2.turn_id)
    assert len(await store.list_active()) == 0


@pytest.mark.asyncio
async def test_in_memory_turn_store_list_all_non_terminal() -> None:
    """InMemoryTurnStore.list_all_non_terminal returns non-terminal turns across all chats."""
    store = InMemoryTurnStore()
    t1 = TurnRecord(id=uuid4(), chat_id=1, status="analyzing")
    t2 = TurnRecord(id=uuid4(), chat_id=2, status="generating")
    t3 = TurnRecord(id=uuid4(), chat_id=1, status="delivered")  # terminal
    t4 = TurnRecord(id=uuid4(), chat_id=2, status="failed")  # terminal
    for t in (t1, t2, t3, t4):
        await store.create(t)

    non_term = await store.list_all_non_terminal()
    ids = {r.id for r in non_term}
    assert t1.id in ids
    assert t2.id in ids
    assert t3.id not in ids
    assert t4.id not in ids


# --- reopen_from_escalated (the only exception to the terminal latch) -------


@pytest.mark.asyncio
async def test_reopen_from_escalated_moves_turn_back_to_live() -> None:
    store = InMemoryTurnStore()
    turn = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.ESCALATED.value)
    await store.create(turn)

    reopened = await store.reopen_from_escalated(turn.id)

    assert reopened is not None
    assert reopened.status == TurnStatus.PENDING_APPROVAL.value
    stored = await store.get(turn.id)
    assert stored is not None and stored.status == TurnStatus.PENDING_APPROVAL.value
    # The reopened turn is a normal live turn again.
    assert len(await store.list_non_terminal(1)) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status",
    [
        TurnStatus.SUPERSEDED,
        TurnStatus.DELIVERED,
        TurnStatus.FAILED,
        TurnStatus.PENDING_APPROVAL,
    ],
)
async def test_reopen_from_escalated_rejects_other_statuses(status: str) -> None:
    store = InMemoryTurnStore()
    turn = TurnRecord(id=uuid4(), chat_id=1, status=status.value)
    await store.create(turn)

    assert await store.reopen_from_escalated(turn.id) is None
    stored = await store.get(turn.id)
    assert stored is not None and stored.status == status.value


@pytest.mark.asyncio
async def test_reopen_from_escalated_missing_turn() -> None:
    assert await InMemoryTurnStore().reopen_from_escalated(uuid4()) is None


@pytest.mark.asyncio
async def test_transition_latch_still_blocks_after_reopen() -> None:
    """The latch stays intact: reopen is the exception, transition is the rule."""
    store = InMemoryTurnStore()
    turn = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.ESCALATED.value)
    await store.create(turn)
    await store.reopen_from_escalated(turn.id)
    await store.transition(turn.id, TurnStatus.DELIVERED.value)

    blocked = await store.transition(turn.id, TurnStatus.ANALYZING.value)

    assert blocked.status == TurnStatus.DELIVERED.value


# --- latest_turn_id (durable staleness source) ------------------------------


@pytest.mark.asyncio
async def test_latest_turn_id_is_the_newest_of_the_chat() -> None:
    store = InMemoryTurnStore()
    older = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.ESCALATED.value)
    newer = TurnRecord(id=uuid4(), chat_id=1, status=TurnStatus.DELIVERED.value)
    other_chat = TurnRecord(id=uuid4(), chat_id=2, status=TurnStatus.RECEIVED.value)
    for turn in (older, newer, other_chat):
        await store.create(turn)

    assert await store.latest_turn_id(1) == newer.id
    assert await store.latest_turn_id(2) == other_chat.id
    assert await store.latest_turn_id(3) is None


@pytest.mark.asyncio
async def test_latest_turn_id_sees_terminal_turns() -> None:
    """Delivered turns are invisible to list_non_terminal, not to this helper."""
    store = InMemoryTurnStore()
    turn = TurnRecord(id=uuid4(), chat_id=7, status=TurnStatus.DELIVERED.value)
    await store.create(turn)

    assert await store.list_non_terminal(7) == []
    assert await store.latest_turn_id(7) == turn.id


@pytest.mark.asyncio
async def test_attended_vip_watermark_tracks_max_mid_and_excludes_sandbox() -> None:
    from datetime import UTC, datetime, timedelta

    store = InMemoryTurnStore()
    t0 = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    assert await store.attended_vip_watermark(50) == (None, None)

    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=50,
            status=TurnStatus.SUPERSEDED.value,
            trigger_message_id=205,
            created_at=t0,
        )
    )
    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=50,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=204,
            created_at=t0 + timedelta(seconds=1),
        )
    )
    # Sandbox and atencion turns must not advance the real VIP watermark.
    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=50,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=999,
            is_sandbox=True,
            created_at=t0 + timedelta(minutes=5),
        )
    )
    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=50,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            channel_type="atencion",
            trigger_message_id=888,
            created_at=t0 + timedelta(minutes=6),
        )
    )

    max_mid, max_created = await store.attended_vip_watermark(50)
    assert max_mid == 205
    assert max_created == t0 + timedelta(seconds=1)


@pytest.mark.asyncio
async def test_closed_no_reply_watermark_filters_status_sandbox_and_channel() -> None:
    store = InMemoryTurnStore()
    t0 = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    assert await store.closed_no_reply_watermark(77) == (None, None)

    for status, mid in (
        (TurnStatus.SUPERSEDED.value, 900),
        (TurnStatus.DELIVERED.value, 901),
        (TurnStatus.ESCALATED.value, 902),
        (TurnStatus.PENDING_APPROVAL.value, 903),
    ):
        await store.create(
            TurnRecord(
                id=uuid4(),
                chat_id=77,
                status=status,
                trigger_message_id=mid,
                created_at=t0 + timedelta(minutes=10),
            )
        )

    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=77,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=300,
            created_at=t0,
        )
    )
    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=77,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            trigger_message_id=999,
            is_sandbox=True,
            created_at=t0 + timedelta(minutes=20),
        )
    )
    await store.create(
        TurnRecord(
            id=uuid4(),
            chat_id=77,
            status=TurnStatus.CLOSED_NO_REPLY.value,
            channel_type="atencion",
            trigger_message_id=888,
            created_at=t0 + timedelta(minutes=30),
        )
    )

    assert await store.closed_no_reply_watermark(77) == (300, t0)
    assert await store.closed_no_reply_watermark(77, channel_type="atencion") == (
        888,
        t0 + timedelta(minutes=30),
    )
