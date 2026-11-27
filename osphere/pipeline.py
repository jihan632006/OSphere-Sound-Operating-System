"""The full OSphere workflow, wired together.

    Voice -> Speech-to-text -> Intent -> Command -> Execution -> Feedback

Each stage is a separate module; this file only connects them so that every
piece stays testable on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from osphere.commands.registry import CommandError, CommandSpec, build_command
from osphere.config import Config
from osphere.executor import CommandExecutor, ExecutionResult
from osphere.feedback import format_result, help_text, speak
from osphere.intents import Intent, Understanding
from osphere.nlu.classifier import IntentClassifier
from osphere.stt.whisper_engine import build_transcriber

NOT_UNDERSTOOD = (
    "🤔 I didn't understand that.\n"
    "Say \"help\" - help is a command too, and it lists everything I can do."
)

ConfirmFn = Callable[[CommandSpec], bool]


def _deny(_spec: CommandSpec) -> bool:
    return False


@dataclass
class TurnResult:
    """Everything that happened in one interaction (handy for tests/JSON)."""

    transcript: str
    understanding: Understanding
    spec: CommandSpec | None = None
    result: ExecutionResult | None = None
    message: str = ""
    cancelled: bool = False
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "transcript": self.transcript,
            "understanding": self.understanding.to_dict(),
            "command": self.spec.to_dict() if self.spec else None,
            "result": self.result.to_dict() if self.result else None,
            "message": self.message,
            "cancelled": self.cancelled,
            "error": self.error,
        }


@dataclass
class OSpherePipeline:
    config: Config = field(default_factory=Config)
    transcriber: Any = None
    classifier: IntentClassifier | None = None
    executor: CommandExecutor | None = None
    confirm: ConfirmFn = _deny

    def __post_init__(self) -> None:
        if self.classifier is None:
            self.classifier = IntentClassifier(self.config)
        if self.executor is None:
            self.executor = CommandExecutor(self.config)
        if self.transcriber is None:
            self.transcriber = build_transcriber(self.config)

    # -- stages ------------------------------------------------------------
    def listen(self) -> str:
        try:
            return self.transcriber.listen()
        except Exception as exc:  # STTUnavailable and friends
            raise RuntimeError(str(exc)) from exc

    def prepare(self, text: str) -> TurnResult:
        """Stages 3-4: understand a sentence and build its allowed command.

        Nothing is executed here, and no confirmation is asked, so callers
        that cannot block on ``input()`` (the web dashboard) can decide for
        themselves what happens to ``turn.spec``.  A turn whose ``spec`` is
        ``None`` is already finished (help, unknown, or a rejected command).
        """
        assert self.classifier is not None

        understanding = self.classifier.understand(text)
        turn = TurnResult(transcript=text, understanding=understanding)

        if understanding.intent is Intent.HELP:
            turn.message = help_text()
            return self._finish(turn)

        if understanding.intent is Intent.UNKNOWN:
            turn.message = NOT_UNDERSTOOD
            return self._finish(turn)

        try:
            turn.spec = build_command(understanding, self.config)
        except CommandError as exc:
            turn.error = str(exc)
            turn.message = f"⚠️ {exc}"
            return self._finish(turn)
        return turn

    def execute(self, turn: TurnResult) -> TurnResult:
        """Stages 5-6: run a prepared turn's command and format the answer."""
        assert self.executor is not None and turn.spec is not None
        turn.result = self.executor.run(turn.spec)
        turn.message = format_result(turn.spec, turn.result)
        return self._finish(turn)

    def cancel(self, turn: TurnResult) -> TurnResult:
        """Mark a prepared turn as declined without running anything."""
        assert turn.spec is not None
        turn.cancelled = True
        turn.message = f"👍 Okay, cancelled: {turn.spec.description}."
        return self._finish(turn)

    def handle_text(self, text: str) -> TurnResult:
        turn = self.prepare(text)
        if turn.spec is None:
            return turn

        if turn.spec.requires_confirmation and self.config.require_confirmation:
            if not self.confirm(turn.spec):
                return self.cancel(turn)

        return self.execute(turn)

    def handle_voice(self) -> TurnResult:
        try:
            transcript = self.listen()
        except RuntimeError as exc:
            return TurnResult(
                transcript="",
                understanding=Understanding(Intent.UNKNOWN),
                message=f"🎤 {exc}",
                error=str(exc),
            )
        return self.handle_text(transcript)

    # -- helpers -----------------------------------------------------------
    def _finish(self, turn: TurnResult) -> TurnResult:
        speak(turn.message, self.config)
        return turn
