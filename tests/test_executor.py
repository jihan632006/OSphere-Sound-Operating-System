"""Executor tests: no shell, dry run, platform guard, error mapping."""

from __future__ import annotations

from pathlib import Path

from osphere.commands.registry import CommandSpec
from osphere.config import Config
from osphere.executor import CommandExecutor
from osphere.intents import Intent


def _spec() -> CommandSpec:
    return CommandSpec(intent=Intent.SHOW_CWD, argv=("pwd",), description="Show the current directory")


def test_dry_run_does_not_spawn(tmp_path: Path, monkeypatch) -> None:
    def boom(*_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("subprocess must not run during a dry run")

    monkeypatch.setattr("osphere.executor.subprocess.run", boom)
    config = Config(sandbox_dir=tmp_path, dry_run=True)
    result = CommandExecutor(config).run(_spec())
    assert result.ok and result.dry_run
    assert result.stdout == "pwd"


def test_never_uses_a_shell(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "ok\n"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return Completed()

    monkeypatch.setattr("osphere.executor.is_linux", lambda: True)
    monkeypatch.setattr("osphere.executor.subprocess.run", fake_run)

    result = CommandExecutor(Config(sandbox_dir=tmp_path)).run(_spec())
    assert result.ok
    assert isinstance(captured["argv"], list)
    assert captured["kwargs"]["shell"] is False
    assert captured["kwargs"]["stdin"] is not None  # DEVNULL, never a TTY prompt


def test_stdin_payload_is_piped_once(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, object] = {}

    class Completed:
        returncode = 0
        stdout = "hello\n"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return Completed()

    monkeypatch.setattr("osphere.executor.is_linux", lambda: True)
    monkeypatch.setattr("osphere.executor.subprocess.run", fake_run)

    spec = CommandSpec(
        intent=Intent.WRITE_FILE,
        argv=("tee", "--", "/tmp/notes.txt"),
        description="Write to notes.txt",
        stdin="hello\n",
    )
    result = CommandExecutor(Config(sandbox_dir=tmp_path)).run(spec)

    assert captured["argv"] == ["tee", "--", "/tmp/notes.txt"]
    assert captured["kwargs"]["input"] == "hello\n"
    assert "stdin" not in captured["kwargs"]  # input= and stdin= are exclusive
    assert result.ok and result.stdout == ""  # tee's echo is not repeated


def test_failure_maps_stderr(tmp_path: Path, monkeypatch) -> None:
    class Completed:
        returncode = 2
        stdout = ""
        stderr = "ls: cannot access 'nope': No such file or directory"

    monkeypatch.setattr("osphere.executor.is_linux", lambda: True)
    monkeypatch.setattr("osphere.executor.subprocess.run", lambda *_a, **_k: Completed())

    result = CommandExecutor(Config(sandbox_dir=tmp_path)).run(_spec())
    assert result.ok is False
    assert "No such file" in (result.error or "")


def test_platform_guard_off_linux(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("osphere.executor.is_linux", lambda: False)
    result = CommandExecutor(Config(sandbox_dir=tmp_path)).run(_spec())
    assert result.ok is False
    assert "Ubuntu" in (result.error or "")


def test_output_is_truncated(tmp_path: Path, monkeypatch) -> None:
    class Completed:
        returncode = 0
        stdout = "x" * 5000
        stderr = ""

    monkeypatch.setattr("osphere.executor.is_linux", lambda: True)
    monkeypatch.setattr("osphere.executor.subprocess.run", lambda *_a, **_k: Completed())

    config = Config(sandbox_dir=tmp_path, max_output_chars=200)
    result = CommandExecutor(config).run(_spec())
    assert len(result.stdout) < 5000
    assert "characters hidden" in result.stdout
