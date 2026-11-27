"""Shared intent vocabulary for OSphere.

Everything the system can understand lives here.  Keeping the vocabulary
fixed is a security property: the AI layer is only allowed to *choose* one of
these intents, never to invent a new command.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Intent(str, Enum):
    """Closed set of supported user intentions."""

    OPEN_APP = "OPEN_APP"
    CLOSE_APP = "CLOSE_APP"
    OPEN_WEBSITE = "OPEN_WEBSITE"
    SEARCH_WEB = "SEARCH_WEB"
    LIST_FILES = "LIST_FILES"
    FIND_FILE = "FIND_FILE"
    READ_FILE = "READ_FILE"
    WRITE_FILE = "WRITE_FILE"
    SHOW_CWD = "SHOW_CWD"
    CREATE_FOLDER = "CREATE_FOLDER"
    CREATE_FILE = "CREATE_FILE"
    DELETE = "DELETE"
    RENAME = "RENAME"
    COPY = "COPY"
    SHOW_DATE = "SHOW_DATE"
    SHOW_TIME = "SHOW_TIME"
    SYSTEM_INFO = "SYSTEM_INFO"
    DISK_USAGE = "DISK_USAGE"
    MEMORY_USAGE = "MEMORY_USAGE"
    LIST_PROCESSES = "LIST_PROCESSES"
    BATTERY = "BATTERY"
    NETWORK = "NETWORK"
    TAKE_SCREENSHOT = "TAKE_SCREENSHOT"
    VOLUME = "VOLUME"
    BRIGHTNESS = "BRIGHTNESS"
    MEDIA = "MEDIA"
    LOCK_SCREEN = "LOCK_SCREEN"
    SHUTDOWN = "SHUTDOWN"
    REBOOT = "REBOOT"
    HELP = "HELP"
    UNKNOWN = "UNKNOWN"


#: Intents that never reach the command registry.
NON_EXECUTABLE: frozenset[Intent] = frozenset({Intent.HELP, Intent.UNKNOWN})


@dataclass(frozen=True)
class Understanding:
    """Result of the intent-understanding stage (stage 3 of the workflow).

    ``slots`` holds only *raw* values extracted from speech.  They are plain
    strings on purpose: the command layer re-validates every slot before it
    becomes part of an argv, so nothing coming from speech or an LLM is ever
    trusted.
    """

    intent: Intent
    slots: dict[str, str] = field(default_factory=dict)
    confidence: float = 0.0
    raw_text: str = ""
    source: str = "rules"  # "rules" | "llm" | "empty"

    def to_dict(self) -> dict[str, object]:
        return {
            "intent": self.intent.value,
            "slots": dict(self.slots),
            "confidence": round(self.confidence, 3),
            "raw_text": self.raw_text,
            "source": self.source,
        }


def unknown(raw_text: str = "") -> Understanding:
    return Understanding(intent=Intent.UNKNOWN, raw_text=raw_text)
