"""Shared Telethon session guard.

Telethon stores its authorization in a SQLite file. Two clients must never use
the same file at the same time, so every adapter that opens the configured
session (history seed, reactions) serializes through this one lock. Keeping it
here — instead of one lock per module — is what makes that guarantee real.
"""

from __future__ import annotations

import asyncio

__all__ = ["telethon_session_lock"]

_SESSION_LOCK = asyncio.Lock()


def telethon_session_lock() -> asyncio.Lock:
    """Return the process-wide lock that serializes Telethon sessions."""
    return _SESSION_LOCK
