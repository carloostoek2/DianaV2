"""Owner commands and draft label for linked VIP accounts."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from diana.application.linked_accounts import (
    LinkedAccountResolver,
    LinkedMember,
    LinkGroup,
    VipLinkService,
)
from diana.application.ports import DraftNotification
from diana.telegram.handlers.vip_link import build_vip_link_router, format_group
from diana.telegram.notifier import AiogramOwnerNotifier

P_ID, S_ID = uuid4(), uuid4()
P_CHAT, S_CHAT = 5525192266, 7673750845
GROUP = LinkGroup(
    primary=LinkedMember(P_ID, P_CHAT, "Hug Rmz"),
    members=(LinkedMember(P_ID, P_CHAT, "Hug Rmz"), LinkedMember(S_ID, S_CHAT, "Sergio Romero")),
)


@pytest.mark.asyncio
async def test_notifier_appends_linked_label_to_draft_dm():
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)

    class Store:
        async def group_for_chat(self, chat_id):
            return GROUP if chat_id == S_CHAT else None

    resolver = LinkedAccountResolver(Store(), enabled=True)  # type: ignore[arg-type]
    notifier.set_linked_label_resolver(resolver.owner_label)

    await notifier.notify_draft(
        DraftNotification(
            turn_id=uuid4(),
            chat_id=S_CHAT,
            vip_display_name="Sergio Romero",
            vip_text="retomo lo de hace rato",
            draft_text="claro!",
            reason="ok",
            business_connection_id="bc",
        )
    )
    sent_text = bot.send_message.await_args.kwargs["text"]
    assert "Sergio Romero (misma persona que Hug Rmz)" in sent_text


def test_format_group_renders_primary_and_secondary():
    rendered = format_group(GROUP)
    assert "Hug Rmz" in rendered and "principal" in rendered
    assert "Sergio Romero" in rendered


@pytest.mark.asyncio
async def test_vip_link_router_builds_cleanly():
    class Store:
        async def group_for_chat(self, _):
            return None

        async def group_for_vip(self, _):
            return GROUP

        async def primary_of(self, _):
            return None

        async def is_primary(self, _):
            return False

        async def link(self, **_):
            pass

        async def unlink(self, _):
            return 1

        async def list_groups(self):
            return [GROUP]

    store = Store()
    svc = VipLinkService(
        store=store,  # type: ignore[arg-type]
        vips=SimpleNamespace(
            get_by_telegram_user_id=AsyncMock(return_value=SimpleNamespace(id=P_ID))
        ),
        resolver=LinkedAccountResolver(store, enabled=True),  # type: ignore[arg-type]
        enabled=True,
    )
    router = build_vip_link_router(service=svc, owner_telegram_id=999)
    assert len(router.message.handlers) == 3


def _flat_callbacks(markup) -> list[tuple[str, str]]:
    return [
        (btn.text, btn.callback_data)
        for row in markup.inline_keyboard
        for btn in row
        if btn.callback_data is not None
    ]


class _MemLinkStore:
    def __init__(self, vips_by_id: dict, initial: list[tuple] | None = None) -> None:
        self._vips = vips_by_id
        self._links: dict = dict(initial or [])  # sec_id -> pri_id

    async def group_for_vip(self, vip_id):
        pri = self._links.get(vip_id, vip_id)
        secs = [s for s, p in self._links.items() if p == pri]
        if not secs:
            return None
        members = tuple(
            LinkedMember(v.id, v.telegram_user_id, v.display_name)
            for v in [self._vips[pri], *(self._vips[s] for s in secs)]
        )
        return LinkGroup(primary=members[0], members=members)

    async def group_for_chat(self, chat_id):
        for v in self._vips.values():
            if v.telegram_user_id == chat_id:
                return await self.group_for_vip(v.id)
        return None

    async def primary_of(self, vip_id):
        return self._links.get(vip_id)

    async def is_primary(self, vip_id):
        return vip_id in self._links.values()

    async def link(self, *, secondary_vip_id, primary_vip_id):
        self._links[secondary_vip_id] = primary_vip_id

    async def unlink(self, vip_id):
        if vip_id in self._links:
            del self._links[vip_id]
            return 1
        secs = [s for s, p in self._links.items() if p == vip_id]
        for s in secs:
            del self._links[s]
        return len(secs)

    async def list_groups(self):
        out = []
        for pri in dict.fromkeys(self._links.values()):
            g = await self.group_for_vip(pri)
            if g:
                out.append(g)
        return out


@pytest.mark.asyncio
async def test_vinculos_menu_full_link_and_unlink_state_machine():
    from diana.application.ports import VipRecord
    from diana.telegram.handlers.vip_link_menu import (
        dispatch_vinculos_action,
        render_vinculos_home,
    )
    from diana.telegram.keyboards import menu_root_keyboard, parse_menu_callback

    # Root keyboard gates the Vínculos button on show_links.
    assert not any(cb == "m:vinculos" for _, cb in _flat_callbacks(menu_root_keyboard()))
    assert any(
        cb == "m:vinculos" for _, cb in _flat_callbacks(menu_root_keyboard(show_links=True))
    )

    v1 = VipRecord(id=P_ID, telegram_user_id=P_CHAT, display_name="Hug Rmz")
    v2 = VipRecord(id=S_ID, telegram_user_id=S_CHAT, display_name="Sergio Romero")
    v3_id = uuid4()
    v3 = VipRecord(id=v3_id, telegram_user_id=1266118954, display_name="Hug Vbs")
    vips_list = [v1, v2, v3]
    vips_by_id = {v.id: v for v in vips_list}
    vips_by_tg = {v.telegram_user_id: v for v in vips_list}

    class FakeVips:
        async def list_active(self):
            return list(vips_list)

        async def get_by_telegram_user_id(self, tg):
            return vips_by_tg.get(tg)

    store = _MemLinkStore(vips_by_id)
    svc = VipLinkService(
        store=store,  # type: ignore[arg-type]
        vips=FakeVips(),
        resolver=LinkedAccountResolver(store, enabled=True),  # type: ignore[arg-type]
        enabled=True,
    )
    rendered: list[tuple[str, object]] = []

    async def show(_msg, text, kb):
        rendered.append((text, kb))
        for _, cb in _flat_callbacks(kb):
            assert len(cb.encode()) <= 64

    msg = MagicMock()

    # 1) Home (empty)
    await render_vinculos_home(msg, vip_link=svc, show_fn=show)
    text, kb = rendered[-1]
    assert "No hay cuentas vinculadas" in text
    cbs = dict(_flat_callbacks(kb))
    assert "m:vinculos:lp:0" in cbs.values()
    assert "m:vinculos:ul:0" in cbs.values()
    assert "m:root" in cbs.values()

    # 2) Link step 1: pick primary
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback("m:vinculos:lp:0"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Paso 1 de 3" in text
    cbs = _flat_callbacks(kb)
    assert any(cb == f"m:vinculos:ls:{P_CHAT}:0" for _, cb in cbs)
    assert any(cb == "m:vinculos" for _, cb in cbs)

    # 3) Link step 2: pick secondary (chosen primary excluded)
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback(f"m:vinculos:ls:{P_CHAT}:0"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Paso 2 de 3" in text and "Hug Rmz" in text
    cbs = _flat_callbacks(kb)
    assert not any(cb.endswith(f":{P_CHAT}") for _, cb in cbs)
    assert any(cb == f"m:vinculos:lc:{P_CHAT}:{S_CHAT}" for _, cb in cbs)
    assert any(cb == "m:vinculos:lp:0" for _, cb in cbs)

    # 4) Link step 3: confirm screen
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback(f"m:vinculos:lc:{P_CHAT}:{S_CHAT}"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Paso 3 de 3" in text and "Hug Rmz" in text and "Sergio Romero" in text
    cbs = _flat_callbacks(kb)
    assert any(cb == f"m:vinculos:lx:{P_CHAT}:{S_CHAT}" for _, cb in cbs)
    assert any(cb == f"m:vinculos:ls:{P_CHAT}:0" for _, cb in cbs)
    assert any(cb == "m:vinculos" for _, cb in cbs)

    # 5) Link step 4: execute
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback(f"m:vinculos:lx:{P_CHAT}:{S_CHAT}"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Vínculo creado" in text and "Hug Rmz" in text and "Sergio Romero" in text
    assert len(await svc.list_groups()) == 1

    # 6) Home now lists the active link immediately
    await render_vinculos_home(msg, vip_link=svc, show_fn=show)
    text, _ = rendered[-1]
    assert "Hug Rmz" in text and "Sergio Romero" in text

    # 7) Unlink step 1: list active links as inline buttons
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback("m:vinculos:ul:0"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    cbs = _flat_callbacks(kb)
    assert any(cb == f"m:vinculos:ud:{S_CHAT}" for _, cb in cbs)
    assert any(cb == "m:vinculos" for _, cb in cbs)

    # 8) Unlink step 2: detail with Desvincular + Regresar
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback(f"m:vinculos:ud:{S_CHAT}"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Sergio Romero" in text and "Hug Rmz" in text
    cbs = _flat_callbacks(kb)
    assert any(cb == f"m:vinculos:ux:{S_CHAT}" for _, cb in cbs)
    assert any(cb == "m:vinculos:ul:0" for _, cb in cbs)
    assert any(cb == "m:vinculos" for _, cb in cbs)

    # 9) Unlink execute
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback(f"m:vinculos:ux:{S_CHAT}"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Desvinculada" in text
    assert await svc.list_groups() == []
    assert any(cb == "m:vinculos" for _, cb in _flat_callbacks(kb))


@pytest.mark.asyncio
async def test_vinculos_menu_paginates_active_vips():
    from diana.application.ports import VipRecord
    from diana.telegram.handlers.vip_link_menu import dispatch_vinculos_action
    from diana.telegram.keyboards import parse_menu_callback

    vips_list = [
        VipRecord(id=uuid4(), telegram_user_id=1000 + i, display_name=f"VIP {i:02d}")
        for i in range(11)
    ]

    class FakeVips:
        async def list_active(self):
            return list(vips_list)

        async def get_by_telegram_user_id(self, tg):
            return next((v for v in vips_list if v.telegram_user_id == tg), None)

    store = _MemLinkStore({v.id: v for v in vips_list})
    svc = VipLinkService(
        store=store,  # type: ignore[arg-type]
        vips=FakeVips(),
        resolver=LinkedAccountResolver(store, enabled=True),  # type: ignore[arg-type]
        enabled=True,
    )
    rendered: list[tuple[str, object]] = []

    async def show(_msg, text, kb):
        rendered.append((text, kb))

    msg = MagicMock()
    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback("m:vinculos:lp:0"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Página 1 de 2" in text
    assert any(cb == "m:vinculos:lp:1" for _, cb in _flat_callbacks(kb))

    await dispatch_vinculos_action(
        msg,
        parsed=parse_menu_callback("m:vinculos:lp:1"),  # type: ignore[arg-type]
        vips=FakeVips(),  # type: ignore[arg-type]
        vip_link=svc,
        show_fn=show,
    )
    text, kb = rendered[-1]
    assert "Página 2 de 2" in text
    assert any(cb == "m:vinculos:lp:0" for _, cb in _flat_callbacks(kb))

