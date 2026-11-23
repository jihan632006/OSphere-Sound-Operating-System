"""Stage 2: turn recorded audio into text with faster-whisper (offline)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from osphere.config import Config
from osphere.stt.recorder import STTUnavailable, record_until_silence


class WhisperTranscriber:
    """Lazy wrapper around ``faster_whisper.WhisperModel``.

    The model is loaded on first use because importing/loading costs a few
    seconds and should not slow down text-mode runs.
    """

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()
        self._model: Any | None = None

    def _load(self) -> Any:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise STTUnavailable(
                    "Speech-to-text needs 'faster-whisper'. "
                    "Install it with: pip install -r requirements.txt"
                ) from exc
            try:
                self._model = WhisperModel(
                    self.config.whisper_model,
                    device=self.config.whisper_device,
                    compute_type=self.config.whisper_compute_type,
                )
            except Exception as exc:
                raise STTUnavailable(f"Could not load the Whisper model: {exc}") from exc
        return self._model

    def transcribe_audio(self, audio: Any) -> str:
        model = self._load()
        try:
            segments, _info = model.transcribe(
                audio,
                language=self.config.language,
                vad_filter=True,
                beam_size=1,
            )
            text = " ".join(segment.text.strip() for segment in segments).strip()
        except Exception as exc:
            raise STTUnavailable(f"Transcription failed: {exc}") from exc
        if not text:
            raise STTUnavailable("I couldn't make out any words. Please try again.")
        return text

    def transcribe_file(self, path: str | Path) -> str:
        return self.transcribe_audio(str(path))

    def listen(self) -> str:
        """Record one utterance and return its transcript."""
        audio = record_until_silence(self.config)
        return self.transcribe_audio(audio)


class TextTranscriber:
    """Stand-in for the microphone, used by tests and ``--text`` mode."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    def listen(self) -> str:
        self.calls += 1
        return self.text


def build_transcriber(config: Config, text: str | None = None) -> Any:
    """Pick the transcriber for the current config (voice or scripted text)."""
    if text is not None or config.stt_engine == "text":
        return TextTranscriber(text or "")
    return WhisperTranscriber(config)
