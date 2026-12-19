"""Unit tests for FfmpegAudioExtractor."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from diana.infrastructure.audio.extract import (
    AudioExtractionError,
    FfmpegAudioExtractor,
)


def _completed(
    args: list[str],
    *,
    returncode: int = 0,
    stdout: bytes = b"",
    stderr: bytes = b"",
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(
        args=args, returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_extract_audio_empty_bytes_raises() -> None:
    extractor = FfmpegAudioExtractor()
    with pytest.raises(AudioExtractionError):
        extractor.extract_audio(b"")


def test_extract_audio_returns_none_when_no_audio_stream() -> None:
    calls: list[list[str]] = []

    def fake_run(cmd, *, capture_output, timeout, check):
        calls.append(cmd)
        assert cmd[0] == "ffprobe"
        return _completed(cmd, returncode=0, stdout=b"")

    extractor = FfmpegAudioExtractor()
    with patch("diana.infrastructure.audio.extract.subprocess.run", fake_run):
        result = extractor.extract_audio(b"fake-video")

    assert result is None
    assert len(calls) == 1
    assert "-select_streams" in calls[0]
    assert "a" in calls[0]


def test_extract_audio_converts_to_16khz_mono_wav_and_cleans_tmpdir() -> None:
    captured_cmds: list[list[str]] = []
    seen_tmp_dirs: list[Path] = []

    def fake_run(cmd, *, capture_output, timeout, check):
        captured_cmds.append(cmd)
        if cmd[0] == "my-ffprobe":
            source = Path(cmd[-1])
            seen_tmp_dirs.append(source.parent)
            assert source.read_bytes() == b"video-bytes"
            return _completed(cmd, returncode=0, stdout=b"audio\n")
        assert cmd[0] == "my-ffmpeg"
        out = Path(cmd[-1])
        out.write_bytes(b"RIFF....WAVEfake")
        return _completed(cmd, returncode=0)

    extractor = FfmpegAudioExtractor(
        ffmpeg_bin="my-ffmpeg",
        ffprobe_bin="my-ffprobe",
        timeout_s=12.0,
        max_duration_s=120.0,
    )
    with patch("diana.infrastructure.audio.extract.subprocess.run", fake_run):
        wav = extractor.extract_audio(b"video-bytes")

    assert wav == b"RIFF....WAVEfake"
    assert len(captured_cmds) == 2
    ffmpeg_cmd = captured_cmds[1]
    assert "-ac" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ac") + 1] == "1"
    assert "-ar" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-ar") + 1] == "16000"
    assert (
        "-acodec" in ffmpeg_cmd
        and ffmpeg_cmd[ffmpeg_cmd.index("-acodec") + 1] == "pcm_s16le"
    )
    assert "-t" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-t") + 1] == "120.000"
    assert seen_tmp_dirs and not seen_tmp_dirs[0].exists()


def test_extract_audio_ffprobe_failure_raises() -> None:
    def fake_run(cmd, *, capture_output, timeout, check):
        return _completed(cmd, returncode=1, stderr=b"boom")

    extractor = FfmpegAudioExtractor()
    with patch("diana.infrastructure.audio.extract.subprocess.run", fake_run):
        with pytest.raises(AudioExtractionError, match="ffprobe"):
            extractor.extract_audio(b"bad-video")


def test_extract_audio_ffmpeg_failure_raises() -> None:
    def fake_run(cmd, *, capture_output, timeout, check):
        if cmd[0] == "ffprobe":
            return _completed(cmd, returncode=0, stdout=b"audio\n")
        return _completed(cmd, returncode=2, stderr=b"fail")

    extractor = FfmpegAudioExtractor()
    with patch("diana.infrastructure.audio.extract.subprocess.run", fake_run):
        with pytest.raises(AudioExtractionError, match="ffmpeg"):
            extractor.extract_audio(b"video")


def test_extract_audio_subprocess_oserror_raises() -> None:
    def fake_run(cmd, *, capture_output, timeout, check):
        raise FileNotFoundError("ffprobe not found")

    extractor = FfmpegAudioExtractor()
    with patch("diana.infrastructure.audio.extract.subprocess.run", fake_run):
        with pytest.raises(AudioExtractionError, match="FileNotFoundError"):
            extractor.extract_audio(b"video")
