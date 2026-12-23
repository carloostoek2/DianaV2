"""Owner notifier draft markup includes turn_id action codes."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from diana.application.ports import (
    DraftNotification,
    EscalationNotification,
    LinkNotification,
)
from diana.telegram.keyboards import encode_callback, parse_callback
from diana.telegram.notifier import AiogramOwnerNotifier


def test_callback_encode_parse_roundtrip() -> None:
    tid = uuid4()
    for action in ("approve", "correct", "escalate"):
        data = encode_callback(action, tid)
        assert len(data.encode()) <= 64
        parsed = parse_callback(data)
        assert parsed == (action, tid)


@pytest.mark.asyncio
async def test_notify_draft_includes_markup_with_turn_id() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=9))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    mid = await notifier.notify_draft(
        DraftNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="hi",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
        )
    )
    assert mid == 9
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == 999
    markup = kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert any(f"a:{turn_id}" == d for d in flat)
    assert any(f"c:{turn_id}" == d for d in flat)
    assert any(f"e:{turn_id}" == d for d in flat)
    assert not any((d or "").startswith("gd:") or (d or "").startswith("rp:") for d in flat)


@pytest.mark.asyncio
async def test_notify_draft_quality_row_when_flagged() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=9))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_draft(
        DraftNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="hi",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
            show_quality_feedback=True,
        )
    )
    markup = bot.send_message.await_args.kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert any(f"gd:{turn_id}" == d for d in flat)
    assert any(f"rp:{turn_id}" == d for d in flat)


@pytest.mark.asyncio
async def test_notify_escalation_sends_dm() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    await notifier.notify_escalation(
        EscalationNotification(
            turn_id=uuid4(),
            chat_id=42,
            reason="forbidden",
            tipo="palabra_prohibida",
        )
    )
    bot.send_message.assert_awaited_once()

@pytest.mark.asyncio
async def test_notify_escalation_uses_vip_name_and_readable_reason() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_escalation(
        EscalationNotification(
            turn_id=turn_id,
            chat_id=42,
            reason="frustracion_directa",
            tipo="frustracion_directa",
            vip_text="estoy molesta",
            vip_display_name="María",
        )
    )
    kwargs = bot.send_message.await_args.kwargs
    body = kwargs["text"]
    assert "Escalación" in body
    assert "María" in body
    assert "Motivo:" in body
    assert "Frustración directa (VIP molesta)" in body
    assert "estoy molesta" in body
    # No raw UUIDs, chat ids, or machine tokens in the owner-facing DM.
    assert str(turn_id) not in body
    assert "chat=" not in body
    assert "turn=" not in body
    assert "reason=" not in body
    assert "frustracion_directa" not in body


@pytest.mark.asyncio
async def test_notify_doctrine_uses_vip_name_and_readable_reason() -> None:
    from diana.application.ports import DoctrineNotification

    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=11))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_doctrine(
        DoctrineNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="¿Hay descuento por volumen?",
            draft_text="borrador",
            evaluation_summary="",
            reason="doctrine_not_found",
            business_connection_id="bc",
            vip_display_name="María",
        )
    )
    text = bot.send_message.await_args.kwargs["text"]
    assert "Consulta de doctrina" in text
    assert "María" in text
    assert "Motivo:" in text
    assert "regla de negocio" in text.lower()
    assert str(turn_id) not in text
    assert "Chat:" not in text
    assert "doctrine_not_found" not in text


def test_escalation_callback_encode_parse_roundtrip() -> None:
    from diana.telegram.keyboards import (
        encode_escalation_callback,
        parse_escalation_callback,
    )

    tid = uuid4()
    for action in ("trace", "fp", "reply"):
        data = encode_escalation_callback(action, tid)
        assert len(data.encode()) <= 64
        assert parse_escalation_callback(data) == (action, tid)


@pytest.mark.asyncio
async def test_notify_escalation_includes_action_buttons() -> None:
    from diana.telegram.keyboards import parse_escalation_callback

    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_escalation(
        EscalationNotification(
            turn_id=turn_id,
            chat_id=42,
            reason="risk_high",
            tipo="risk_high",
            vip_text="algo",
        )
    )
    kwargs = bot.send_message.await_args.kwargs
    markup = kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    actions = {parse_escalation_callback(d)[0] for d in flat}
    assert actions == {"trace", "fp", "reply"}


@pytest.mark.asyncio
async def test_notify_link_includes_approved_copy_and_buttons() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=7))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    mid = await notifier.notify_link(
        LinkNotification(display_name="Ana", username="ana_vip", event_id="evt-1")
    )
    assert mid == 7
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == 999
    body = kwargs["text"]
    assert body == (
        "⚠️ ATENCIÓN ⚠️\n"
        "El suscriptor Ana @ana_vip ha sido expulsado del Canal VIP. "
        "¿Quieres inhabilitarlo aquí?"
    )
    markup = kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert flat == ["link:expel:evt-1", "link:disable:evt-1", "link:keep:evt-1"]


@pytest.mark.asyncio
async def test_notify_link_normalizes_at_prefixed_username() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=7))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    await notifier.notify_link(
        LinkNotification(display_name="Ana", username="@ana", event_id="evt-1")
    )
    body = bot.send_message.await_args.kwargs["text"]
    assert "Ana @ana" in body
    assert "Ana @@ana" not in body


@pytest.mark.asyncio
async def test_notify_link_without_username_shows_display_name_only() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=7))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    await notifier.notify_link(
        LinkNotification(display_name="Ana", username=None, event_id="evt-1")
    )
    kwargs = bot.send_message.await_args.kwargs
    body = kwargs["text"]
    assert "Ana" in body
    assert "@" not in body



@pytest.mark.asyncio
async def test_notify_doctrine_shows_original_message_then_proposal() -> None:
    """AGENTS §4.5: DM shows the ORIGINAL message as context first, then the
    system proposal (rule + reply), then the action buttons."""
    from diana.application.ports import DoctrineNotification

    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=11))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_doctrine(
        DoctrineNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="¿Hay descuento por volumen?",
            draft_text="borrador original del bot",
            evaluation_summary="",
            reason="doctrine_not_found",
            business_connection_id="bc",
            proposed_rule="Ofrecer 10% si piden 3 o más",
            proposed_reply="Sí, con 3 o más te hago 10%",
            proposal_source="gray_zone_proposal",
        )
    )
    text = bot.send_message.await_args.kwargs["text"]
    # Context first, clearly labeled.
    assert "Mensaje original" in text
    assert "¿Hay descuento por volumen?" in text
    # Then the proposal, labeled as suggestion.
    assert "Propuesta del sistema" in text
    assert "Ofrecer 10% si piden 3 o más" in text
    assert "Sí, con 3 o más te hago 10%" in text
    assert "sugerencia" in text.lower()
    # The button adopts the RULE, not the reply.
    assert "Usar regla propuesta" in text
    markup = bot.send_message.await_args.kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert any(d.startswith("dp:") for d in flat)


@pytest.mark.asyncio
async def test_notify_doctrine_without_proposal_has_classic_keyboard() -> None:
    """No proposal ⇒ classic keyboard (dr:/de:), no dp: button."""
    from diana.application.ports import DoctrineNotification

    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=12))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_doctrine(
        DoctrineNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="hola",
            draft_text="draft",
            evaluation_summary="",
            reason="doctrine_not_found",
            business_connection_id="bc",
        )
    )
    text = bot.send_message.await_args.kwargs["text"]
    assert "Propuesta del sistema" not in text
    markup = bot.send_message.await_args.kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert not any(d.startswith("dp:") for d in flat)
    assert any(d.startswith("dr:") for d in flat)
    assert any(d.startswith("de:") for d in flat)


# --- Image vision: photo attached to the draft DM ----------------------------


@pytest.mark.asyncio
async def test_notify_draft_with_photo_sends_photo_then_text_with_markup() -> None:
    """Vision: the VIP photo goes above the draft; the text keeps the buttons."""
    bot = MagicMock()
    bot.send_photo = AsyncMock(return_value=SimpleNamespace(message_id=1))
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=2))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    mid = await notifier.notify_draft(
        DraftNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="[imagen: una foto del plato]",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
            photo_file_id="big",
        )
    )
    # The returned id is the TEXT message (the one with the action buttons),
    # because edit_draft/void_draft target it.
    assert mid == 2
    bot.send_photo.assert_awaited_once_with(
        chat_id=999, photo="big", caption="📸 Foto del mensaje del VIP"
    )
    kwargs = bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == 999
    assert "draft" in kwargs["text"]
    assert kwargs["reply_markup"] is not None


@pytest.mark.asyncio
async def test_notify_draft_photo_failure_does_not_break_approval() -> None:
    """A stale/invalid file_id must never break the approval flow."""
    bot = MagicMock()
    bot.send_photo = AsyncMock(side_effect=RuntimeError("file expired"))
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=5))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    mid = await notifier.notify_draft(
        DraftNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text="x",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
            photo_file_id="stale",
        )
    )
    assert mid == 5
    bot.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_draft_without_photo_never_sends_photo() -> None:
    bot = MagicMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=9))
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    await notifier.notify_draft(
        DraftNotification(
            turn_id=uuid4(),
            chat_id=42,
            vip_text="hi",
            draft_text="draft",
            reason="ok",
            business_connection_id="bc",
        )
    )
    bot.send_photo.assert_not_called()


# --- Telegram 4096 limit: long VIP bursts must still reach the owner ---------


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _visible_text(html_text: str) -> str:
    import html
    import re

    return html.unescape(re.sub(r"<[^>]+>", "", html_text))


@pytest.mark.asyncio
async def test_notify_draft_long_burst_splits_and_buttons_land_on_last() -> None:
    """A 13-message burst over 4096 chars must not make Telegram reject the DM.

    Every chunk stays under Telegram's limit, the complete VIP context is
    delivered across the chunks, and the actionable keyboard stays on the last
    message returned as owner_message_id.
    """
    burst = "(el VIP envió 13 mensajes seguidos)\n" + "\n".join(
        f"[{i}/13] FLOJO{i:02d} " + ("mensaje largo del vip " * 25)
        for i in range(1, 14)
    )
    assert _utf16_len(burst) > 4096

    ids = iter(range(100, 120))
    bot = MagicMock()
    bot.send_message = AsyncMock(
        side_effect=lambda **_: SimpleNamespace(message_id=next(ids))
    )
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()

    mid = await notifier.notify_draft(
        DraftNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text=burst,
            draft_text="Borrador cortito para el VIP",
            reason="ok",
            business_connection_id="bc",
        )
    )

    calls = bot.send_message.await_args_list
    assert len(calls) >= 2
    assert mid == 100 + len(calls) - 1
    for call in calls:
        assert _utf16_len(call.kwargs["text"]) <= 4096
    assert calls[-1].kwargs["reply_markup"] is not None
    for call in calls[:-1]:
        assert call.kwargs.get("reply_markup") is None
    combined_visible = "\n".join(_visible_text(c.kwargs["text"]) for c in calls)
    assert "FLOJO01" in combined_visible
    assert "FLOJO13" in combined_visible
    assert "Borrador cortito para el VIP" in combined_visible


@pytest.mark.asyncio
async def test_notify_escalation_long_vip_text_splits_with_buttons_on_last() -> None:
    from diana.telegram.keyboards import parse_escalation_callback

    huge = "inicio " + ("texto muy largo del vip " * 400) + " final"
    assert _utf16_len(huge) > 4096
    ids = iter(range(200, 220))
    bot = MagicMock()
    bot.send_message = AsyncMock(
        side_effect=lambda **_: SimpleNamespace(message_id=next(ids))
    )
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_escalation(
        EscalationNotification(
            turn_id=turn_id,
            chat_id=42,
            reason="risk_high",
            tipo="risk_high",
            vip_text=huge,
        )
    )
    calls = bot.send_message.await_args_list
    assert len(calls) >= 2
    for call in calls:
        assert _utf16_len(call.kwargs["text"]) <= 4096
    markup = calls[-1].kwargs["reply_markup"]
    flat = [btn.callback_data for row in markup.inline_keyboard for btn in row]
    assert {parse_escalation_callback(d)[0] for d in flat} == {"trace", "fp", "reply"}
    body = "\n".join(c.kwargs["text"] for c in calls)
    assert "inicio" in body and "final" in body


@pytest.mark.asyncio
async def test_notify_doctrine_long_vip_text_splits_with_keyboard_on_last() -> None:
    from diana.application.ports import DoctrineNotification

    huge = "pregunta " + ("contexto extenso del vip " * 400) + " cierre"
    assert _utf16_len(huge) > 4096
    ids = iter(range(300, 320))
    bot = MagicMock()
    bot.send_message = AsyncMock(
        side_effect=lambda **_: SimpleNamespace(message_id=next(ids))
    )
    notifier = AiogramOwnerNotifier(bot, owner_telegram_id=999)
    turn_id = uuid4()
    await notifier.notify_doctrine(
        DoctrineNotification(
            turn_id=turn_id,
            chat_id=42,
            vip_text=huge,
            draft_text="borrador",
            evaluation_summary="",
            reason="doctrine_not_found",
            business_connection_id="bc",
        )
    )
    calls = bot.send_message.await_args_list
    assert len(calls) >= 2
    for call in calls:
        assert _utf16_len(call.kwargs["text"]) <= 4096
    assert calls[-1].kwargs["reply_markup"] is not None
    body = "\n".join(c.kwargs["text"] for c in calls)
    assert "pregunta" in body and "cierre" in body
    assert "borrador" in body
