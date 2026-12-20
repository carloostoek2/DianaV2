"""Telethon adapter: mark a voice note or video note as listened/watched.

Why the personal session: the Bot API ``readBusinessMessage`` endpoint only
marks the chat history read (double checkmarks). Clearing the unplayed dot on
voice notes and round video notes requires MTProto's
``messages.readMessageContents`` on the personal account that owns the business
connection — the same session already used for silent-close reactions.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from diana.infrastructure.telethon.session import telethon_session_lock

logger = logging.getLogger("diana.infrastructure.telethon")


def _default_client_factory(session: str, api_id: int, api_hash: str) -> Any:
    from telethon import TelegramClient

    return TelegramClient(session, api_id, api_hash)


class TelethonContentReader:
    """Connect with the user session → mark message content read → disconnect."""

    def __init__(
        self,
        *,
        api_id: int,
        api_hash: str,
        session_path: str | Path,
        client_factory: Callable[[str, int, str], Any] | None = None,
    ) -> None:
        self._api_id = int(api_id)
        self._api_hash = str(api_hash)
        path = Path(session_path)
        if path.suffix == ".session":
            path = path.with_suffix("")
        self._session = str(path)
        self._client_factory = client_factory or _default_client_factory

    async def mark_listened(self, chat_id: int, message_id: int) -> None:
        """Mark one voice/video-note message content as listened/watched."""
        from telethon.tl.functions.messages import ReadMessageContentsRequest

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
                await client(ReadMessageContentsRequest(id=[int(message_id)]))
                logger.info(
                    "telethon_media_marked_listened",
                    extra={"chat_id": int(chat_id), "message_id": int(message_id)},
                )
            finally:
                await client.disconnect()


__all__ = ["TelethonContentReader"]
