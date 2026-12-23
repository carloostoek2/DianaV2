"""FreezeCheckMiddleware — VIP freeze enforcement for message handlers."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject

from diana.application.ports import (
    DoctrineNotification,
    GrayZoneServicePort,
    OwnerNotifierPort,
    VipStore,
)

logger = logging.getLogger("diana.telegram")

_DEFAULT_REMINDER_TTL_S = 1200.0  # 20 min


class FreezeCheckMiddleware(BaseMiddleware):
    """Drop messages from VIPs whose frozen_until > now (silent discard).

    Self-sufficient: looks up VIP by ``event.from_user.id`` via injected
    ``VipStore``. Does NOT depend on AuthMiddleware.
    Registered after ErrorHandler + Dedup + RateLimit + Logging + BC + Owner (index 6).

    Lookup failure is fail-CLOSED: log and drop (do not call handler).
    ``vip_record is None`` still passes through (non-VIP / unknown).

    When a frozen VIP with an open gray zone query sends a message, a
    reminder notification is sent to the owner with doctrine resolution
    buttons. Reminders are debounced per VIP (default 20 min).
    """

    def __init__(
        self,
        vips: VipStore,
        *,
        gray_zone: GrayZoneServicePort | None = None,
        notifier: OwnerNotifierPort | None = None,
        reminder_ttl_s: float = _DEFAULT_REMINDER_TTL_S,
        general_mode_enabled: bool = False,
    ) -> None:
        self._vips = vips
        self._gray_zone = gray_zone
        self._notifier = notifier
        self._reminder_ttl = timedelta(seconds=reminder_ttl_s)
        self._last_reminder: dict[UUID, datetime] = {}
        self._general_mode_enabled = general_mode_enabled
        # F4 (A1): atencion chat freeze debounce, keyed by chat_id.
        self._last_chat_reminder: dict[int, datetime] = {}

    def _prune_reminders(self, now: datetime) -> None:
        """Drop stale debounce timestamps so the dicts stay bounded (F7)."""
        cutoff = now - self._reminder_ttl
        self._last_reminder = {
            k: v for k, v in self._last_reminder.items() if v >= cutoff
        }
        self._last_chat_reminder = {
            k: v for k, v in self._last_chat_reminder.items() if v >= cutoff
        }

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Message):
            return await handler(event, data)

        user_id = getattr(getattr(event, "from_user", None), "id", None)
        if user_id is None:
            return await handler(event, data)

        try:
            vip_record = await self._vips.get_by_telegram_user_id(user_id)
        except Exception:
            logger.exception(
                "freeze_check_lookup_error",
                extra={"telegram_user_id": user_id},
            )
            return None

        if vip_record is None:
            # F4 (A5): atencion chat freeze runs ONLY when general mode is ON.
            # With flag OFF this returns the handler unchanged (byte-identical).
            if self._general_mode_enabled:
                return await self._maybe_atencion_freeze(handler, event, data)
            return await handler(event, data)

        # Cache the record so AuthMiddleware can reuse it.
        data["_vip_record"] = vip_record

        frozen_until = getattr(vip_record, "frozen_until", None)
        if frozen_until is not None:
            # Mirror admin/orchestrator: normalize naive datetimes before compare.
            if frozen_until.tzinfo is None:
                frozen_until = frozen_until.replace(tzinfo=UTC)
            if frozen_until > datetime.now(UTC):
                logger.debug(
                    "freeze_drop",
                    extra={
                        "telegram_user_id": user_id,
                        "frozen_until": frozen_until.isoformat(),
                    },
                )
                await self._maybe_notify_freeze_reminder(event, vip_record)
                return None

        return await handler(event, data)

    async def _maybe_notify_freeze_reminder(
        self, event: Message, vip_record: Any
    ) -> None:
        """Send a doctrine reminder when a frozen VIP with an open gray zone
        query sends a new message. Debounced per VIP; fail-soft so the
        drop path is never affected by notification failures."""
        if self._gray_zone is None or self._notifier is None:
            return
        if getattr(event, "edit_date", None) is not None:
            return  # edits are not new messages — don't re-nag

        vip_id = getattr(vip_record, "id", None)
        if vip_id is None:
            return

        now = datetime.now(UTC)
        self._prune_reminders(now)
        last = self._last_reminder.get(vip_id)
        if last is not None and now - last < self._reminder_ttl:
            return

        try:
            query = await self._gray_zone.get_open_query_by_vip_id(vip_id)
        except Exception:
            logger.exception(
                "freeze_reminder_lookup_error",
                extra={"vip_id": str(vip_id)},
            )
            return

        if query is None:
            return

        chat = getattr(event, "chat", None)
        if chat is None or getattr(chat, "id", None) is None:
            return

        payload = DoctrineNotification(
            turn_id=query.turn_id,
            chat_id=chat.id,
            vip_text=getattr(event, "text", None) or getattr(event, "caption", None) or query.question,
            draft_text=getattr(query, "draft", None),
            evaluation_summary="",
            reason="recordatorio_zona_gris",
            business_connection_id=getattr(event, "business_connection_id", None),
            vip_display_name=getattr(vip_record, "display_name", None),
            # FEATURE_GRAY_ZONE_PROPOSAL_ENABLED: re-send the persisted proposal
            # so the owner can still adopt it from the reminder (dp: callback).
            proposed_rule=getattr(query, "proposed_rule", None),
            proposed_reply=getattr(query, "proposed_reply", None),
            proposal_source=getattr(query, "proposal_source", None),
        )
        try:
            await self._notifier.notify_doctrine(payload)
        except Exception:
            logger.exception(
                "freeze_reminder_failed",
                extra={
                    "vip_id": str(vip_id),
                    "turn_id": str(query.turn_id),
                },
            )
            return

        self._last_reminder[vip_id] = now
        logger.info(
            "freeze_reminder_sent",
            extra={
                "vip_id": str(vip_id),
                "turn_id": str(query.turn_id),
            },
        )

    async def _maybe_atencion_freeze(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: dict[str, Any],
    ) -> Any:
        """Drop atencion-chat messages while a doctrine hold freezes them.

        A1: for non-VIP atencion the freeze is a ``gray_zone_queries`` row in
        status ``open`` or ``awaiting_send`` with a future ``freeze_until``,
        resolved by ``chat_id``. Fail-soft: any lookup/notify failure passes
        the message through; with ``gray_zone is None`` no freeze is possible.
        """
        if self._gray_zone is None:
            return await handler(event, data)

        chat = getattr(event, "chat", None)
        if chat is None or getattr(chat, "id", None) is None:
            return await handler(event, data)
        chat_id = chat.id

        try:
            query = await self._gray_zone.get_open_query_by_chat_id(chat_id)
        except Exception:
            logger.exception(
                "atencion_freeze_lookup_error",
                extra={"chat_id": chat_id},
            )
            return await handler(event, data)

        if query is None:
            return await handler(event, data)

        freeze_until = getattr(query, "freeze_until", None)
        if freeze_until is None:
            return await handler(event, data)
        if freeze_until.tzinfo is None:
            freeze_until = freeze_until.replace(tzinfo=UTC)
        if freeze_until <= datetime.now(UTC):
            return await handler(event, data)

        text = getattr(event, "text", None) or getattr(event, "caption", None) or ""
        if text.lstrip().startswith("/"):
            # Commands (e.g. /start) pass through the atencion freeze; only
            # substantive messages are dropped while a query is open (F11).
            return await handler(event, data)

        await self._maybe_notify_chat_freeze_reminder(event, query, chat_id)
        return None

    async def _maybe_notify_chat_freeze_reminder(
        self, event: Message, query: Any, chat_id: int
    ) -> None:
        """Send a doctrine reminder for an atencion chat with an open query.

        Mirrors the VIP reminder payload/buttons; debounced per chat_id.
        Fail-soft so the drop path never depends on notification success.
        """
        if self._notifier is None:
            return
        if getattr(event, "edit_date", None) is not None:
            return  # edits are not new messages — don't re-nag

        now = datetime.now(UTC)
        self._prune_reminders(now)
        last = self._last_chat_reminder.get(chat_id)
        if last is not None and now - last < self._reminder_ttl:
            return

        from_user = getattr(event, "from_user", None)
        payload = DoctrineNotification(
            turn_id=query.turn_id,
            chat_id=chat_id,
            vip_text=getattr(event, "text", None) or getattr(event, "caption", None) or getattr(query, "question", ""),
            draft_text=getattr(query, "draft", None),
            evaluation_summary="",
            reason="recordatorio_zona_gris",
            business_connection_id=getattr(event, "business_connection_id", None),
            vip_display_name=getattr(from_user, "full_name", None) or None,
        )
        try:
            await self._notifier.notify_doctrine(payload)
        except Exception:
            logger.exception(
                "atencion_freeze_reminder_failed",
                extra={"chat_id": chat_id, "turn_id": str(query.turn_id)},
            )
            return

        self._last_chat_reminder[chat_id] = now
        logger.info(
            "atencion_freeze_reminder_sent",
            extra={"chat_id": chat_id, "turn_id": str(query.turn_id)},
        )


__all__ = ["FreezeCheckMiddleware"]
