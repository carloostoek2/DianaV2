"""AiogramOwnerNotifier — OwnerNotifierPort over private DM."""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from aiogram import Bot

from diana.application.ports import (
    DoctrineNotification,
    DraftNotification,
    EscalationNotification,
    LinkNotification,
)
from diana.application.escalation_labels import (
    localize_doctrine_reason,
    localize_escalation_reason,
)
from diana.application.draft_variants import (
    OWNER_MESSAGE_SAFE_UTF16,
    format_draft_owner_messages,
    read_versions,
    telegram_utf16_len,
)
from diana.telegram.keyboards import (
    doctrine_keyboard,
    draft_keyboard,
    escalation_keyboard,
    link_kick_keyboard,
)

logger = logging.getLogger("diana.telegram")


def _esc(text: str) -> str:
    """Escape text for Telegram HTML parse_mode."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _split_plain_text(
    text: str, *, max_chars: int = OWNER_MESSAGE_SAFE_UTF16
) -> list[str]:
    """Split plain-text DM bodies under Telegram's 4096 limit.

    Breaks preferably at newlines; no content is dropped. Short bodies come
    back as a single-element list, so existing one-message flows are unchanged.
    """
    if telegram_utf16_len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if telegram_utf16_len(remaining) <= max_chars:
            chunks.append(remaining)
            break
        lo, hi = 1, len(remaining) - 1
        best = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if telegram_utf16_len(remaining[:mid]) <= max_chars:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        if best <= 0:
            best = 1
        part = remaining[:best]
        newline = part.rfind("\n")
        cut = newline + 1 if newline > 0 else best
        chunks.append(remaining[:cut])
        remaining = remaining[cut:]
    return chunks


class AiogramOwnerNotifier:
    """Owner private-chat notifications (draft / escalate / info)."""

    def __init__(self, bot: Bot, *, owner_telegram_id: int) -> None:
        self._bot = bot
        self._owner_id = owner_telegram_id
        # Cuentas vinculadas: chat_id → "misma persona que X" (None = sin vínculo).
        self._linked_label: Any = None

    def set_linked_label_resolver(self, resolver: Any) -> None:
        """Optional async ``chat_id -> str | None`` appended to the VIP name."""
        self._linked_label = resolver

    async def _vip_name(self, display_name: str | None, chat_id: int) -> str:
        name = display_name or str(chat_id)
        if self._linked_label is None:
            return name
        try:
            label = await self._linked_label(chat_id)
        except Exception:
            logger.debug("linked_label_failed", extra={"chat_id": chat_id}, exc_info=True)
            return name
        return f"{name} ({label})" if label else name

    async def notify_draft(self, payload: DraftNotification) -> int | None:
        turn_id = payload.turn_id if isinstance(payload.turn_id, UUID) else UUID(str(payload.turn_id))
        name = await self._vip_name(payload.vip_display_name, payload.chat_id)
        versions = read_versions(payload.evaluation)
        items = versions.get("items") or []
        selected = int(versions.get("selected") or 0)
        count = max(len(items), 1)
        messages = format_draft_owner_messages(
            vip_name=name,
            vip_text=payload.vip_text,
            draft_text=payload.draft_text,
            reason=payload.reason or "",
            evaluation=payload.evaluation,
            version_index=selected if items else 0,
            version_count=count,
        )
        # Image vision: attach the VIP's photo above the draft so the owner
        # judges what Diana saw. Best-effort — a stale/invalid file_id must
        # never break the approval flow (the text DM always goes through).
        if payload.photo_file_id:
            try:
                await self._bot.send_photo(
                    chat_id=self._owner_id,
                    photo=payload.photo_file_id,
                    caption="📸 Foto del mensaje del VIP",
                )
            except Exception:
                logger.warning(
                    "draft_photo_attach_failed",
                    extra={"turn_id": str(turn_id), "chat_id": payload.chat_id},
                )
        # Audio transcription: attach the VIP's voice/audio/video_note above the
        # draft so the owner hears what Diana received. Best-effort — a stale
        # file_id must never break the approval flow.
        if payload.audio_file_id:
            try:
                if payload.audio_kind == "voice":
                    await self._bot.send_voice(
                        chat_id=self._owner_id,
                        voice=payload.audio_file_id,
                        caption="🎤 Nota de voz del VIP",
                    )
                elif payload.audio_kind == "video_note":
                    await self._bot.send_video_note(
                        chat_id=self._owner_id,
                        video_note=payload.audio_file_id,
                    )
                else:
                    await self._bot.send_audio(
                        chat_id=self._owner_id,
                        audio=payload.audio_file_id,
                        caption="🎵 Audio del VIP",
                    )
            except Exception:
                logger.warning(
                    "draft_audio_attach_failed",
                    extra={
                        "turn_id": str(turn_id),
                        "chat_id": payload.chat_id,
                        "audio_kind": payload.audio_kind,
                    },
                )
        # Long VIP bursts arrive as context chunks first; the actionable draft
        # (with the keyboard) always goes last and fits under Telegram's limit.
        for chunk in messages[:-1]:
            await self._bot.send_message(
                chat_id=self._owner_id,
                text=chunk,
                parse_mode="HTML",
            )
        msg = await self._bot.send_message(
            chat_id=self._owner_id,
            text=messages[-1],
            reply_markup=draft_keyboard(
                turn_id,
                chat_id=payload.chat_id,
                show_quality_feedback=payload.show_quality_feedback,
                show_close_without_reply=payload.show_close_without_reply,
            ),
            parse_mode="HTML",
        )
        return int(msg.message_id)

    async def edit_draft(
        self,
        *,
        owner_message_id: int,
        text: str,
        turn_id: UUID,
        chat_id: int,
        show_quality_feedback: bool = False,
        show_close_without_reply: bool = False,
    ) -> None:
        """Update the existing owner draft message in place (regen / prev / next).

        ``show_close_without_reply`` comes from the approval's stored reason, so
        the button tracks what the Decisor decided for the draft being shown:
        a regeneration that is no longer a closing removes it, and the owner
        never closes with a draft the latch did not justify.
        """
        await self._bot.edit_message_text(
            chat_id=self._owner_id,
            message_id=owner_message_id,
            text=text,
            reply_markup=draft_keyboard(
                turn_id,
                chat_id=chat_id,
                show_quality_feedback=show_quality_feedback,
                show_close_without_reply=show_close_without_reply,
            ),
            parse_mode="HTML",
        )

    async def void_draft(self, *, owner_message_id: int, text: str) -> None:
        """Mark a draft DM as cancelled, keep the draft body, remove inline buttons."""
        await self._bot.edit_message_text(
            chat_id=self._owner_id,
            message_id=owner_message_id,
            text=text,
            reply_markup=None,
            parse_mode="HTML",
        )

    async def notify_escalation(self, payload: EscalationNotification) -> None:
        name = await self._vip_name(payload.vip_display_name, payload.chat_id)
        reason = localize_escalation_reason(payload.reason, payload.tipo)
        lines = [
            f"🚨 Escalación — {name}",
            f"📌 Motivo: {reason}",
        ]
        if payload.vip_text:
            lines += ["", "📩 Mensaje recibido:", payload.vip_text]
        text = "\n".join(lines)
        chunks = _split_plain_text(text)
        for chunk in chunks[:-1]:
            await self._bot.send_message(chat_id=self._owner_id, text=chunk)
        await self._bot.send_message(
            chat_id=self._owner_id,
            text=chunks[-1],
            reply_markup=escalation_keyboard(payload.turn_id),
        )

    async def notify_doctrine(self, payload: DoctrineNotification) -> int | None:
        """Send a gray zone doctrine query to the owner DM (asks for a RULE).

        Layout (AGENTS §4.5): the ORIGINAL message of the turn is shown first,
        clearly labeled as CONTEXT; then, when a system proposal exists, the
        "Propuesta del sistema" block (rule + suggested reply) as a SUGGESTION
        only — the owner decides; then the action buttons.
        """
        name = await self._vip_name(payload.vip_display_name, payload.chat_id)
        reason = localize_doctrine_reason(payload.reason)
        text = (
            f"🧭 Consulta de doctrina — {name}\n"
            f"📌 Motivo: {reason}\n\n"
            "📩 Mensaje original (contexto):\n"
            f"{payload.vip_text or '(sin texto)'}"
        )
        if payload.draft_text:
            text += f"\n\n🤖 Borrador generado por Diana (solo contexto):\n{payload.draft_text}"
        if payload.proposed_rule:
            text += (
                "\n\n💡 Propuesta del sistema (sugerencia, revise antes de usar):\n"
                f"Regla propuesta: {payload.proposed_rule}"
            )
            if payload.proposed_reply:
                text += f"\nRespuesta sugerida: {payload.proposed_reply}"
            text += (
                "\n\n'Usar regla propuesta' adopta la REGLA sugerida (no el mensaje); "
                "Diana regenerará el borrador y lo enviará a tu aprobación."
            )
        else:
            text += (
                "\n\nEscribe una REGLA / norma de negocio (no el texto que recibirá el "
                "VIP). Diana regenerará el borrador con esa regla y te lo mandará a aprobar."
            )
        if payload.evaluation_summary:
            text += f"\nEval: {payload.evaluation_summary}"
        markup = doctrine_keyboard(
            turn_id=payload.turn_id, has_proposal=bool(payload.proposed_rule)
        )
        chunks = _split_plain_text(text)
        for chunk in chunks[:-1]:
            await self._bot.send_message(chat_id=self._owner_id, text=chunk)
        msg = await self._bot.send_message(
            chat_id=self._owner_id,
            text=chunks[-1],
            reply_markup=markup,
        )
        return int(msg.message_id)

    async def notify_link(self, payload: LinkNotification) -> int | None:
        """Send the kicked-VIP Expel/Disable/Keep notification to the owner DM."""
        name = payload.display_name
        if payload.username:
            name = f"{name} @{payload.username.lstrip('@')}"
        text = (
            "⚠️ ATENCIÓN ⚠️\n"
            f"El suscriptor {name} ha sido expulsado del Canal VIP. "
            "¿Quieres inhabilitarlo aquí?"
        )
        msg = await self._bot.send_message(
            chat_id=self._owner_id,
            text=text,
            reply_markup=link_kick_keyboard(payload.event_id),
        )
        return int(msg.message_id)

    async def notify_info(self, text: str, *, chat_id: int | None = None) -> None:
        _ = chat_id
        for chunk in _split_plain_text(text):
            await self._bot.send_message(chat_id=self._owner_id, text=chunk)


__all__ = ["AiogramOwnerNotifier"]
