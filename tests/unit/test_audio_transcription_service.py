"""Unit tests for AudioTranscriptionService and media_text audio helpers."""

from __future__ import annotations

import pytest

from diana.application.audio_transcription_service import (
    AudioTranscriptionResult,
    AudioTranscriptionService,
    audio_activity_snapshot,
)
from diana.application.media_text import (
    SENSITIVE_MARK,
    audio_without_transcript,
    compose_audio_text,
    compose_video_note_text,
)
from diana.application.video_vision_service import VideoVisionResult
from diana.infrastructure.audio.extract import AudioExtractionError


class FakeColab:
    def __init__(
        self,
        *,
        configured: bool = True,
        ready: bool = True,
        transcript: str | None = "hola colab",
        exc: Exception | None = None,
    ) -> None:
        self._configured = configured
        self._ready = ready
        self._transcript = transcript
        self._exc = exc
        self.calls: list[tuple[str, object]] = []

    def is_configured(self) -> bool:
        return self._configured

    async def ensure_ready(self, *, can_fallback: bool) -> bool:
        self.calls.append(("ensure_ready", can_fallback))
        if self._exc is not None:
            raise self._exc
        return self._ready

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.ogg",
        mime_type: str = "audio/ogg",
        language: str = "auto",
    ) -> str | None:
        self.calls.append(("transcribe", (filename, mime_type, language)))
        return self._transcript


class FakeReplicate:
    def __init__(
        self,
        *,
        configured: bool = True,
        transcript: str | None = "hola replicate",
        exc: Exception | None = None,
    ) -> None:
        self._configured = configured
        self._transcript = transcript
        self._exc = exc
        self.calls: list[tuple[str, str, str]] = []

    def is_configured(self) -> bool:
        return self._configured

    async def transcribe(
        self,
        audio_bytes: bytes,
        *,
        filename: str = "audio.ogg",
        mime_type: str = "audio/ogg",
        language: str = "auto",
    ) -> str | None:
        self.calls.append((filename, mime_type, language))
        if self._exc is not None:
            raise self._exc
        return self._transcript


class FakeExtractor:
    def __init__(
        self,
        result: bytes | None = b"wav-bytes",
        *,
        exc: Exception | None = None,
    ) -> None:
        self._result = result
        self._exc = exc

    def extract_audio(self, media_bytes: bytes) -> bytes | None:
        if self._exc is not None:
            raise self._exc
        return self._result


@pytest.mark.asyncio
async def test_disabled_or_unconfigured_returns_disabled() -> None:
    svc = AudioTranscriptionService(
        colab=FakeColab(configured=False),
        replicate=FakeReplicate(configured=False),
        enabled=True,
        backend="auto",
    )
    assert svc.backend_ready is False
    assert svc.enabled is False
    res = await svc.transcribe(b"abc")
    assert res == AudioTranscriptionResult(enabled=False)

    svc_off = AudioTranscriptionService(
        colab=FakeColab(configured=True),
        enabled=False,
        backend="colab",
    )
    assert svc_off.enabled is False
    assert await svc_off.transcribe(b"abc") == AudioTranscriptionResult(enabled=False)


@pytest.mark.asyncio
async def test_auto_prefers_colab_and_falls_back_to_replicate() -> None:
    before = audio_activity_snapshot()
    colab = FakeColab(ready=True, transcript="hola desde colab")
    rep = FakeReplicate(transcript="hola replicate")
    svc = AudioTranscriptionService(
        colab=colab,
        replicate=rep,
        enabled=True,
        backend="auto",
        language="es",
    )
    res = await svc.transcribe(b"audio")
    assert res.enabled is True
    assert res.transcript == "hola desde colab"
    assert res.backend == "colab"
    assert rep.calls == []
    assert colab.calls[0] == ("ensure_ready", True)
    after = audio_activity_snapshot()
    assert after["analyzed"] == before["analyzed"] + 1
    assert after["transcribed"] == before["transcribed"] + 1
    assert after["colab_ok"] == before["colab_ok"] + 1

    # Fallback when Colab not ready
    colab_down = FakeColab(ready=False)
    rep2 = FakeReplicate(transcript="desde fallback")
    svc2 = AudioTranscriptionService(
        colab=colab_down,
        replicate=rep2,
        enabled=True,
        backend="auto",
    )
    res2 = await svc2.transcribe(b"audio")
    assert res2.transcript == "desde fallback"
    assert res2.backend == "replicate"
    after2 = audio_activity_snapshot()
    assert after2["replicate_ok"] == after["replicate_ok"] + 1


@pytest.mark.asyncio
async def test_colab_only_never_uses_replicate_and_catches_errors() -> None:
    colab = FakeColab(exc=RuntimeError("boom"))
    rep = FakeReplicate(transcript="should not run")
    svc = AudioTranscriptionService(
        colab=colab,
        replicate=rep,
        enabled=True,
        backend="colab",
    )
    res = await svc.transcribe(b"audio")
    assert res.enabled is True
    assert res.transcript is None
    assert res.reason == "colab_error"
    assert rep.calls == []


@pytest.mark.asyncio
async def test_whitespace_transcript_treated_as_empty() -> None:
    before = audio_activity_snapshot()
    svc = AudioTranscriptionService(
        replicate=FakeReplicate(transcript="   \n\t "),
        enabled=True,
        backend="replicate",
    )
    res = await svc.transcribe(b"audio")
    assert res.enabled is True
    assert res.transcript is None
    assert res.reason == "empty_transcript"
    after = audio_activity_snapshot()
    assert after["failed"] == before["failed"] + 1


@pytest.mark.asyncio
async def test_empty_audio_records_failure() -> None:
    svc = AudioTranscriptionService(
        replicate=FakeReplicate(),
        enabled=True,
        backend="replicate",
    )
    res = await svc.transcribe(b"")
    assert res.enabled is True
    assert res.transcript is None
    assert res.reason == "empty_audio"


@pytest.mark.asyncio
async def test_transcribe_video_note_flows() -> None:
    # No audio stream
    before = audio_activity_snapshot()
    svc_silent = AudioTranscriptionService(
        colab=FakeColab(),
        extractor=FakeExtractor(None),
        enabled=True,
        backend="colab",
    )
    res_silent = await svc_silent.transcribe_video_note(b"video")
    assert res_silent.enabled is True
    assert res_silent.no_audio is True
    assert res_silent.reason == "no_audio"
    assert audio_activity_snapshot()["no_audio"] == before["no_audio"] + 1

    # Extraction error
    svc_err = AudioTranscriptionService(
        colab=FakeColab(),
        extractor=FakeExtractor(exc=AudioExtractionError("ffprobe failed")),
        enabled=True,
        backend="colab",
    )
    res_err = await svc_err.transcribe_video_note(b"video")
    assert res_err.enabled is True
    assert res_err.transcript is None
    assert res_err.reason == "extract_failed"

    # Happy path
    colab = FakeColab(transcript="hola video")
    svc_ok = AudioTranscriptionService(
        colab=colab,
        extractor=FakeExtractor(b"wav-data"),
        enabled=True,
        backend="colab",
    )
    res_ok = await svc_ok.transcribe_video_note(b"video")
    assert res_ok.transcript == "hola video"
    assert res_ok.backend == "colab"
    assert colab.calls[-1] == ("transcribe", ("video_note.wav", "audio/wav", "auto"))

    # Missing extractor
    svc_no_ext = AudioTranscriptionService(
        colab=FakeColab(),
        extractor=None,
        enabled=True,
        backend="colab",
    )
    assert (await svc_no_ext.transcribe_video_note(b"video")).reason == "no_extractor"


def test_media_text_audio_helpers() -> None:
    ok = AudioTranscriptionResult(enabled=True, transcript="  buenas  ", backend="colab")
    off = AudioTranscriptionResult(enabled=False)
    empty = AudioTranscriptionResult(enabled=True, transcript="   ")
    no_audio = AudioTranscriptionResult(enabled=True, no_audio=True, reason="no_audio")

    assert audio_without_transcript(ok) is False
    assert audio_without_transcript(no_audio) is False
    assert audio_without_transcript(off) is True
    assert audio_without_transcript(empty) is True

    assert compose_audio_text(ok, tag="nota de voz") == '[nota de voz: "buenas"]'
    assert (
        compose_audio_text(ok, tag="audio", caption="mira esto")
        == '[audio: "buenas"] mira esto'
    )
    assert compose_audio_text(off, tag="nota de voz") == "[nota de voz]"
    assert compose_audio_text(empty, tag="audio", caption="hola") == "[audio] hola"


def test_media_text_compose_video_note_text() -> None:
    vis_ok = VideoVisionResult(enabled=True, sensitive=False, description="una calle")
    vis_sens = VideoVisionResult(enabled=True, sensitive=True, reason="identidad")
    vis_off = VideoVisionResult(enabled=False)
    aud_ok = AudioTranscriptionResult(enabled=True, transcript="hola")
    aud_none = AudioTranscriptionResult(enabled=True, no_audio=True)

    assert (
        compose_video_note_text(
            vision_result=vis_sens, audio_result=aud_ok, tag="video circular"
        )
        == f'[video circular] {SENSITIVE_MARK} | audio: "hola"'
    )
    assert (
        compose_video_note_text(
            vision_result=vis_sens, audio_result=aud_none, tag="video circular"
        )
        == f"[video circular] {SENSITIVE_MARK}"
    )
    assert (
        compose_video_note_text(
            vision_result=vis_ok,
            audio_result=aud_ok,
            tag="video circular",
            caption="cap",
        )
        == '[video circular: una calle | audio: "hola"] cap'
    )
    assert (
        compose_video_note_text(
            vision_result=vis_ok, audio_result=None, tag="video circular"
        )
        == "[video circular: una calle]"
    )
    assert (
        compose_video_note_text(
            vision_result=vis_off, audio_result=aud_ok, tag="video circular"
        )
        == '[video circular: audio: "hola"]'
    )
    assert (
        compose_video_note_text(
            vision_result=None, audio_result=None, tag="video circular"
        )
        == "[video circular]"
    )
