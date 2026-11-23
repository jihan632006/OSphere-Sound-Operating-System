"""Speech-to-text stage: microphone capture plus faster-whisper."""

from osphere.stt.recorder import STTUnavailable, record_until_silence
from osphere.stt.whisper_engine import (
    TextTranscriber,
    WhisperTranscriber,
    build_transcriber,
)

__all__ = [
    "STTUnavailable",
    "TextTranscriber",
    "WhisperTranscriber",
    "build_transcriber",
    "record_until_silence",
]
