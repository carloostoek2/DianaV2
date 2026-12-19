"""End-to-end unit tests for audio transcription in the business handler and /health."""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aiogram.types import Audio, Chat, Message, User, VideoNote, Voice

from diana.application.audio_transcription_service import AudioTranscriptionResult
from diana.application.ports import VipInboundMessage
from diana.application.video_vision_service import VideoVisionResult
from diana.composition import _build_vision_health
from diana.config.settings import Settings
from diana.telegram.handlers.business import build_business_router


def _voice_message(
    *,
    file_id: str = "voice-1",
    file_size: int | None = 12_000,
    mime_type: str | None = "audio/ogg",
    caption: str | None = None,
) -> Message:
    return Message(
        message_id=20,
        date=0,
        chat=Chat(id=42, type="private"),
        from_user=User(id=111, is_bot=False, first_name="Vip"),
        voice=Voice(
            file_id=file_id,
            file_unique_id="vu1",
            duration=5,
            file_size=file_size,
            mime_type=mime_type,
        ),
        caption=caption,
        business_connection_id="bc-1",
    )


def _audio_message(
    *,
    file_id: str = "audio-1",
    file_size: int | None = 50_000,
    mime_type: str | None = "audio/mpeg",
    file_name: str | None = "nota.mp3",
    caption: str | None = None,
) -> Message:
    return Message(
        message_id=21,
        date=0,
        chat=Chat(id=42, type="private"),
        from_user=User(id=111, is_bot=False, first_name="Vip"),
        audio=Audio(
            file_id=file_id,
            file_unique_id="au1",
            duration=10,
            file_size=file_size,
            mime_type=mime_type,
            file_name=file_name,
        ),
        caption=caption,
        business_connection_id="bc-1",
    )


def _video_note_message(*, file_id: str = "vnote-1", file_size: int | None = 100_000) -> Message:
    return Message(
        message_id=22,
        date=0,
        chat=Chat(id=42, type="private"),
        from_user=User(id=111, is_bot=False, first_name="Vip"),
        video_note=VideoNote(
            file_id=file_id,
            file_unique_id="vn1",
            length=240,
            duration=6,
            file_size=file_size,
        ),
        business_connection_id="bc-1",
    )


def _make_orchestrator() -> AsyncMock:
    orch = AsyncMock()
    orch.handle_vip_message = AsyncMock(return_value=uuid4())
    return orch


def _make_audio_service(*, enabled: bool = True, result: AudioTranscriptionResult | None = None) -> AsyncMock:
    svc = AsyncMock()
    svc.enabled = enabled
    svc.transcribe = AsyncMock(
        return_value=result
        or AudioTranscriptionResult(enabled=True, transcript="hola, ya pagué", backend="colab")
    )
    svc.transcribe_video_note = AsyncMock(
        return_value=result
        or AudioTranscriptionResult(enabled=True, transcript="saludos desde acá", backend="colab")
    )
    return svc


def _make_video_vision(*, enabled: bool = True, result: VideoVisionResult | None = None) -> AsyncMock:
    svc = AsyncMock()
    svc.enabled = enabled
    svc.analyze = AsyncMock(
        return_value=result
        or VideoVisionResult(enabled=True, sensitive=False, description="persona saludando")
    )
    return svc


async def _dispatch(router, message: Message, *, channel_type: str = "vip") -> None:
    handler = router.business_message.handlers[0].callback
    await handler(
        message,
        business_connection_id="bc-1",
        vip_id=uuid4() if channel_type == "vip" else None,
        channel_type=channel_type,
        atencion_limit_counted=False,
    )


@pytest.mark.asyncio
async def test_voice_transcribed_sets_text_and_attaches_file_id() -> None:
    orch = _make_orchestrator()
    audio_svc = _make_audio_service()
    downloader = AsyncMock(return_value=b"ogg-bytes")
    router = build_business_router(
        orchestrator=orch,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _voice_message(caption="escucha esto"))

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == '[voz: "hola, ya pagué"] escucha esto'
    assert inbound.audio_file_id == "voice-1"
    assert inbound.audio_kind == "voice"
    assert inbound.media_unverified is False
    downloader.assert_awaited_once_with("voice-1")
    audio_svc.transcribe.assert_awaited_once_with(
        b"ogg-bytes", filename="voice.ogg", mime_type="audio/ogg"
    )


@pytest.mark.asyncio
async def test_audio_atencion_channel_transcribes() -> None:
    orch = _make_orchestrator()
    audio_svc = _make_audio_service(
        result=AudioTranscriptionResult(enabled=True, transcript="duda de acceso", backend="replicate")
    )
    downloader = AsyncMock(return_value=b"mp3-bytes")
    router = build_business_router(
        orchestrator=orch,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _audio_message(), channel_type="atencion")

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == '[audio: "duda de acceso"]'
    assert inbound.audio_file_id == "audio-1"
    assert inbound.audio_kind == "audio"
    assert inbound.media_unverified is False


@pytest.mark.asyncio
async def test_voice_failure_fail_open_keeps_file_id_and_marks_unverified() -> None:
    orch = _make_orchestrator()
    audio_svc = _make_audio_service()
    audio_svc.transcribe.side_effect = RuntimeError("boom")
    downloader = AsyncMock(return_value=b"ogg-bytes")
    router = build_business_router(
        orchestrator=orch,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _voice_message())

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == "[voz]"
    assert inbound.audio_file_id == "voice-1"
    assert inbound.audio_kind == "voice"
    assert inbound.media_unverified is True


@pytest.mark.asyncio
async def test_voice_disabled_still_attaches_file_id_without_download() -> None:
    orch = _make_orchestrator()
    downloader = AsyncMock(return_value=b"should-not-download")
    router = build_business_router(
        orchestrator=orch,
        audio_transcription=None,
        media_downloader=downloader,
    )
    await _dispatch(router, _voice_message())

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == "[voz]"
    assert inbound.audio_file_id == "voice-1"
    assert inbound.audio_kind == "voice"
    assert inbound.media_unverified is True
    downloader.assert_not_awaited()


@pytest.mark.asyncio
async def test_voice_too_large_skips_download_and_keeps_file_id() -> None:
    orch = _make_orchestrator()
    audio_svc = _make_audio_service()
    downloader = AsyncMock()
    router = build_business_router(
        orchestrator=orch,
        audio_transcription=audio_svc,
        media_downloader=downloader,
        max_audio_bytes=1024,
    )
    await _dispatch(router, _voice_message(file_size=4096))

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == "[voz]"
    assert inbound.audio_file_id == "voice-1"
    assert inbound.audio_kind == "voice"
    assert inbound.media_unverified is True
    downloader.assert_not_awaited()


@pytest.mark.asyncio
async def test_video_note_combines_vision_and_audio_with_single_download() -> None:
    orch = _make_orchestrator()
    video_svc = _make_video_vision()
    audio_svc = _make_audio_service()
    downloader = AsyncMock(return_value=b"mp4-bytes")
    router = build_business_router(
        orchestrator=orch,
        video_vision=video_svc,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _video_note_message())

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == '[video: persona saludando | audio: "saludos desde acá"]'
    assert inbound.audio_file_id == "vnote-1"
    assert inbound.audio_kind == "video_note"
    assert inbound.media_unverified is False
    downloader.assert_awaited_once_with("vnote-1")
    video_svc.analyze.assert_awaited_once_with(b"mp4-bytes", mime_type="video/mp4")
    audio_svc.transcribe_video_note.assert_awaited_once_with(b"mp4-bytes", mime_type="video/mp4")


@pytest.mark.asyncio
async def test_video_note_audio_only_without_vision_stays_unverified() -> None:
    """Owner decision: if visual description is missing, send to approval queue."""
    orch = _make_orchestrator()
    audio_svc = _make_audio_service()
    downloader = AsyncMock(return_value=b"mp4-bytes")
    router = build_business_router(
        orchestrator=orch,
        video_vision=None,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _video_note_message())

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == '[video: audio: "saludos desde acá"]'
    assert inbound.audio_file_id == "vnote-1"
    assert inbound.audio_kind == "video_note"
    assert inbound.media_unverified is True


@pytest.mark.asyncio
async def test_video_note_no_audio_track_with_vision_ok_is_verified() -> None:
    orch = _make_orchestrator()
    video_svc = _make_video_vision()
    audio_svc = _make_audio_service(
        result=AudioTranscriptionResult(enabled=True, no_audio=True, reason="no_audio")
    )
    downloader = AsyncMock(return_value=b"mp4-bytes")
    router = build_business_router(
        orchestrator=orch,
        video_vision=video_svc,
        audio_transcription=audio_svc,
        media_downloader=downloader,
    )
    await _dispatch(router, _video_note_message())

    inbound: VipInboundMessage = orch.handle_vip_message.call_args.args[0]
    assert inbound.text == "[video: persona saludando]"
    assert inbound.media_unverified is False


def test_build_vision_health_includes_audio_block() -> None:
    settings = Settings(
        telegram_bot_token="123:abc",
        owner_telegram_id=1,
        database_url="postgresql+asyncpg://u:p@localhost/d",
        feature_audio_transcription_enabled=True,
    )
    health_off = _build_vision_health(
        settings,
        image_ready=False,
        video_ready=False,
        captioner_ready=False,
        audio_ready=False,
        audio_backend_ready=False,
    )
    assert health_off["ok"] is False
    assert health_off["audio"]["flag"] is True
    assert health_off["audio"]["ok"] is False
    assert "no_audio_backend" in health_off["audio"]["problems"]

    health_ok = _build_vision_health(
        settings,
        image_ready=False,
        video_ready=False,
        captioner_ready=False,
        audio_ready=True,
        audio_backend_ready=True,
        audio_colab_ready=True,
        audio_replicate_ready=True,
    )
    assert health_ok["audio"]["ok"] is True
    assert health_ok["audio"]["colab_configured"] is True
    assert health_ok["audio"]["replicate_configured"] is True
