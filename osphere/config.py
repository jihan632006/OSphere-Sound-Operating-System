"""Configuration for OSphere, loaded from environment variables.

Every tunable lives in one frozen dataclass so tests can build a config
without touching the process environment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

TRUE_VALUES = {"1", "true", "yes", "on"}
FALSE_VALUES = {"0", "false", "no", "off", ""}


def _env_str(name: str, default: str) -> str:
    value = os.environ.get(name)
    return default if value is None or value.strip() == "" else value.strip()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    raw = raw.strip().lower()
    if raw in TRUE_VALUES:
        return True
    if raw in FALSE_VALUES:
        return False
    return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env_str(name, str(default)))
    except ValueError:
        return default


def _env_optional(name: str) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return None
    return value.strip()


@dataclass(frozen=True)
class Config:
    """All runtime settings.

    The sandbox directory is the only place OSphere is allowed to create or
    delete files, which keeps ``rm -r`` from turning into a foot-gun.
    """

    sandbox_dir: Path = Path("~/OSphere").expanduser()

    # Speech-to-text
    stt_engine: str = "whisper"  # "whisper" | "text"
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    language: str | None = None  # e.g. "en" or "ar"; None = auto-detect
    record_seconds: float = 10.0
    silence_threshold: float = 0.012
    silence_duration: float = 1.0
    sample_rate: int = 16_000

    # Intent understanding
    llm_enabled: bool = False
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str | None = None
    llm_timeout: float = 15.0
    llm_min_rule_confidence: float = 0.75

    # Execution
    dry_run: bool = False  # print the command instead of running it
    require_confirmation: bool = True
    command_timeout: float = 20.0
    max_output_chars: int = 4000

    # Feedback
    speak: bool = False  # read the answer back with espeak-ng

    @classmethod
    def from_env(cls) -> "Config":
        sandbox = Path(_env_str("OSPHERE_SANDBOX", "~/OSphere")).expanduser()
        return cls(
            sandbox_dir=sandbox,
            stt_engine=_env_str("OSPHERE_STT", "whisper").lower(),
            whisper_model=_env_str("OSPHERE_WHISPER_MODEL", "small"),
            whisper_device=_env_str("OSPHERE_WHISPER_DEVICE", "cpu"),
            whisper_compute_type=_env_str("OSPHERE_WHISPER_COMPUTE", "int8"),
            language=_env_optional("OSPHERE_LANGUAGE"),
            record_seconds=_env_float("OSPHERE_RECORD_SECONDS", 10.0),
            silence_threshold=_env_float("OSPHERE_SILENCE_THRESHOLD", 0.012),
            silence_duration=_env_float("OSPHERE_SILENCE_DURATION", 1.0),
            sample_rate=int(_env_float("OSPHERE_SAMPLE_RATE", 16_000)),
            llm_enabled=_env_bool("OSPHERE_LLM", False),
            llm_base_url=_env_str("OSPHERE_LLM_BASE_URL", "https://api.openai.com/v1"),
            llm_model=_env_str("OSPHERE_LLM_MODEL", "gpt-4o-mini"),
            llm_api_key=_env_optional("OSPHERE_LLM_API_KEY") or _env_optional("OPENAI_API_KEY"),
            llm_timeout=_env_float("OSPHERE_LLM_TIMEOUT", 15.0),
            llm_min_rule_confidence=_env_float("OSPHERE_LLM_MIN_CONFIDENCE", 0.75),
            dry_run=_env_bool("OSPHERE_DRY_RUN", False),
            require_confirmation=_env_bool("OSPHERE_CONFIRM", True),
            command_timeout=_env_float("OSPHERE_COMMAND_TIMEOUT", 20.0),
            max_output_chars=int(_env_float("OSPHERE_MAX_OUTPUT", 4000)),
            speak=_env_bool("OSPHERE_SPEAK", False),
        )

    def ensure_sandbox(self) -> Path:
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        return self.sandbox_dir
