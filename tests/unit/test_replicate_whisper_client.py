"""Unit tests for ReplicateWhisperClient."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from pydantic import SecretStr

from diana.infrastructure.audio.replicate_whisper import ReplicateWhisperClient


def test_is_configured() -> None:
    assert (
        ReplicateWhisperClient(api_token="", version="v1").is_configured() is False
    )
    assert (
        ReplicateWhisperClient(api_token="tok", version="").is_configured() is False
    )
    assert (
        ReplicateWhisperClient(
            api_token=SecretStr("tok"), version="v1"
        ).is_configured()
        is True
    )


@pytest.mark.asyncio
async def test_transcribe_upload_predict_sync_success(
    caplog: pytest.LogCaptureFixture,
) -> None:
    requests: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        requests.append(req)
        if str(req.url) == "https://api.replicate.com/v1/files":
            assert req.headers.get("authorization") == "Bearer r8_super_secret"
            assert b"RAW-AUDIO-PAYLOAD" in req.read()
            return httpx.Response(
                201,
                json={"urls": {"get": "https://api.replicate.com/v1/files/f1"}},
            )
        if str(req.url) == "https://api.replicate.com/v1/predictions":
            assert req.headers.get("prefer", "").startswith("wait")
            payload = json.loads(req.read().decode("utf-8"))
            assert payload == {
                "version": "ver-123",
                "input": {
                    "audio": "https://api.replicate.com/v1/files/f1",
                    "language": "es",
                    "translate": False,
                    "temperature": 0,
                    "transcription": "plain text",
                },
            }
            return httpx.Response(
                201,
                json={
                    "id": "pred-1",
                    "status": "succeeded",
                    "output": {"transcription": "  hola desde replicate  "},
                },
            )
        raise AssertionError(f"Unexpected URL: {req.url}")

    client = ReplicateWhisperClient(
        api_token=SecretStr("r8_super_secret"),
        version="ver-123",
        transport=httpx.MockTransport(handler),
    )
    with caplog.at_level(logging.DEBUG):
        text = await client.transcribe(
            b"RAW-AUDIO-PAYLOAD",
            filename="note.ogg",
            mime_type="audio/ogg",
            language="es",
        )

    assert text == "hola desde replicate"
    assert len(requests) == 2
    assert "r8_super_secret" not in caplog.text
    assert "RAW-AUDIO-PAYLOAD" not in caplog.text


@pytest.mark.asyncio
async def test_transcribe_polls_until_succeeded_and_supports_str_output() -> None:
    poll_count = [0]
    now = [0.0]

    def handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://api.replicate.com/v1/files":
            return httpx.Response(
                201,
                json={"urls": {"get": "https://api.replicate.com/v1/files/f2"}},
            )
        if str(req.url) == "https://api.replicate.com/v1/predictions":
            return httpx.Response(
                201,
                json={
                    "id": "pred-2",
                    "status": "starting",
                    "urls": {
                        "get": "https://api.replicate.com/v1/predictions/pred-2"
                    },
                },
            )
        if str(req.url) == "https://api.replicate.com/v1/predictions/pred-2":
            poll_count[0] += 1
            if poll_count[0] == 1:
                return httpx.Response(200, json={"status": "processing"})
            return httpx.Response(
                200, json={"status": "succeeded", "output": "  texto plano  "}
            )
        raise AssertionError(f"Unexpected URL: {req.url}")

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    client = ReplicateWhisperClient(
        api_token="r8_tok",
        version="ver-123",
        timeout_s=30.0,
        poll_interval_s=1.0,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.transcribe(b"audio") == "texto plano"
    assert poll_count[0] == 2


@pytest.mark.asyncio
async def test_transcribe_returns_none_on_failed_status_or_timeout() -> None:
    def fail_handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://api.replicate.com/v1/files":
            return httpx.Response(
                201, json={"urls": {"get": "https://api.replicate.com/v1/files/f3"}}
            )
        return httpx.Response(201, json={"id": "p3", "status": "failed"})

    client_fail = ReplicateWhisperClient(
        api_token="r8_tok",
        version="v1",
        transport=httpx.MockTransport(fail_handler),
    )
    assert await client_fail.transcribe(b"audio") is None

    now = [0.0]

    def timeout_handler(req: httpx.Request) -> httpx.Response:
        if str(req.url) == "https://api.replicate.com/v1/files":
            return httpx.Response(
                201, json={"urls": {"get": "https://api.replicate.com/v1/files/f4"}}
            )
        return httpx.Response(
            201,
            json={
                "id": "p4",
                "status": "processing",
                "urls": {"get": "https://api.replicate.com/v1/predictions/p4"},
            },
        )

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    client_timeout = ReplicateWhisperClient(
        api_token="r8_tok",
        version="v1",
        timeout_s=2.0,
        poll_interval_s=1.0,
        transport=httpx.MockTransport(timeout_handler),
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client_timeout.transcribe(b"audio") is None
