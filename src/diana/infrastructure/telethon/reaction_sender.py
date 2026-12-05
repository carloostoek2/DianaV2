"""Telethon adapter: leave Diana's reaction on a VIP message.

Why the personal session: the Bot API has no reaction endpoint for business
messages, so the reaction is sent by the same Telegram account that owns the
business connection. It is deliberately narrow — one reaction, no text, no
retries beyond the caller's timeout, no persistence.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from diana.infrastructure.telethon.entities import resolve_entity
from diana.infrastructure.telethon.session import telethon_session_lock

logger = logging.getLogger("diana.infrastructure.telethon")

#: Corazón: la reacción que Diana deja cuando no escribe (decisión 2026-12-05).
DEFAULT_REACTION_EMOJI = "❤"


def _default_client_factory(session: str, api_id: int, api_hash: str) -> Any:
    from telethon import TelegramClient

    return TelegramClient(session, api_id, api_hash)


class TelethonReactionSender:
    """Connect with the user session → react → disconnect (serialized)."""

    def __init__(
        self,
        *,
        api_id: int,
        api_hash: str,
        session_path: str | Path,
        emoji: str = DEFAULT_REACTION_EMOJI,
        client_factory: Callable[[str, int, str], Any] | None = None,
    ) -> None:
        self._api_id = int(api_id)
        self._api_hash = str(api_hash)
        path = Path(session_path)
        # TelegramClient session name is the path without the .session suffix.
        if path.suffix == ".session":
            path = path.with_suffix("")
        self._session = str(path)
        self._emoji = str(emoji or DEFAULT_REACTION_EMOJI)
        self._client_factory = client_factory or _default_client_factory

    async def react(self, chat_id: int, message_id: int) -> None:
        """Send the configured reaction; raises on any Telegram/session error."""
        from telethon.tl.functions.messages import SendReactionRequest
        from telethon.tl.types import ReactionEmoji

        async with telethon_session_lock():
            client = self._client_factory(
                self._session, self._api_id, self._api_hash
            )
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise RuntimeError(
                        f"Telethon session not authorized: {self._session}.session"
                    )
                peer = await resolve_entity(client, int(chat_id))
                await client(
                    SendReactionRequest(
                        peer=peer,
                        msg_id=int(message_id),
                        reaction=[ReactionEmoji(emoticon=self._emoji)],
                    )
                )
            finally:
                await client.disconnect()


__all__ = ["DEFAULT_REACTION_EMOJI", "TelethonReactionSender"]
