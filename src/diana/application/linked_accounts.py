"""Linked accounts — one person, two (or more) VIP Telegram accounts.

The owner explicitly declares that a *secondary* VIP account is the same person
as a *primary* one (``vip_links``, migration 039). While the link exists, the
context the bot reads for any account of the group is the person's context:

* **History** (Analyst window, ``knowledge.history``, ``knowledge.context``):
  the recent messages of every chat of the group, interleaved by timestamp.
  Rows from the *other* accounts carry ``linked_account=True`` so the Director
  never mistakes them for the open burst of the current chat.
* **Memory**: semantic search over the facts of every account of the group.
* **Profile** (manual + synthesized): the primary's, falling back to the
  current account's own when the primary has none.

Everything else stays per account on purpose: freeze/pause, approvals, delivery
(the reply always goes to the chat the VIP wrote from), daily limits, sandbox.
Recontact is consolidated on the primary (see ``RecontactService``).

Nothing is copied or moved: removing the link restores the per-account view.
This module is application-layer glue injected in composition; the Cognitive
Core only ever sees the same ports it always did (it imports nothing here).

Fail-open: if the link cannot be read, the account behaves as a standalone VIP
(exactly the pre-link behavior) — never a crash, never another person's data.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

logger = logging.getLogger("diana.application")

LINK_CACHE_TTL_SECONDS = 30.0


@dataclass(frozen=True)
class LinkedMember:
    vip_id: UUID
    chat_id: int
    display_name: str | None = None


@dataclass(frozen=True)
class LinkGroup:
    """A person: one primary account plus its linked secondaries."""

    primary: LinkedMember
    members: tuple[LinkedMember, ...]  # primary first, then secondaries

    @property
    def vip_ids(self) -> list[UUID]:
        return [m.vip_id for m in self.members]

    @property
    def chat_ids(self) -> list[int]:
        return [m.chat_id for m in self.members]

    def member_for_chat(self, chat_id: int) -> LinkedMember | None:
        return next((m for m in self.members if m.chat_id == chat_id), None)

    def member_for_vip(self, vip_id: UUID) -> LinkedMember | None:
        return next((m for m in self.members if m.vip_id == vip_id), None)

    def others(self, chat_id: int) -> list[LinkedMember]:
        return [m for m in self.members if m.chat_id != chat_id]


class VipLinkStore(Protocol):
    async def group_for_vip(self, vip_id: UUID) -> LinkGroup | None: ...

    async def group_for_chat(self, chat_id: int) -> LinkGroup | None: ...

    async def primary_of(self, vip_id: UUID) -> UUID | None:
        """Primary id when ``vip_id`` is a secondary; None otherwise."""
        ...

    async def is_primary(self, vip_id: UUID) -> bool: ...

    async def link(self, *, secondary_vip_id: UUID, primary_vip_id: UUID) -> None: ...

    async def unlink(self, vip_id: UUID) -> int: ...

    async def list_groups(self) -> list[LinkGroup]: ...


class LinkedAccountResolver:
    """Cached, fail-open lookup of the person behind an account.

    ``enabled=False`` → every lookup returns None (standalone accounts).
    """

    def __init__(
        self,
        store: VipLinkStore | None,
        *,
        enabled: bool,
        ttl_seconds: float = LINK_CACHE_TTL_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self._enabled = bool(enabled) and store is not None
        self._ttl = ttl_seconds
        self._now = monotonic
        self._by_chat: dict[int, tuple[float, LinkGroup | None]] = {}
        self._by_vip: dict[UUID, tuple[float, LinkGroup | None]] = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    def invalidate(self) -> None:
        self._by_chat.clear()
        self._by_vip.clear()

    async def group_for_chat(self, chat_id: int) -> LinkGroup | None:
        if not self._enabled:
            return None
        hit = self._by_chat.get(chat_id)
        if hit is not None and self._now() - hit[0] < self._ttl:
            return hit[1]
        try:
            group = await self._store.group_for_chat(chat_id)  # type: ignore[union-attr]
        except Exception:
            logger.exception("linked_accounts_lookup_failed", extra={"chat_id": chat_id})
            return None
        self._by_chat[chat_id] = (self._now(), group)
        return group

    async def group_for_vip(self, vip_id: UUID | None) -> LinkGroup | None:
        if not self._enabled or vip_id is None:
            return None
        hit = self._by_vip.get(vip_id)
        if hit is not None and self._now() - hit[0] < self._ttl:
            return hit[1]
        try:
            group = await self._store.group_for_vip(vip_id)  # type: ignore[union-attr]
        except Exception:
            logger.exception("linked_accounts_lookup_failed", extra={"vip_id": str(vip_id)})
            return None
        self._by_vip[vip_id] = (self._now(), group)
        return group

    async def primary_vip_id(self, vip_id: UUID) -> UUID:
        """The person's primary account id (``vip_id`` itself when standalone)."""
        group = await self.group_for_vip(vip_id)
        return group.primary.vip_id if group is not None else vip_id

    async def is_secondary(self, vip_id: UUID) -> bool:
        group = await self.group_for_vip(vip_id)
        return group is not None and group.primary.vip_id != vip_id

    async def owner_label(self, chat_id: int) -> str | None:
        """Short owner-facing note: which other account(s) are the same person."""
        group = await self.group_for_chat(chat_id)
        if group is None:
            return None
        names = [m.display_name or str(m.chat_id) for m in group.others(chat_id)]
        if not names:
            return None
        return "misma persona que " + ", ".join(names)


# --------------------------------------------------------------------------- #
# Read adapters (injected only into the cognitive registry / Director).
# --------------------------------------------------------------------------- #


def _ts_key(row: dict) -> datetime:
    value = row.get("timestamp")
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.min.replace(tzinfo=UTC)


class LinkedHistoryPort:
    """``get_recent`` over every chat of the person, interleaved by time."""

    def __init__(self, inner: Any, resolver: LinkedAccountResolver) -> None:
        self._inner = inner
        self._resolver = resolver

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def get_recent(self, chat_id: int, *, limit: int = 20) -> list[dict]:
        group = await self._resolver.group_for_chat(chat_id)
        if group is None or limit <= 0:
            return await self._inner.get_recent(chat_id, limit=limit)
        own = await self._inner.get_recent(chat_id, limit=limit)
        merged: list[tuple[datetime, int, dict]] = []
        seq = 0
        for row in own:
            merged.append((_ts_key(row), seq, row))
            seq += 1
        for other in group.others(chat_id):
            try:
                rows = await self._inner.get_recent(other.chat_id, limit=limit)
            except Exception:
                logger.exception(
                    "linked_history_other_failed",
                    extra={"chat_id": chat_id, "other_chat_id": other.chat_id},
                )
                continue
            for row in rows:
                if isinstance(row, dict):
                    merged.append((_ts_key(row), seq, {**row, "linked_account": True}))
                    seq += 1
        merged.sort(key=lambda item: (item[0], item[1]))
        return [row for _, _, row in merged[-limit:]]


class LinkedMemoryRepo:
    """Semantic memory over every account of the person (owner-declared link)."""

    def __init__(self, inner: Any, resolver: LinkedAccountResolver) -> None:
        self._inner = inner
        self._resolver = resolver

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def find_by_vip_and_similarity(
        self,
        vip_id: UUID,
        embedding: list[float],
        threshold: float = 0.75,
        limit: int = 5,
    ) -> list[dict]:
        group = await self._resolver.group_for_vip(vip_id)
        if group is None:
            return await self._inner.find_by_vip_and_similarity(
                vip_id, embedding, threshold=threshold, limit=limit
            )
        multi = getattr(self._inner, "find_by_vips_and_similarity", None)
        if callable(multi):
            return await multi(group.vip_ids, embedding, threshold=threshold, limit=limit)
        out: list[dict] = []
        for vid in [vip_id, *[v for v in group.vip_ids if v != vip_id]]:
            out.extend(
                await self._inner.find_by_vip_and_similarity(
                    vid, embedding, threshold=threshold, limit=limit
                )
            )
        return out[:limit]


class LinkedPrimaryFirstReader:
    """Profile reads: the primary's record, else the current account's own."""

    def __init__(self, inner: Any, resolver: LinkedAccountResolver, *, method: str) -> None:
        self._inner = inner
        self._resolver = resolver
        self._method = method

    def __getattr__(self, name: str) -> Any:
        if name == self._method:
            return self._read
        return getattr(self._inner, name)

    async def _read(self, vip_id: UUID) -> Any:
        fn = getattr(self._inner, self._method)
        primary = await self._resolver.primary_vip_id(vip_id)
        if primary != vip_id:
            rec = await fn(primary)
            if rec:
                return rec
        return await fn(vip_id)


# --------------------------------------------------------------------------- #
# Owner-facing service: link / unlink / list.
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LinkResult:
    status: str  # linked | unlinked | not_found | same_account | already_linked |
    #              primary_is_secondary | secondary_is_primary | not_linked | disabled
    group: LinkGroup | None = None


class VipLinkService:
    """Owner commands to declare (or undo) that two accounts are one person."""

    def __init__(
        self,
        *,
        store: VipLinkStore,
        vips: Any,
        resolver: LinkedAccountResolver,
        enabled: bool,
    ) -> None:
        self._store = store
        self._vips = vips
        self._resolver = resolver
        self._enabled = enabled

    async def link(self, *, secondary_tg_id: int, primary_tg_id: int) -> LinkResult:
        if not self._enabled:
            return LinkResult("disabled")
        if secondary_tg_id == primary_tg_id:
            return LinkResult("same_account")
        secondary = await self._vips.get_by_telegram_user_id(secondary_tg_id)
        primary = await self._vips.get_by_telegram_user_id(primary_tg_id)
        if secondary is None or primary is None:
            return LinkResult("not_found")
        if await self._store.primary_of(primary.id) is not None:
            return LinkResult("primary_is_secondary")
        if await self._store.is_primary(secondary.id):
            return LinkResult("secondary_is_primary")
        current = await self._store.primary_of(secondary.id)
        if current is not None:
            if current == primary.id:
                return LinkResult("already_linked", await self._store.group_for_vip(primary.id))
            return LinkResult("already_linked", await self._store.group_for_vip(current))
        await self._store.link(secondary_vip_id=secondary.id, primary_vip_id=primary.id)
        self._resolver.invalidate()
        logger.info(
            "vip_accounts_linked",
            extra={"secondary_vip_id": str(secondary.id), "primary_vip_id": str(primary.id)},
        )
        return LinkResult("linked", await self._store.group_for_vip(primary.id))

    async def unlink(self, *, tg_id: int) -> LinkResult:
        if not self._enabled:
            return LinkResult("disabled")
        rec = await self._vips.get_by_telegram_user_id(tg_id)
        if rec is None:
            return LinkResult("not_found")
        removed = await self._store.unlink(rec.id)
        self._resolver.invalidate()
        if removed == 0:
            return LinkResult("not_linked")
        logger.info("vip_accounts_unlinked", extra={"vip_id": str(rec.id), "rows": removed})
        return LinkResult("unlinked")

    async def list_groups(self) -> list[LinkGroup]:
        return await self._store.list_groups()


__all__ = [
    "LinkGroup",
    "LinkResult",
    "LinkedAccountResolver",
    "LinkedHistoryPort",
    "LinkedMember",
    "LinkedMemoryRepo",
    "LinkedPrimaryFirstReader",
    "VipLinkService",
    "VipLinkStore",
]
