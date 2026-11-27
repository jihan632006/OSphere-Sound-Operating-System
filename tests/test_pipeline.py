"""End-to-end pipeline tests (text input, dry run)."""

from __future__ import annotations

from pathlib import Path

import pytest

from osphere.config import Config
from osphere.intents import Intent
from osphere.pipeline import NOT_UNDERSTOOD, OSpherePipeline


def _pipeline(tmp_path: Path, *, confirm: bool = True, require_confirmation: bool = True) -> OSpherePipeline:
    config = Config(
        sandbox_dir=tmp_path,
        dry_run=True,
        require_confirmation=require_confirmation,
        stt_engine="text",
    )
    return OSpherePipeline(config=config, confirm=lambda _spec: confirm)


def test_help_turn(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("help")
    assert turn.understanding.intent is Intent.HELP
    assert "create a folder" in turn.message
    assert turn.spec is None


def test_help_lists_the_new_commands(tmp_path: Path) -> None:
    message = _pipeline(tmp_path).handle_text("help").message
    for phrase in (
        "read notes.txt",
        "search for python tutorials",
        "battery status",
        "play music",
        "close firefox",
        "brightness up",
    ):
        assert phrase in message, phrase
    # The complaint: the list must advertise "help" itself.
    assert '"help" is itself a command' in message


def test_unknown_message_points_at_help(tmp_path: Path) -> None:
    message = _pipeline(tmp_path).handle_text("make me a sandwich").message
    assert "help" in message.lower()


def test_write_command_previews_without_leaking_content(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("write hello in notes.txt")
    assert turn.spec is not None and turn.spec.intent is Intent.WRITE_FILE
    assert turn.spec.stdin == "hello\n"
    assert "hello" not in turn.spec.preview
    assert turn.result is not None and turn.result.dry_run is True


def test_search_command_opens_a_google_query(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("search for python tutorials")
    assert turn.spec is not None and turn.spec.intent is Intent.SEARCH_WEB
    assert "google.com/search?q=python+tutorials" in turn.spec.preview


def test_unknown_turn(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("make me a sandwich")
    assert turn.understanding.intent is Intent.UNKNOWN
    assert turn.message == NOT_UNDERSTOOD


def test_folder_command_runs_dry(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("create a folder called Projects")
    assert turn.spec is not None
    assert turn.result is not None and turn.result.ok
    assert "mkdir" in turn.spec.preview
    assert "Dry run" in turn.message


def test_destructive_cancel(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path, confirm=False).handle_text("delete Projects")
    assert turn.cancelled is True
    assert turn.result is None
    assert "cancelled" in turn.message.lower()


def test_destructive_confirmed(tmp_path: Path) -> None:
    (tmp_path / "Projects").mkdir()
    config = Config(sandbox_dir=tmp_path, dry_run=False, require_confirmation=True)
    pipeline = OSpherePipeline(config=config, confirm=lambda _spec: True)
    turn = pipeline.handle_text("delete Projects")
    # Real execution is blocked off Linux, but the command must be built and run.
    assert turn.spec is not None and turn.spec.risk.value == "DESTRUCTIVE"
    assert turn.result is not None


def test_no_confirm_config_skips_prompt(tmp_path: Path) -> None:
    config = Config(sandbox_dir=tmp_path, dry_run=True, require_confirmation=False)
    pipeline = OSpherePipeline(config=config, confirm=lambda _spec: False)
    turn = pipeline.handle_text("shutdown")
    assert turn.cancelled is False
    assert turn.spec is not None and turn.spec.intent is Intent.SHUTDOWN


def test_json_shape(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("open firefox")
    data = turn.to_dict()
    assert data["understanding"]["intent"] == "OPEN_APP"
    assert data["command"]["preview"] == "firefox"
    assert data["result"]["dry_run"] is True


def test_voice_error_is_reported(tmp_path: Path) -> None:
    class Broken:
        def listen(self):
            raise RuntimeError("no microphone")

    pipeline = _pipeline(tmp_path)
    pipeline.transcriber = Broken()
    turn = pipeline.handle_voice()
    assert turn.error == "no microphone"
    assert "🎤" in turn.message


def test_missing_slot_message(tmp_path: Path) -> None:
    turn = _pipeline(tmp_path).handle_text("create a new folder")
    assert turn.spec is None
    assert "name" in turn.message
