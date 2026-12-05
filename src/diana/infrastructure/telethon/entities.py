"""Resolve a VIP user id to a Telethon entity.

Shared by the history seed and the reaction sender: a positive integer is not
enough on its own (Telegram needs the access hash), so the cache is tried first
and the dialog list is the reliable fallback. Kept in one place so both adapters
fail and recover the same way.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("diana.infrastructure.telethon")

__all__ = ["resolve_entity"]


async def resolve_entity(
    client: object, user_id: int, username: str | None = None
) -> object:
    """Return the Telethon entity for ``user_id`` (cache, then dialog list)."""
    errors: list[str] = []
    for spec in (user_id, f"@{username}" if username else None):
        if spec is None:
            continue
        try:
            return await client.get_entity(spec)  # type: ignore[attr-defined]
        except Exception as exc:
            errors.append(f"{spec}: {type(exc).__name__}: {exc}")

    async for dialog in client.iter_dialogs():  # type: ignore[attr-defined]
        entity = dialog.entity
        if getattr(entity, "id", None) == user_id:
            return entity

    detail = "; ".join(errors) if errors else "sin intentos previos"
    raise ValueError(
        f"Could not resolve VIP entity user_id={user_id} "
        f"(username={username!r}). {detail}"
    )
