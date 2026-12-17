"""Linked accounts: one person, several VIP accounts (owner-declared)."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from diana.application.linked_accounts import (
    LinkedAccountResolver,
    LinkedHistoryPort,
    LinkedMember,
    LinkedMemoryRepo,
    LinkedPrimaryFirstReader,
    LinkGroup,
    VipLinkService,
)
from diana.cognitive.director import CognitiveDirector

P_ID, S_ID = uuid4(), uuid4()
P_CHAT, S_CHAT = 5525192266, 7673750845
GROUP = LinkGroup(
    primary=LinkedMember(P_ID, P_CHAT, "Hug Rmz"),
    members=(LinkedMember(P_ID, P_CHAT, "Hug Rmz"), LinkedMember(S_ID, S_CHAT, "Sergio Romero")),
)


class FakeStore:
    def __init__(self, group: LinkGroup | None = GROUP) -> None:
        self.group = group
        self.calls = 0
        self.links: list[tuple] = []

    async def group_for_chat(self, chat_id):
        self.calls += 1
        if self.group and chat_id in self.group.chat_ids:
            return self.group
        return None

    async def group_for_vip(self, vip_id):
        self.calls += 1
        if self.group and vip_id in self.group.vip_ids:
            return self.group
        return None

    async def primary_of(self, vip_id):
        if self.group and vip_id in self.group.vip_ids and vip_id != self.group.primary.vip_id:
            return self.group.primary.vip_id
        return None

    async def is_primary(self, vip_id):
        return bool(self.group and vip_id == self.group.primary.vip_id)

    async def link(self, *, secondary_vip_id, primary_vip_id):
        self.links.append((secondary_vip_id, primary_vip_id))

    async def unlink(self, vip_id):
        return 1 if self.group else 0

    async def list_groups(self):
        return [self.group] if self.group else []


class FakeHistory:
    def __init__(self, rows: dict[int, list[dict]]) -> None:
        self.rows = rows

    async def get_recent(self, chat_id, *, limit=20):
        return list(self.rows.get(chat_id, [])[-limit:])


def _row(role, text, ts):
    return {"role": role, "text": text, "timestamp": f"2026-12-15T{ts}:00+00:00"}


@pytest.mark.asyncio
async def test_history_interleaves_both_chats_and_marks_other_account():
    hist = FakeHistory(
        {
            P_CHAT: [_row("vip", "te cuento lo de mi viaje", "10:00"), _row("owner", "cuéntame", "10:01")],
            S_CHAT: [_row("vip", "pues como te decía", "10:05")],
        }
    )
    port = LinkedHistoryPort(hist, LinkedAccountResolver(FakeStore(), enabled=True))
    out = await port.get_recent(S_CHAT, limit=10)
    assert [r["text"] for r in out] == ["te cuento lo de mi viaje", "cuéntame", "pues como te decía"]
    assert out[0]["linked_account"] is True and "linked_account" not in out[2]


@pytest.mark.asyncio
async def test_history_unlinked_or_flag_off_is_untouched():
    hist = FakeHistory({P_CHAT: [_row("vip", "a", "10:00")], S_CHAT: [_row("vip", "b", "10:01")]})
    off = LinkedHistoryPort(hist, LinkedAccountResolver(FakeStore(), enabled=False))
    assert [r["text"] for r in await off.get_recent(S_CHAT)] == ["b"]
    alone = LinkedHistoryPort(hist, LinkedAccountResolver(FakeStore(None), enabled=True))
    assert [r["text"] for r in await alone.get_recent(S_CHAT)] == ["b"]


@pytest.mark.asyncio
async def test_history_respects_limit_keeping_newest():
    hist = FakeHistory(
        {P_CHAT: [_row("vip", f"p{i}", f"10:0{i}") for i in range(5)],
         S_CHAT: [_row("vip", f"s{i}", f"11:0{i}") for i in range(5)]}
    )
    port = LinkedHistoryPort(hist, LinkedAccountResolver(FakeStore(), enabled=True))
    out = await port.get_recent(P_CHAT, limit=3)
    assert [r["text"] for r in out] == ["s2", "s3", "s4"]


@pytest.mark.asyncio
async def test_resolver_fail_open_and_cache():
    class Boom(FakeStore):
        async def group_for_chat(self, chat_id):
            raise RuntimeError("db down")

    assert await LinkedAccountResolver(Boom(), enabled=True).group_for_chat(S_CHAT) is None
    store = FakeStore()
    r = LinkedAccountResolver(store, enabled=True)
    await r.group_for_chat(S_CHAT)
    await r.group_for_chat(S_CHAT)
    assert store.calls == 1
    assert await r.owner_label(S_CHAT) == "misma persona que Hug Rmz"
    assert await r.primary_vip_id(S_ID) == P_ID
    assert await r.is_secondary(S_ID) and not await r.is_secondary(P_ID)


@pytest.mark.asyncio
async def test_memory_union_over_group_only_when_linked():
    seen = {}

    class Mem:
        async def find_by_vip_and_similarity(self, vip_id, emb, threshold=0.75, limit=5):
            seen["single"] = vip_id
            return [{"fact": "solo"}]

        async def find_by_vips_and_similarity(self, vip_ids, emb, threshold=0.75, limit=5):
            seen["multi"] = list(vip_ids)
            return [{"fact": "persona"}]

    repo = LinkedMemoryRepo(Mem(), LinkedAccountResolver(FakeStore(), enabled=True))
    assert await repo.find_by_vip_and_similarity(S_ID, [0.0]) == [{"fact": "persona"}]
    assert set(seen["multi"]) == {P_ID, S_ID}
    other = uuid4()
    assert await repo.find_by_vip_and_similarity(other, [0.0]) == [{"fact": "solo"}]
    assert seen["single"] == other


@pytest.mark.asyncio
async def test_profile_reads_primary_then_falls_back_to_own():
    data = {P_ID: {"name": "principal"}}

    class Prof:
        async def get_by_vip_id(self, vip_id):
            return data.get(vip_id)

        def other(self):
            return "passthrough"

    reader = LinkedPrimaryFirstReader(
        Prof(), LinkedAccountResolver(FakeStore(), enabled=True), method="get_by_vip_id"
    )
    assert await reader.get_by_vip_id(S_ID) == {"name": "principal"}
    assert reader.other() == "passthrough"
    data.pop(P_ID)
    data[S_ID] = {"name": "propio"}
    assert await reader.get_by_vip_id(S_ID) == {"name": "propio"}


def test_director_burst_drop_keeps_other_account_rows():
    raw = [
        {"role": "owner", "text": "hola"},
        {"role": "vip", "text": "B1"},
        {"role": "vip", "text": "A1", "linked_account": True},
        {"role": "vip", "text": "B2"},
    ]
    out = CognitiveDirector._drop_open_vip_burst(raw)
    assert [r["text"] for r in out] == ["hola", "A1"]
    # Without linked rows the behavior is the historical one.
    plain = [{"role": "owner", "text": "x"}, {"role": "vip", "text": "y"}]
    assert CognitiveDirector._drop_open_vip_burst(plain) == [{"role": "owner", "text": "x"}]


@pytest.mark.asyncio
async def test_link_service_validations():
    recs = {
        P_CHAT: SimpleNamespace(id=P_ID),
        S_CHAT: SimpleNamespace(id=S_ID),
    }

    class Vips:
        async def get_by_telegram_user_id(self, tg):
            return recs.get(tg)

    store = FakeStore(None)
    svc = VipLinkService(
        store=store, vips=Vips(), resolver=LinkedAccountResolver(store, enabled=True), enabled=True
    )
    assert (await svc.link(secondary_tg_id=S_CHAT, primary_tg_id=S_CHAT)).status == "same_account"
    assert (await svc.link(secondary_tg_id=1, primary_tg_id=P_CHAT)).status == "not_found"
    assert (await svc.link(secondary_tg_id=S_CHAT, primary_tg_id=P_CHAT)).status == "linked"
    assert store.links == [(S_ID, P_ID)]
    store.group = GROUP
    # Reversing the link is refused: the primary is already a primary.
    assert (await svc.link(secondary_tg_id=P_CHAT, primary_tg_id=S_CHAT)).status in {
        "primary_is_secondary",
        "secondary_is_primary",
    }
    assert (await svc.unlink(tg_id=S_CHAT)).status == "unlinked"


@pytest.mark.asyncio
async def test_recontact_consolidates_on_primary_and_blocks_secondary():
    from datetime import UTC, datetime

    from diana.application.ports import VipRecord
    from diana.application.recontact_service import RecontactService

    upserted: list[object] = []
    cancelled: list[object] = []
    open_approvals: list[object] = []

    class Schedules:
        async def upsert_pending(self, vip_id, *, last_contact_at, next_contact_at):
            upserted.append(vip_id)
            return SimpleNamespace(vip_id=vip_id)

        async def cancel_pending(self, vip_id):
            cancelled.append(vip_id)
            return True

    class Vips:
        async def get_by_id(self, vip_id):
            return VipRecord(id=vip_id, telegram_user_id=P_CHAT, is_active=True)

    class Config:
        async def get_recontact_config(self):
            return {"days": 7, "templates": ["hola"], "personalize": False}

    class Approvals:
        async def list_open(self):
            return list(open_approvals)

    resolver = LinkedAccountResolver(FakeStore(), enabled=True)
    svc = RecontactService(
        feature_recontact_enabled=True,
        schedules=Schedules(),  # type: ignore[arg-type]
        vips=Vips(),  # type: ignore[arg-type]
        config=Config(),  # type: ignore[arg-type]
        approvals=Approvals(),  # type: ignore[arg-type]
        ams=SimpleNamespace(),  # type: ignore[arg-type]
        behavior=SimpleNamespace(),  # type: ignore[arg-type]
        turns=SimpleNamespace(),  # type: ignore[arg-type]
        route_resolver=SimpleNamespace(),  # type: ignore[arg-type]
        notifier=SimpleNamespace(),  # type: ignore[arg-type]
        clock=SimpleNamespace(now=lambda: datetime(2026, 12, 15, tzinfo=UTC)),  # type: ignore[arg-type]
        linked_accounts=resolver,
    )
    await svc.schedule_recontact(S_ID)
    await svc.cancel_recontact(S_ID)
    assert upserted == [P_ID]
    assert cancelled == [P_ID]
    assert await svc.is_blocked(S_ID) is True
    assert await svc.is_blocked(P_ID) is False
    # An open approval on the secondary account also holds off recontacting the person.
    open_approvals.append(SimpleNamespace(vip_id=S_ID))
    assert await svc.is_blocked(P_ID) is True


def test_trailing_vip_max_message_id_handles_out_of_order_burst():
    from diana.application.turn_orchestrator import trailing_vip_max_message_id

    rows = [
        {"role": "owner", "text": "prev", "telegram_message_id": 63999},
        {"role": "vip", "text": "a", "telegram_message_id": 63853},
        {"role": "vip", "text": "b", "telegram_message_id": 63855},
        {"role": "vip", "text": "c", "telegram_message_id": 63854},
    ]
    # Stops at the last owner row (ignores 63999) and picks max(63853, 63855, 63854).
    assert trailing_vip_max_message_id(rows, fallback=63854) == 63855
    assert trailing_vip_max_message_id([], fallback=63854) == 63854

