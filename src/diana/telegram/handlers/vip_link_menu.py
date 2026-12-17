"""Admin-menu inline state machine for linked VIP accounts (Vínculos).

Callback scheme (all under ``m:vinculos`` so ``menu.py`` routes them cleanly,
every payload <= 40 bytes, well below Telegram's 64-byte limit):

* ``m:vinculos``                              → Home: lists active links + actions
* ``m:vinculos:lp:<page>``                    → Link step 1/3: pick primary VIP
* ``m:vinculos:ls:<primary_id>:<page>``       → Link step 2/3: pick secondary VIP
* ``m:vinculos:lc:<primary_id>:<sec_id>``     → Link step 3/3: confirm link
* ``m:vinculos:lx:<primary_id>:<sec_id>``     → Execute link
* ``m:vinculos:ul:<page>``                    → Unlink step 1/2: list active links
* ``m:vinculos:ud:<sec_id>``                  → Unlink step 2/2: detail + confirm
* ``m:vinculos:ux:<sec_id>``                  → Execute unlink
"""

from __future__ import annotations

import math
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from diana.application.linked_accounts import LinkGroup, LinkedMember, VipLinkService
from diana.application.ports import VipRecord, VipStore
from diana.telegram.keyboards import MenuCallback, encode_menu

_PAGE_SIZE = 8

_LINK_ERROR_COPY = {
    "disabled": "Las cuentas vinculadas están apagadas.",
    "not_found": "No encontré una de las dos cuentas entre los VIP.",
    "same_account": "Es la misma cuenta dos veces: no hay nada que vincular.",
    "primary_is_secondary": (
        "La cuenta elegida como principal ya es secundaria de otra. "
        "Usa esa otra como principal."
    ),
    "secondary_is_primary": (
        "La cuenta elegida como secundaria ya es principal de otro vínculo. "
        "Desvincúlala primero o úsala como principal."
    ),
    "already_linked": "Esas cuentas ya estaban vinculadas.",
}


def _member_label(member: LinkedMember) -> str:
    return member.display_name or str(member.chat_id)


def _vip_label(vip: VipRecord) -> str:
    return vip.display_name or str(vip.telegram_user_id)


def _truncate(text: str, max_len: int = 36) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _format_groups_plain(groups: list[LinkGroup]) -> str:
    if not groups:
        return "No hay cuentas vinculadas actualmente."
    blocks: list[str] = []
    for g in groups:
        lines = [f"👤 {_member_label(g.primary)} (principal · {g.primary.chat_id})"]
        for m in g.members[1:]:
            lines.append(f"   ↳ {_member_label(m)} ({m.chat_id})")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _paginate(items: list[Any], page: int) -> tuple[list[Any], int, int]:
    total_pages = max(1, math.ceil(len(items) / _PAGE_SIZE))
    safe_page = max(0, min(page, total_pages - 1))
    start = safe_page * _PAGE_SIZE
    return items[start : start + _PAGE_SIZE], safe_page, total_pages


def _pager_row(
    prefix: str, page: int, total_pages: int
) -> list[InlineKeyboardButton] | None:
    if total_pages <= 1:
        return None
    row: list[InlineKeyboardButton] = []
    if page > 0:
        row.append(
            InlineKeyboardButton(text="⬅️ Anterior", callback_data=f"{prefix}:{page - 1}")
        )
    if page < total_pages - 1:
        row.append(
            InlineKeyboardButton(text="Siguiente ➡️", callback_data=f"{prefix}:{page + 1}")
        )
    return row or None


def _parse_int(raw: str | None) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_pair(extra: str | None) -> tuple[int, int] | None:
    if not extra or ":" not in extra:
        return None
    left, right = extra.split(":", 1)
    a, b = _parse_int(left), _parse_int(right)
    if a is None or b is None:
        return None
    return a, b


def _home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔗 Vincular usuarios",
                    callback_data=encode_menu("vinculos", "lp:0"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔓 Desvincular usuarios",
                    callback_data=encode_menu("vinculos", "ul:0"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 Volver",
                    callback_data=encode_menu("root"),
                )
            ],
        ]
    )


async def render_vinculos_home(
    message: Message,
    *,
    vip_link: VipLinkService | None,
    show_fn: Any,
) -> None:
    """Entry view of Vínculos: lists active links + navigation buttons."""
    if vip_link is None:
        await show_fn(
            message,
            "Las cuentas vinculadas no están disponibles.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="🔙 Volver", callback_data=encode_menu("root"))]
                ]
            ),
        )
        return
    groups = await vip_link.list_groups()
    body = f"🔗 Vínculos\n\n{_format_groups_plain(groups)}"
    await show_fn(message, body, _home_keyboard())


async def _render_pick_primary(
    message: Message,
    *,
    vips: VipStore,
    vip_link: VipLinkService,
    page: int,
    show_fn: Any,
) -> None:
    active = await vips.list_active()
    groups = await vip_link.list_groups()
    secondary_ids = {m.vip_id for g in groups for m in g.members[1:]}
    primary_ids = {g.primary.vip_id for g in groups}

    candidates = [v for v in active if v.id not in secondary_ids]
    candidates.sort(key=lambda v: (_vip_label(v).lower(), v.telegram_user_id))

    if len(active) < 2 or not candidates:
        await show_fn(
            message,
            "🔗 Vincular usuarios (Paso 1 de 3)\n\n"
            "Necesitas al menos dos VIP activos disponibles para crear un vínculo.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔙 Volver a Vínculos",
                            callback_data=encode_menu("vinculos"),
                        )
                    ]
                ]
            ),
        )
        return

    slice_vips, safe_page, total_pages = _paginate(candidates, page)
    rows: list[list[InlineKeyboardButton]] = []
    for vip in slice_vips:
        suffix = " (principal)" if vip.id in primary_ids else ""
        label = _truncate(f"👤 {_vip_label(vip)}{suffix}")
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=encode_menu("vinculos", f"ls:{vip.telegram_user_id}:0"),
                )
            ]
        )
    pager = _pager_row(encode_menu("vinculos", "lp"), safe_page, total_pages)
    if pager:
        rows.append(pager)
    rows.append(
        [
            InlineKeyboardButton(text="🔙 Volver a Vínculos", callback_data=encode_menu("vinculos")),
            InlineKeyboardButton(text="🏠 Menú", callback_data=encode_menu("root")),
        ]
    )
    page_note = f" · Página {safe_page + 1} de {total_pages}" if total_pages > 1 else ""
    text = (
        f"🔗 Vincular usuarios (Paso 1 de 3{page_note})\n\n"
        "Elige la cuenta PRINCIPAL (la que conserva el perfil y el recontacto):"
    )
    await show_fn(message, text, InlineKeyboardMarkup(inline_keyboard=rows))


async def _render_pick_secondary(
    message: Message,
    *,
    vips: VipStore,
    vip_link: VipLinkService,
    primary_tg_id: int,
    page: int,
    show_fn: Any,
) -> None:
    primary = await vips.get_by_telegram_user_id(primary_tg_id)
    if primary is None:
        await _render_pick_primary(message, vips=vips, vip_link=vip_link, page=0, show_fn=show_fn)
        return

    active = await vips.list_active()
    groups = await vip_link.list_groups()
    taken_ids = {m.vip_id for g in groups for m in g.members}
    # A secondary cannot be the primary itself, nor already linked (primary or secondary).
    candidates = [
        v
        for v in active
        if v.telegram_user_id != primary_tg_id and v.id not in taken_ids
    ]
    candidates.sort(key=lambda v: (_vip_label(v).lower(), v.telegram_user_id))

    if not candidates:
        await show_fn(
            message,
            f"🔗 Vincular usuarios (Paso 2 de 3)\n"
            f"Cuenta principal: {_vip_label(primary)}\n\n"
            "No hay otras cuentas VIP libres para elegir como secundaria.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="⬅️ Cambiar principal",
                            callback_data=encode_menu("vinculos", "lp:0"),
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="🔙 Volver a Vínculos",
                            callback_data=encode_menu("vinculos"),
                        )
                    ],
                ]
            ),
        )
        return

    slice_vips, safe_page, total_pages = _paginate(candidates, page)
    rows: list[list[InlineKeyboardButton]] = []
    for vip in slice_vips:
        label = _truncate(f"👤 {_vip_label(vip)}")
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=encode_menu("vinculos", f"lc:{primary_tg_id}:{vip.telegram_user_id}"),
                )
            ]
        )
    pager = _pager_row(
        encode_menu("vinculos", f"ls:{primary_tg_id}"), safe_page, total_pages
    )
    if pager:
        rows.append(pager)
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Cambiar principal",
                callback_data=encode_menu("vinculos", "lp:0"),
            ),
            InlineKeyboardButton(
                text="🔙 Vínculos",
                callback_data=encode_menu("vinculos"),
            ),
        ]
    )
    page_note = f" · Página {safe_page + 1} de {total_pages}" if total_pages > 1 else ""
    text = (
        f"🔗 Vincular usuarios (Paso 2 de 3{page_note})\n"
        f"Cuenta principal: {_vip_label(primary)}\n\n"
        "Ahora elige la cuenta SECUNDARIA:"
    )
    await show_fn(message, text, InlineKeyboardMarkup(inline_keyboard=rows))


async def _render_link_confirm(
    message: Message,
    *,
    vips: VipStore,
    primary_tg_id: int,
    secondary_tg_id: int,
    show_fn: Any,
) -> None:
    primary = await vips.get_by_telegram_user_id(primary_tg_id)
    secondary = await vips.get_by_telegram_user_id(secondary_tg_id)
    p_name = _vip_label(primary) if primary else str(primary_tg_id)
    s_name = _vip_label(secondary) if secondary else str(secondary_tg_id)

    text = (
        "🔗 Confirmar vínculo (Paso 3 de 3)\n\n"
        f"• Principal: {p_name} ({primary_tg_id})\n"
        f"• Secundaria: {s_name} ({secondary_tg_id})\n\n"
        "Ambas cuentas compartirán conversación, memoria y perfil. "
        "El bot siempre responderá en la ventana donde el usuario escriba."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Confirmar vínculo",
                    callback_data=encode_menu("vinculos", f"lx:{primary_tg_id}:{secondary_tg_id}"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Cambiar secundaria",
                    callback_data=encode_menu("vinculos", f"ls:{primary_tg_id}:0"),
                ),
                InlineKeyboardButton(
                    text="⬅️ Cambiar principal",
                    callback_data=encode_menu("vinculos", "lp:0"),
                ),
            ],
            [
                InlineKeyboardButton(
                    text="❌ Cancelar",
                    callback_data=encode_menu("vinculos"),
                )
            ],
        ]
    )
    await show_fn(message, text, kb)


async def _execute_link(
    message: Message,
    *,
    vip_link: VipLinkService,
    primary_tg_id: int,
    secondary_tg_id: int,
    show_fn: Any,
) -> None:
    result = await vip_link.link(
        secondary_tg_id=secondary_tg_id, primary_tg_id=primary_tg_id
    )
    if result.status == "linked" and result.group is not None:
        text = (
            "✅ Vínculo creado.\n\n"
            f"{_format_groups_plain([result.group])}\n\n"
            "El bot ya ve las dos conversaciones juntas y comparte lo que sabe de él."
        )
    else:
        text = _LINK_ERROR_COPY.get(result.status, f"No se pudo vincular ({result.status}).")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔗 Vincular otra cuenta",
                    callback_data=encode_menu("vinculos", "lp:0"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔙 Volver a Vínculos",
                    callback_data=encode_menu("vinculos"),
                ),
                InlineKeyboardButton(
                    text="🏠 Menú",
                    callback_data=encode_menu("root"),
                ),
            ],
        ]
    )
    await show_fn(message, text, kb)


def _flatten_pairs(groups: list[LinkGroup]) -> list[tuple[LinkedMember, LinkedMember]]:
    """Return ``(secondary, primary)`` pairs for every active link."""
    pairs: list[tuple[LinkedMember, LinkedMember]] = []
    for g in groups:
        for sec in g.members[1:]:
            pairs.append((sec, g.primary))
    pairs.sort(key=lambda pair: (_member_label(pair[0]).lower(), pair[0].chat_id))
    return pairs


async def _render_unlink_list(
    message: Message,
    *,
    vip_link: VipLinkService,
    page: int,
    show_fn: Any,
) -> None:
    pairs = _flatten_pairs(await vip_link.list_groups())
    if not pairs:
        await show_fn(
            message,
            "🔓 Desvincular usuarios\n\nNo hay vinculaciones activas.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="🔙 Volver a Vínculos",
                            callback_data=encode_menu("vinculos"),
                        ),
                        InlineKeyboardButton(
                            text="🏠 Menú",
                            callback_data=encode_menu("root"),
                        ),
                    ]
                ]
            ),
        )
        return

    slice_pairs, safe_page, total_pages = _paginate(pairs, page)
    rows: list[list[InlineKeyboardButton]] = []
    for sec, pri in slice_pairs:
        label = _truncate(f"🔓 {_member_label(sec)} → {_member_label(pri)}")
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=encode_menu("vinculos", f"ud:{sec.chat_id}"),
                )
            ]
        )
    pager = _pager_row(encode_menu("vinculos", "ul"), safe_page, total_pages)
    if pager:
        rows.append(pager)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 Volver a Vínculos",
                callback_data=encode_menu("vinculos"),
            ),
            InlineKeyboardButton(text="🏠 Menú", callback_data=encode_menu("root")),
        ]
    )
    page_note = f" · Página {safe_page + 1} de {total_pages}" if total_pages > 1 else ""
    text = (
        f"🔓 Desvincular usuarios{page_note}\n\n"
        "Selecciona la vinculación que deseas separar:"
    )
    await show_fn(message, text, InlineKeyboardMarkup(inline_keyboard=rows))


async def _render_unlink_detail(
    message: Message,
    *,
    vip_link: VipLinkService,
    secondary_tg_id: int,
    show_fn: Any,
) -> None:
    pairs = _flatten_pairs(await vip_link.list_groups())
    match = next((p for p in pairs if p[0].chat_id == secondary_tg_id), None)
    if match is None:
        await show_fn(
            message,
            "Esa vinculación ya no está activa.",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="⬅️ Regresar",
                            callback_data=encode_menu("vinculos", "ul:0"),
                        ),
                        InlineKeyboardButton(
                            text="🔙 Vínculos",
                            callback_data=encode_menu("vinculos"),
                        ),
                    ]
                ]
            ),
        )
        return

    sec, pri = match
    text = (
        "🔓 Detalle del vínculo\n\n"
        f"• Secundaria: {_member_label(sec)} ({sec.chat_id})\n"
        f"• Principal: {_member_label(pri)} ({pri.chat_id})\n\n"
        "Al desvincular, cada cuenta volverá a llevar su conversación, "
        "memoria y perfil por separado."
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔓 Desvincular",
                    callback_data=encode_menu("vinculos", f"ux:{sec.chat_id}"),
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Regresar",
                    callback_data=encode_menu("vinculos", "ul:0"),
                ),
                InlineKeyboardButton(
                    text="🔙 Vínculos",
                    callback_data=encode_menu("vinculos"),
                ),
            ],
        ]
    )
    await show_fn(message, text, kb)


async def _execute_unlink(
    message: Message,
    *,
    vip_link: VipLinkService,
    secondary_tg_id: int,
    show_fn: Any,
) -> None:
    result = await vip_link.unlink(tg_id=secondary_tg_id)
    if result.status == "unlinked":
        text = "✅ Desvinculada. Cada cuenta vuelve a llevar su conversación por separado."
    elif result.status == "not_linked":
        text = "Esa cuenta ya no estaba vinculada."
    else:
        text = _LINK_ERROR_COPY.get(result.status, f"No se pudo desvincular ({result.status}).")

    remaining = await vip_link.list_groups()
    rows: list[list[InlineKeyboardButton]] = []
    if remaining:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔓 Desvincular otra",
                    callback_data=encode_menu("vinculos", "ul:0"),
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔙 Volver a Vínculos",
                callback_data=encode_menu("vinculos"),
            ),
            InlineKeyboardButton(text="🏠 Menú", callback_data=encode_menu("root")),
        ]
    )
    await show_fn(message, text, InlineKeyboardMarkup(inline_keyboard=rows))


async def dispatch_vinculos_action(
    message: Message,
    *,
    parsed: MenuCallback,
    vips: VipStore,
    vip_link: VipLinkService | None,
    show_fn: Any,
) -> None:
    """Route ``m:vinculos:<action>[:<extra>]`` callbacks."""
    if vip_link is None:
        await render_vinculos_home(message, vip_link=None, show_fn=show_fn)
        return

    action = parsed.action
    extra = parsed.extra

    if action == "lp":
        page = _parse_int(extra) or 0
        await _render_pick_primary(
            message, vips=vips, vip_link=vip_link, page=page, show_fn=show_fn
        )
        return

    if action == "ls":
        pair = _parse_pair(extra)
        if pair is None:
            await render_vinculos_home(message, vip_link=vip_link, show_fn=show_fn)
            return
        primary_id, page = pair
        await _render_pick_secondary(
            message,
            vips=vips,
            vip_link=vip_link,
            primary_tg_id=primary_id,
            page=page,
            show_fn=show_fn,
        )
        return

    if action == "lc":
        pair = _parse_pair(extra)
        if pair is None:
            await render_vinculos_home(message, vip_link=vip_link, show_fn=show_fn)
            return
        primary_id, secondary_id = pair
        await _render_link_confirm(
            message,
            vips=vips,
            primary_tg_id=primary_id,
            secondary_tg_id=secondary_id,
            show_fn=show_fn,
        )
        return

    if action == "lx":
        pair = _parse_pair(extra)
        if pair is None:
            await render_vinculos_home(message, vip_link=vip_link, show_fn=show_fn)
            return
        primary_id, secondary_id = pair
        await _execute_link(
            message,
            vip_link=vip_link,
            primary_tg_id=primary_id,
            secondary_tg_id=secondary_id,
            show_fn=show_fn,
        )
        return

    if action == "ul":
        page = _parse_int(extra) or 0
        await _render_unlink_list(message, vip_link=vip_link, page=page, show_fn=show_fn)
        return

    if action == "ud":
        sec_id = _parse_int(extra)
        if sec_id is None:
            await _render_unlink_list(message, vip_link=vip_link, page=0, show_fn=show_fn)
            return
        await _render_unlink_detail(
            message, vip_link=vip_link, secondary_tg_id=sec_id, show_fn=show_fn
        )
        return

    if action == "ux":
        sec_id = _parse_int(extra)
        if sec_id is None:
            await _render_unlink_list(message, vip_link=vip_link, page=0, show_fn=show_fn)
            return
        await _execute_unlink(
            message, vip_link=vip_link, secondary_tg_id=sec_id, show_fn=show_fn
        )
        return

    await render_vinculos_home(message, vip_link=vip_link, show_fn=show_fn)


__all__ = ["dispatch_vinculos_action", "render_vinculos_home"]
