"""Owner commands for linked accounts (same person, several VIP accounts).

/vincular <id_secundaria> <id_principal>  → declare both accounts one person
/desvincular <id>                        → undo (the account goes back to standalone)
/vinculos                                → list current links
"""

from __future__ import annotations

import html
from typing import Any

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from diana.application.linked_accounts import LinkGroup, VipLinkService
from diana.telegram.handlers.admin import is_private_owner_message

_USAGE_LINK = (
    "Uso: /vincular &lt;id_cuenta_secundaria&gt; &lt;id_cuenta_principal&gt;\n"
    "Los ids salen en /list_vips."
)
_USAGE_UNLINK = "Uso: /desvincular &lt;id_cuenta&gt;"

_LINK_REPLIES = {
    "disabled": "Las cuentas vinculadas están apagadas.",
    "not_found": "No encontré una de las dos cuentas entre los VIP.",
    "same_account": "Es la misma cuenta dos veces: no hay nada que vincular.",
    "primary_is_secondary": (
        "La cuenta que pusiste como principal ya es secundaria de otra. "
        "Usa esa otra como principal."
    ),
    "secondary_is_primary": (
        "La cuenta que pusiste como secundaria ya es principal de otro vínculo. "
        "Desvincúlala primero o úsala como principal."
    ),
}


def _name(member: Any) -> str:
    return html.escape(member.display_name or str(member.chat_id))


def format_group(group: LinkGroup) -> str:
    lines = [f"👤 <b>{_name(group.primary)}</b> (principal · {group.primary.chat_id})"]
    for m in group.members[1:]:
        lines.append(f"   ↳ {_name(m)} ({m.chat_id})")
    return "\n".join(lines)


def _parse_ids(text: str, expected: int) -> list[int] | None:
    parts = (text or "").strip().split()[1:]
    if len(parts) != expected:
        return None
    try:
        return [int(p) for p in parts]
    except ValueError:
        return None


def build_vip_link_router(*, service: VipLinkService, owner_telegram_id: int) -> Router:
    router = Router(name="vip_link")

    @router.message(Command("vincular"))
    async def on_link(message: Message, **_: Any) -> None:
        if not is_private_owner_message(message, owner_telegram_id):
            return
        ids = _parse_ids(message.text or "", 2)
        if ids is None:
            await message.answer(_USAGE_LINK, parse_mode="HTML")
            return
        result = await service.link(secondary_tg_id=ids[0], primary_tg_id=ids[1])
        if result.status == "linked" and result.group is not None:
            await message.answer(
                "✅ Listo, ahora son la misma persona:\n"
                f"{format_group(result.group)}\n\n"
                "El bot ve las dos conversaciones juntas, comparte lo que sabe de él "
                "y siempre contesta en la ventana donde escribió.",
                parse_mode="HTML",
            )
            return
        if result.status == "already_linked" and result.group is not None:
            await message.answer(
                f"Ya estaban vinculadas:\n{format_group(result.group)}", parse_mode="HTML"
            )
            return
        await message.answer(_LINK_REPLIES.get(result.status, result.status))

    @router.message(Command("desvincular"))
    async def on_unlink(message: Message, **_: Any) -> None:
        if not is_private_owner_message(message, owner_telegram_id):
            return
        ids = _parse_ids(message.text or "", 1)
        if ids is None:
            await message.answer(_USAGE_UNLINK, parse_mode="HTML")
            return
        result = await service.unlink(tg_id=ids[0])
        replies = {
            "unlinked": "✅ Desvinculada. Cada cuenta vuelve a llevar su conversación por separado.",
            "not_linked": "Esa cuenta no estaba vinculada.",
        }
        await message.answer(
            replies.get(result.status) or _LINK_REPLIES.get(result.status, result.status)
        )

    @router.message(Command("vinculos"))
    async def on_list(message: Message, **_: Any) -> None:
        if not is_private_owner_message(message, owner_telegram_id):
            return
        groups = await service.list_groups()
        if not groups:
            await message.answer("No hay cuentas vinculadas.")
            return
        body = "\n\n".join(format_group(g) for g in groups)
        await message.answer(f"Cuentas vinculadas:\n\n{body}", parse_mode="HTML")

    return router


__all__ = ["build_vip_link_router", "format_group"]
