"""Dashboard controller: the pipeline, driven from a web page.

The CLI asks for confirmation on the terminal; a web page cannot.  So the
controller uses :meth:`OSpherePipeline.prepare` (understand + validate, no
execution), parks risky commands in a short-lived pending list, and only calls
:meth:`OSpherePipeline.execute` once the browser posts back the token.

That keeps the security model intact: a dangerous command is still blocked
until a human approves it, only the channel changed.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from osphere import __version__
from osphere.commands.registry import CommandSpec
from osphere.config import Config
from osphere.pipeline import OSpherePipeline, TurnResult
from osphere.web.hub import EventHub

#: How long a risky command waits for the browser to approve it.
PENDING_TTL = 120.0

#: Upper bound on parked confirmations, so a script cannot grow the list.
MAX_PENDING = 8

ListenFn = Callable[[], str]


@dataclass
class PendingCommand:
    """A validated but deliberately unexecuted command."""

    token: str
    spec: CommandSpec
    turn: TurnResult
    source: str
    created: float

    def expired(self, ttl: float) -> bool:
        return ttl >= 0 and (time.time() - self.created) > ttl

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "source": self.source,
            "created": self.created,
            "turn": self.turn.to_dict(),
        }


@dataclass
class DashboardController:
    config: Config = field(default_factory=Config)
    hub: EventHub = field(default_factory=EventHub)
    pending_ttl: float = PENDING_TTL
    listen: ListenFn | None = None
    pipeline: OSpherePipeline | None = None

    def __post_init__(self) -> None:
        if self.pipeline is None:
            # The dashboard never lets the pipeline ask on stdin by itself.
            self.pipeline = OSpherePipeline(config=self.config, confirm=lambda _spec: False)
        self._lock = threading.Lock()
        self._exec_lock = threading.Lock()
        self._pending: dict[str, PendingCommand] = {}
        self._voice_thread: threading.Thread | None = None
        self._stop_voice = threading.Event()
        self._stop_voice.set()

    # -- text --------------------------------------------------------------
    def submit_text(self, text: str, source: str = "text") -> dict[str, Any]:
        """Handle one sentence; returns a small JSON-able status object."""
        text = (text or "").strip()
        if not text:
            return {"status": "ignored", "message": "I didn't hear anything."}

        assert self.pipeline is not None
        self.hub.publish({"type": "heard", "transcript": text, "source": source})

        turn = self.pipeline.prepare(text)
        if turn.spec is None:
            return {"status": "done", "record": self._record(turn, source)}

        if turn.spec.requires_confirmation and self.config.require_confirmation:
            pending = self._park(turn, source)
            return {"status": "pending_confirmation", "pending": pending.to_dict()}

        return self._run(turn, source)

    def _run(self, turn: TurnResult, source: str) -> dict[str, Any]:
        assert self.pipeline is not None and turn.spec is not None
        with self._exec_lock:
            self.hub.set_status("executing", turn.spec.description)
            turn = self.pipeline.execute(turn)
        self.hub.set_status("idle")
        return {"status": "done", "record": self._record(turn, source)}

    def _record(self, turn: TurnResult, source: str) -> dict[str, Any]:
        return self.hub.add_turn(turn.to_dict(), source).to_dict()

    # -- confirmation ------------------------------------------------------
    def _park(self, turn: TurnResult, source: str) -> PendingCommand:
        assert turn.spec is not None
        pending = PendingCommand(
            token=secrets.token_urlsafe(12),
            spec=turn.spec,
            turn=turn,
            source=source,
            created=time.time(),
        )
        with self._lock:
            self._drop_expired()
            while len(self._pending) >= MAX_PENDING:
                # Oldest first: an unanswered prompt must not pile up.
                oldest = min(self._pending.values(), key=lambda item: item.created)
                self._pending.pop(oldest.token, None)
            self._pending[pending.token] = pending
        self.hub.publish({"type": "pending", "pending": pending.to_dict()})
        return pending

    def resolve(self, token: str, approve: bool) -> tuple[int, dict[str, Any]]:
        """Answer a parked confirmation. Returns ``(http_status, body)``."""
        with self._lock:
            self._drop_expired()
            pending = self._pending.pop(token or "", None)

        if pending is None:
            return 409, {"error": "That confirmation expired or was already answered."}

        self.hub.publish({"type": "resolved", "token": pending.token, "approved": approve})

        assert self.pipeline is not None
        if not approve:
            turn = self.pipeline.cancel(pending.turn)
            self.hub.set_status("idle")
            return 200, {"status": "cancelled", "record": self._record(turn, pending.source)}

        return 200, self._run(pending.turn, pending.source)

    def _drop_expired(self) -> None:
        for token, pending in list(self._pending.items()):
            if pending.expired(self.pending_ttl):
                self._pending.pop(token, None)
                self.hub.publish({"type": "resolved", "token": token, "approved": False})

    def _has_pending(self) -> bool:
        with self._lock:
            self._drop_expired()
            return bool(self._pending)

    # -- voice -------------------------------------------------------------
    def start_voice(self) -> dict[str, Any]:
        if self._voice_thread is not None and self._voice_thread.is_alive():
            return {"status": "listening"}
        self._stop_voice.clear()
        self._voice_thread = threading.Thread(
            target=self._voice_loop, name="osphere-voice", daemon=True
        )
        self._voice_thread.start()
        self.hub.publish({"type": "voice", "listening": True})
        return {"status": "listening"}

    def stop_voice(self) -> dict[str, Any]:
        self._stop_voice.set()
        self.hub.set_status("idle")
        self.hub.publish({"type": "voice", "listening": False})
        return {"status": "idle"}

    @property
    def is_listening(self) -> bool:
        return self._voice_thread is not None and self._voice_thread.is_alive()

    def _voice_loop(self) -> None:
        assert self.pipeline is not None
        listen = self.listen or self.pipeline.listen
        self.hub.set_status("listening", "Speak a command.")
        try:
            while not self._stop_voice.is_set():
                # Never stack prompts: wait for the browser to answer the last one.
                if self._has_pending():
                    time.sleep(0.2)
                    continue
                try:
                    text = listen()
                except Exception as exc:  # STTUnavailable, no mic, bad model...
                    self.hub.publish({"type": "error", "message": str(exc)})
                    break
                if not text.strip():
                    continue
                self.submit_text(text, source="voice")
                if not self._has_pending():
                    self.hub.set_status("listening", "Speak a command.")
        finally:
            self.hub.set_status("idle")
            self.hub.publish({"type": "voice", "listening": False})

    # -- snapshot ----------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._drop_expired()
            pending = [item.to_dict() for item in self._pending.values()]
        return {
            "version": __version__,
            "dry_run": self.config.dry_run,
            "sandbox": str(self.config.sandbox_dir),
            **self.hub.status(),
            "listening": self.is_listening,
            "turns": self.hub.history(),
            "pending": pending,
            "help": _help_line(),
        }

    def stop(self) -> None:
        self.stop_voice()


def _help_line() -> str:
    from osphere.feedback import help_text

    return help_text()
