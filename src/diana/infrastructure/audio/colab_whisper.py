"""Cliente HTTP asíncrono para Whisper en Colab con arranque bajo demanda.

Lee ``url_file``, ``api_key_file`` y ``state_file`` en cada llamada para
reflejar cambios de túnel/estado del daemon sin reiniciar el proceso.
Nunca registra el contenido del audio ni la clave de API.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

logger = logging.getLogger("diana.infrastructure.audio")

_FAST_FALLBACK_STATES = frozenset({"cooldown", "stopping"})


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


class ColabWhisperClient:
    """Cliente async para el servidor Whisper en Colab (on-demand)."""

    def __init__(
        self,
        *,
        url_file: str | Path,
        api_key_file: str | Path,
        start_request_file: str | Path,
        state_file: str | Path,
        start_wait_s: float = 120.0,
        max_start_wait_s: float | None = None,
        poll_interval_s: float = 5.0,
        down_grace_s: float = 15.0,
        health_timeout_s: float = 3.0,
        http_timeout_s: float = 90.0,
        transport: httpx.AsyncBaseTransport | None = None,
        client_factory: Callable[[float], httpx.AsyncClient] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url_file = Path(url_file)
        self._api_key_file = Path(api_key_file)
        self._start_request_file = Path(start_request_file)
        self._state_file = Path(state_file)
        self._start_wait_s = float(start_wait_s)
        # El arranque en frío (crear sesión Colab, instalar faster-whisper,
        # liberar la GPU compartida) puede pasar de los ~210 s; mientras el
        # daemon diga ``starting`` se espera hasta este tope duro.
        hard_cap_s = 480.0 if max_start_wait_s is None else float(max_start_wait_s)
        self._max_start_wait_s = max(self._start_wait_s, hard_cap_s)
        self._poll_interval_s = float(poll_interval_s)
        self._down_grace_s = float(down_grace_s)
        self._health_timeout_s = float(health_timeout_s)
        self._http_timeout_s = float(http_timeout_s)
        self._transport = transport
        self._client_factory = client_factory
        self._sleep = sleep
        self._clock = clock

    def _read_url(self) -> str:
        raw = _read_text_file(self._url_file)
        if not raw:
            return ""
        first_line = raw.splitlines()[0].strip()
        return first_line.rstrip("/")

    def _read_api_key(self) -> str:
        return _read_text_file(self._api_key_file)

    def _make_client(self, timeout: float) -> httpx.AsyncClient:
        if self._client_factory is not None:
            return self._client_factory(timeout)
        return httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            transport=self._transport,
        )

    def is_configured(self) -> bool:
        """True si existe el directorio del daemon (permite arranque en frío) o hay URL."""
        try:
            if self._start_request_file.parent.exists():
                return True
        except OSError:
            # Directorio inaccesible (p. ej. permisos): se trata como no configurado.
            return False
        return bool(self._read_url())

    def request_start(self) -> None:
        """Toca ``start_request_file`` de forma idempotente para despertar Colab."""
        try:
            self._start_request_file.touch()
        except OSError as exc:
            logger.warning(
                "colab_whisper_start_request_failed",
                extra={"error_type": type(exc).__name__},
            )

    def read_state(self) -> str:
        """Primer token en minúsculas de ``state_file`` ('' si falta o está vacío)."""
        raw = _read_text_file(self._state_file)
        return raw.split()[0].lower() if raw else ""

    async def health(self) -> bool:
        """GET {url}/health con ``X-API-Key``; True si 200 y ok + model_loaded."""
        url = self._read_url()
        if not url:
            return False
        api_key = self._read_api_key()
        try:
            async with self._make_client(self._health_timeout_s) as client:
                resp = await client.get(
                    f"{url}/health",
                    headers={"X-API-Key": api_key},
                )
            if resp.status_code != 200:
                return False
            data = resp.json()
            return (
                isinstance(data, dict)
                and bool(data.get("ok"))
                and bool(data.get("model_loaded"))
            )
        except Exception as exc:
            logger.info(
                "colab_whisper_health_failed",
                extra={"error_type": type(exc).__name__},
            )
            return False

    async def ensure_ready(self, *, can_fallback: bool) -> bool:
        """Asegura que el servidor Colab esté listo, arrancándolo bajo demanda."""
        if await self.health():
            return True

        self.request_start()
        start = self._clock()
        interval = max(0.05, self._poll_interval_s)

        while True:
            state = self.read_state()
            elapsed = self._clock() - start
            if can_fallback and (
                state in _FAST_FALLBACK_STATES
                or (state == "down" and elapsed >= self._down_grace_s)
            ):
                logger.info(
                    "colab_whisper_fast_fallback",
                    extra={"state": state, "elapsed_s": round(elapsed, 2)},
                )
                return False
            if not can_fallback and state == "cooldown":
                logger.warning("colab_whisper_cooldown_no_fallback")
                return False
            deadline_s = (
                self._max_start_wait_s
                if state == "starting"
                else self._start_wait_s
            )
            if elapsed >= deadline_s:
                logger.info(
                    "colab_whisper_start_timeout",
                    extra={"state": state, "elapsed_s": round(elapsed, 2)},
                )
                return False
            remaining = max(0.0, deadline_s - elapsed)
            await self._sleep(min(interval, remaining))
            if await self.health():
                logger.info(
                    "colab_whisper_ready",
                    extra={"elapsed_s": round(self._clock() - start, 2)},
                )
                return True

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.ogg",
        mime_type: str = "audio/ogg",
        language: str = "auto",
    ) -> str | None:
        """POST {url}/transcribe; devuelve texto limpio o ``None``."""
        if not audio_bytes:
            return None
        url = self._read_url()
        if not url:
            return None
        api_key = self._read_api_key()
        data: dict[str, str] = {}
        lang = (language or "").strip()
        if lang and lang.lower() != "auto":
            data["language"] = lang

        try:
            async with self._make_client(self._http_timeout_s) as client:
                resp = await client.post(
                    f"{url}/transcribe",
                    headers={"X-API-Key": api_key},
                    files={"audio": (filename, audio_bytes, mime_type)},
                    data=data,
                )
            if resp.status_code != 200:
                detail = ""
                try:
                    err_body = resp.json()
                    if isinstance(err_body, dict) and err_body.get("error"):
                        detail = str(err_body["error"])[:200]
                except Exception:
                    detail = (resp.text or "")[:200]
                logger.warning(
                    "colab_whisper_transcribe_http_error",
                    extra={"status_code": resp.status_code, "detail": detail},
                )
                return None
            payload = resp.json()
            if not isinstance(payload, dict):
                return None
            text = payload.get("text")
            if not isinstance(text, str):
                return None
            cleaned = text.strip()
            return cleaned or None
        except Exception as exc:
            logger.warning(
                "colab_whisper_transcribe_failed",
                extra={"error_type": type(exc).__name__},
            )
            return None


__all__ = ["ColabWhisperClient"]
