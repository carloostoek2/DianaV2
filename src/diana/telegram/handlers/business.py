"""Business message handler → TurnOrchestrator."""

from __future__ import annotations

import asyncio
import io
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal
from uuid import UUID

from aiogram import Bot, Router
from aiogram.types import Message

from diana.application.audio_transcription_service import (
    AudioTranscriptionResult,
    AudioTranscriptionService,
    record_audio_activity,
)
from diana.application.image_vision_service import (
    ImageVisionResult,
    ImageVisionService,
    record_vision_activity,
)
from diana.application.media_text import (
    SENSITIVE_MARK,
    audio_without_transcript,
    compose_audio_text,
    compose_media_text,
    compose_video_note_text,
    media_without_description,
)
from diana.application.ports import VipInboundMessage
from diana.application.turn_orchestrator import TurnOrchestrator
from diana.application.video_vision_service import (
    VideoVisionResult,
    VideoVisionService,
)
from diana.infrastructure.vision.ocr import (
    OcrUnavailableError,
    detect_image_mime,
)
from diana.telegram.media_tags import (
    inbound_text,
    media_tag,
    requires_media_verification,
)

logger = logging.getLogger("diana.telegram")

MediaDownloader = Callable[[str], Awaitable[bytes]]

# Tope real de la API de Telegram para que un bot descargue un archivo. Un video
# más pesado ni siquiera se puede bajar, así que no se intenta.
_MAX_VIDEO_BYTES = 20 * 1024 * 1024
_DEFAULT_VIDEO_MIME = "video/mp4"
_DEFAULT_VOICE_MIME = "audio/ogg"
_DEFAULT_AUDIO_MIME = "audio/mpeg"
AudioKind = Literal["voice", "audio", "video_note"]


def _audio_file_meta(message: Message) -> tuple[str | None, AudioKind | None]:
    """Telegram file_id y tipo de audio para adjuntar en el borrador de la dueña."""
    voice = getattr(message, "voice", None)
    if voice is not None:
        return voice.file_id, "voice"
    audio = getattr(message, "audio", None)
    if audio is not None:
        return audio.file_id, "audio"
    video_note = getattr(message, "video_note", None)
    if video_note is not None:
        return video_note.file_id, "video_note"
    return None, None


async def download_media_bytes(bot: Bot, file_id: str) -> bytes:
    """Descarga un archivo de Telegram en memoria (nunca se escribe en disco)."""
    file = await bot.get_file(file_id)
    if file.file_path is None:
        raise OcrUnavailableError("telegram file has no download path")
    buffer = io.BytesIO()
    await bot.download_file(file.file_path, destination=buffer)
    return buffer.getvalue()


async def _photo_text_and_id(
    message: Message,
    *,
    vision: ImageVisionService,
    downloader: MediaDownloader,
    tag: str,
    caption: str,
    plain: str,
) -> tuple[str, str | None, bool]:
    """Describe la foto entrante → (texto, file_id para la dueña, sin describir)."""
    file_id = message.photo[-1].file_id  # type: ignore[index]
    try:
        image_bytes = await downloader(file_id)
        mime_type = detect_image_mime(image_bytes)
        result = await vision.analyze(image_bytes, mime_type=mime_type)
    except Exception as exc:
        # Fallo de descarga, decodificación o análisis NO previsto: se cierra
        # (la foto no sale) y se marca sensible, para que la dueña sepa que
        # hay algo que revisar y el fallo quede contado. La foto igual llega
        # a la aprobación para revisión manual.
        logger.warning(
            "image_vision_failed_fail_closed",
            extra={"error_type": type(exc).__name__},
        )
        record_vision_activity("image", "failed")
        return (
            compose_media_text(
                ImageVisionResult(
                    enabled=True, sensitive=True, reason="vision_error"
                ),
                tag=tag,
                caption=caption,
            ),
            file_id,
            True,
        )
    return (
        compose_media_text(result, tag=tag, caption=caption),
        file_id,
        media_without_description(result),
    )


async def _video_text(
    message: Message,
    *,
    video_vision: VideoVisionService,
    downloader: MediaDownloader,
    tag: str,
    caption: str,
    plain: str,
) -> tuple[str, bool]:
    """Describe el video entrante → (texto, sin describir)."""
    video = message.video or message.video_note
    if video is None:
        return plain, True
    declared = getattr(video, "file_size", None)
    if isinstance(declared, int) and declared > _MAX_VIDEO_BYTES:
        logger.info(
            "video_vision_skipped_too_large",
            extra={"file_size": declared},
        )
        return plain, True
    try:
        video_bytes = await downloader(video.file_id)
        mime_type = (getattr(video, "mime_type", None) or _DEFAULT_VIDEO_MIME).strip()
        result = await video_vision.analyze(video_bytes, mime_type=mime_type)
    except Exception as exc:
        # Fallo de descarga o de análisis → etiqueta plana (el video no viaja).
        logger.warning(
            "video_vision_failed_fail_open",
            extra={"error_type": type(exc).__name__},
        )
        record_vision_activity("video", "failed")
        return plain, True
    return (
        compose_media_text(result, tag=tag, caption=caption),
        media_without_description(result),
    )


async def _audio_text_and_id(
    message: Message,
    *,
    audio_transcription: AudioTranscriptionService,
    downloader: MediaDownloader,
    tag: str,
    caption: str,
    plain: str,
    max_audio_bytes: int,
) -> tuple[str, str | None, AudioKind | None, bool, bool]:
    """Transcribe nota de voz o audio → (texto, file_id, kind, sin verificar, transcrito)."""
    voice = getattr(message, "voice", None)
    audio = getattr(message, "audio", None)
    if voice is not None:
        media_obj = voice
        kind: AudioKind = "voice"
        default_mime = _DEFAULT_VOICE_MIME
        default_name = "voice.ogg"
    elif audio is not None:
        media_obj = audio
        kind = "audio"
        default_mime = _DEFAULT_AUDIO_MIME
        default_name = "audio.mp3"
    else:
        return plain, None, None, True, False
    file_id = media_obj.file_id
    declared = getattr(media_obj, "file_size", None)
    if isinstance(declared, int) and declared > max_audio_bytes:
        logger.info(
            "audio_transcription_skipped_too_large",
            extra={"file_size": declared, "audio_kind": kind},
        )
        return plain, file_id, kind, True, False
    try:
        audio_bytes = await downloader(file_id)
        mime_type = (getattr(media_obj, "mime_type", None) or default_mime).strip()
        filename = (getattr(media_obj, "file_name", None) or default_name).strip()
        result = await audio_transcription.transcribe(
            audio_bytes, filename=filename, mime_type=mime_type
        )
    except Exception as exc:
        logger.warning(
            "audio_transcription_failed_fail_open",
            extra={"error_type": type(exc).__name__, "audio_kind": kind},
        )
        record_audio_activity("failed")
        return plain, file_id, kind, True, False
    return (
        compose_audio_text(result, tag=tag, caption=caption),
        file_id,
        kind,
        audio_without_transcript(result),
        bool(result.enabled and bool((result.transcript or "").strip())),
    )


async def _video_note_text_and_id(
    message: Message,
    *,
    video_vision: VideoVisionService | None,
    audio_transcription: AudioTranscriptionService | None,
    downloader: MediaDownloader,
    tag: str,
    caption: str,
    plain: str,
    max_bytes: int,
) -> tuple[str, str | None, AudioKind | None, bool, bool]:
    """Analiza video circular (visión + transcripción) descargando una sola vez."""
    video_note = getattr(message, "video_note", None)
    if video_note is None:
        return plain, None, None, True, False
    file_id = video_note.file_id
    declared = getattr(video_note, "file_size", None)
    if isinstance(declared, int) and declared > max_bytes:
        logger.info(
            "video_note_skipped_too_large",
            extra={"file_size": declared},
        )
        return plain, file_id, "video_note", True, False
    try:
        video_bytes = await downloader(file_id)
    except Exception as exc:
        logger.warning(
            "video_note_download_failed_fail_open",
            extra={"error_type": type(exc).__name__},
        )
        if video_vision is not None:
            record_vision_activity("video", "failed")
        if audio_transcription is not None:
            record_audio_activity("failed")
        return plain, file_id, "video_note", True, False

    mime_type = (getattr(video_note, "mime_type", None) or _DEFAULT_VIDEO_MIME).strip()

    async def _run_vision() -> VideoVisionResult | None:
        if video_vision is None:
            return None
        try:
            return await video_vision.analyze(video_bytes, mime_type=mime_type)
        except Exception as exc:
            logger.warning(
                "video_vision_failed_fail_open",
                extra={"error_type": type(exc).__name__},
            )
            record_vision_activity("video", "failed")
            return VideoVisionResult(enabled=True, sensitive=None, description=None)

    async def _run_audio() -> AudioTranscriptionResult | None:
        if audio_transcription is None:
            return None
        try:
            return await audio_transcription.transcribe_video_note(
                video_bytes, mime_type=mime_type
            )
        except Exception as exc:
            logger.warning(
                "video_note_audio_failed_fail_open",
                extra={"error_type": type(exc).__name__},
            )
            record_audio_activity("failed")
            return AudioTranscriptionResult(enabled=True, reason="video_note_error")

    vision_result, audio_result = await asyncio.gather(_run_vision(), _run_audio())
    text = compose_video_note_text(
        vision_result=vision_result,
        audio_result=audio_result,
        tag=tag,
        caption=caption,
    )
    # Decisión de producto: si no hay descripción visual (visión apagada,
    # sensible o falló), el turno igual va a la cola de aprobación.
    visual_unverified = (
        True if vision_result is None else media_without_description(vision_result)
    )
    audio_unverified = (
        False if audio_result is None else audio_without_transcript(audio_result)
    )
    audio_transcribed = bool(
        audio_result is not None
        and audio_result.enabled
        and not audio_result.no_audio
        and bool((audio_result.transcript or "").strip())
    )
    return (
        text,
        file_id,
        "video_note",
        visual_unverified or audio_unverified,
        audio_transcribed,
    )


async def _vision_text_and_media(
    message: Message,
    *,
    vision: ImageVisionService | None,
    video_vision: VideoVisionService | None,
    audio_transcription: AudioTranscriptionService | None,
    downloader: MediaDownloader,
    max_audio_bytes: int = _MAX_VIDEO_BYTES,
) -> tuple[str, str | None, str | None, AudioKind | None, bool, bool, float]:
    """Describe la media entrante → (texto, foto_file_id, audio_file_id, audio_kind, sin describir, audio_transcrito, elapsed_s).

    Se llama solo cuando alguna función de media está encendida. Nunca levanta
    excepciones: cualquier fallo vuelve a la etiqueta plana de media. La foto y
    el audio/video circular viajan además a la dueña en el borrador de
    aprobación. Los bytes nunca se guardan en disco.

    El quinto valor dice si la media quedó sin describir/transcribir: ese turno
    nunca se envía solo (decisión de producto 2026-10-27).
    """
    caption = (message.caption or "").strip()
    # Etiqueta base consciente de álbum (``imagen`` / ``imagen parte de
    # álbum``): las variantes se arman desde ella para que un miembro de álbum
    # siga siendo identificable sin importar cómo termine el análisis.
    tag = media_tag(message) or "imagen"
    plain = f"[{tag}]" if not caption else f"[{tag}] {caption}"
    audio_file_id, audio_kind = _audio_file_meta(message)
    if message.photo and vision is not None:
        text, photo_id, unverified = await _photo_text_and_id(
            message,
            vision=vision,
            downloader=downloader,
            tag=tag,
            caption=caption,
            plain=plain,
        )
        return text, photo_id, None, None, unverified, False, 0.0
    if getattr(message, "video_note", None) is not None and (
        video_vision is not None or audio_transcription is not None
    ):
        t0 = time.monotonic()
        text, a_id, a_kind, unverified, transcribed = await _video_note_text_and_id(
            message,
            video_vision=video_vision,
            audio_transcription=audio_transcription,
            downloader=downloader,
            tag=tag,
            caption=caption,
            plain=plain,
            max_bytes=max(_MAX_VIDEO_BYTES, max_audio_bytes),
        )
        elapsed_s = max(0.0, time.monotonic() - t0) if audio_transcription is not None else 0.0
        return text, None, a_id, a_kind, unverified, transcribed, elapsed_s
    if message.video and video_vision is not None:
        text, unverified = await _video_text(
            message,
            video_vision=video_vision,
            downloader=downloader,
            tag=tag,
            caption=caption,
            plain=plain,
        )
        return text, None, None, None, unverified, False, 0.0
    if (
        getattr(message, "voice", None) is not None
        or getattr(message, "audio", None) is not None
    ) and audio_transcription is not None:
        t0 = time.monotonic()
        text, a_id, a_kind, unverified, transcribed = await _audio_text_and_id(
            message,
            audio_transcription=audio_transcription,
            downloader=downloader,
            tag=tag,
            caption=caption,
            plain=plain,
            max_audio_bytes=max_audio_bytes,
        )
        elapsed_s = max(0.0, time.monotonic() - t0)
        return text, None, a_id, a_kind, unverified, transcribed, elapsed_s
    # Función apagada para este tipo de media: la etiqueta plana viaja igual.
    # GIF y sticker quedan exentos de verificación (media casual sin visión).
    return (
        inbound_text(message),
        None,
        audio_file_id,
        audio_kind,
        requires_media_verification(message),
        False,
        0.0,
    )


def build_business_router(
    *,
    orchestrator: TurnOrchestrator,
    on_vip_inbound: Callable[[int], None] | None = None,
    image_vision: ImageVisionService | None = None,
    video_vision: VideoVisionService | None = None,
    audio_transcription: AudioTranscriptionService | None = None,
    media_downloader: MediaDownloader | None = None,
    max_audio_bytes: int = _MAX_VIDEO_BYTES,
) -> Router:
    router = Router(name="business")

    def _notify_inbound(chat_id: int) -> None:
        if on_vip_inbound is None:
            return
        try:
            on_vip_inbound(chat_id)
        except Exception:
            logger.exception(
                "vip_inbound_hook_failed", extra={"chat_id": chat_id}
            )

    async def _build_inbound(
        message: Message,
        *,
        is_edit: bool,
        channel_type: str,
        atencion_limit_counted: bool,
        business_connection_id: str | None,
        vip_id: UUID | None,
    ) -> VipInboundMessage:
        text = inbound_text(message)
        photo_file_id: str | None = None
        audio_file_id, audio_kind = _audio_file_meta(message)
        audio_transcribed = False
        elapsed_delay_seconds = 0.0
        media_unverified = False
        image_on = image_vision is not None and image_vision.enabled
        video_on = video_vision is not None and video_vision.enabled
        audio_on = (
            audio_transcription is not None
            and audio_transcription.enabled
            and channel_type in ("vip", "atencion")
        )
        if media_downloader is not None and (image_on or video_on or audio_on):
            # Camino de media solo con la función encendida: apagada se
            # conserva la etiqueta de media, sin descarga ni análisis
            # (regla de oro AGENTS §1).
            (
                text,
                photo_file_id,
                audio_file_id,
                audio_kind,
                media_unverified,
                audio_transcribed,
                elapsed_delay_seconds,
            ) = await _vision_text_and_media(
                message,
                vision=image_vision if image_on else None,
                video_vision=video_vision if video_on else None,
                audio_transcription=audio_transcription if audio_on else None,
                downloader=media_downloader,
                max_audio_bytes=max_audio_bytes,
            )
        else:
            # Sin camino de visión/audio: si hay media que requiere
            # verificación, nadie la pudo ver ni oír. GIF y sticker quedan exentos.
            media_unverified = requires_media_verification(message)
        return VipInboundMessage(
            chat_id=message.chat.id,
            text=text,
            telegram_message_id=message.message_id,
            business_connection_id=business_connection_id,
            vip_id=vip_id,
            is_edit=is_edit,
            channel_type=channel_type,
            counts_toward_limit=atencion_limit_counted,
            photo_file_id=photo_file_id,
            audio_file_id=audio_file_id,
            audio_kind=audio_kind,
            audio_transcribed=audio_transcribed,
            elapsed_delay_seconds=elapsed_delay_seconds,
            media_unverified=media_unverified,
        )

    @router.business_message()
    async def on_business_message(
        message: Message,
        business_connection_id: str | None = None,
        vip_id: UUID | None = None,
        channel_type: str = "vip",
        atencion_limit_counted: bool = False,
        **_: Any,
    ) -> None:
        bc = business_connection_id or message.business_connection_id
        inbound = await _build_inbound(
            message,
            is_edit=False,
            channel_type=channel_type,
            atencion_limit_counted=atencion_limit_counted,
            business_connection_id=bc,
            vip_id=vip_id,
        )
        _notify_inbound(inbound.chat_id)
        try:
            turn_id = await orchestrator.handle_vip_message(inbound)
            logger.info(
                "business_handled",
                extra={"turn_id": str(turn_id), "chat_id": inbound.chat_id},
            )
        except Exception:
            logger.exception(
                "business_handler_error",
                extra={
                    "chat_id": inbound.chat_id,
                    "telegram_message_id": inbound.telegram_message_id,
                    "vip_id": str(inbound.vip_id) if inbound.vip_id else None,
                    "business_connection_id": inbound.business_connection_id,
                },
            )

    @router.edited_business_message()
    async def on_edited_business_message(
        message: Message,
        business_connection_id: str | None = None,
        vip_id: UUID | None = None,
        channel_type: str = "vip",
        atencion_limit_counted: bool = False,
        **_: Any,
    ) -> None:
        bc = business_connection_id or message.business_connection_id
        inbound = await _build_inbound(
            message,
            is_edit=True,
            channel_type=channel_type,
            atencion_limit_counted=atencion_limit_counted,
            business_connection_id=bc,
            vip_id=vip_id,
        )
        if not inbound.text:
            return
        _notify_inbound(inbound.chat_id)
        try:
            # Same path as new message: bumps VIP epoch → cancels in-flight
            # turn for the original text; history upsert keeps only latest text.
            turn_id = await orchestrator.handle_vip_message(inbound)
            logger.info(
                "edited_business_handled",
                extra={"turn_id": str(turn_id), "chat_id": inbound.chat_id},
            )
        except Exception:
            logger.exception(
                "edited_business_handler_error",
                extra={
                    "chat_id": inbound.chat_id,
                    "telegram_message_id": inbound.telegram_message_id,
                    "vip_id": str(inbound.vip_id) if inbound.vip_id else None,
                    "business_connection_id": inbound.business_connection_id,
                },
            )

    return router


async def handle_business_message(
    *,
    orchestrator: TurnOrchestrator,
    chat_id: int,
    text: str,
    telegram_message_id: int | None,
    business_connection_id: str | None,
    vip_id: UUID | None,
    counts_toward_limit: bool = False,
    photo_file_id: str | None = None,
) -> UUID:
    """Pure callable used by unit tests (no aiogram Router required)."""
    inbound = VipInboundMessage(
        chat_id=chat_id,
        text=text,
        telegram_message_id=telegram_message_id,
        business_connection_id=business_connection_id,
        vip_id=vip_id,
        counts_toward_limit=counts_toward_limit,
        photo_file_id=photo_file_id,
    )
    return await orchestrator.handle_vip_message(inbound)


__all__ = [
    "MediaDownloader",
    "build_business_router",
    "download_media_bytes",
    "handle_business_message",
]
