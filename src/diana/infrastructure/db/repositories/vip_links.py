"""SqlVipLinksRepo — owner-declared links between VIP accounts (migration 039)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from diana.application.linked_accounts import LinkedMember, LinkGroup
from diana.infrastructure.db.models import Vip, VipLink


class SqlVipLinksRepo:
    """Implements ``VipLinkStore``."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    async def _group_for_primary(self, session: AsyncSession, primary_id: UUID) -> LinkGroup | None:
        sec_rows = (
            await session.execute(
                select(VipLink.secondary_vip_id)
                .where(VipLink.primary_vip_id == primary_id)
                .order_by(VipLink.created_at)
            )
        ).scalars().all()
        if not sec_rows:
            return None
        ids = [primary_id, *sec_rows]
        vips = {
            v.id: v
            for v in (await session.execute(select(Vip).where(Vip.id.in_(ids)))).scalars().all()
        }
        members = tuple(
            LinkedMember(vip_id=v.id, chat_id=int(v.telegram_user_id), display_name=v.display_name)
            for vid in ids
            if (v := vips.get(vid)) is not None
        )
        if len(members) < 2 or members[0].vip_id != primary_id:
            return None
        return LinkGroup(primary=members[0], members=members)

    async def _primary_for(self, session: AsyncSession, vip_id: UUID) -> UUID | None:
        row = (
            await session.execute(
                select(VipLink.primary_vip_id, VipLink.secondary_vip_id).where(
                    or_(VipLink.secondary_vip_id == vip_id, VipLink.primary_vip_id == vip_id)
                ).limit(1)
            )
        ).first()
        if row is None:
            return None
        return row.primary_vip_id

    async def group_for_vip(self, vip_id: UUID) -> LinkGroup | None:
        async with self._sf() as session:
            primary = await self._primary_for(session, vip_id)
            if primary is None:
                return None
            return await self._group_for_primary(session, primary)

    async def group_for_chat(self, chat_id: int) -> LinkGroup | None:
        async with self._sf() as session:
            vip_id = (
                await session.execute(select(Vip.id).where(Vip.telegram_user_id == chat_id))
            ).scalar_one_or_none()
            if vip_id is None:
                return None
            primary = await self._primary_for(session, vip_id)
            if primary is None:
                return None
            return await self._group_for_primary(session, primary)

    async def primary_of(self, vip_id: UUID) -> UUID | None:
        async with self._sf() as session:
            return (
                await session.execute(
                    select(VipLink.primary_vip_id).where(VipLink.secondary_vip_id == vip_id)
                )
            ).scalar_one_or_none()

    async def is_primary(self, vip_id: UUID) -> bool:
        async with self._sf() as session:
            row = (
                await session.execute(
                    select(VipLink.secondary_vip_id).where(VipLink.primary_vip_id == vip_id).limit(1)
                )
            ).first()
            return row is not None

    async def link(self, *, secondary_vip_id: UUID, primary_vip_id: UUID) -> None:
        async with self._sf() as session:
            session.add(VipLink(secondary_vip_id=secondary_vip_id, primary_vip_id=primary_vip_id))
            await session.commit()

    async def unlink(self, vip_id: UUID) -> int:
        """Remove ``vip_id`` from its group (as secondary, or the whole group if primary)."""
        async with self._sf() as session:
            result = await session.execute(
                delete(VipLink).where(
                    or_(VipLink.secondary_vip_id == vip_id, VipLink.primary_vip_id == vip_id)
                )
            )
            await session.commit()
            return int(result.rowcount or 0)

    async def list_groups(self) -> list[LinkGroup]:
        async with self._sf() as session:
            primaries = (
                await session.execute(select(VipLink.primary_vip_id).distinct())
            ).scalars().all()
            out: list[LinkGroup] = []
            for pid in primaries:
                group = await self._group_for_primary(session, pid)
                if group is not None:
                    out.append(group)
            return out


__all__ = ["SqlVipLinksRepo"]
