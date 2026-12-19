"""Cliente HTTP asíncrono para Whisper en Replicate (fallback de pago por uso).

Flujo: subir audio a ``/v1/files`` -> crear predicción en ``/v1/predictions``
con ``Prefer: wait`` -> sondear ``urls.get`` si sigue en curso -> devolver texto
limpio. Nunca registra los bytes del audio ni el token de API.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import httpx
from pydantic import SecretStr

logger = logging.getLogger("diana.infrastructure.audio")

_REPLICATE_FILES_URL = "https://api.replicate.com/v1/files"
_REPLICATE_PREDICTIONS_URL = "https://api.replicate.com/v1/predictions"
_ACTIVE_STATUSES = frozenset({"starting", "processing"})


class ReplicateWhisperClient:
    """Cliente async para transcripción con Whisper en Replicate."""

    def __init__(
        self,
        *,
        api_token: str | SecretStr,
        version: str,
        timeout_s: float = 90.0,
        poll_interval_s: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        client_factory: Callable[[float], httpx.AsyncClient] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._token = (
            api_token
            if isinstance(api_token, SecretStr)
            else SecretStr((api_token or "").strip())
        )
        self._version = (version or "").strip()
        self._timeout_s = float(timeout_s)
        self._poll_interval_s = float(poll_interval_s)
        self._transport = transport
        self._client_factory = client_factory
        self._sleep = sleep
        self._clock = clock

    def _token_value(self) -> str:
        return self._token.get_secret_value().strip()

    def _make_client(self, timeout: float) -> httpx.AsyncClient:
        if self._client_factory is not None:
            return self._client_factory(timeout)
        return httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            transport=self._transport,
        )

    def is_configured(self) -> bool:
        """True si hay token y versión configurados."""
        return bool(self._token_value() and self._version)

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.ogg",
        mime_type: str = "audio/ogg",
        language: str = "auto",
    ) -> str | None:
        """Sube el audio, ejecuta Whisper en Replicate y devuelve el texto limpio."""
        if not self.is_configured() or not audio_bytes:
            return None

        token = self._token_value()
        auth_headers = {"Authorization": f"Bearer {token}"}
        deadline = self._clock() + self._timeout_s
        wait_s = max(1, min(60, int(self._timeout_s)))

        try:
            async with self._make_client(self._timeout_s) as client:
                file_url = await self._upload_file(
                    client,
                    auth_headers=auth_headers,
                    audio_bytes=audio_bytes,
                    filename=filename,
                    mime_type=mime_type,
                )
                if not file_url:
                    return None

                prediction = await self._create_prediction(
                    client,
                    auth_headers=auth_headers,
                    file_url=file_url,
                    language=language,
                    wait_s=wait_s,
                )
                if not prediction:
                    return None

                prediction = await self._poll_until_done(
                    client,
                    auth_headers=auth_headers,
                    prediction=prediction,
                    deadline=deadline,
                )
                if not prediction:
                    return None
        except Exception as exc:
            logger.warning(
                "replicate_whisper_transcribe_failed",
                extra={"error_type": type(exc).__name__},
            )
            return None

        return _extract_transcript(prediction)

    async def _upload_file(
        self,
        client: httpx.AsyncClient,
        *,
        auth_headers: dict[str, str],
        audio_bytes: bytes,
        filename: str,
        mime_type: str,
    ) -> str | None:
        resp = await client.post(
            _REPLICATE_FILES_URL,
            headers=auth_headers,
            files={"content": (filename, audio_bytes, mime_type)},
        )
        if resp.status_code not in (200, 201):
            logger.warning(
                "replicate_whisper_upload_http_error",
                extra={"status_code": resp.status_code},
            )
            return None
        data = resp.json()
        if not isinstance(data, dict):
            return None
        urls = data.get("urls")
        if not isinstance(urls, dict):
            return None
        file_url = urls.get("get")
        return file_url if isinstance(file_url, str) and file_url.strip() else None

    async def _create_prediction(
        self,
        client: httpx.AsyncClient,
        *,
        auth_headers: dict[str, str],
        file_url: str,
        language: str,
        wait_s: int,
    ) -> dict[str, object] | None:
        headers = {**auth_headers, "Prefer": f"wait={wait_s}"}
        lang = (language or "auto").strip() or "auto"
        body = {
            "version": self._version,
            "input": {
                "audio": file_url,
                "language": lang,
                "translate": False,
                "temperature": 0,
                "transcription": "plain text",
            },
        }
        resp = await client.post(
            _REPLICATE_PREDICTIONS_URL,
            headers=headers,
            json=body,
        )
        if resp.status_code not in (200, 201):
            logger.warning(
                "replicate_whisper_prediction_http_error",
                extra={"status_code": resp.status_code},
            )
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None

    async def _poll_until_done(
        self,
        client: httpx.AsyncClient,
        *,
        auth_headers: dict[str, str],
        prediction: dict[str, object],
        deadline: float,
    ) -> dict[str, object] | None:
        current = prediction
        poll_url = _resolve_poll_url(current)
        while str(current.get("status") or "").lower() in _ACTIVE_STATUSES:
            remaining = deadline - self._clock()
            if remaining <= 0:
                logger.warning("replicate_whisper_poll_timeout")
                return None
            poll_url = _resolve_poll_url(current) or poll_url
            if not poll_url:
                return None
            await self._sleep(min(self._poll_interval_s, remaining))
            if self._clock() >= deadline:
                logger.warning("replicate_whisper_poll_timeout")
                return None
            resp = await client.get(poll_url, headers=auth_headers)
            if resp.status_code != 200:
                logger.warning(
                    "replicate_whisper_poll_http_error",
                    extra={"status_code": resp.status_code},
                )
                return None
            data = resp.json()
            if not isinstance(data, dict):
                return None
            current = data
        return current


def _resolve_poll_url(prediction: dict[str, object]) -> str | None:
    urls = prediction.get("urls")
    if isinstance(urls, dict):
        get_url = urls.get("get")
        if isinstance(get_url, str) and get_url.strip():
            return get_url.strip()
    pred_id = prediction.get("id")
    if isinstance(pred_id, str) and pred_id.strip():
        return f"{_REPLICATE_PREDICTIONS_URL}/{pred_id.strip()}"
    return None


def _extract_transcript(prediction: dict[str, object]) -> str | None:
    status = str(prediction.get("status") or "").lower()
    if status != "succeeded":
        logger.warning(
            "replicate_whisper_prediction_not_succeeded",
            extra={"status": status},
        )
        return None
    output = prediction.get("output")
    if isinstance(output, dict):
        raw = output.get("transcription")
        text = raw.strip() if isinstance(raw, str) else ""
    elif isinstance(output, str):
        text = output.strip()
    else:
        text = ""
    return text or None


__all__ = ["ReplicateWhisperClient"]
