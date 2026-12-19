"""Audio extraction and transcription infrastructure clients."""

from diana.infrastructure.audio.colab_whisper import ColabWhisperClient
from diana.infrastructure.audio.extract import (
    AudioExtractionError,
    AudioExtractor,
    FfmpegAudioExtractor,
)
from diana.infrastructure.audio.replicate_whisper import ReplicateWhisperClient

__all__ = [
    "AudioExtractionError",
    "AudioExtractor",
    "ColabWhisperClient",
    "FfmpegAudioExtractor",
    "ReplicateWhisperClient",
]
