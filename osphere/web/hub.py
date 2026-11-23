"""In-process event bus that feeds the local dashboard.

The dashboard is just a second *view* over the same pipeline: every turn the
pipeline handles is turned into a record here, kept in a small bounded history,
and pushed to every connected browser over Server-Sent Events.

No third-party packages, no database, no network beyond loopback.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

#: How many finished turns the dashboard remembers (newest last).
MAX_HISTORY = 100

#: Per-subscriber buffer.  A browser that cannot keep up simply drops events
#: and resyncs from ``GET /api/state`` instead of slowing the pipeline down.
SUBSCRIBER_BUFFER = 256


def status_for(turn: dict[str, Any]) -> str:
    """Classify a finished turn for the history list."""
    if turn.get("cancelled"):
        return "cancelled"
    if turn.get("error"):
        return "failed"
    result = turn.get("result")
    if isinstance(result, dict) and not result.get("ok"):
        return "failed"
    understanding = turn.get("understanding") or {}
    if understanding.get("intent") == "UNKNOWN":
        return "unknown"
    return "ok"


@dataclass(frozen=True)
class TurnRecord:
    """One completed interaction, as the dashboard displays it."""

    id: int
    ts: float
    source: str  # "text" | "voice"
    status: str  # "ok" | "failed" | "cancelled" | "unknown"
    turn: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "ts": self.ts,
            "source": self.source,
            "status": self.status,
            "turn": self.turn,
        }


class EventHub:
    """Bounded history plus a fan-out queue per SSE client.

    All mutation happens under one lock; publishing never blocks on a slow
    subscriber because queues are non-blocking and full ones drop events.
    """

    def __init__(self, max_history: int = MAX_HISTORY) -> None:
        self._lock = threading.Lock()
        self._history: deque[TurnRecord] = deque(maxlen=max_history)
        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._status = "idle"
        self._detail = ""
        self._next_id = 1

    # -- subscribers -------------------------------------------------------
    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        channel: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=SUBSCRIBER_BUFFER)
        with self._lock:
            self._subscribers.add(channel)
        return channel

    def unsubscribe(self, channel: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(channel)

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event: dict[str, Any]) -> None:
        """Send an event to every connected dashboard (best effort)."""
        with self._lock:
            subscribers = list(self._subscribers)
        for channel in subscribers:
            try:
                channel.put_nowait(event)
            except queue.Full:  # pragma: no cover - only a stalled browser
                continue

    # -- state -------------------------------------------------------------
    def set_status(self, status: str, detail: str = "") -> None:
        with self._lock:
            if self._status == status and self._detail == detail:
                return
            self._status = status
            self._detail = detail
        self.publish({"type": "status", "status": status, "detail": detail})

    def status(self) -> dict[str, str]:
        with self._lock:
            return {"status": self._status, "detail": self._detail}

    def add_turn(self, turn: dict[str, Any], source: str) -> TurnRecord:
        status = status_for(turn)
        with self._lock:
            record = TurnRecord(
                id=self._next_id,
                ts=time.time(),
                source=source,
                status=status,
                turn=turn,
            )
            self._next_id += 1
            self._history.append(record)
        self.publish({"type": "turn", "record": record.to_dict()})
        return record

    def history(self) -> list[dict[str, Any]]:
        with self._lock:
            return [record.to_dict() for record in self._history]

    def clear(self) -> None:
        with self._lock:
            self._history.clear()
            self._next_id = 1
