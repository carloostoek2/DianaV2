"""AudioTranscriptionService — orquestación de transcripción de voz y video circular.

Capa de aplicación (solo orquesta; no conoce Telegram ni genera texto de negocio).
Nunca levanta excepciones: ante fallos devuelve ``transcript=None`` (fail-open).
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import Literal

from diana.infrastructure.audio.colab_whisper import ColabWhisperClient
from diana.infrastructure.audio.extract import AudioExtractionError, AudioExtractor
from diana.infrastructure.audio.replicate_whisper import ReplicateWhisperClient

logger = logging.getLogger("diana.application")

AudioBackend = Literal["auto", "colab", "replicate"]

# --- Contadores de actividad en memoria (publicables en /health) -------------
_ACTIVITY_LOCK = threading.Lock()
_ACTIVITY: dict[str, int] = {
    "analyzed": 0,
    "transcribed": 0,
    "colab_ok": 0,
    "replicate_ok": 0,
    "failed": 0,
    "no_audio": 0,
}


def record_audio_activity(event: str) -> None:
    """Cuenta un evento de transcripción de audio."""
    if event not in _ACTIVITY:
        return
    with _ACTIVITY_LOCK:
        _ACTIVITY[event] += 1


def audio_activity_snapshot() -> dict[str, int]:
    """Copia inmutable de los contadores de actividad para ``/health``."""
    with _ACTIVITY_LOCK:
        return dict(_ACTIVITY)


@dataclass(frozen=True, slots=True)
class AudioTranscriptionResult:
    """Resultado de transcribir una nota de voz, audio o video circular."""

    enabled: bool
    transcript: str | None = None
    backend: str | None = None
    reason: str | None = None
    no_audio: bool = False


class AudioTranscriptionService:
    """Orquesta la transcripción con Colab Whisper (on-demand) y/o Replicate."""

    def __init__(
        self,
        *,
        colab: ColabWhisperClient | None = None,
        replicate: ReplicateWhisperClient | None = None,
        extractor: AudioExtractor | None = None,
        enabled: bool,
        backend: AudioBackend = "auto",
        language: str = "auto",
    ) -> None:
        self._colab = colab
        self._replicate = replicate
        self._extractor = extractor
        self._enabled = bool(enabled)
        self._backend: AudioBackend = backend
        self._language = (language or "auto").strip() or "auto"

    def _colab_ready(self) -> bool:
        return self._colab is not None and self._colab.is_configured()

    def _replicate_ready(self) -> bool:
        return self._replicate is not None and self._replicate.is_configured()

    @property
    def backend_ready(self) -> bool:
        """True si el backend configurado tiene credenciales/ruta utilizable."""
        if self._backend == "colab":
            return self._colab_ready()
        if self._backend == "replicate":
            return self._replicate_ready()
        return self._colab_ready() or self._replicate_ready()

    @property
    def enabled(self) -> bool:
        return self._enabled and self.backend_ready

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.ogg",
        mime_type: str = "audio/ogg",
    ) -> AudioTranscriptionResult:
        """Transcribe bytes de audio. Fail-open: nunca levanta excepciones."""
        if not self.enabled:
            return AudioTranscriptionResult(enabled=False)
        record_audio_activity("analyzed")
        if not audio_bytes:
            record_audio_activity("failed")
            return AudioTranscriptionResult(enabled=True, reason="empty_audio")

        if self._backend == "colab":
            return await self._try_single_colab(
                audio_bytes, filename=filename, mime_type=mime_type
            )
        if self._backend == "replicate":
            return await self._try_single_replicate(
                audio_bytes, filename=filename, mime_type=mime_type
            )
        return await self._try_auto(
            audio_bytes, filename=filename, mime_type=mime_type
        )

    async def transcribe_video_note(
        self,
        video_bytes: bytes,
        *,
        mime_type: str = "video/mp4",
    ) -> AudioTranscriptionResult:
        """Extrae el audio de un video circular y lo transcribe."""
        del mime_type  # reservado para futuras extensiones del extractor
        if not self.enabled:
            return AudioTranscriptionResult(enabled=False)
        if self._extractor is None:
            return AudioTranscriptionResult(enabled=True, reason="no_extractor")

        try:
            wav_bytes = await asyncio.to_thread(
                self._extractor.extract_audio, video_bytes
            )
        except AudioExtractionError:
            record_audio_activity("analyzed")
            record_audio_activity("failed")
            return AudioTranscriptionResult(enabled=True, reason="extract_failed")
        except Exception as exc:
            logger.warning(
                "audio_video_note_extract_unexpected",
                extra={"error_type": type(exc).__name__},
            )
            record_audio_activity("analyzed")
            record_audio_activity("failed")
            return AudioTranscriptionResult(enabled=True, reason="extract_failed")

        if wav_bytes is None:
            record_audio_activity("analyzed")
            record_audio_activity("no_audio")
            return AudioTranscriptionResult(
                enabled=True, no_audio=True, reason="no_audio"
            )

        return await self.transcribe(
            wav_bytes, filename="video_note.wav", mime_type="audio/wav"
        )

    async def _try_auto(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
    ) -> AudioTranscriptionResult:
        colab_ok = self._colab_ready()
        replicate_ok = self._replicate_ready()
        last_reason = "backend_unavailable"

        if colab_ok:
            text, reason = await self._run_colab(
                audio_bytes,
                filename=filename,
                mime_type=mime_type,
                can_fallback=replicate_ok,
            )
            if text is not None:
                return self._ok(text, "colab")
            last_reason = reason

        if replicate_ok:
            text, reason = await self._run_replicate(
                audio_bytes,
                filename=filename,
                mime_type=mime_type,
            )
            if text is not None:
                return self._ok(text, "replicate")
            last_reason = reason

        record_audio_activity("failed")
        return AudioTranscriptionResult(enabled=True, reason=last_reason)

    async def _try_single_colab(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
    ) -> AudioTranscriptionResult:
        text, reason = await self._run_colab(
            audio_bytes,
            filename=filename,
            mime_type=mime_type,
            can_fallback=False,
        )
        if text is not None:
            return self._ok(text, "colab")
        record_audio_activity("failed")
        return AudioTranscriptionResult(enabled=True, reason=reason)

    async def _try_single_replicate(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
    ) -> AudioTranscriptionResult:
        text, reason = await self._run_replicate(
            audio_bytes,
            filename=filename,
            mime_type=mime_type,
        )
        if text is not None:
            return self._ok(text, "replicate")
        record_audio_activity("failed")
        return AudioTranscriptionResult(enabled=True, reason=reason)

    async def _run_colab(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        can_fallback: bool,
    ) -> tuple[str | None, str]:
        if self._colab is None:
            return None, "colab_unavailable"
        try:
            ready = await self._colab.ensure_ready(can_fallback=can_fallback)
            if not ready:
                return None, "colab_not_ready"
            raw = await self._colab.transcribe(
                audio_bytes,
                filename=filename,
                mime_type=mime_type,
                language=self._language,
            )
        except Exception as exc:
            logger.warning(
                "audio_service_colab_failed",
                extra={"error_type": type(exc).__name__},
            )
            return None, "colab_error"
        if raw is None:
            return None, "colab_failed"
        cleaned = raw.strip()
        if not cleaned:
            return None, "empty_transcript"
        return cleaned, ""

    async def _run_replicate(
        self,
        audio_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
    ) -> tuple[str | None, str]:
        if self._replicate is None:
            return None, "replicate_unavailable"
        try:
            raw = await self._replicate.transcribe(
                audio_bytes,
                filename=filename,
                mime_type=mime_type,
                language=self._language,
            )
        except Exception as exc:
            logger.warning(
                "audio_service_replicate_failed",
                extra={"error_type": type(exc).__name__},
            )
            return None, "replicate_error"
        if raw is None:
            return None, "replicate_failed"
        cleaned = raw.strip()
        if not cleaned:
            return None, "empty_transcript"
        return cleaned, ""

    def _ok(self, transcript: str, backend: str) -> AudioTranscriptionResult:
        record_audio_activity("transcribed")
        record_audio_activity(f"{backend}_ok")
        return AudioTranscriptionResult(
            enabled=True,
            transcript=transcript,
            backend=backend,
        )


__all__ = [
    "AudioBackend",
    "AudioTranscriptionResult",
    "AudioTranscriptionService",
    "audio_activity_snapshot",
    "record_audio_activity",
]
