"""Unit tests for Telethon mark-as-listened and Colab cold-start delay subtraction."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from aiogram.types import Chat, Message, User, Voice

from diana.application.audio_transcription_service import AudioTranscriptionResult
from diana.application.media_text import is_audio_transcribed_text
from diana.application.ports import DeliveryContext, VipInboundMessage
from diana.behavior.engine import BehaviorEngine
from diana.behavior.fake import FakeTelegramActuator, FixedDelayPolicy, ImmediateClock
from diana.infrastructure.telethon.content_reader import TelethonContentReader
from diana.telegram.handlers.business import build_business_router


@pytest.mark.asyncio
async def test_telethon_content_reader_calls_read_message_contents_and_disconnects() -> None:
    captured: list[object] = []
    client = MagicMock()
    client.connect = AsyncMock()
    client.disconnect = AsyncMock()
    client.is_user_authorized = AsyncMock(return_value=True)

    async def _call(req: object) -> None:
        captured.append(req)

    client.side_effect = _call

    reader = TelethonContentReader(
        api_id=123,
        api_hash="hash",
        session_path="/tmp/fake.session",
        client_factory=lambda *_: client,
    )
    await reader.mark_listened(42, 999)

    assert len(captured) == 1
    assert list(captured[0].id) == [999]
    client.connect.assert_awaited_once()
    client.disconnect.assert_awaited_once()


@pytest.mark.asyncio
async def test_telethon_content_reader_disconnects_on_error() -> None:
    client = MagicMock()
    client.connect = AsyncMock()
    client.disconnect = AsyncMock()
    client.is_user_authorized = AsyncMock(return_value=False)

    reader = TelethonContentReader(
        api_id=123,
        api_hash="hash",
        session_path="/tmp/fake",
        client_factory=lambda *_: client,
    )
    with pytest.raises(RuntimeError, match="not authorized"):
        await reader.mark_listened(42, 999)

    client.disconnect.assert_awaited_once()


class _FakeDeliveries:
    async def insert_pending(self, record: object) -> None:
        return None

    async def update_status(self, delivery_id: object, status: str, **_: object) -> bool:
        return True


@pytest.mark.asyncio
async def test_behavior_engine_marks_listened_after_read_only_when_flag_set() -> None:
    order: list[str] = []
    actuator = FakeTelegramActuator()
    orig_read = actuator.read_business_message

    async def _read(*args, **kwargs):
        order.append("read")
        return await orig_read(*args, **kwargs)

    actuator.read_business_message = _read  # type: ignore[method-assign]

    reader = AsyncMock()

    async def _mark(chat_id: int, message_id: int):
        order.append(f"listened:{chat_id}:{message_id}")

    reader.mark_listened = AsyncMock(side_effect=_mark)

    engine = BehaviorEngine(
        actuator,
        _FakeDeliveries(),
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(initial=0.0, typing=0.0, pre_read=0.0, post_read=0.0),
        content_reader=reader,
    )

    # Flag False -> never calls content_reader
    res_false = await engine.deliver(
        ["ok"],
        DeliveryContext(
            chat_id=42,
            business_connection_id="bc-1",
            telegram_message_id=10,
            skip_initial_delay=True,
            mark_media_listened=False,
        ),
        uuid4(),
    )
    assert res_false.success is True
    assert order == ["read"]

    # Flag True -> read first, then mark_listened
    order.clear()
    res_true = await engine.deliver(
        ["ok"],
        DeliveryContext(
            chat_id=42,
            business_connection_id="bc-1",
            telegram_message_id=11,
            skip_initial_delay=True,
            mark_media_listened=True,
        ),
        uuid4(),
    )
    assert res_true.success is True
    assert order == ["read", "listened:42:11"]


@pytest.mark.asyncio
async def test_behavior_engine_content_read_error_never_fails_delivery() -> None:
    reader = AsyncMock()
    reader.mark_listened = AsyncMock(side_effect=RuntimeError("telethon down"))

    engine = BehaviorEngine(
        FakeTelegramActuator(),
        _FakeDeliveries(),
        clock=ImmediateClock(),
        delay_policy=FixedDelayPolicy(initial=0.0, typing=0.0, pre_read=0.0, post_read=0.0),
        content_reader=reader,
    )
    res = await engine.deliver(
        ["hola"],
        DeliveryContext(
            chat_id=42,
            business_connection_id="bc-1",
            telegram_message_id=12,
            skip_initial_delay=True,
            mark_media_listened=True,
        ),
        uuid4(),
    )
    assert res.success is True
    reader.mark_listened.assert_awaited_once_with(42, 12)


@pytest.mark.parametrize(
    ("text", "kind", "expected"),
    [
        ('[voz: "hola"]', "voice", True),
        ("[voz]", "voice", False),
        ('[audio: "nota"]', "audio", True),
        ("[audio]", "audio", False),
        ('[video: saludando | audio: "hola"]', "video_note", True),
        ('[video: audio: "hola"]', "video_note", True),
        ("[video: saludando]", "video_note", False),
        ("[video]", "video_note", False),
        ("texto normal", None, False),
    ],
)
def test_is_audio_transcribed_text(text: str, kind: str | None, expected: bool) -> None:
    assert is_audio_transcribed_text(text, kind) is expected


@pytest.mark.asyncio
async def test_business_handler_tracks_transcription_elapsed_and_flag() -> None:
    orch = AsyncMock()
    orch.handle_vip_message = AsyncMock(return_value=uuid4())

    async def _slow_transcribe(*args, **kwargs):
        await asyncio.sleep(0.05)
        return AudioTranscriptionResult(enabled=True, transcript="hola", backend="colab")

    audio_svc = AsyncMock()
    audio_svc.enabled = True
    audio_svc.transcribe = AsyncMock(side_effect=_slow_transcribe)

    router = build_business_router(
        orchestrator=orch,
        audio_transcription=audio_svc,
        media_downloader=AsyncMock(return_value=b"ogg"),
    )
    msg = Message(
        message_id=77,
        date=0,
        chat=Chat(id=42, type="private"),
        from_user=User(id=111, is_bot=False, first_name="Vip"),
        voice=Voice(file_id="v77", file_unique_id="vu77", duration=3, file_size=5000),
        business_connection_id="bc-1",
    )
    await router.business_message.handlers[0].callback(
        msg,
        business_connection_id="bc-1",
        vip_id=uuid4(),
        channel_type="vip",
        atencion_limit_counted=False,
    )
    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.audio_transcribed is True
    assert inbound.elapsed_delay_seconds >= 0.04


@pytest.mark.asyncio
async def test_pre_delay_subtracts_elapsed_delay_and_clamps_zero() -> None:
    from contextlib import asynccontextmanager
    from diana.application.turn_orchestrator import TurnOrchestrator

    sleeps: list[float] = []

    async def _sleep(seconds: float) -> None:
        sleeps.append(seconds)

    @asynccontextmanager
    async def _scope(_chat_id: int):
        yield

    orch = object.__new__(TurnOrchestrator)
    orch._feature_sandbox_auto_send = False
    orch._sandbox_active = lambda _cid: False
    orch._should_enforce_daily_limit = lambda _inc: False
    orch._append_vip_history_if_persist = AsyncMock()
    orch._coordinator = SimpleNamespace(
        chat_scope=_scope,
        bump_vip_epoch=lambda _cid: 1,
        is_vip_epoch_current=lambda _cid, _ep: True,
    )
    orch._mint_turn_for_inbound = AsyncMock(return_value=(uuid4(), False))
    orch._resolve_effective_mode = AsyncMock(return_value="autonomous")
    orch._delay_policy = SimpleNamespace(initial_delay_seconds=lambda _mode: 120.0)
    orch._persist_pre_delay_timer = AsyncMock(return_value=None)
    orch._runtime_timers = None
    orch._sleep_seconds = _sleep
    orch._run_after_pre_delay = AsyncMock(return_value=uuid4())

    await orch.handle_vip_message(
        VipInboundMessage(
            chat_id=42,
            text='[voz: "hola"]',
            telegram_message_id=10,
            business_connection_id="bc-1",
            audio_kind="voice",
            audio_transcribed=True,
            elapsed_delay_seconds=65.0,
        )
    )
    assert sleeps == [pytest.approx(55.0)]

    sleeps.clear()
    await orch.handle_vip_message(
        VipInboundMessage(
            chat_id=42,
            text='[voz: "hola"]',
            telegram_message_id=11,
            business_connection_id="bc-1",
            audio_kind="voice",
            audio_transcribed=True,
            elapsed_delay_seconds=150.0,
        )
    )
    assert sleeps == []


@pytest.mark.asyncio
async def test_instant_delivery_marks_read_and_listened_when_requested() -> None:
    order: list[str] = []
    actuator = FakeTelegramActuator()
    orig_read = actuator.read_business_message
    orig_send = actuator.send_message

    async def _read(*args, **kwargs):
        order.append("read")
        return await orig_read(*args, **kwargs)

    async def _send(*args, **kwargs):
        order.append("send")
        return await orig_send(*args, **kwargs)

    actuator.read_business_message = _read  # type: ignore[method-assign]
    actuator.send_message = _send  # type: ignore[method-assign]

    reader = AsyncMock()

    async def _mark(chat_id: int, message_id: int):
        order.append(f"listened:{chat_id}:{message_id}")

    reader.mark_listened = AsyncMock(side_effect=_mark)

    clock = ImmediateClock()
    engine = BehaviorEngine(
        actuator,
        _FakeDeliveries(),
        clock=clock,
        delay_policy=FixedDelayPolicy(initial=120.0, typing=5.0, pre_read=1.0, post_read=2.0),
        content_reader=reader,
    )
    res = await engine.deliver(
        ["ok"],
        DeliveryContext(
            chat_id=42,
            business_connection_id="bc-1",
            telegram_message_id=88,
            skip_initial_delay=True,
            instant=True,
            mark_read_when_instant=True,
            mark_media_listened=True,
        ),
        uuid4(),
    )
    assert res.success is True
    assert clock.sleeps == []
    assert order == ["read", "listened:42:88", "send"]
