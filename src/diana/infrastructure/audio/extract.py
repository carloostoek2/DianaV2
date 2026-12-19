"""Extracción local de audio a WAV 16 kHz mono (ffmpeg/ffprobe).

Solo hace I/O: recibe bytes multimedia, verifica con ``ffprobe`` si existe una
pista de audio y, si la hay, la convierte a WAV PCM 16 kHz mono (con tope de
duración) dentro de un directorio temporal que se borra al terminar.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

logger = logging.getLogger("diana.infrastructure.audio")

_DEFAULT_TIMEOUT_S = 30.0
_DEFAULT_MAX_DURATION_S = 300.0


class AudioExtractionError(RuntimeError):
    """Fallo al inspeccionar o extraer la pista de audio."""


class AudioExtractor(Protocol):
    """Extrae la pista de audio de un archivo multimedia (bytes WAV o None)."""

    def extract_audio(self, media_bytes: bytes) -> bytes | None: ...


class FfmpegAudioExtractor:
    """Extrae audio a WAV PCM 16 kHz mono usando ffprobe y ffmpeg."""

    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        max_duration_s: float = _DEFAULT_MAX_DURATION_S,
    ) -> None:
        self._ffmpeg = ffmpeg_bin
        self._ffprobe = ffprobe_bin
        self._timeout_s = float(timeout_s)
        self._max_duration_s = float(max_duration_s)

    def extract_audio(self, media_bytes: bytes) -> bytes | None:
        """Devuelve WAV 16 kHz mono, ``None`` si no hay pista de audio.

        Levanta :class:`AudioExtractionError` ante bytes vacíos o fallo de
        ``ffprobe``/``ffmpeg``.
        """
        if not media_bytes:
            raise AudioExtractionError("media vacío")
        with tempfile.TemporaryDirectory(prefix="diana-audio-") as tmp:
            tmp_dir = Path(tmp)
            source = tmp_dir / "entrada.bin"
            output = tmp_dir / "audio.wav"
            source.write_bytes(media_bytes)
            if not self._has_audio_stream(source):
                return None
            return self._convert_to_wav(source, output)

    def _has_audio_stream(self, source: Path) -> bool:
        result = self._run(
            [
                self._ffprobe,
                "-v",
                "error",
                "-select_streams",
                "a",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                str(source),
            ]
        )
        if result.returncode != 0:
            logger.warning(
                "audio_extract_ffprobe_failed",
                extra={"returncode": result.returncode},
            )
            raise AudioExtractionError(
                f"ffprobe falló (rc={result.returncode})"
            )
        lines = [
            line.strip().lower()
            for line in result.stdout.decode("utf-8", "replace").splitlines()
            if line.strip()
        ]
        return any("audio" in line for line in lines)

    def _convert_to_wav(self, source: Path, output: Path) -> bytes:
        result = self._run(
            [
                self._ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(source),
                "-t",
                f"{self._max_duration_s:.3f}",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-acodec",
                "pcm_s16le",
                "-f",
                "wav",
                str(output),
            ]
        )
        if result.returncode != 0:
            logger.warning(
                "audio_extract_ffmpeg_failed",
                extra={"returncode": result.returncode},
            )
            raise AudioExtractionError(
                f"ffmpeg falló (rc={result.returncode})"
            )
        if not output.exists():
            raise AudioExtractionError("ffmpeg no generó el archivo WAV")
        data = output.read_bytes()
        if not data:
            raise AudioExtractionError("ffmpeg generó un archivo WAV vacío")
        return data

    def _run(self, command: list[str]) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                command,
                capture_output=True,
                timeout=self._timeout_s,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning(
                "audio_extract_command_failed",
                extra={"error_type": type(exc).__name__},
            )
            raise AudioExtractionError(
                f"error ejecutando herramienta de audio ({type(exc).__name__})"
            ) from exc


__all__ = [
    "AudioExtractionError",
    "AudioExtractor",
    "FfmpegAudioExtractor",
]
