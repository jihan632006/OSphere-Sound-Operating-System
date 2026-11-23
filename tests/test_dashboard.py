"""Tests for the dashboard controller (no HTTP involved)."""

from __future__ import annotations

import time
from pathlib import Path
from queue import Empty

from osphere.config import Config
from osphere.web.dashboard import DashboardController
from osphere.web.hub import EventHub, status_for


def _controller(
    tmp_path: Path,
    *,
    dry_run: bool = True,
    require_confirmation: bool = True,
    pending_ttl: float = 120.0,
    listen=None,
) -> DashboardController:
    config = Config(
        sandbox_dir=tmp_path,
        dry_run=dry_run,
        require_confirmation=require_confirmation,
        stt_engine="text",
    )
    return DashboardController(config=config, listen=listen, pending_ttl=pending_ttl)


def _drain(channel) -> list[dict]:
    events = []
    while True:
        try:
            events.append(channel.get_nowait())
        except Empty:
            return events


def test_help_turn_is_recorded(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    body = controller.submit_text("help")

    assert body["status"] == "done"
    record = body["record"]
    assert record["status"] == "ok"
    assert record["turn"]["command"] is None
    assert "create a folder" in record["turn"]["message"]

    snapshot = controller.snapshot()
    assert len(snapshot["turns"]) == 1
    assert snapshot["turns"][0]["turn"]["transcript"] == "help"


def test_unknown_sentence_is_marked_unknown(tmp_path: Path) -> None:
    record = _controller(tmp_path).submit_text("make me a sandwich")["record"]
    assert record["status"] == "unknown"
    assert record["turn"]["understanding"]["intent"] == "UNKNOWN"


def test_folder_command_runs_dry_and_streams_events(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    channel = controller.hub.subscribe()

    body = controller.submit_text("create a folder called Projects")

    record = body["record"]
    assert record["status"] == "ok"
    assert "mkdir" in record["turn"]["command"]["preview"]
    assert record["turn"]["result"]["dry_run"] is True

    events = _drain(channel)
    assert [event["type"] for event in events] == ["heard", "status", "status", "turn"]
    assert events[0]["transcript"] == "create a folder called Projects"
    assert events[-1]["record"]["id"] == record["id"]


def test_destructive_command_waits_for_the_browser(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    channel = controller.hub.subscribe()

    body = controller.submit_text("delete Projects")

    assert body["status"] == "pending_confirmation"
    pending = body["pending"]
    assert pending["turn"]["command"]["risk"] == "DESTRUCTIVE"
    # Nothing ran, and nothing entered the history yet.
    assert pending["turn"]["result"] is None
    assert controller.snapshot()["turns"] == []
    assert len(controller.snapshot()["pending"]) == 1
    assert "pending" in [event["type"] for event in _drain(channel)]

    status, resolved = controller.resolve(pending["token"], True)
    assert status == 200
    assert resolved["status"] == "done"
    assert resolved["record"]["turn"]["result"]["dry_run"] is True
    assert controller.snapshot()["pending"] == []
    assert len(controller.snapshot()["turns"]) == 1


def test_destructive_command_can_be_cancelled(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    token = controller.submit_text("shutdown")["pending"]["token"]

    status, body = controller.resolve(token, False)

    assert status == 200
    assert body["status"] == "cancelled"
    assert body["record"]["status"] == "cancelled"
    assert body["record"]["turn"]["result"] is None
    assert "cancelled" in body["record"]["turn"]["message"].lower()


def test_unknown_or_reused_token_is_rejected(tmp_path: Path) -> None:
    controller = _controller(tmp_path)
    token = controller.submit_text("delete Projects")["pending"]["token"]

    assert controller.resolve(token, False)[0] == 200
    status, body = controller.resolve(token, True)
    assert status == 409
    assert "expired" in body["error"]

    assert controller.resolve("not-a-token", True)[0] == 409


def test_pending_confirmation_expires(tmp_path: Path) -> None:
    controller = _controller(tmp_path, pending_ttl=0)
    token = controller.submit_text("delete Projects")["pending"]["token"]

    assert controller.snapshot()["pending"] == []
    status, _body = controller.resolve(token, True)
    assert status == 409


def test_confirmation_is_skipped_when_disabled(tmp_path: Path) -> None:
    controller = _controller(tmp_path, require_confirmation=False)
    body = controller.submit_text("delete Projects")
    assert body["status"] == "done"
    assert "rm" in body["record"]["turn"]["command"]["preview"]
    assert controller.snapshot()["pending"] == []


def test_execution_errors_are_reported_as_failed(tmp_path: Path) -> None:
    controller = _controller(tmp_path, dry_run=False)  # real run, blocked off Linux
    body = controller.submit_text("list files")
    assert body["record"]["status"] == "failed"
    assert body["record"]["turn"]["result"]["ok"] is False


def test_voice_loop_turns_speech_into_history(tmp_path: Path) -> None:
    calls = {"n": 0}

    def fake_listen() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            return "what is the date"
        raise RuntimeError("no microphone")

    controller = _controller(tmp_path, listen=fake_listen)
    channel = controller.hub.subscribe()

    controller.start_voice()
    deadline = time.time() + 5
    while controller.is_listening and time.time() < deadline:
        time.sleep(0.02)

    assert not controller.is_listening
    snapshot = controller.snapshot()
    assert len(snapshot["turns"]) == 1
    assert snapshot["turns"][0]["source"] == "voice"
    assert snapshot["status"] == "idle"

    events = _drain(channel)
    assert any(event["type"] == "error" and "no microphone" in event["message"] for event in events)
    assert any(event["type"] == "voice" and event["listening"] is False for event in events)


def test_stop_voice_marks_not_listening(tmp_path: Path) -> None:
    controller = _controller(tmp_path, listen=lambda: "")
    assert controller.start_voice()["status"] == "listening"
    assert controller.stop_voice()["status"] == "idle"


def test_snapshot_describes_the_session(tmp_path: Path) -> None:
    snapshot = _controller(tmp_path).snapshot()
    assert snapshot["dry_run"] is True
    assert snapshot["sandbox"] == str(tmp_path)
    assert snapshot["status"] == "idle"
    assert snapshot["turns"] == []
    assert "create a folder" in snapshot["help"]


def test_status_for_classifies_turns() -> None:
    assert status_for({"cancelled": True}) == "cancelled"
    assert status_for({"error": "boom"}) == "failed"
    assert status_for({"result": {"ok": False}}) == "failed"
    assert status_for({"understanding": {"intent": "UNKNOWN"}}) == "unknown"
    assert status_for({"understanding": {"intent": "SHOW_DATE"}, "result": {"ok": True}}) == "ok"


def test_hub_keeps_history_bounded() -> None:
    hub = EventHub(max_history=2)
    for index in range(3):
        hub.add_turn({"transcript": f"t{index}", "understanding": {"intent": "SHOW_DATE"}}, "text")
    ids = [record["id"] for record in hub.history()]
    assert ids == [2, 3]


def test_hub_unsubscribe_stops_delivery() -> None:
    hub = EventHub()
    channel = hub.subscribe()
    hub.unsubscribe(channel)
    assert hub.subscriber_count == 0
    hub.publish({"type": "status", "status": "idle"})
    assert channel.empty()
