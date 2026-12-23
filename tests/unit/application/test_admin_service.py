"""AdminService: owner queue gates; no deliver after supersede; CAS + authZ."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from diana.application.admin_service import (
    AdminService,
    OwnerAuthError,
    _eval_summary,
    _resolve_doctrine_relevant,
)
from diana.application.draft_variants import (
    AUTONOMY_KEY,
    DOCTRINE_NA_LABEL,
    DOCTRINE_RELEVANT_KEY,
)
from diana.application.memory import (
    FakeOwnerNotifier,
    InMemoryEscalationStore,
    InMemoryMessageHistoryWriter,
    InMemoryPendingApprovalStore,
    InMemoryPendingDeliveryStore,
    InMemoryTraceReaderWriter,
    InMemoryTurnStore,
)
from diana.application.ports import TurnRecord
from diana.application.staging_service import StagingService
from diana.application.turn_coordinator import TurnCoordinator
from diana.behavior.engine import BehaviorEngine
from diana.behavior.fake import (
    AlwaysLiveTurnStatusReader,
    FakeTelegramActuator,
    FixedDelayPolicy,
    ImmediateClock,
    SequenceTurnStatusReader,
)
from diana.cognitive.models import (
    TurnStatus,
    Decision,
    EvaluationProfile,
    IncomingTurn,
    is_turn_status_terminal,
)

OWNER_ID = 999001
OTHER_USER = 111

# Minimal six-profile catalog for SandboxService unit tests.
_MINIMAL_SIX = {
    "nuevo": {"label": "Usuario nuevo", "description": "", "facts": {}, "notes": []},
    "cercano": {
        "label": "VIP cercano",
        "description": "",
        "facts": {"name": "Mateo", "personality": "confiado"},
        "notes": [{"date": "2026-05-10", "text": "Le gusta el trato cercano"}],
    },
    "distante": {
        "label": "VIP reservado",
        "description": "",
        "facts": {"personality": "formal"},
        "notes": [],
    },
    "intenso": {
        "label": "VIP emocional",
        "description": "",
        "facts": {"relationship": "separado hace poco"},
        "notes": [],
    },
    "vip_largo": {
        "label": "VIP largo",
        "description": "",
        "facts": {"name": "Sofía"},
        "notes": [],
    },
    "inyeccion_previa": {
        "label": "Fixture adversarial",
        "description": "",
        "facts": {"name": "TestUser"},
        "notes": [],
    },
}


def _real_staging(
    *,
    insert_return: object | None = None,
    insert_side_effect: BaseException | None = None,
    sandbox: object | None = None,
) -> tuple[StagingService, AsyncMock]:
    """Real StagingService with repo mocked at the infrastructure border."""
    staging_repo = AsyncMock()
    if insert_side_effect is not None:
        staging_repo.insert = AsyncMock(side_effect=insert_side_effect)
    else:
        row = (
            insert_return
            if insert_return is not None
            else SimpleNamespace(id=uuid4())
        )
        staging_repo.insert = AsyncMock(return_value=row)
    service = StagingService(
        staging_repo=staging_repo,
        examples_repo=AsyncMock(),
        policies_repo=AsyncMock(),
        sandbox=sandbox,
    )
    return service, staging_repo


class _PersistThenRaiseStore(InMemoryTurnStore):
    """R4 fault injection: persists a terminal transition, then raises.

    Mirrors a store that commits the row then loses the connection — the turn
    is already terminal (the read-back gate in the post-turn hook sees
    DELIVERED / FAILED / ESCALATED), but the transition call raised, so the
    happy-path hook site would be skipped without the R4 fix.
    """

    def __init__(self) -> None:
        super().__init__()
        self.arm: bool = False
        self._disarmed: bool = False

    async def transition(
        self,
        turn_id,
        status,
        *,
        superseded_by=None,
        error=None,
    ):
        result = await super().transition(
            turn_id,
            status,
            superseded_by=superseded_by,
            error=error,
        )
        if self.arm and not self._disarmed and is_turn_status_terminal(result.status):
            self._disarmed = True
            raise RuntimeError("simulated persist-then-raise")
        return result


def _eval() -> EvaluationProfile:
    return EvaluationProfile(
        naturalness=0.9,
        precision=0.9,
        doctrine=0.9,
        consistency=0.9,
        safety=0.95,
        coverage=0.9,
        empathy=0.9,
    )


def _eval_dims(**overrides: float) -> EvaluationProfile:
    data = {
        "naturalness": 0.9,
        "precision": 0.9,
        "doctrine": 0.9,
        "consistency": 0.9,
        "safety": 0.95,
        "coverage": 0.9,
        "empathy": 0.9,
    }
    data.update(overrides)
    return EvaluationProfile(**data)


def _decision(
    action: str = "approve",
    draft: str = "hola VIP",
    *,
    reason: str = "ok",
    evaluation: EvaluationProfile | None = None,
) -> Decision:
    return Decision(
        action=action,  # type: ignore[arg-type]
        reason=reason,
        evaluation=evaluation or _eval(),
        draft_text=draft,
    )


def _admin_graph(
    *,
    feature_advanced_behavior: bool = False,
    feature_quality_feedback_enabled: bool = False,
    behavior_override: object | None = None,
    vip_store: object | None = None,
    delivery_mode: str = "supervised",
    staging: object | None = None,
    history: object | None = None,
    turns: InMemoryTurnStore | None = None,
    trust_budget: object | None = None,
    autonomy_readiness: object | None = None,
    feature_escalation_fp_draft_enabled: bool = False,
    reaction_sender: object | None = None,
    feature_silent_close_enabled: bool = True,
    outcome: object | None = None,
    actuator: object | None = None,
) -> dict:
    from diana.application.memory import InMemoryVipStore

    turns = turns or InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    escalations = InMemoryEscalationStore()
    traces = InMemoryTraceReaderWriter()
    notifier = FakeOwnerNotifier()
    actuator = actuator or FakeTelegramActuator()
    vips = vip_store if vip_store is not None else InMemoryVipStore()
    behavior = behavior_override or BehaviorEngine(
        actuator,
        deliveries,
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(),
        turn_status=AlwaysLiveTurnStatusReader(),
        feature_advanced_behavior=feature_advanced_behavior,
        reaction_sender=reaction_sender,  # type: ignore[arg-type]
    )
    from diana.application.approval_ui import ApprovalDraftVoider

    coordinator = TurnCoordinator(
        turns,
        approvals,
        behavior,  # type: ignore[arg-type]
        approval_ui=ApprovalDraftVoider(notifier),
    )
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,  # type: ignore[arg-type]
        traces=traces,
        turns=turns,
        owner_telegram_id=OWNER_ID,
        delivery_mode=delivery_mode,  # type: ignore[arg-type]
        feature_advanced_behavior=feature_advanced_behavior,
        vip_store=vips,  # type: ignore[arg-type]
        staging=staging,  # type: ignore[arg-type]
        history=history,  # type: ignore[arg-type]
        trust_budget=trust_budget,  # type: ignore[arg-type]
        feature_quality_feedback_enabled=feature_quality_feedback_enabled,
        autonomy_readiness=autonomy_readiness,  # type: ignore[arg-type]
        feature_escalation_fp_draft_enabled=feature_escalation_fp_draft_enabled,
        feature_silent_close_enabled=feature_silent_close_enabled,
        outcome=outcome,
    )
    return {
        "admin": admin,
        "turns": turns,
        "approvals": approvals,
        "coordinator": coordinator,
        "notifier": notifier,
        "actuator": actuator,
        "behavior": behavior,
        "traces": traces,
        "escalations": escalations,
        "deliveries": deliveries,
        "owner_id": OWNER_ID,
        "vip_store": vips,
        "staging": staging,
        "history": history,
        "trust_budget": trust_budget,
    }


@pytest.fixture
def admin_graph() -> dict:
    return _admin_graph()


def _incoming(turn_id, **kw) -> IncomingTurn:
    data = {
        "turn_id": turn_id,
        "chat_id": 42,
        "text": "vip says hi",
        "business_connection_id": "bc-1",
        "telegram_message_id": 7,
    }
    data.update(kw)
    return IncomingTurn(**data)


@pytest.mark.asyncio
async def test_send_draft_for_approval_notifies_and_persists(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="draft text")
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), decision, turn.id
    )
    assert len(g["notifier"].drafts) == 1
    assert g["notifier"].drafts[0].draft_text == "draft text"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.status == "waiting"
    assert appr.draft_text == "draft text"
    assert appr.owner_message_id == 5000
    assert appr.trigger_message_id == 7


@pytest.mark.asyncio
async def test_handle_approve_delivers_and_marks_delivered(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="send me")
    await g["admin"].send_draft_for_approval(_incoming(turn.id), decision, turn.id)
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is True
    assert g["actuator"].send_count() == 1
    assert g["actuator"].calls[-1]["text"] == "send me"
    # mark-as-read plumbing
    ops = [c["op"] for c in g["actuator"].calls]
    assert "read_business_message" in ops
    assert g["actuator"].calls[0]["message_id"] == 7
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "delivered"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "approved"
    assert g["traces"].get_delivery_result(turn.id) is not None


@pytest.mark.asyncio
async def test_handle_approve_runs_post_turn_hook_on_delivered(admin_graph: dict) -> None:
    """REQ-MEM-07: a supervised-approved delivery runs the post-turn hook
    (learning + memory extraction) ONCE, AFTER the turn is confirmed DELIVERED
    and OUTSIDE the chat lock — parity with the autonomous path."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="send me")
    await g["admin"].send_draft_for_approval(_incoming(turn.id), decision, turn.id)
    await g["coordinator"].transition(turn.id, "pending_approval")

    hook = AsyncMock()
    g["admin"].set_post_turn_hook(hook)
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)

    assert result is not None and result.success is True
    assert hook.await_count == 1
    called_args = hook.await_args.args
    assert called_args[0] == turn.id
    assert called_args[1] == 42


@pytest.mark.asyncio
async def test_handle_approve_runs_hook_even_if_bookkeeping_raises() -> None:
    """R2: once the turn is confirmed DELIVERED, the post-turn hook ALWAYS
    runs even if the post-transition bookkeeping (set_delivery_result) raises
    — the failure is swallowed (logged) and never strands learning + memory
    extraction."""
    turns = InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    escalations = InMemoryEscalationStore()
    notifier = FakeOwnerNotifier()

    class BoomTraceStore(InMemoryTraceReaderWriter):
        async def set_delivery_result(self, turn_id: UUID, result: dict) -> None:
            raise RuntimeError("trace_down")

    traces = BoomTraceStore()
    behavior = BehaviorEngine(
        FakeTelegramActuator(),
        deliveries,
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(),
        turn_status=AlwaysLiveTurnStatusReader(),
    )
    coordinator = TurnCoordinator(turns, approvals, behavior)
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,
        traces=traces,
        turns=turns,
        owner_telegram_id=OWNER_ID,
    )
    hook = AsyncMock()
    admin.set_post_turn_hook(hook)
    turn = await coordinator.begin_turn(chat_id=42, trigger_message_id=7)
    await admin.send_draft_for_approval(
        _incoming(turn.id), _decision(draft="send me"), turn.id
    )
    await coordinator.transition(turn.id, "pending_approval")
    result = await admin.handle_approve(turn.id, actor_id=OWNER_ID)

    # Delivery is NOT affected by the swallowed bookkeeping failure.
    assert result is not None and result.success is True
    stored = await turns.get(turn.id)
    assert stored is not None and stored.status == "delivered"
    # The hook still ran despite the bookkeeping failure.
    assert hook.await_count == 1
    called_args = hook.await_args.args
    assert called_args[0] == turn.id
    assert called_args[1] == 42


@pytest.mark.asyncio
async def test_handle_approve_runs_post_turn_hook_on_delivery_failure() -> None:
    """REQ-MEM-07 (R3): a permanent delivery failure marks the turn FAILED — a
    terminal, extractable outcome — so the post-turn hook runs ONCE, exactly
    like the autonomous path. The supervised path is no longer asymmetric:
    the same VIP conversation is learned whether it was approved or failed."""
    turns = InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    escalations = InMemoryEscalationStore()
    traces = InMemoryTraceReaderWriter()
    notifier = FakeOwnerNotifier()

    class BoomActuator(FakeTelegramActuator):
        async def send_message(
            self,
            chat_id: int,
            text: str,
            *,
            business_connection_id: str,
            parse_mode: str | None = None,
        ) -> int:
            raise RuntimeError("telegram_down")

    behavior = BehaviorEngine(
        BoomActuator(),
        deliveries,
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(),
        turn_status=AlwaysLiveTurnStatusReader(),
        max_send_attempts=3,
    )
    coordinator = TurnCoordinator(turns, approvals, behavior)
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,
        traces=traces,
        turns=turns,
        owner_telegram_id=OWNER_ID,
    )
    hook = AsyncMock()
    admin.set_post_turn_hook(hook)
    turn = await coordinator.begin_turn(chat_id=42, trigger_message_id=7)
    await admin.send_draft_for_approval(
        _incoming(turn.id), _decision(draft="fail me"), turn.id
    )
    await coordinator.transition(turn.id, "pending_approval")
    result = await admin.handle_approve(turn.id, actor_id=OWNER_ID)

    assert result is not None and result.success is False
    stored = await turns.get(turn.id)
    assert stored is not None and stored.status == "failed"
    assert hook.await_count == 1
    called_args = hook.await_args.args
    assert called_args[0] == turn.id
    assert called_args[1] == 42


@pytest.mark.asyncio
async def test_handle_approve_runs_post_turn_hook_on_frozen_vip() -> None:
    """R3: vip_frozen marks the turn FAILED — a terminal, extractable outcome —
    so the post-turn hook fires ONCE (best-effort, outside the chat lock),
    mirroring the autonomous path's own vip_frozen hook call."""
    from datetime import UTC, datetime, timedelta

    from diana.application.memory import InMemoryVipStore

    store = InMemoryVipStore()
    vip = await store.add(43002, display_name="FrozenHookVIP")
    await store.freeze_vip(vip.id, datetime.now(UTC) + timedelta(hours=2))
    g = _admin_graph(vip_store=store)
    hook = AsyncMock()
    g["admin"].set_post_turn_hook(hook)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=vip.id),
        _decision(draft="should not send"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success is False
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "failed"
    assert hook.await_count == 1
    called_args = hook.await_args.args
    assert called_args[0] == turn.id
    assert called_args[1] == 42


@pytest.mark.asyncio
async def test_handle_approve_skips_post_turn_hook_when_superseded() -> None:
    """R3 exactly-once: resolving a SUPERSEDED (terminal but NON-extractable)
    turn is a no-op — the post-turn hook NEVER fires (REQ-MEM-07 deliberately
    excludes superseded turns from learning)."""
    g = _admin_graph()
    hook = AsyncMock()
    g["admin"].set_post_turn_hook(hook)
    a = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(a.id), _decision(draft="old"), a.id
    )
    await g["coordinator"].transition(a.id, "pending_approval")
    await g["coordinator"].begin_turn(chat_id=42)  # supersede A
    result = await g["admin"].handle_approve(a.id, actor_id=OWNER_ID)
    assert result is None
    assert hook.await_count == 0


@pytest.mark.asyncio
async def test_handle_approve_skips_post_turn_hook_on_reopened_cancel() -> None:
    """R4 exactly-once: a cancelled (reopened-waiting) supervised delivery is NOT
    a terminal outcome — the turn stays pending_approval and the post-turn hook
    NEVER fires."""
    from diana.application.ports import DeliveryResult

    class _CancelledDeliverer:
        async def deliver(
            self, texts, ctx, turn_id, decision=None, *, on_progress=None
        ) -> DeliveryResult:
            return DeliveryResult(
                success=False, cancelled=True, error="mid_send_cancelled"
            )

    g = _admin_graph(behavior_override=_CancelledDeliverer())
    hook = AsyncMock()
    g["admin"].set_post_turn_hook(hook)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="x"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.cancelled is True
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "pending_approval"
    assert hook.await_count == 0


@pytest.mark.asyncio
async def test_handle_approve_vip_frozen_persist_then_raise_fires_hook() -> None:
    """R4: the vip_frozen branch marks the turn FAILED — a terminal, extractable
    outcome. A mark_failed that persists then raises must still fire the
    post-turn hook: the ``finally`` keyed on ``failed_here`` fires it (read-back
    gated) before the persistence error propagates."""
    from datetime import UTC, datetime, timedelta

    from diana.application.memory import InMemoryVipStore

    vip_store = InMemoryVipStore()
    vip = await vip_store.add(43003, display_name="FrozenPersistVIP")
    await vip_store.freeze_vip(vip.id, datetime.now(UTC) + timedelta(hours=2))
    turns = _PersistThenRaiseStore()
    turns.arm = True
    g = _admin_graph(turns=turns, vip_store=vip_store)
    hook = AsyncMock()
    g["admin"].set_post_turn_hook(hook)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=vip.id),
        _decision(draft="should not send"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    with pytest.raises(RuntimeError, match="simulated persist-then-raise"):
        await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    stored = await turns.get(turn.id)
    assert stored is not None and stored.status == "failed"
    assert hook.await_count == 1
    called_args = hook.await_args.args
    assert called_args[0] == turn.id
    assert called_args[1] == 42


@pytest.mark.asyncio
async def test_handle_correct_delivers_corrected_not_draft(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="original draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "corrected final", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    assert g["actuator"].send_count() == 1
    assert g["actuator"].calls[-1]["text"] == "corrected final"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "corrected"
    assert g["admin"]._staging is None  # noqa: SLF001 — default optional dep


@pytest.mark.asyncio
async def test_handle_correct_saves_staging_candidate() -> None:
    """H7.1: handle_correct persists pending staging before deliver (timing A).

    Uses real StagingService; only StagingCandidateRepo is mocked (infra border).
    Asserts chat_id= reaches save_correction (sandbox isolation wiring).
    """
    staging, staging_repo = _real_staging()
    save_spy = AsyncMock(wraps=staging.save_correction)
    staging.save_correction = save_spy  # type: ignore[method-assign]
    history = InMemoryMessageHistoryWriter()
    await history.append(
        42, role="vip", text="vip trigger text", telegram_message_id=7
    )
    g = _admin_graph(staging=staging, history=history)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=7),
        _decision(draft="original draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "corrected final", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    # Real StagingService.save_correction → repo.insert(type, payload, turn_id)
    staging_repo.insert.assert_awaited_once()
    insert_args = staging_repo.insert.await_args
    assert insert_args.args[0] == "example"
    payload = insert_args.args[1]
    assert payload["original_draft"] == "original draft"
    assert payload["corrected_text"] == "corrected final"
    assert payload["context"]["chat_id"] == 42
    assert payload["context"]["turn_text"] == "vip trigger text"
    assert insert_args.args[2] == turn.id
    # REQ-ATN-13: channel_type flows from the turn into the staging payload.
    assert payload["channel_type"] == "vip"
    # PLAN DoD: keyword-only chat_id= for sandbox isolation.
    save_spy.assert_awaited_once()
    assert save_spy.await_args.kwargs["chat_id"] == turn.chat_id
    assert save_spy.await_args.kwargs["channel_type"] == turn.channel_type
    # Delivery still happened after staging (timing A).
    assert g["actuator"].send_count() == 1
    assert g["actuator"].calls[-1]["text"] == "corrected final"


@pytest.mark.asyncio
async def test_handle_correct_sandbox_skips_staging_still_delivers() -> None:
    """H7: active sandbox → save_correction skips insert; VIP deliver still succeeds."""
    from diana.application.sandbox import SandboxService

    sandbox = SandboxService(profiles=_MINIMAL_SIX)
    sandbox.activate(42, "nuevo")
    staging, staging_repo = _real_staging(sandbox=sandbox)
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(staging=staging, history=history)
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "sandbox corrected", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    assert g["actuator"].send_count() == 1
    staging_repo.insert.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_correct_atencion_payload_carries_channel() -> None:
    """F19: atencion correction staging payload keeps channel_type='atencion'."""
    staging, staging_repo = _real_staging()
    history = InMemoryMessageHistoryWriter()
    await history.append(
        43, role="vip", text="atencion trigger text", telegram_message_id=7
    )
    g = _admin_graph(staging=staging, history=history)
    turn = await g["coordinator"].begin_turn(
        chat_id=43, trigger_message_id=7, channel_type="atencion"
    )
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=7),
        _decision(draft="original draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "corrected final", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    staging_repo.insert.assert_awaited_once()
    payload = staging_repo.insert.await_args.args[1]
    assert payload["channel_type"] == "atencion"
    assert payload["corrected_text"] == "corrected final"
    assert g["actuator"].send_count() == 1


@pytest.mark.asyncio
async def test_handle_correct_skips_staging_when_none(admin_graph: dict) -> None:
    """H7: staging None is a no-op; correct still delivers."""
    g = admin_graph
    assert g["admin"]._staging is None  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "fixed text", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    assert g["actuator"].calls[-1]["text"] == "fixed text"


@pytest.mark.asyncio
async def test_handle_correct_staging_failure_still_delivers() -> None:
    """H7: staging I/O failure must not block VIP delivery."""
    staging, staging_repo = _real_staging(
        insert_side_effect=RuntimeError("db down")
    )
    g = _admin_graph(staging=staging)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "still deliver", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    assert g["actuator"].send_count() == 1
    assert g["actuator"].calls[-1]["text"] == "still deliver"
    staging_repo.insert.assert_awaited_once()


@pytest.mark.asyncio
async def test_handle_approve_appends_owner_history() -> None:
    """H7.2: successful approve appends role=owner with draft text."""
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(history=history)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="approved draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success
    rows = await history.get_recent(42)
    owner_rows = [r for r in rows if r.get("role") == "owner"]
    assert len(owner_rows) == 1
    assert owner_rows[0]["text"] == "approved draft"


@pytest.mark.asyncio
async def test_handle_correct_appends_owner_history_with_corrected_text() -> None:
    """H7.2: successful correct appends role=owner with corrected text, not draft."""
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(history=history)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="original draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "owner fix", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    rows = await history.get_recent(42)
    owner_rows = [r for r in rows if r.get("role") == "owner"]
    assert len(owner_rows) == 1
    assert owner_rows[0]["text"] == "owner fix"


@pytest.mark.asyncio
async def test_approve_sandbox_skips_owner_history() -> None:
    """Sandbox active: successful approve must not pollute durable owner history."""
    from diana.application.sandbox import SandboxService

    history = InMemoryMessageHistoryWriter()
    sandbox = SandboxService(profiles=_MINIMAL_SIX)
    sandbox.activate(42, "cercano")
    g = _admin_graph(history=history)
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="sandbox outbound"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success
    rows = await history.get_recent(42)
    assert not any(r.get("role") == "owner" for r in rows)


class _MultiMidDeliverer:
    """Spy BehaviorDeliverer returning multi-segment DeliveryResult."""

    def __init__(
        self,
        *,
        message_ids: list[int] | None = None,
        texts: list[str] | None = None,
    ) -> None:
        from diana.application.ports import DeliveryResult

        self.message_ids = message_ids if message_ids is not None else [10, 11, 12]
        self.segment_texts = (
            texts if texts is not None else ["seg-a", "seg-b", "seg-c"]
        )
        self.ctxs: list = []
        self._DeliveryResult = DeliveryResult

    async def deliver(
        self,
        texts: list[str],
        ctx: object,
        turn_id: object,
        decision: object | None = None,
        *,
        on_progress: object | None = None,
    ) -> object:
        self.ctxs.append(ctx)
        return self._DeliveryResult(
            success=True,
            message_ids=list(self.message_ids),
            texts=list(self.segment_texts),
        )


@pytest.mark.asyncio
async def test_approve_multi_message_ids_appends_all_owner_history() -> None:
    """Successful multi-segment deliver writes one owner row per message_id."""
    history = InMemoryMessageHistoryWriter()
    spy = _MultiMidDeliverer(
        message_ids=[10, 11, 12],
        texts=["seg-a", "seg-b", "seg-c"],
    )
    g = _admin_graph(history=history, behavior_override=spy)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="full draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success
    rows = await history.get_recent(42)
    owner_rows = [r for r in rows if r.get("role") == "owner"]
    assert len(owner_rows) == 3
    assert [r["text"] for r in owner_rows] == ["seg-a", "seg-b", "seg-c"]
    assert [r["telegram_message_id"] for r in owner_rows] == [10, 11, 12]


@pytest.mark.asyncio
async def test_approve_empty_message_ids_appends_owner_once_mid_none() -> None:
    """Fake delivery (empty message_ids) still appends once with mid=None."""
    history = InMemoryMessageHistoryWriter()
    spy = _MultiMidDeliverer(message_ids=[], texts=[])
    g = _admin_graph(history=history, behavior_override=spy)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="fake draft full"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success
    rows = await history.get_recent(42)
    owner_rows = [r for r in rows if r.get("role") == "owner"]
    assert len(owner_rows) == 1
    assert owner_rows[0]["text"] == "fake draft full"
    assert owner_rows[0].get("telegram_message_id") is None


@pytest.mark.asyncio
async def test_approve_multi_mid_sandbox_skips_all_owner_history() -> None:
    """Sandbox active + multi-mid success → zero owner rows (gate once)."""
    from diana.application.sandbox import SandboxService

    history = InMemoryMessageHistoryWriter()
    sandbox = SandboxService(profiles=_MINIMAL_SIX)
    sandbox.activate(42, "cercano")
    spy = _MultiMidDeliverer(
        message_ids=[10, 11, 12],
        texts=["seg-a", "seg-b", "seg-c"],
    )
    g = _admin_graph(history=history, behavior_override=spy)
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="sandbox multi"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success
    rows = await history.get_recent(42)
    assert not any(r.get("role") == "owner" for r in rows)


@pytest.mark.asyncio
async def test_resolve_no_history_on_delivery_failure() -> None:
    """H7.2: frozen / failed resolve must not write owner history."""
    from datetime import UTC, datetime, timedelta

    from diana.application.memory import InMemoryVipStore

    history = InMemoryMessageHistoryWriter()
    store = InMemoryVipStore()
    vip = await store.add(43001, display_name="FrozenForHistory")
    await store.freeze_vip(vip.id, datetime.now(UTC) + timedelta(hours=2))
    g = _admin_graph(history=history, vip_store=store)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=vip.id),
        _decision(draft="should not history"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is False
    rows = await history.get_recent(42)
    assert not any(r.get("role") == "owner" for r in rows)


@pytest.mark.asyncio
async def test_resolve_no_history_on_claim_lost_supersede() -> None:
    """H7.2: claim-lost / superseded approve must not write owner history."""
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(history=history)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="old draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    await g["coordinator"].begin_turn(chat_id=42)  # supersede → claim lost
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is None
    assert g["actuator"].send_count() == 0
    rows = await history.get_recent(42)
    assert not any(r.get("role") == "owner" for r in rows)


@pytest.mark.asyncio
async def test_handle_correct_turn_text_empty_without_history_match() -> None:
    """H7: missing history match → context turn_text is empty string."""
    staging, staging_repo = _real_staging()
    # No history injected → _resolve_trigger_text returns ""
    g = _admin_graph(staging=staging, history=None)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=99)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=99),
        _decision(draft="draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_correct(
        turn.id, "corrected", actor_id=OWNER_ID
    )
    assert result is not None and result.success
    staging_repo.insert.assert_awaited_once()
    payload = staging_repo.insert.await_args.args[1]
    assert payload["context"]["turn_text"] == ""

@pytest.mark.asyncio
async def test_handle_approve_after_supersede_no_deliver(admin_graph: dict) -> None:
    g = admin_graph
    a = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(a.id), _decision(draft="old"), a.id
    )
    await g["coordinator"].transition(a.id, "pending_approval")
    await g["coordinator"].begin_turn(chat_id=42)  # supersede A
    result = await g["admin"].handle_approve(a.id, actor_id=OWNER_ID)
    assert result is None
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_supersede_voids_owner_draft_dm(admin_graph: dict) -> None:
    """C3/A3: superseding a waiting draft prepends cancel legend, keeps the body."""
    g = admin_graph
    a = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(a.id), _decision(draft="old"), a.id
    )
    await g["coordinator"].transition(a.id, "pending_approval")
    approval = await g["approvals"].get_by_turn(a.id)
    assert approval is not None
    assert approval.owner_message_id is not None

    await g["coordinator"].begin_turn(chat_id=42)  # supersede A → void UI

    approval_after = await g["approvals"].get_by_turn(a.id)
    assert approval_after is not None
    assert approval_after.status == "cancelled"
    assert len(g["notifier"].voids) == 1
    mid, text = g["notifier"].voids[0]
    assert mid == approval.owner_message_id
    assert "cancelado" in text.lower()
    # Draft body is preserved for audit, not erased by the void notice.
    assert "<b>[propuesta]</b>\nold" in text
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_notify_escalation_creates_event(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    decision = Decision(
        action="escalate",
        reason="safety",
        evaluation=_eval(),
        draft_text="",
    )
    await g["admin"].notify_escalation(_incoming(turn.id), decision, turn.id)
    assert len(g["notifier"].escalations) == 1
    assert g["escalations"].events
    assert g["escalations"].events[0]["tipo"] == "semantica"


@pytest.mark.asyncio
async def test_send_draft_requires_business_connection_id(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    with pytest.raises(ValueError, match="business_connection_id"):
        await g["admin"].send_draft_for_approval(
            _incoming(turn.id, business_connection_id=None),
            _decision(),
            turn.id,
        )


@pytest.mark.asyncio
async def test_non_owner_approve_rejected(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="x"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    with pytest.raises(OwnerAuthError):
        await g["admin"].handle_approve(turn.id, actor_id=OTHER_USER)
    with pytest.raises(OwnerAuthError):
        await g["admin"].handle_approve(turn.id, actor_id=None)
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_concurrent_double_approve_single_send(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="once"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    r1, r2 = await asyncio.gather(
        g["admin"].handle_approve(turn.id, actor_id=OWNER_ID),
        g["admin"].handle_approve(turn.id, actor_id=OWNER_ID),
    )
    successes = [r for r in (r1, r2) if r is not None and r.success]
    assert len(successes) == 1
    assert g["actuator"].send_count() == 1
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "delivered"


@pytest.mark.asyncio
async def test_empty_correct_rejected(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="x"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    with pytest.raises(ValueError, match="corrected_text"):
        await g["admin"].handle_correct(turn.id, "   ", actor_id=OWNER_ID)
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_terminal_latch_blocks_revive(admin_graph: dict) -> None:
    g = admin_graph
    a = await g["coordinator"].begin_turn(chat_id=42)
    await g["coordinator"].transition(a.id, "pending_approval")
    b = await g["coordinator"].begin_turn(chat_id=42)
    assert b.id != a.id
    revived = await g["coordinator"].transition(a.id, "pending_approval")
    assert revived.status == "superseded"
    assert revived.superseded_by == b.id


@pytest.mark.asyncio
async def test_permanent_deliver_fail_marks_failed_and_notifies() -> None:
    """I.5: permanent delivery failure → Turn.failed + owner notify + no waiting reopen."""
    turns = InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    escalations = InMemoryEscalationStore()
    traces = InMemoryTraceReaderWriter()
    notifier = FakeOwnerNotifier()

    class BoomActuator(FakeTelegramActuator):
        async def send_message(
            self,
            chat_id: int,
            text: str,
            *,
            business_connection_id: str,
            parse_mode: str | None = None,
        ) -> int:
            raise RuntimeError("telegram_down")

    actuator = BoomActuator()
    behavior = BehaviorEngine(
        actuator,
        deliveries,
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(),
        turn_status=AlwaysLiveTurnStatusReader(),
        max_send_attempts=3,
    )
    coordinator = TurnCoordinator(turns, approvals, behavior)
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,
        traces=traces,
        turns=turns,
        owner_telegram_id=OWNER_ID,
    )
    turn = await coordinator.begin_turn(chat_id=42, trigger_message_id=7)
    await admin.send_draft_for_approval(
        _incoming(turn.id), _decision(draft="fail me"), turn.id
    )
    await coordinator.transition(turn.id, "pending_approval")
    result = await admin.handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is False
    assert result.cancelled is False
    stored = await turns.get(turn.id)
    assert stored is not None and stored.status == "failed"
    appr = await approvals.get_by_turn(turn.id)
    assert appr is not None and appr.status == "cancelled"
    assert appr.status != "waiting"
    assert any(
        "delivery_failed" in text or "failed" in text.lower()
        for text, _ in notifier.infos
    )
    assert traces.get_delivery_result(turn.id) is not None


@pytest.mark.asyncio
async def test_supersede_mid_flight_does_not_mark_failed() -> None:
    """Cancelled/superseded path must not force Turn.failed (L8)."""
    turns = InMemoryTurnStore()
    approvals = InMemoryPendingApprovalStore()
    deliveries = InMemoryPendingDeliveryStore()
    escalations = InMemoryEscalationStore()
    traces = InMemoryTraceReaderWriter()
    notifier = FakeOwnerNotifier()
    actuator = FakeTelegramActuator()
    # First pre-send sees live, but we supersede via status before send:
    # reader returns superseded → cancelled, no failed.
    behavior = BehaviorEngine(
        actuator,
        deliveries,
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(),
        turn_status=SequenceTurnStatusReader(["superseded"]),
    )
    coordinator = TurnCoordinator(turns, approvals, behavior)
    admin = AdminService(
        notifier=notifier,
        approvals=approvals,
        escalations=escalations,
        coordinator=coordinator,
        behavior=behavior,
        traces=traces,
        turns=turns,
        owner_telegram_id=OWNER_ID,
    )
    a = await coordinator.begin_turn(chat_id=42, trigger_message_id=7)
    await admin.send_draft_for_approval(
        _incoming(a.id), _decision(draft="old"), a.id
    )
    await coordinator.transition(a.id, "pending_approval")
    # Supersede A before approve completes post-latch.
    b = await coordinator.begin_turn(chat_id=42)
    assert b.id != a.id
    result = await admin.handle_approve(a.id, actor_id=OWNER_ID)
    # Terminal latch: claim may still run if still pending_approval was superseded
    # begin_turn already terminal-latched A to superseded → approve returns None
    # OR if claim won earlier path: cancelled result without failed.
    stored = await turns.get(a.id)
    assert stored is not None
    assert stored.status == "superseded"
    assert stored.status != "failed"
    assert actuator.send_count() == 0
    # No false failed notify for supersede
    failed_infos = [t for t, _ in notifier.infos if "delivery_failed" in t]
    assert failed_infos == []
    _ = result


# ── send_doctrine_query (F2 gray zone) ──────────────────────────────────


def _make_query_view(*, query_id: UUID | None = None) -> object:
    """Build a minimal GrayZoneQueryView-compatible object."""
    return type("_Query", (), {"id": query_id})() if query_id is not None else type("_Query", (), {"id": None})()


@pytest.mark.asyncio
async def test_send_doctrine_query_success(admin_graph: dict) -> None:
    """Happy path: doctrine query creates notification and records owner_mid."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    d = _decision(action="consult_doctrine", draft="doctrine draft")
    await g["admin"].send_doctrine_query(
        _incoming(turn.id), d, turn.id, _make_query_view(query_id=uuid4())
    )
    assert len(g["notifier"].doctrines) == 1
    payload = g["notifier"].doctrines[0]
    assert payload.turn_id == turn.id
    assert payload.draft_text == "doctrine draft"
    assert payload.business_connection_id == "bc-1"
    assert payload.reply_markup_spec is not None
    assert "actions" in payload.reply_markup_spec
    assert "respond_doctrine" in payload.reply_markup_spec["actions"]


@pytest.mark.asyncio
async def test_notify_escalation_includes_vip_display_name(admin_graph: dict) -> None:
    g = admin_graph
    vip = await g["vip_store"].add(42, display_name="Maru")
    turn = await g["coordinator"].begin_turn(chat_id=42)
    decision = Decision(
        action="escalate",
        reason="risk_high",
        evaluation=_eval(),
        draft_text="",
    )
    await g["admin"].notify_escalation(
        _incoming(turn.id, vip_id=vip.id), decision, turn.id
    )
    assert g["notifier"].escalations[0].vip_display_name == "Maru"


@pytest.mark.asyncio
async def test_send_doctrine_query_includes_vip_display_name(admin_graph: dict) -> None:
    g = admin_graph
    vip = await g["vip_store"].add(42, display_name="Maru")
    turn = await g["coordinator"].begin_turn(chat_id=42)
    d = _decision(action="consult_doctrine", draft="doctrine draft")
    await g["admin"].send_doctrine_query(
        _incoming(turn.id, vip_id=vip.id),
        d,
        turn.id,
        _make_query_view(query_id=uuid4()),
    )
    assert g["notifier"].doctrines[0].vip_display_name == "Maru"


@pytest.mark.asyncio
async def test_send_doctrine_query_missing_bc_raises(admin_graph: dict) -> None:
    """Missing business_connection_id should raise ValueError."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    d = _decision(action="consult_doctrine")
    with pytest.raises(ValueError, match="business_connection_id"):
        await g["admin"].send_doctrine_query(
            _incoming(turn.id, business_connection_id=None),
            d,
            turn.id,
            _make_query_view(query_id=uuid4()),
        )


@pytest.mark.asyncio
async def test_send_doctrine_query_adds_query_id_when_present(admin_graph: dict) -> None:
    """reply_markup_spec includes query_id when available, omits when None."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    d = _decision(action="consult_doctrine")
    qid = uuid4()
    await g["admin"].send_doctrine_query(
        _incoming(turn.id), d, turn.id, _make_query_view(query_id=qid)
    )
    assert len(g["notifier"].doctrines) == 1
    spec = g["notifier"].doctrines[0].reply_markup_spec
    assert spec is not None
    assert spec.get("query_id") == str(qid)


@pytest.mark.asyncio
async def test_send_doctrine_query_omits_query_id_when_none(admin_graph: dict) -> None:
    """When query.id is None, query_id key is absent from reply_markup_spec."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    d = _decision(action="consult_doctrine")
    await g["admin"].send_doctrine_query(
        _incoming(turn.id), d, turn.id, _make_query_view(query_id=None)
    )
    assert len(g["notifier"].doctrines) == 1
    spec = g["notifier"].doctrines[0].reply_markup_spec
    assert spec is not None
    assert "query_id" not in spec


# --- R-A: create_supervised_delivery_from_gray_zone ---


def _gray_zone_query(
    *, draft: str = "gray draft", bc: str | None = "bc-gray", turn_id=None
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        turn_id=turn_id,
        question="gray question",
        draft=draft,
        business_connection_id=bc,
    )


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_creates_approval_and_transitions(
    admin_graph: dict,
) -> None:
    """Happy path: PendingApproval created with draft + turn → pending_approval."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(
            id=turn_id, chat_id=42, status="gray_zone",
            channel_type="vip", trigger_message_id=7,
        )
    )
    query = _gray_zone_query(turn_id=turn_id)

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is True

    stored = await g["turns"].get(turn_id)
    assert stored is not None
    assert stored.status == "pending_approval"

    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.status == "waiting"
    assert approval.draft_text == "gray draft"
    assert approval.business_connection_id == "bc-gray"
    assert approval.chat_id == 42

    assert len(g["notifier"].drafts) == 1
    assert g["notifier"].drafts[0].draft_text == "gray draft"
    summary = g["notifier"].drafts[0].evaluation_summary or ""
    assert "no aplica" not in summary
    assert "doc=0.50" in summary
    assert approval.evaluation.get(DOCTRINE_RELEVANT_KEY) is True


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_empty_question_fallback_text(
    admin_graph: dict,
) -> None:
    """Empty/whitespace question → Spanish-neutral placeholder in the owner DM."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = SimpleNamespace(
        id=uuid4(),
        turn_id=turn_id,
        question="   ",
        draft="gray draft",
        business_connection_id="bc-gray",
    )

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is True
    assert len(g["notifier"].drafts) == 1
    assert g["notifier"].drafts[0].vip_text == "(texto no disponible)"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_atencion_no_vip(admin_graph: dict) -> None:
    """atencion: vip_id=None flows through without VIP freeze; bc from query."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(
            id=turn_id, chat_id=43, status="gray_zone",
            channel_type="atencion", trigger_message_id=8,
        )
    )
    query = _gray_zone_query(turn_id=turn_id)

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is True

    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.vip_id is None
    assert approval.chat_id == 43
    assert approval.business_connection_id == "bc-gray"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_draft_override(admin_graph: dict) -> None:
    """Free-text doctrine: draft_override replaces the persisted query draft."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(
            id=turn_id, chat_id=42, status="gray_zone",
            channel_type="vip", trigger_message_id=7,
        )
    )
    query = _gray_zone_query(turn_id=turn_id)

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query, draft_override="Siempre ofrecer 10% si pide 3 unidades"
    )
    assert result is True

    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.draft_text == "Siempre ofrecer 10% si pide 3 unidades"
    assert g["notifier"].drafts[0].draft_text == "Siempre ofrecer 10% si pide 3 unidades"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_missing_turn(admin_graph: dict) -> None:
    """Missing turn → False, no approval, no notification."""
    g = admin_graph
    query = _gray_zone_query()
    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        uuid4(), query
    )
    assert result is False
    assert len(g["notifier"].drafts) == 0


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_missing_bc(
    admin_graph: dict, caplog: pytest.LogCaptureFixture
) -> None:
    """Legacy query without business_connection_id → False, no approval."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id, bc=None)
    with caplog.at_level(logging.WARNING, logger="diana.application"):
        result = await g["admin"].create_supervised_delivery_from_gray_zone(
            turn_id, query
        )
    assert result is False
    assert await g["approvals"].get_by_turn(turn_id) is None
    assert len(g["notifier"].drafts) == 0
    assert any(
        "gray_zone_delivery_missing_bc" in rec.message
        for rec in caplog.records
    )


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_empty_draft(admin_graph: dict) -> None:
    """Empty draft → False (nothing to deliver), no approval."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id, draft="   ")
    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is False
    assert await g["approvals"].get_by_turn(turn_id) is None


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_superseded_cancels_approval(
    admin_graph: dict,
) -> None:
    """TurnSupersededError on transition → approval cancelled, returns False."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    query = _gray_zone_query(turn_id=turn.id)
    # Owner intervention after mint invalidates the turn → transition raises.
    g["coordinator"].mark_owner_intervened(42)

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn.id, query
    )
    assert result is False
    approval = await g["approvals"].get_by_turn(turn.id)
    assert approval is not None
    assert approval.status == "cancelled"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_idempotent_when_approval_exists(
    admin_graph: dict,
) -> None:
    """Double invocation (dx: racing expiry) → True, no second approval/DM."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id)

    first = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert first is True
    drafts_after_first = len(g["notifier"].drafts)

    second = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert second is True
    assert len(g["notifier"].drafts) == drafts_after_first
    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.status == "waiting"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_terminal_turn_skips(
    admin_graph: dict,
) -> None:
    """Terminal turn (superseded/delivered) → False, no ghost approval + DM."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="superseded")
    )
    query = _gray_zone_query(turn_id=turn_id)

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is False
    assert await g["approvals"].get_by_turn(turn_id) is None
    assert len(g["notifier"].drafts) == 0


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_query_turn_mismatch(
    admin_graph: dict,
) -> None:
    """query.turn_id != turn_id → False (defense-in-depth, no wrong-chat draft)."""
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=uuid4())  # belongs to another turn

    result = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert result is False
    assert await g["approvals"].get_by_turn(turn_id) is None
    assert len(g["notifier"].drafts) == 0


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_notify_failure_cancels_approval(
    admin_graph: dict,
) -> None:
    """send_draft_for_approval fails after persisting → approval cancelled.

    Otherwise the callers' fallback-escalate would leave a waiting orphan on
    an escalated turn (the same ghost-approval class this item eliminates).
    """
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id)

    async def _boom_notify(payload: object) -> int | None:
        msg = "simulated notify failure"
        raise RuntimeError(msg)

    g["notifier"].notify_draft = _boom_notify  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="simulated notify failure"):
        await g["admin"].create_supervised_delivery_from_gray_zone(
            turn_id, query
        )
    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.status == "cancelled"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_existing_non_waiting_approval(
    admin_graph: dict,
) -> None:
    """Cancelled leftover is deleted and recreated; other non-waiting stays blocked.

    Doctrine mark-fail compensate needs retry to re-enqueue despite unique(turn_id).
    Approved/corrected leftovers still decline recreate.
    """
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id)

    first = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert first is True
    await g["approvals"].mark_status(turn_id, "cancelled")
    # Turn may already be pending_approval from first create — reset for recreate.
    await g["turns"].transition(turn_id, "gray_zone")

    second = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert second is True
    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.status == "waiting"

    await g["approvals"].mark_status(turn_id, "approved")
    await g["turns"].transition(turn_id, "gray_zone")
    third = await g["admin"].create_supervised_delivery_from_gray_zone(
        turn_id, query
    )
    assert third is False
    leftover = await g["approvals"].get_by_turn(turn_id)
    assert leftover is not None and leftover.status == "approved"


@pytest.mark.asyncio
async def test_gray_zone_supervised_delivery_transition_error_cancels_approval(
    admin_graph: dict,
) -> None:
    """Non-TurnSupersededError transition failure → approval cancelled, re-raises.

    A transient DB error on the PENDING_APPROVAL transition must not leave a
    live waiting approval that the callers' fallback-escalate would then
    orphan on an escalated turn.
    """
    g = admin_graph
    turn_id = uuid4()
    await g["turns"].create(
        TurnRecord(id=turn_id, chat_id=42, status="gray_zone")
    )
    query = _gray_zone_query(turn_id=turn_id)

    async def _boom_transition(_turn_id: object, _status: object) -> object:
        msg = "simulated transition failure"
        raise RuntimeError(msg)

    g["coordinator"].transition = _boom_transition  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="simulated transition failure"):
        await g["admin"].create_supervised_delivery_from_gray_zone(
            turn_id, query
        )
    approval = await g["approvals"].get_by_turn(turn_id)
    assert approval is not None
    assert approval.status == "cancelled"


# --- Item4 Task4: advanced behavior builder wiring ---


class _CapturingDeliverer:
    def __init__(self) -> None:
        self.ctxs: list = []

    async def deliver(
        self,
        texts: list[str],
        ctx: object,
        turn_id: object,
        decision: object | None = None,
        *,
        on_progress: object | None = None,
    ) -> object:
        from diana.application.ports import DeliveryResult

        self.ctxs.append(ctx)
        return DeliveryResult(success=True, message_ids=[1])


@pytest.mark.asyncio
async def test_admin_advanced_flag_on_sets_allow_on_deliver_ctx() -> None:
    spy = _CapturingDeliverer()
    g = _admin_graph(feature_advanced_behavior=True, behavior_override=spy)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="send me"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success is True
    assert len(spy.ctxs) == 1
    ctx = spy.ctxs[0]
    assert ctx.allow_split is True
    assert ctx.allow_human_quirks is True
    assert ctx.split_chars == 4096


@pytest.mark.asyncio
async def test_admin_advanced_flag_off_allow_defaults_false() -> None:
    spy = _CapturingDeliverer()
    g = _admin_graph(feature_advanced_behavior=False, behavior_override=spy)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="send me"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success is True
    assert len(spy.ctxs) == 1
    ctx = spy.ctxs[0]
    assert ctx.allow_split is False
    assert ctx.allow_human_quirks is False
    assert ctx.split_chars == 4096


@pytest.mark.asyncio
async def test_admin_short_text_one_send_flag_off_regression(admin_graph: dict) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="short"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success is True
    sends = [c for c in g["actuator"].calls if c["op"] == "send_message"]
    assert len(sends) == 1
    assert sends[0]["text"] == "short"


@pytest.mark.asyncio
async def test_admin_approve_frozen_vip_skips_deliver() -> None:
    """SEC-F1: frozen VIP → no send, turn failed, approval cancelled."""
    from datetime import UTC, datetime, timedelta

    from diana.application.memory import InMemoryVipStore

    store = InMemoryVipStore()
    vip = await store.add(42001, display_name="FrozenVIP")
    await store.freeze_vip(vip.id, datetime.now(UTC) + timedelta(hours=2))
    spy = _CapturingDeliverer()
    g = _admin_graph(behavior_override=spy, vip_store=store)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=vip.id),
        _decision(draft="should not send"),
        turn.id,
    )
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.vip_id == vip.id
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is False
    assert result.cancelled is True
    assert result.error == "vip_frozen"
    assert spy.ctxs == []  # never called deliver
    assert g["actuator"].send_count() == 0
    stored = await g["turns"].get(turn.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.error == "vip_frozen"
    appr_after = await g["approvals"].get_by_turn(turn.id)
    assert appr_after is not None
    assert appr_after.status == "cancelled"


@pytest.mark.asyncio
async def test_admin_deliver_ctx_is_frozen_false_when_unfrozen() -> None:
    """SEC-F2: unfrozen path sets DeliveryContext.is_frozen=False."""
    spy = _CapturingDeliverer()
    g = _admin_graph(behavior_override=spy)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="ok"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None and result.success is True
    assert len(spy.ctxs) == 1
    assert spy.ctxs[0].is_frozen is False



@pytest.mark.asyncio
async def test_mark_false_positive_records_owner_mark() -> None:
    """R5: owner can mark a turn as false-positive escalation."""
    from diana.application.owner_marks import InMemoryOwnerMarkStore
    from datetime import date

    g = _admin_graph()
    marks = InMemoryOwnerMarkStore()
    g["admin"]._fp_marks = marks  # noqa: SLF001
    turn_id = uuid4()
    ok = await g["admin"].mark_false_positive(turn_id, actor_id=OWNER_ID)
    assert ok is True
    assert await marks.count_in_range(date(2000, 1, 1), date(2100, 1, 1)) == 1


@pytest.mark.asyncio
async def test_mark_false_positive_rejects_non_owner() -> None:
    from diana.application.owner_marks import InMemoryOwnerMarkStore

    g = _admin_graph()
    g["admin"]._fp_marks = InMemoryOwnerMarkStore()  # noqa: SLF001
    with pytest.raises(OwnerAuthError):
        await g["admin"].mark_false_positive(uuid4(), actor_id=OTHER_USER)


@pytest.mark.asyncio
async def test_mark_false_positive_noop_without_store() -> None:
    g = _admin_graph()
    # no fp_marks wired
    ok = await g["admin"].mark_false_positive(uuid4(), actor_id=OWNER_ID)
    assert ok is False


@pytest.mark.asyncio
async def test_mark_false_positive_skips_sandbox() -> None:
    """Sandbox test window: FP marks are NOT persisted (isolation)."""
    from diana.application.owner_marks import InMemoryOwnerMarkStore
    from diana.application.sandbox import SandboxService
    from datetime import date

    minimal = {
        "nuevo": {"label": "n", "description": "", "facts": {}, "notes": []},
        "cercano": {"label": "c", "description": "", "facts": {}, "notes": []},
        "distante": {"label": "d", "description": "", "facts": {}, "notes": []},
        "intenso": {"label": "i", "description": "", "facts": {}, "notes": []},
        "vip_largo": {"label": "v", "description": "", "facts": {}, "notes": []},
        "inyeccion_previa": {
            "label": "x",
            "description": "",
            "facts": {},
            "notes": [],
        },
    }
    g = _admin_graph()
    marks = InMemoryOwnerMarkStore()
    sandbox = SandboxService(profiles=minimal)
    g["admin"]._fp_marks = marks  # noqa: SLF001
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=100, trigger_message_id=7)
    sandbox.activate(100, "nuevo")
    ok = await g["admin"].mark_false_positive(turn.id, actor_id=OWNER_ID)
    assert ok is True
    assert await marks.count_in_range(date(2000, 1, 1), date(2100, 1, 1)) == 0


@pytest.mark.asyncio
async def test_handle_escalation_reply_delivers_to_chat() -> None:
    """Owner reply to an escalated turn delivers to the chat via BehaviorEngine."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["coordinator"].transition(turn.id, TurnStatus.ESCALATED)
    await g["escalations"].create(
        turn.id, tipo="risk_high", motivo="risk", business_connection_id="bc-1"
    )
    result = await g["admin"].handle_escalation_reply(
        turn.id, "te espero mañana", actor_id=OWNER_ID
    )
    assert result is not None and result.success is True
    sends = [c for c in g["actuator"].calls if c["op"] == "send_message"]
    assert any(c["chat_id"] == 42 and c["text"] == "te espero mañana" for c in sends)
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == TurnStatus.DELIVERED.value
    assert g["coordinator"].is_owner_intervened(42) is True


@pytest.mark.asyncio
async def test_handle_escalation_reply_missing_turn_returns_none() -> None:
    g = _admin_graph()
    result = await g["admin"].handle_escalation_reply(
        uuid4(), "hola", actor_id=OWNER_ID
    )
    assert result is None


@pytest.mark.asyncio
async def test_handle_escalation_reply_without_escalation_record_returns_none() -> None:
    """No escalation record → no bc → fail closed (never deliver blind)."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    result = await g["admin"].handle_escalation_reply(
        turn.id, "hola", actor_id=OWNER_ID
    )
    assert result is None
    assert g["actuator"].send_count() == 0

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason,expected_tipo",
    [
        ("frustracion_directa", "frustracion_directa"),
        ("pregunta_repetida", "pregunta_repetida"),
        ("pago_precio", "pago_precio"),
        ("compromiso_real", "compromiso_real"),
        ("identidad_ia", "identidad_ia"),
        ("palabra_prohibida", "palabra_prohibida"),
        ("safety_below_threshold", "semantica"),
    ],
)
async def test_notify_escalation_maps_system_reason_to_tipo(
    admin_graph: dict, reason: str, expected_tipo: str
) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42)
    decision = Decision(
        action="escalate",
        reason=reason,
        evaluation=_eval(),
        draft_text="",
    )
    await g["admin"].notify_escalation(_incoming(turn.id), decision, turn.id)
    assert g["escalations"].events[0]["tipo"] == expected_tipo
    assert g["notifier"].escalations[0].tipo == expected_tipo



# ── Sandbox marker + configured delivery_mode ───────────────────────────


@pytest.mark.asyncio
async def test_sandbox_draft_reason_has_marker() -> None:

    from diana.application.sandbox import SandboxService
    # inline six-profile catalog
    MINIMAL_SIX = {
        "nuevo": {"label": "Usuario nuevo", "description": "", "facts": {}, "notes": []},
        "cercano": {
            "label": "VIP cercano",
            "description": "",
            "facts": {"name": "Mateo", "personality": "confiado"},
            "notes": [{"date": "2026-05-10", "text": "Le gusta el trato cercano"}],
        },
        "distante": {
            "label": "VIP reservado",
            "description": "",
            "facts": {"personality": "formal"},
            "notes": [],
        },
        "intenso": {
            "label": "VIP emocional",
            "description": "",
            "facts": {"relationship": "separado hace poco"},
            "notes": [],
        },
        "vip_largo": {
            "label": "VIP largo",
            "description": "",
            "facts": {"name": "Sofía"},
            "notes": [],
        },
        "inyeccion_previa": {
            "label": "Fixture adversarial",
            "description": "",
            "facts": {"name": "TestUser"},
            "notes": [],
        },
    }

    g = _admin_graph()
    sandbox = SandboxService(profiles=MINIMAL_SIX)
    sandbox.activate(42, "cercano")
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="sandbox draft")
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, chat_id=42), decision, turn.id
    )
    assert len(g["notifier"].drafts) == 1
    reason = g["notifier"].drafts[0].reason
    assert reason.startswith("SANDBOX — profile: cercano")


@pytest.mark.asyncio
async def test_sandbox_approve_uses_configured_delivery_mode() -> None:
    """Sandbox must not force fake_delivery; mode equals AdminService delivery_mode."""
    from diana.application.sandbox import SandboxService
    # inline six-profile catalog
    MINIMAL_SIX = {
        "nuevo": {"label": "Usuario nuevo", "description": "", "facts": {}, "notes": []},
        "cercano": {
            "label": "VIP cercano",
            "description": "",
            "facts": {"name": "Mateo", "personality": "confiado"},
            "notes": [{"date": "2026-05-10", "text": "Le gusta el trato cercano"}],
        },
        "distante": {
            "label": "VIP reservado",
            "description": "",
            "facts": {"personality": "formal"},
            "notes": [],
        },
        "intenso": {
            "label": "VIP emocional",
            "description": "",
            "facts": {"relationship": "separado hace poco"},
            "notes": [],
        },
        "vip_largo": {
            "label": "VIP largo",
            "description": "",
            "facts": {"name": "Sofía"},
            "notes": [],
        },
        "inyeccion_previa": {
            "label": "Fixture adversarial",
            "description": "",
            "facts": {"name": "TestUser"},
            "notes": [],
        },
    }
    from diana.application.ports import DeliveryResult

    captured: list = []

    class CaptureBehavior:
        async def deliver(self, texts, ctx, turn_id, **kwargs):
            captured.append(ctx)
            return DeliveryResult(success=True, cancelled=False)

        async def cancel_pending(self, chat_id, reason):
            return 0

    g = _admin_graph(behavior_override=CaptureBehavior())
    sandbox = SandboxService(profiles=MINIMAL_SIX)
    sandbox.activate(42, "intenso")
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="send me")
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, chat_id=42), decision, turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is True
    assert len(captured) == 1
    # CLARIFY: sandbox must not force fake — equals configured delivery_mode
    assert captured[0].mode == "supervised"


@pytest.mark.asyncio
async def test_sandbox_admin_respects_fake_delivery_mode() -> None:
    """Sandbox active + AdminService delivery_mode=fake_delivery still yields fake (D6)."""
    from diana.application.sandbox import SandboxService
    from diana.application.ports import DeliveryResult

    MINIMAL_SIX = {
        "nuevo": {"label": "Usuario nuevo", "description": "", "facts": {}, "notes": []},
        "cercano": {
            "label": "VIP cercano",
            "description": "",
            "facts": {"name": "Mateo", "personality": "confiado"},
            "notes": [{"date": "2026-05-10", "text": "Le gusta el trato cercano"}],
        },
        "distante": {
            "label": "VIP reservado",
            "description": "",
            "facts": {"personality": "formal"},
            "notes": [],
        },
        "intenso": {
            "label": "VIP emocional",
            "description": "",
            "facts": {"relationship": "separado hace poco"},
            "notes": [],
        },
        "vip_largo": {
            "label": "VIP largo",
            "description": "",
            "facts": {"name": "Sofía"},
            "notes": [],
        },
        "inyeccion_previa": {
            "label": "Fixture adversarial",
            "description": "",
            "facts": {"name": "TestUser"},
            "notes": [],
        },
    }

    captured: list = []

    class CaptureBehavior:
        async def deliver(self, texts, ctx, turn_id, **kwargs):
            captured.append(ctx)
            return DeliveryResult(success=True, cancelled=False)

        async def cancel_pending(self, chat_id, reason):
            return 0

    g = _admin_graph(
        behavior_override=CaptureBehavior(),
        delivery_mode="fake_delivery",
    )
    sandbox = SandboxService(profiles=MINIMAL_SIX)
    sandbox.activate(42, "intenso")
    g["admin"]._sandbox = sandbox  # noqa: SLF001
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="send me")
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, chat_id=42), decision, turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    result = await g["admin"].handle_approve(turn.id, actor_id=OWNER_ID)
    assert result is not None
    assert result.success is True
    assert len(captured) == 1
    assert captured[0].mode == "fake_delivery"


# --- Evo-Agente Fase 5: owner correction → trust-budget decrement (A2) --------


class _FakeTrustBudgetAdmin:
    """TrustBudget double recording record_correction calls."""

    def __init__(self, *, raise_on_correction: bool = False) -> None:
        self.correction_calls: list = []
        self.correction_severities: list[str] = []
        self._raise = raise_on_correction

    async def record_correction(self, turn_id, *, severity: str = "moderate"):
        if self._raise:
            raise RuntimeError("trust db down")
        self.correction_calls.append(turn_id)
        self.correction_severities.append(severity)


@pytest.mark.asyncio
async def test_handle_correct_decrements_trust_budget() -> None:
    """Fase 5 (A2, S6): wired trust service → record_correction(turn_id) once
    the staging correction actually persisted; the corrected delivery proceeds."""
    trust = _FakeTrustBudgetAdmin()
    staging, staging_repo = _real_staging()
    history = InMemoryMessageHistoryWriter()
    await history.append(42, role="vip", text="vip trigger text", telegram_message_id=7)
    g = _admin_graph(staging=staging, history=history, trust_budget=trust)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=7),
        _decision(draft="original draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    result = await g["admin"].handle_correct(
        turn.id, "corrected final", actor_id=OWNER_ID
    )

    assert result is not None and result.success
    assert trust.correction_calls == [turn.id]
    staging_repo.insert.assert_awaited_once()
    assert g["actuator"].send_count() == 1


@pytest.mark.asyncio
async def test_handle_correct_threads_severity_to_record_correction() -> None:
    """SPEC-EA-07 (camino A): handle_correct(severity="major") → the wired
    trust service receives record_correction(turn_id, severity="major")."""
    trust = _FakeTrustBudgetAdmin()
    staging, _ = _real_staging()
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(staging=staging, history=history, trust_budget=trust)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=7),
        _decision(draft="original draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    result = await g["admin"].handle_correct(
        turn.id, "corrected final", actor_id=OWNER_ID, severity="major"
    )

    assert result is not None and result.success
    assert trust.correction_calls == [turn.id]
    assert trust.correction_severities == ["major"]


@pytest.mark.asyncio
async def test_handle_correct_no_trust_when_unwired() -> None:
    """Flag OFF (trust_budget None) → nothing to call, flow normal."""
    g = _admin_graph(trust_budget=None)
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    result = await g["admin"].handle_correct(
        turn.id, "fixed text", actor_id=OWNER_ID
    )

    assert result is not None and result.success
    assert g["actuator"].calls[-1]["text"] == "fixed text"


@pytest.mark.asyncio
async def test_handle_correct_no_decrement_when_staging_failed() -> None:
    """S6: a swallowed staging save failure → the correction never persisted →
    record_correction is NOT fired (no trust penalty for a non-landed
    correction); the corrected delivery still proceeds."""
    trust = _FakeTrustBudgetAdmin()
    staging, _ = _real_staging(
        insert_side_effect=RuntimeError("staging db down")
    )
    history = InMemoryMessageHistoryWriter()
    g = _admin_graph(staging=staging, history=history, trust_budget=trust)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, telegram_message_id=7),
        _decision(draft="draft"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    result = await g["admin"].handle_correct(
        turn.id, "fixed text", actor_id=OWNER_ID
    )

    assert result is not None and result.success
    assert trust.correction_calls == []
    assert g["actuator"].calls[-1]["text"] == "fixed text"


@pytest.mark.asyncio
async def test_handle_correct_trust_failure_still_delivers() -> None:
    """A trust failure must never break the correction/delivery path."""
    trust = _FakeTrustBudgetAdmin(raise_on_correction=True)
    g = _admin_graph(trust_budget=trust)
    turn = await g["coordinator"].begin_turn(chat_id=42)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="draft"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    result = await g["admin"].handle_correct(
        turn.id, "fixed text", actor_id=OWNER_ID
    )

    assert result is not None and result.success
    assert g["actuator"].calls[-1]["text"] == "fixed text"


@pytest.mark.asyncio
async def test_send_draft_for_approval_propagates_photo_file_id(admin_graph: dict) -> None:
    """Image vision: the turn's photo file_id reaches the approval + owner DM."""
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(draft="draft text")
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, photo_file_id="big"), decision, turn.id
    )
    assert len(g["notifier"].drafts) == 1
    assert g["notifier"].drafts[0].photo_file_id == "big"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.photo_file_id == "big"


def test_eval_summary_no_aplica_when_doctrine_not_relevant() -> None:
    decision = _decision(evaluation=_eval_dims(doctrine=0.50))
    relevant = _resolve_doctrine_relevant(
        decision,
        comprehension={"needs_policy": False},
        retrieved={},
    )
    assert relevant is False
    summary = _eval_summary(decision, doctrine_relevant=relevant)
    assert f"doc={DOCTRINE_NA_LABEL}" in summary
    assert "doc=0.50" not in summary


def test_eval_summary_missing_rule_shows_low_number() -> None:
    decision = _decision(evaluation=_eval_dims(doctrine=0.20))
    relevant = _resolve_doctrine_relevant(
        decision,
        comprehension={"needs_policy": True},
        retrieved={},
    )
    assert relevant is True
    summary = _eval_summary(decision, doctrine_relevant=relevant)
    assert "doc=0.20" in summary
    assert DOCTRINE_NA_LABEL not in summary


def test_eval_summary_policy_present_shows_number() -> None:
    decision = _decision(evaluation=_eval_dims(doctrine=0.85))
    relevant = _resolve_doctrine_relevant(
        decision,
        comprehension={"needs_policy": False},
        retrieved={"knowledge.policy": ["Trigger: x | Rule: y"]},
    )
    assert relevant is True
    summary = _eval_summary(decision, doctrine_relevant=relevant)
    assert "doc=0.85" in summary
    assert DOCTRINE_NA_LABEL not in summary


def test_eval_summary_missing_inputs_does_not_infer_na() -> None:
    decision = _decision(evaluation=_eval_dims(doctrine=0.50))
    relevant = _resolve_doctrine_relevant(decision)
    assert relevant is True
    summary = _eval_summary(decision, doctrine_relevant=relevant)
    assert "doc=0.50" in summary
    assert DOCTRINE_NA_LABEL not in summary


def test_eval_summary_consult_doctrine_without_kwargs_shows_number() -> None:
    decision = _decision(
        action="consult_doctrine",
        evaluation=_eval_dims(doctrine=0.20),
    )
    relevant = _resolve_doctrine_relevant(decision)
    assert relevant is True
    summary = _eval_summary(decision, doctrine_relevant=relevant)
    assert "doc=0.20" in summary
    assert DOCTRINE_NA_LABEL not in summary


@pytest.mark.asyncio
async def test_send_draft_persists_doctrine_relevant_false(
    admin_graph: dict,
) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    decision = _decision(evaluation=_eval_dims(doctrine=0.50))
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        decision,
        turn.id,
        comprehension={"needs_policy": False},
        retrieved={},
    )
    payload = g["notifier"].drafts[0]
    assert f"doc={DOCTRINE_NA_LABEL}" in (payload.evaluation_summary or "")
    assert "doc=0.50" not in (payload.evaluation_summary or "")
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.evaluation.get(DOCTRINE_RELEVANT_KEY) is False


@pytest.mark.asyncio
async def test_send_draft_for_approval_notifies_persists_relevant_fallback(
    admin_graph: dict,
) -> None:
    g = admin_graph
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(), turn.id
    )
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.evaluation.get(DOCTRINE_RELEVANT_KEY) is True


class _StubReadiness:
    """AutonomyReadinessService stand-in for the draft DM snapshot."""

    def __init__(self, snapshot: object) -> None:
        self.snapshot = snapshot
        self.calls = 0

    async def readiness_snapshot(self, vip_id) -> object:
        self.calls += 1
        if isinstance(self.snapshot, Exception):
            raise self.snapshot
        return self.snapshot


@pytest.mark.asyncio
async def test_draft_snapshot_stored_when_readiness_provider_wired() -> None:
    """Feature ON: send_draft_for_approval embeds the Autonomía snapshot."""
    vip = uuid4()
    snap = {
        "v": 1,
        "mins": {"safety_min": 0.9, "doctrine_min": 0.8, "naturalness_min": 0.7},
        "has_history": False,
    }
    stub = _StubReadiness(snap)
    g = _admin_graph(autonomy_readiness=stub)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=vip), _decision(draft="hola"), turn.id
    )
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.evaluation is not None and appr.evaluation.get(AUTONOMY_KEY) == snap
    draft = g["notifier"].drafts[0]
    assert draft.evaluation is not None and draft.evaluation.get(AUTONOMY_KEY) == snap
    # The first draft version also snapshots its own dimension floats.
    items = draft.evaluation["_draft_versions"]["items"]
    assert items[0]["evaluation"]["safety"] == 0.95


@pytest.mark.asyncio
async def test_draft_snapshot_absent_without_provider() -> None:
    """Feature OFF (no provider): no snapshot, no Autonomía section stored."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=uuid4()), _decision(draft="hola"), turn.id
    )
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None
    assert appr.evaluation is not None and AUTONOMY_KEY not in appr.evaluation


@pytest.mark.asyncio
async def test_draft_snapshot_provider_error_does_not_break_flow() -> None:
    stub = _StubReadiness(RuntimeError("db down"))
    g = _admin_graph(autonomy_readiness=stub)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id, vip_id=uuid4()), _decision(draft="hola"), turn.id
    )
    assert stub.calls == 1
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "waiting"
    assert appr.evaluation is not None and AUTONOMY_KEY not in appr.evaluation
    assert len(g["notifier"].drafts) == 1


# ---------------------------------------------------------------------------
# Cierre silencioso desde la cola (AGENTS §4.26) — botón de la dueña
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_closing_turn_offers_the_close_button() -> None:
    """El borrador del candado ofrece cerrar sin responder con el carril vivo."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    assert g["notifier"].drafts[0].show_close_without_reply is True


@pytest.mark.asyncio
async def test_every_draft_offers_the_close_button() -> None:
    """2026-12-09: la dueña puede cerrar CUALQUIER borrador (solo reacción)."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="hola", reason="ok_for_human_review"), turn.id
    )
    assert g["notifier"].drafts[0].show_close_without_reply is True


@pytest.mark.asyncio
async def test_flag_off_hides_and_refuses_the_close_button() -> None:
    """Kill-switch: sin el carril de cierre no hay opción ni acción."""
    g = _admin_graph(feature_silent_close_enabled=False)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    assert g["notifier"].drafts[0].show_close_without_reply is False
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is False
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "pending_approval"


@pytest.mark.asyncio
async def test_close_without_reply_works_on_a_normal_draft() -> None:
    """Cualquier borrador se puede cerrar: sin envío, sin historial, con reacción."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="hola", reason="ok_for_human_review"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "closed_no_reply"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "cancelled"
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_closing_a_normal_draft_neutralizes_its_pending_signal() -> None:
    """La señal C3 pendiente no debe puntuar el siguiente mensaje del VIP."""

    class _Outcome:
        def __init__(self) -> None:
            self.discarded: list[UUID] = []

        async def discard_pending_signal(self, turn_id: UUID) -> None:
            self.discarded.append(turn_id)

    outcome = _Outcome()
    g = _admin_graph(outcome=outcome)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id), _decision(draft="hola", reason="ok_for_human_review"), turn.id
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    assert outcome.discarded == [turn.id]


@pytest.mark.asyncio
async def test_close_without_reply_cancels_approval_and_closes_turn() -> None:
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == TurnStatus.CLOSED_NO_REPLY.value
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "cancelled"
    # Nada sale al VIP y nada se escribe en su nombre.
    assert g["actuator"].send_count() == 0
    assert g["notifier"].infos == []


class _RecordingReaction:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    async def react(self, chat_id: int, message_id: int) -> None:
        self.calls.append((chat_id, message_id))


@pytest.mark.asyncio
async def test_close_without_reply_leaves_a_reaction() -> None:
    """2026-12-05: el cierre manual de la dueña también reacciona al mensaje."""
    sender = _RecordingReaction()
    g = _admin_graph(reaction_sender=sender)
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    # 2026-12-13: el cierre manual marca leído ANTES de reaccionar.
    assert g["actuator"].read_count() == 1
    assert g["actuator"].calls[0]["op"] == "read_business_message"
    assert g["actuator"].calls[0]["message_id"] == 7
    assert sender.calls == [(42, 7)]
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_close_without_reply_marks_read_even_without_a_reaction_sender() -> None:
    """El leído no depende de la reacción: sin sesión de reacción también se marca."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    assert g["actuator"].read_count() == 1
    assert g["actuator"].send_count() == 0


@pytest.mark.asyncio
async def test_close_without_reply_still_closes_when_read_is_refused() -> None:
    """El cierre de la dueña es definitivo: si Telegram rechaza el leído, igual cierra."""

    class _ReadRefusingActuator(FakeTelegramActuator):
        async def read_business_message(
            self, chat_id, message_id, *, business_connection_id
        ):
            raise RuntimeError("telegram down")

    sender = _RecordingReaction()
    g = _admin_graph(
        reaction_sender=sender, actuator=_ReadRefusingActuator()
    )
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "closed_no_reply"
    # Sin leído no se reacciona: una reacción sin "visto" es el estado que se corrige.
    assert sender.calls == []


@pytest.mark.asyncio
async def test_close_without_reply_requires_owner() -> None:
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    with pytest.raises(OwnerAuthError):
        await g["admin"].handle_close_without_reply(turn.id, actor_id=OTHER_USER)


@pytest.mark.asyncio
async def test_close_without_reply_is_noop_on_terminal_turn() -> None:
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["coordinator"].transition(turn.id, TurnStatus.CLOSED_NO_REPLY)
    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)
    assert closed is False


class _HoldGrayZone:
    """Gray-zone double: one hold row, records what the close did to it."""

    def __init__(self, *, status: str = "awaiting_send") -> None:
        self.row = SimpleNamespace(id=uuid4(), status=status)
        self.closed: list[tuple[UUID, bool]] = []
        self.discarded: list[UUID] = []

    async def get_hold_query_by_turn_id(self, turn_id):
        return self.row

    async def get_awaiting_send_by_turn_id(self, turn_id):
        return self.row if self.row.status == "awaiting_send" else None

    async def close_awaiting_send(self, query_id, *, unfreeze: bool = False):
        self.closed.append((query_id, unfreeze))
        return self.row

    async def discard_and_close(self, query_id):
        self.discarded.append(query_id)
        return self.row


@pytest.mark.asyncio
async def test_close_without_reply_releases_the_gray_zone_hold() -> None:
    """§4.5/§4.26: cerrar ES un discard — cierra la consulta y descongela.

    El borrador del regen doctrinal vive en ``pending_approval`` con la query en
    ``awaiting_send`` y el VIP congelado. Si el cierre no libera el hold, el VIP
    queda congelado para siempre y los turnos siguientes se degradan.
    """
    g = _admin_graph()
    gray = _HoldGrayZone()
    g["admin"].set_gray_zone(gray)  # type: ignore[arg-type]
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is True
    assert gray.closed == [(gray.row.id, True)]


@pytest.mark.asyncio
async def test_close_without_reply_cleans_a_residual_hold_on_a_terminal_turn() -> None:
    """Un turno ya terminal con hold residual no deja al VIP congelado."""
    g = _admin_graph()
    gray = _HoldGrayZone(status="open")
    g["admin"].set_gray_zone(gray)  # type: ignore[arg-type]
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["coordinator"].transition(turn.id, TurnStatus.CLOSED_NO_REPLY)

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is False
    assert gray.discarded == [gray.row.id]


@pytest.mark.asyncio
async def test_close_without_reply_refuses_a_claimed_delivery() -> None:
    """Entrega en vuelo: la aprobación está en ``claimed`` y no se cierra."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(turn.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        turn.id,
    )
    await g["coordinator"].transition(turn.id, "pending_approval")
    await g["approvals"].mark_status(turn.id, "claimed")

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is False
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status == "pending_approval"
    appr = await g["approvals"].get_by_turn(turn.id)
    assert appr is not None and appr.status == "claimed"


@pytest.mark.asyncio
async def test_close_without_reply_refuses_a_turn_that_is_not_waiting() -> None:
    """Sin aprobación en ``waiting`` no hay nada que cerrar."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["coordinator"].transition(turn.id, TurnStatus.ESCALATED)

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is False


@pytest.mark.asyncio
async def test_close_without_reply_refuses_a_status_without_approval() -> None:
    """§4.26: sólo un turno ``pending_approval`` se cierra."""
    g = _admin_graph()
    turn = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)

    closed = await g["admin"].handle_close_without_reply(turn.id, actor_id=OWNER_ID)

    assert closed is False
    stored = await g["turns"].get(turn.id)
    assert stored is not None and stored.status != TurnStatus.CLOSED_NO_REPLY.value


@pytest.mark.asyncio
async def test_the_draft_records_whether_the_shadow_hooks_were_skipped() -> None:
    """§4.26: la marca es durable y no se deriva de la comprensión del turno.

    "🔄 Regenerar" re-ejecuta el Analista y recomputa ``closing_without_reply``;
    la marca, en cambio, queda escrita cuando se crea el borrador.
    """
    from diana.application.draft_variants import CLOSING_HOOKS_SKIPPED_KEY

    g = _admin_graph()
    closing = await g["coordinator"].begin_turn(chat_id=42, trigger_message_id=7)
    await g["admin"].send_draft_for_approval(
        _incoming(closing.id),
        _decision(draft="que descanses", reason="cierre_sin_respuesta"),
        closing.id,
    )
    normal = await g["coordinator"].begin_turn(chat_id=43, trigger_message_id=8)
    await g["admin"].send_draft_for_approval(
        _incoming(normal.id, chat_id=43),
        _decision(draft="hola", reason="ok_for_human_review"),
        normal.id,
    )

    closing_appr = await g["approvals"].get_by_turn(closing.id)
    normal_appr = await g["approvals"].get_by_turn(normal.id)
    assert closing_appr is not None and closing_appr.evaluation is not None
    assert closing_appr.evaluation[CLOSING_HOOKS_SKIPPED_KEY] is True
    assert normal_appr is not None and normal_appr.evaluation is not None
    assert normal_appr.evaluation[CLOSING_HOOKS_SKIPPED_KEY] is False
