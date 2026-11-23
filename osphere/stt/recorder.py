"""Stage 1: capture the user's voice from the microphone.

Recording stops automatically after ``silence_duration`` seconds of silence, so
the user does not have to press Ctrl+C after every sentence.
"""

from __future__ import annotations

from typing import Any

from osphere.config import Config

BLOCK_SECONDS = 0.05
PREROLL_BLOCKS = 6


class STTUnavailable(RuntimeError):
    """Raised when speech-to-text cannot run (missing dep, no mic, no speech)."""


def record_until_silence(config: Config | None = None) -> Any:
    """Record mono float32 audio at ``config.sample_rate``.

    Returns a numpy array.  Raises :class:`STTUnavailable` with an install hint
    when the audio stack is missing.
    """
    config = config or Config()
    try:
        import numpy as np
        import sounddevice as sd
    except (ImportError, OSError) as exc:
        raise STTUnavailable(
            "Audio capture needs 'sounddevice' and 'numpy'. "
            "Install them with: pip install -r requirements.txt"
        ) from exc

    block = max(1, int(config.sample_rate * BLOCK_SECONDS))
    max_blocks = max(1, int(config.record_seconds / BLOCK_SECONDS))
    silence_blocks_needed = max(1, int(config.silence_duration / BLOCK_SECONDS))
    threshold = config.silence_threshold

    collected: list[Any] = []
    preroll: list[Any] = []
    speaking = False
    silent_blocks = 0

    try:
        with sd.InputStream(
            samplerate=config.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=block,
        ) as stream:
            for _ in range(max_blocks):
                data, _overflowed = stream.read(block)
                chunk = data[:, 0].copy()
                rms = float(np.sqrt(np.mean(np.square(chunk))))

                if rms >= threshold:
                    if not speaking and preroll:
                        collected.extend(preroll)
                        preroll.clear()
                    speaking = True
                    silent_blocks = 0
                    collected.append(chunk)
                    continue

                if speaking:
                    collected.append(chunk)
                    silent_blocks += 1
                    if silent_blocks >= silence_blocks_needed:
                        break
                else:
                    preroll.append(chunk)
                    if len(preroll) > PREROLL_BLOCKS:
                        preroll.pop(0)
    except STTUnavailable:
        raise
    except Exception as exc:  # sounddevice raises PortAudioError and friends
        raise STTUnavailable(f"Microphone error: {exc}") from exc

    if not collected:
        raise STTUnavailable("I didn't hear anything. Check your microphone and try again.")

    return np.concatenate(collected)
