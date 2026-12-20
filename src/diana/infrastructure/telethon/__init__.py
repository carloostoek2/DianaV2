"""Telethon (user-account) adapters — optional at runtime if not configured."""

from diana.infrastructure.telethon.content_reader import TelethonContentReader
from diana.infrastructure.telethon.reaction_sender import TelethonReactionSender
from diana.infrastructure.telethon.vip_history_fetcher import TelethonVipHistoryFetcher

__all__ = [
    "TelethonContentReader",
    "TelethonReactionSender",
    "TelethonVipHistoryFetcher",
]
