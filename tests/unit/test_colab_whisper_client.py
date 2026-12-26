"""Unit tests for ColabWhisperClient."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest

from diana.infrastructure.audio.colab_whisper import ColabWhisperClient


def _make_client(
    tmp_path: Path,
    handler,
    *,
    start_wait_s: float = 30.0,
    max_start_wait_s: float | None = None,
    poll_interval_s: float = 5.0,
    down_grace_s: float = 15.0,
    sleep=None,
    clock=None,
) -> ColabWhisperClient:
    kwargs: dict[str, object] = {
        "url_file": tmp_path / "url.txt",
        "api_key_file": tmp_path / "api_key",
        "start_request_file": tmp_path / "start_request",
        "state_file": tmp_path / "state",
        "start_wait_s": start_wait_s,
        "poll_interval_s": poll_interval_s,
        "down_grace_s": down_grace_s,
        "transport": httpx.MockTransport(handler),
    }
    if max_start_wait_s is not None:
        kwargs["max_start_wait_s"] = max_start_wait_s
    if sleep is not None:
        kwargs["sleep"] = sleep
    if clock is not None:
        kwargs["clock"] = clock
    return ColabWhisperClient(**kwargs)  # type: ignore[arg-type]


def test_is_configured_checks_parent_dir_or_url(tmp_path: Path) -> None:
    missing_dir = tmp_path / "nonexistent"
    client_missing = ColabWhisperClient(
        url_file=missing_dir / "url.txt",
        api_key_file=missing_dir / "api_key",
        start_request_file=missing_dir / "start_request",
        state_file=missing_dir / "state",
    )
    assert client_missing.is_configured() is False

    # Existing daemon directory allows cold-start even when url.txt is empty.
    client_dir = _make_client(tmp_path, lambda req: httpx.Response(200))
    assert client_dir.is_configured() is True


def test_is_configured_false_si_el_directorio_no_es_accesible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un directorio sin permisos de stat no debe tumbar build_app()."""
    client = ColabWhisperClient(
        url_file=tmp_path / "url.txt",
        api_key_file=tmp_path / "api_key",
        start_request_file=tmp_path / "start_request",
        state_file=tmp_path / "state",
    )

    def _deny(self: Path, *args: object, **kwargs: object) -> bool:
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "exists", _deny)
    assert client.is_configured() is False


@pytest.mark.asyncio
async def test_health_ok_and_api_key_header(tmp_path: Path) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com/\n", encoding="utf-8")
    (tmp_path / "api_key").write_text("secret-key-123\n", encoding="utf-8")
    seen_headers: dict[str, str] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(req.headers))
        assert str(req.url) == "https://colab.example.com/health"
        return httpx.Response(200, json={"ok": True, "model_loaded": True})

    client = _make_client(tmp_path, handler)
    assert await client.health() is True
    assert seen_headers.get("x-api-key") == "secret-key-123"


@pytest.mark.asyncio
async def test_health_false_when_model_not_loaded_or_missing_url(tmp_path: Path) -> None:
    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(200, json={"ok": True, "model_loaded": False}),
    )
    # Missing url.txt
    assert await client.health() is False

    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    assert await client.health() is False


@pytest.mark.asyncio
async def test_ensure_ready_already_healthy_does_not_touch_start_request(
    tmp_path: Path,
) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(200, json={"ok": True, "model_loaded": True}),
    )
    assert await client.ensure_ready(can_fallback=True) is True
    assert not (tmp_path / "start_request").exists()


@pytest.mark.asyncio
async def test_ensure_ready_fast_fallback_on_cooldown_and_stopping(
    tmp_path: Path,
) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("cooldown waiting", encoding="utf-8")

    slept: list[float] = []

    async def fake_sleep(dt: float) -> None:
        slept.append(dt)

    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(503),
        sleep=fake_sleep,
        clock=lambda: 0.0,
    )
    assert await client.ensure_ready(can_fallback=True) is False
    assert (tmp_path / "start_request").exists()
    assert slept == []

    # stopping also returns False fast when fallback allowed
    (tmp_path / "state").write_text("stopping", encoding="utf-8")
    assert await client.ensure_ready(can_fallback=True) is False
    assert slept == []


@pytest.mark.asyncio
async def test_ensure_ready_fast_fallback_on_down_after_grace(tmp_path: Path) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("down", encoding="utf-8")

    now = [0.0]
    slept: list[float] = []

    async def fake_sleep(dt: float) -> None:
        slept.append(dt)
        now[0] += dt

    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(503),
        start_wait_s=60.0,
        poll_interval_s=5.0,
        down_grace_s=10.0,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.ensure_ready(can_fallback=True) is False
    assert slept == [5.0, 5.0]
    assert now[0] == 10.0


@pytest.mark.asyncio
async def test_ensure_ready_polls_until_healthy(tmp_path: Path) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("starting", encoding="utf-8")

    now = [0.0]
    health_calls = [0]

    def handler(req: httpx.Request) -> httpx.Response:
        health_calls[0] += 1
        if health_calls[0] >= 3:
            return httpx.Response(200, json={"ok": True, "model_loaded": True})
        return httpx.Response(503)

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    client = _make_client(
        tmp_path,
        handler,
        start_wait_s=60.0,
        poll_interval_s=5.0,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.ensure_ready(can_fallback=False) is True
    assert (tmp_path / "start_request").exists()
    assert health_calls[0] == 3


@pytest.mark.asyncio
async def test_ensure_ready_extends_wait_while_daemon_is_starting(
    tmp_path: Path,
) -> None:
    """Un arranque en frío real tarda ~200 s: no se corta al vencer el plazo blando."""
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("starting", encoding="utf-8")

    now = [0.0]

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    def handler(req: httpx.Request) -> httpx.Response:
        if now[0] >= 45.0:
            return httpx.Response(200, json={"ok": True, "model_loaded": True})
        return httpx.Response(503)

    client = _make_client(
        tmp_path,
        handler,
        start_wait_s=30.0,
        max_start_wait_s=90.0,
        poll_interval_s=5.0,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.ensure_ready(can_fallback=False) is True
    assert now[0] >= 45.0


@pytest.mark.asyncio
async def test_ensure_ready_hard_cap_stops_starting_forever(tmp_path: Path) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("starting", encoding="utf-8")

    now = [0.0]

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(503),
        start_wait_s=10.0,
        max_start_wait_s=25.0,
        poll_interval_s=5.0,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.ensure_ready(can_fallback=False) is False
    assert now[0] == 25.0


@pytest.mark.asyncio
async def test_ensure_ready_respects_soft_wait_when_not_starting(
    tmp_path: Path,
) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "state").write_text("up", encoding="utf-8")

    now = [0.0]

    async def fake_sleep(dt: float) -> None:
        now[0] += dt

    client = _make_client(
        tmp_path,
        lambda req: httpx.Response(503),
        start_wait_s=10.0,
        max_start_wait_s=90.0,
        poll_interval_s=5.0,
        sleep=fake_sleep,
        clock=lambda: now[0],
    )
    assert await client.ensure_ready(can_fallback=False) is False
    assert now[0] == 10.0


@pytest.mark.asyncio
async def test_ensure_ready_cooldown_without_fallback_returns_false(
    tmp_path: Path,
) -> None:
    (tmp_path / "state").write_text("cooldown", encoding="utf-8")
    client = _make_client(tmp_path, lambda req: httpx.Response(503))
    assert await client.ensure_ready(can_fallback=False) is False


@pytest.mark.asyncio
async def test_transcribe_multipart_language_and_no_secret_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    (tmp_path / "api_key").write_text("super-secret-colab-key", encoding="utf-8")
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        captured["api_key"] = req.headers.get("x-api-key")
        captured["body"] = req.read()
        return httpx.Response(200, json={"text": "  hola mundo  "})

    client = _make_client(tmp_path, handler)
    with caplog.at_level(logging.DEBUG):
        text = await client.transcribe(
            b"SECRET-AUDIO-BYTES",
            filename="voice.ogg",
            mime_type="audio/ogg",
            language="es",
        )

    assert text == "hola mundo"
    assert captured["url"] == "https://colab.example.com/transcribe"
    assert captured["api_key"] == "super-secret-colab-key"
    assert b'name="audio"' in captured["body"]  # type: ignore[operator]
    assert b'name="language"' in captured["body"]  # type: ignore[operator]
    assert b"es" in captured["body"]  # type: ignore[operator]
    assert "super-secret-colab-key" not in caplog.text
    assert "SECRET-AUDIO-BYTES" not in caplog.text


@pytest.mark.asyncio
async def test_transcribe_omits_auto_language_and_handles_errors(
    tmp_path: Path,
) -> None:
    (tmp_path / "url.txt").write_text("https://colab.example.com", encoding="utf-8")
    bodies: list[bytes] = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(req.read())
        if len(bodies) == 1:
            return httpx.Response(200, json={"text": "   "})
        return httpx.Response(500, text="server error")

    client = _make_client(tmp_path, handler)
    assert await client.transcribe(b"abc", language="auto") is None
    assert b'name="language"' not in bodies[0]
    assert await client.transcribe(b"abc") is None
