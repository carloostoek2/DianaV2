"""I/O ports for the behavior engine (no LLM, no cognitive decision modules).

English ↔ Anexo I (docstring map only):
- mode="supervised"      ↔ modo: "supervisado"
- mode="autonomous"      ↔ modo: "autonomo"
- mode="fake_delivery"   ↔ modo: "fake_delivery"
- DeliveryResult.success ↔ ok
- Pre-send TurnStatusReader ↔ I.4 last-mile supersede abort
- Bounded TransientSendError retries ↔ I.4 / REQ-NFR-04
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from diana.application.ports import DeliveryContext, DeliveryMode, DeliveryResult


class TransientSendError(Exception):
    """Transient channel/API failure eligible for bounded retry (I.4)."""


# Progress stages the owner sees while a supervised delivery is in flight.
# "sending" carries the 1-based segment position + total when a delivery is
# split into multiple messages. "sent" is not reported: the caller maps the
# DeliveryResult itself to the final "Enviado" state.
ProgressKind = Literal["reading", "typing", "sending"]


@dataclass(frozen=True)
class DeliveryProgress:
    """Single live progress event surfaced to the owner during delivery.

    ``index``/``total`` are only set for ``kind == "sending"`` (1-based).
    """

    kind: ProgressKind
    index: int | None = None
    total: int | None = None


DeliveryProgressCallback = Callable[[DeliveryProgress], Awaitable[None]]


@dataclass(frozen=True)
class SilentCloseAck:
    """Visible half of a silent close: read receipt first, then reaction.

    Returned by ``BehaviorEngine.acknowledge_silent_close`` so every path that
    closes a turn without writing (the automatic ``silent_close`` and the
    owner's "🤐 Cerrar sin responder") reports the same two facts instead of
    assembling the sequence on its own — that drift is how the manual close
    ended up reacting without ever marking the message read.
    """

    read: bool
    reacted: bool


@runtime_checkable
class TelegramActuatorPort(Protocol):
    """Telegram I/O for Business messages. Implementations must not decide content."""

    async def read_business_message(
        self,
        chat_id: int,
        message_id: int | None,
        *,
        business_connection_id: str,
    ) -> None: ...

    async def send_chat_action(
        self,
        chat_id: int,
        action: str,
        *,
        business_connection_id: str,
    ) -> None: ...

    async def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        business_connection_id: str,
        parse_mode: str | None = None,
    ) -> int: ...


@runtime_checkable
class TelegramReactionPort(Protocol):
    """Leaves a reaction on an inbound message (Diana's personal account).

    The reaction is the visible half of "I saw it, I am not writing": the
    BehaviorEngine applies it after a silent close, never decides it. The port
    takes no text and no business connection id — it works on the personal
    account, not on the Bot API business surface.
    """

    async def react(self, chat_id: int, message_id: int) -> None: ...


@runtime_checkable
class TelegramContentReadPort(Protocol):
    """Marks a voice/video-note message as listened (Diana's personal account).

    Bot API ``readBusinessMessage`` only marks history read (double checks);
    clearing the unplayed dot requires MTProto ``messages.readMessageContents``.
    Best-effort: the BehaviorEngine never fails delivery when this errors.
    """

    async def mark_listened(self, chat_id: int, message_id: int) -> None: ...


@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...

    async def sleep(self, seconds: float) -> None: ...


@runtime_checkable
class DelayPolicy(Protocol):
    def initial_delay_seconds(self, mode: DeliveryMode = "supervised") -> float: ...

    def typing_duration_seconds(self, text: str) -> float: ...

    def pre_read_delay_seconds(self) -> float: ...

    def post_read_delay_seconds(self) -> float: ...

    def inter_message_gap_seconds(self) -> float: ...


@runtime_checkable
class TurnStatusReader(Protocol):
    """Read current turn status without cognitive imports (I.4 pre-send gate)."""

    async def get_status(self, turn_id: UUID) -> str | None:
        """Return current turn status string, or None if missing."""
        ...


__all__ = [
    "Clock",
    "DelayPolicy",
    "DeliveryContext",
    "DeliveryMode",
    "DeliveryProgress",
    "DeliveryProgressCallback",
    "DeliveryResult",
    "ProgressKind",
    "SilentCloseAck",
    "TelegramActuatorPort",
    "TelegramContentReadPort",
    "TelegramReactionPort",
    "TransientSendError",
    "TurnStatusReader",
]
