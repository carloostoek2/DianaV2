"""Turn lifecycle owner: concurrency guard for one non-terminal turn per chat.

Single question (Anexo G.1): given (chat_id, autor, event), create a new turn
or affect existing non-terminal turns? Never reasons on message text, never
calls an LLM, never produces draft text or cognitive Decision actions.

English runtime tokens ↔ Anexo G (Spanish):
  autor="vip" | "owner"          ↔ autor: "vip" | "dueña"
  action="create"                ↔ accion: "crear"
  action="replace"               ↔ accion: "reemplazar"
  action="discard_owner_message" ↔ accion: "descartar_mensaje_dueña"
  CoordinateResult               ↔ CoordinatorOutput
  coordinate / coordinate_unlocked ↔ G.2 entry under G.4 lock
  ChatLockTimeoutError           ↔ G.5 lock failure (F1: raise, no enqueue)

F1 residuals (out of scope here):
  - Multi-process G.4: Postgres SELECT … FOR UPDATE / advisory lock across workers
  - G.5 durable message requeue/outbox after lock timeout exhausts retries
"""

from __future__ import annotations

import asyncio
import logging
import time as _time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from collections.abc import Sequence
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from diana.application.observability import log_swallowed
from diana.application.ports import (
    ApprovalRecord,
    BehaviorCanceller,
    GrayZoneServicePort,
    PendingApprovalStore,
    RuntimeTimerStore,
    TurnRecord,
    TurnStore,
)
from diana.cognitive.exceptions import TurnSupersededError
from diana.cognitive.models import TERMINAL_TURN_STATUSES, TurnStatus, parse_turn_status

logger = logging.getLogger("diana.application")

Autor = Literal["vip", "owner"]
CoordinateAction = Literal["create", "replace", "discard_owner_message"]

LOCK_ACQUIRE_TIMEOUT_S = 5.0
LOCK_ACQUIRE_RETRIES = 2
_LOCK_BACKOFF_BASE_S = 0.05


class RecontactLifecycle(Protocol):
    """Cancel + re-seed recontact schedule on VIP activity (BR-07 / R3)."""

    async def cancel_recontact(self, vip_id: UUID) -> bool: ...

    async def schedule_recontact(self, vip_id: UUID) -> object | None: ...


# Backward-compatible alias (cancel-only callers still type-check loosely).
RecontactCanceller = RecontactLifecycle


class ApprovalUiInvalidator(Protocol):
    """Best-effort owner DM cleanup when waiting approvals are cancelled."""

    async def on_approvals_cancelled(
        self,
        records: Sequence[ApprovalRecord],
        *,
        reason: str,
    ) -> None: ...


class ChatLockTimeoutError(TimeoutError):
    """Raised when per-chat lock cannot be acquired (G.5 F1 loud fail)."""


@dataclass(frozen=True, slots=True)
class CoordinateResult:
    """G.2 output: English action + optional turn id for create/replace."""

    action: CoordinateAction
    turn_id: UUID | None


class ChatLockProvider:
    """Per-chat asyncio locks — process-local, single-instance only.

    Multi-process G.4 (Postgres advisory / SELECT FOR UPDATE) remains residual;
    see docs/OPS_SINGLE_INSTANCE.md.
    """

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}
        self._guard = asyncio.Lock()

    async def lock_for(self, chat_id: int) -> asyncio.Lock:
        async with self._guard:
            if chat_id not in self._locks:
                self._locks[chat_id] = asyncio.Lock()
            return self._locks[chat_id]


class TurnCoordinator:
    """Owns turn entry (G.3) and durable status transitions including Director sink."""

    def __init__(
        self,
        turns: TurnStore,
        approvals: PendingApprovalStore,
        behavior: BehaviorCanceller,
        *,
        locks: ChatLockProvider | None = None,
        lock_acquire_timeout_s: float = LOCK_ACQUIRE_TIMEOUT_S,
        lock_acquire_retries: int = LOCK_ACQUIRE_RETRIES,
        recontact: RecontactLifecycle | None = None,
        feature_recontact_enabled: bool = False,
        approval_ui: ApprovalUiInvalidator | None = None,
        runtime_timers: RuntimeTimerStore | None = None,
        gray_zone: GrayZoneServicePort | None = None,
        sandbox: Any | None = None,
    ) -> None:
        self._turns = turns
        # Migration 037: duck-typed SandboxService (``is_active(chat_id)``).
        # The value is frozen on the TurnRecord at creation (turn.is_sandbox).
        self._sandbox = sandbox
        self._approvals = approvals
        self._behavior = behavior
        self._locks = locks or ChatLockProvider()
        self._lock_acquire_timeout_s = lock_acquire_timeout_s
        self._lock_acquire_retries = lock_acquire_retries
        self._recontact = recontact
        self._feature_recontact_enabled = feature_recontact_enabled
        self._approval_ui = approval_ui
        self._runtime_timers = runtime_timers
        self._gray_zone = gray_zone
        self._owner_interventions: dict[int, float] = {}
        self._turn_chat_ids: dict[UUID, int] = {}
        # Per-chat VIP inbound epoch: newer message aborts older in-flight work.
        self._vip_epochs: dict[int, int] = {}
        self._turn_vip_epochs: dict[UUID, int] = {}
        # Latest minted turn id per chat (terminal or not) for real abort ids.
        self._last_turn_by_chat: dict[int, UUID] = {}

    def _is_sandbox(self, chat_id: int) -> bool:
        if self._sandbox is None:
            return False
        try:
            return bool(self._sandbox.is_active(chat_id))
        except Exception:
            logger.exception("sandbox_is_active_failed", extra={"chat_id": chat_id})
            return False

    @asynccontextmanager
    async def chat_scope(self, chat_id: int) -> AsyncIterator[None]:
        """Hold the per-chat lock; G.5 F1 timeout + bounded retry then raise."""
        lock = await self._locks.lock_for(chat_id)
        attempts = self._lock_acquire_retries + 1
        acquired = False
        last_exc: BaseException | None = None
        for attempt in range(attempts):
            try:
                await asyncio.wait_for(
                    lock.acquire(),
                    timeout=self._lock_acquire_timeout_s,
                )
                acquired = True
                break
            except TimeoutError as exc:
                last_exc = exc
                if attempt + 1 < attempts:
                    await asyncio.sleep(_LOCK_BACKOFF_BASE_S * (attempt + 1))
        if not acquired:
            logger.error(
                "chat_lock_timeout",
                extra={
                    "chat_id": chat_id,
                    "timeout_s": self._lock_acquire_timeout_s,
                    "retries": self._lock_acquire_retries,
                },
            )
            raise ChatLockTimeoutError(
                f"chat lock acquire timed out for chat_id={chat_id}"
            ) from last_exc
        try:
            yield
        finally:
            lock.release()

    def mark_owner_intervened(self, chat_id: int) -> None:
        """Record that the owner wrote in a VIP chat (no lock needed).

        Called by OwnerDetectionMiddleware before attempting coordinate()
        so the flag is set even when the chat lock is held by the pipeline.
        """
        self._owner_interventions[chat_id] = _time.monotonic()

    def is_owner_intervened(
        self, chat_id: int, since: float | None = None
    ) -> bool:
        """Check whether the owner wrote in *chat_id* during the current turn."""
        ts = self._owner_interventions.get(chat_id)
        if ts is None:
            return False
        if since is not None and ts < since:
            return False
        return True

    def clear_owner_intervention(self, chat_id: int) -> None:
        self._owner_interventions.pop(chat_id, None)

    def bump_vip_epoch(self, chat_id: int) -> int:
        """Advance VIP inbound generation for *chat_id*; return new epoch token."""
        n = self._vip_epochs.get(chat_id, 0) + 1
        self._vip_epochs[chat_id] = n
        return n

    def current_vip_epoch(self, chat_id: int) -> int:
        return self._vip_epochs.get(chat_id, 0)

    def bind_turn_vip_epoch(self, turn_id: UUID, chat_id: int, epoch: int) -> None:
        """Associate a live turn with the VIP epoch that minted it."""
        self._turn_chat_ids[turn_id] = chat_id
        self._turn_vip_epochs[turn_id] = epoch

    def restore_vip_epoch(self, chat_id: int, epoch: int) -> None:
        """Raise in-memory epoch floor after restart (pre_delay resume).

        Never lowers a chat that already advanced via missed updates.
        """
        cur = self._vip_epochs.get(chat_id, 0)
        if epoch > cur:
            self._vip_epochs[chat_id] = epoch

    def is_vip_epoch_current(self, chat_id: int, epoch: int) -> bool:
        return self._vip_epochs.get(chat_id, 0) == epoch

    async def coordinate(
        self,
        chat_id: int,
        autor: Autor,
        *,
        trigger_message_id: int | None = None,
        vip_id: UUID | None = None,
        turn_id: UUID | None = None,
        channel_type: str = "vip",
    ) -> CoordinateResult:
        """G.2 entry: decide create | replace | discard_owner_message under lock."""
        async with self.chat_scope(chat_id):
            return await self.coordinate_unlocked(
                chat_id,
                autor,
                trigger_message_id=trigger_message_id,
                vip_id=vip_id,
                turn_id=turn_id,
                channel_type=channel_type,
            )

    async def coordinate_unlocked(
        self,
        chat_id: int,
        autor: Autor,
        *,
        trigger_message_id: int | None = None,
        vip_id: UUID | None = None,
        turn_id: UUID | None = None,
        channel_type: str = "vip",
    ) -> CoordinateResult:
        """G.3 matrix; caller MUST already hold ``chat_scope(chat_id)``."""
        if autor not in ("vip", "owner"):
            raise ValueError(f"invalid autor: {autor!r}")

        if autor == "owner":
            prior = await self._supersede_nonterminal(
                chat_id,
                superseded_by=None,
                cancel_reason="owner_message",
            )
            # Never clear owner intervention here. VIP mint / post-delay defense
            # observe the flag with since=before_inbound then clear. Clearing on
            # supersede would hide owner from a concurrent VIP2 still in pre-mint.
            result = CoordinateResult(action="discard_owner_message", turn_id=None)
            logger.info(
                "coordinate_result",
                extra={
                    "chat_id": chat_id,
                    "autor": autor,
                    "action": result.action,
                    "prior_count": len(prior),
                    "trigger_message_id": trigger_message_id,
                },
            )
            return result

        # VIP path: BR-07 cancel pending recontact, then re-seed inactivity window.
        if (
            self._feature_recontact_enabled
            and self._recontact is not None
            and vip_id is not None
        ):
            try:
                cancelled = await self._recontact.cancel_recontact(vip_id)
                if cancelled:
                    logger.info(
                        "recontact_cancelled_on_vip_message",
                        extra={"vip_id": str(vip_id), "chat_id": chat_id},
                    )
            except Exception:
                log_swallowed(
                    logger,
                    "recontact_cancel_on_vip_message_failed",
                    vip_id=str(vip_id),
                    chat_id=chat_id,
                )
            try:
                scheduled = await self._recontact.schedule_recontact(vip_id)
                if scheduled is not None:
                    logger.info(
                        "recontact_scheduled_on_vip_message",
                        extra={"vip_id": str(vip_id), "chat_id": chat_id},
                    )
            except Exception:
                log_swallowed(
                    logger,
                    "recontact_schedule_on_vip_message_failed",
                    vip_id=str(vip_id),
                    chat_id=chat_id,
                )

        # VIP path: create or replace.
        new_id = turn_id or uuid4()
        prior = await self._turns.list_non_terminal(chat_id)
        action: CoordinateAction = "replace" if prior else "create"
        if prior:
            await self._supersede_nonterminal(
                chat_id,
                superseded_by=new_id,
                cancel_reason="new_message",
            )

        record = TurnRecord(
            id=new_id,
            chat_id=chat_id,
            status=TurnStatus.WAITING_DELAY.value,
            vip_id=vip_id,
            trigger_message_id=trigger_message_id,
            channel_type=channel_type,
            is_sandbox=self._is_sandbox(chat_id),
        )
        created = await self._turns.create(record)
        self._last_turn_by_chat[chat_id] = created.id
        logger.info(
            "coordinate_result",
            extra={
                "chat_id": chat_id,
                "autor": autor,
                "action": action,
                "turn_id": str(created.id),
                "prior_count": len(prior),
            },
        )
        logger.info(
            "turn_begun",
            extra={"turn_id": str(created.id), "chat_id": chat_id},
        )
        return CoordinateResult(action=action, turn_id=created.id)

    async def reset_chat_session(
        self, chat_id: int, *, reason: str = "sandbox_reset"
    ) -> int:
        """Supersede non-terminal turns for chat; cancel delivery/approvals.

        Does not deactivate sandbox sessions (application concern).
        Returns the count of superseded turns.
        """
        async with self.chat_scope(chat_id):
            prior = await self._supersede_nonterminal(
                chat_id, superseded_by=None, cancel_reason=reason
            )
            return len(prior)

    async def list_non_terminal(self, chat_id: int) -> list[TurnRecord]:
        """Return non-terminal turns for chat (caller may hold chat_scope)."""
        return await self._turns.list_non_terminal(chat_id)

    def last_turn_id(self, chat_id: int) -> UUID | None:
        """Most recently minted turn for chat, if any (may be terminal)."""
        return self._last_turn_by_chat.get(chat_id)

    async def supersede_chat(
        self,
        chat_id: int,
        *,
        reason: str,
        superseded_by: UUID | None = None,
    ) -> list[TurnRecord]:
        """Cascade-supersede all non-terminal turns for chat.

        Marks turns ``superseded``, cancels pending deliveries and waiting
        approvals. Caller MUST already hold ``chat_scope(chat_id)``.
        """
        return await self._supersede_nonterminal(
            chat_id,
            superseded_by=superseded_by,
            cancel_reason=reason,
        )

    async def _supersede_nonterminal(
        self,
        chat_id: int,
        *,
        superseded_by: UUID | None,
        cancel_reason: str,
    ) -> list[TurnRecord]:
        """Mark all live turns superseded and cascade cancel delivery/approvals."""
        prior = await self._turns.list_non_terminal(chat_id)
        for old in prior:
            await self._turns.transition(
                old.id,
                TurnStatus.SUPERSEDED.value,
                superseded_by=superseded_by,
            )
            logger.info(
                "turn_superseded",
                extra={
                    "turn_id": str(old.id),
                    "chat_id": chat_id,
                    "superseded_by": str(superseded_by) if superseded_by else None,
                    "reason": cancel_reason,
                },
            )
        if prior:
            await self._behavior.cancel_pending(chat_id, cancel_reason)
            # Complete durable pre_delay / delivery timers for superseded turns.
            if self._runtime_timers is not None:
                for old in prior:
                    try:
                        await self._runtime_timers.complete_for_turn(old.id)
                    except Exception:
                        log_swallowed(
                            logger,
                            "runtime_timer_complete_for_turn_failed",
                            chat_id=chat_id,
                            turn_id=str(old.id),
                        )
            # Snapshot open approvals (incl. owner_message_id) before cancel.
            open_for_chat: list[ApprovalRecord] = []
            try:
                open_for_chat = [
                    r
                    for r in await self._approvals.list_open()
                    if r.chat_id == chat_id
                ]
            except Exception:
                log_swallowed(
                    logger,
                    "list_open_approvals_before_cancel_failed",
                    chat_id=chat_id,
                )
            cancelled = await self._approvals.cancel_waiting_for_chat(chat_id)
            if self._approval_ui is not None and open_for_chat:
                try:
                    await self._approval_ui.on_approvals_cancelled(
                        open_for_chat, reason=cancel_reason
                    )
                except Exception:
                    log_swallowed(
                        logger,
                        "approval_ui_void_failed",
                        chat_id=chat_id,
                        reason=cancel_reason,
                    )
            logger.info(
                "supersede_cascade",
                extra={
                    "chat_id": chat_id,
                    "approvals_cancelled": cancelled,
                    "prior_count": len(prior),
                    "reason": cancel_reason,
                },
            )
            # Doctrine hold cleanup: a superseded turn must not leave an open
            # gray_zone_query (zombie keyboard + 24h VIP freeze). Keyed by
            # turn_id, never chat_id (F20 atencion keys queries by chat). Runs
            # after the approval cascade so the VIP stays frozen until every
            # pending approval is cancelled. Best-effort: a cleanup failure must
            # never break the supersede itself.
            if self._gray_zone is not None:
                for old in prior:
                    try:
                        query = await self._gray_zone.get_hold_query_by_turn_id(
                            old.id
                        )
                    except Exception:
                        log_swallowed(
                            logger,
                            "supersede_gray_zone_lookup_failed",
                            turn_id=str(old.id),
                            chat_id=chat_id,
                        )
                        continue
                    if query is None:
                        continue
                    try:
                        await self._gray_zone.discard_and_close(query.id)
                    except Exception:
                        log_swallowed(
                            logger,
                            "supersede_gray_zone_discard_failed",
                            turn_id=str(old.id),
                            query_id=str(query.id),
                            chat_id=chat_id,
                        )
        return prior

    async def begin_turn(
        self,
        *,
        chat_id: int,
        trigger_message_id: int | None = None,
        vip_id: UUID | None = None,
        turn_id: UUID | None = None,
        channel_type: str = "vip",
    ) -> TurnRecord:
        """VIP wrapper: coordinate create/replace and return the new TurnRecord."""
        result = await self.coordinate(
            chat_id,
            "vip",
            trigger_message_id=trigger_message_id,
            vip_id=vip_id,
            turn_id=turn_id,
            channel_type=channel_type,
        )
        assert result.turn_id is not None
        record = await self._turns.get(result.turn_id)
        assert record is not None
        self._turn_chat_ids[record.id] = chat_id
        # Public begin_turn clears so non-orchestrator callers (e.g. escalate)
        # do not leave a stuck owner flag. Orchestrator uses unlocked mint path.
        self.clear_owner_intervention(chat_id)
        return record

    async def get_turn(self, turn_id: UUID) -> TurnRecord | None:
        """Load a durable turn row."""
        return await self._turns.get(turn_id)

    async def attended_vip_watermark(
        self, chat_id: int
    ) -> tuple[int | None, datetime | None]:
        """Return ``(max_trigger_message_id, max_created_at)`` of real VIP turns."""
        reader = getattr(self._turns, "attended_vip_watermark", None)
        if not callable(reader):
            return None, None
        return await reader(chat_id)

    async def closed_no_reply_watermark(
        self, chat_id: int, *, channel_type: str = "vip"
    ) -> tuple[int | None, datetime | None]:
        """Return ``(max_trigger_message_id, max_created_at)`` of closed_no_reply turns."""
        reader = getattr(self._turns, "closed_no_reply_watermark", None)
        if not callable(reader):
            return None, None
        return await reader(chat_id, channel_type=channel_type)

    async def begin_turn_unlocked(
        self,
        *,
        chat_id: int,
        trigger_message_id: int | None = None,
        vip_id: UUID | None = None,
        turn_id: UUID | None = None,
        channel_type: str = "vip",
    ) -> TurnRecord:
        """VIP wrapper body; caller must already hold ``chat_scope(chat_id)``.

        Does **not** clear owner intervention — orchestrator mint path checks
        the flag after mint (pre-mint owner race) then clears.
        """
        result = await self.coordinate_unlocked(
            chat_id,
            "vip",
            trigger_message_id=trigger_message_id,
            vip_id=vip_id,
            turn_id=turn_id,
            channel_type=channel_type,
        )
        assert result.turn_id is not None
        record = await self._turns.get(result.turn_id)
        assert record is not None
        self._turn_chat_ids[record.id] = chat_id
        # Intentionally no clear_owner_intervention here.
        return record

    async def transition(
        self,
        turn_id: UUID,
        status: str | TurnStatus,
        **meta: object,
    ) -> TurnRecord:
        """Director status sink + durable transitions.

        Before applying a non-terminal progress status, abort if the owner
        intervened or a newer VIP message advanced the chat epoch — total
        cancel (no approve/send from the stale turn).
        """
        value = status.value if isinstance(status, TurnStatus) else str(status)
        # Terminal writes (failed/superseded/…) skip stale checks so cleanup works.
        if value not in {s.value for s in TERMINAL_TURN_STATUSES}:
            await self._raise_if_turn_cancelled(turn_id)
        superseded_by = meta.get("superseded_by")
        error = meta.get("error")
        return await self._turns.transition(
            turn_id,
            value,
            superseded_by=superseded_by if isinstance(superseded_by, UUID) else None,
            error=error if isinstance(error, str) else None,
        )

    async def mark_failed(
        self, turn_id: UUID, error: str | None = None
    ) -> TurnRecord:
        return await self.transition(turn_id, TurnStatus.FAILED, error=error)

    async def _raise_if_turn_cancelled(self, turn_id: UUID) -> None:
        """Supersede + raise when owner or newer VIP invalidated this turn."""
        chat_id = self._turn_chat_ids.get(turn_id)
        if chat_id is None:
            return
        if self.is_owner_intervened(chat_id):
            await self._supersede_nonterminal(
                chat_id, superseded_by=None, cancel_reason="owner_message"
            )
            raise TurnSupersededError()
        bound = self._turn_vip_epochs.get(turn_id)
        if bound is not None and self._vip_epochs.get(chat_id, 0) != bound:
            await self._supersede_nonterminal(
                chat_id, superseded_by=None, cancel_reason="new_message"
            )
            raise TurnSupersededError()

    async def transition_sink(
        self, turn_id: UUID, status: str | TurnStatus
    ) -> None:
        """TurnStatusSink adapter — same cancel checks as ``transition``."""
        await self.transition(turn_id, status)

    def is_terminal_status(self, status: str) -> bool:
        try:
            return parse_turn_status(status) in TERMINAL_TURN_STATUSES
        except ValueError:
            return False


__all__ = [
    "Autor",
    "ChatLockProvider",
    "ChatLockTimeoutError",
    "CoordinateAction",
    "CoordinateResult",
    "LOCK_ACQUIRE_RETRIES",
    "LOCK_ACQUIRE_TIMEOUT_S",
    "RecontactCanceller",
    "RecontactLifecycle",
    "TurnCoordinator",
]
