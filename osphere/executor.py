"""Stage 5: run a validated :class:`CommandSpec` on Ubuntu.

Two hard rules:
* ``shell=False`` always - arguments are passed as a list, never a string;
* the executor only ever sees commands produced by the registry, so there is
  no path from raw speech to ``/bin/sh``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field

from osphere.commands.registry import CommandSpec
from osphere.config import Config

#: How long a GUI app gets to fail before we call it a success.
_LAUNCH_GRACE = 1.5


@dataclass
class ExecutionResult:
    ok: bool
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None
    dry_run: bool = False
    argv: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error": self.error,
            "dry_run": self.dry_run,
            "argv": list(self.argv),
        }


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head
    return f"{text[:head]}\n... ({len(text) - limit} characters hidden) ...\n{text[-tail:]}"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


class CommandExecutor:
    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()

    def run(self, spec: CommandSpec) -> ExecutionResult:
        if self.config.dry_run:
            return ExecutionResult(ok=True, dry_run=True, stdout=spec.preview, argv=list(spec.argv))

        if not is_linux():
            return ExecutionResult(
                ok=False,
                argv=list(spec.argv),
                error=(
                    "OSphere executes commands on Ubuntu/Linux only. "
                    "Use --dry-run here to preview the command instead."
                ),
            )

        if spec.background:
            return self._run_background(spec)
        return self._run_foreground(spec)

    # -- internals ---------------------------------------------------------
    def _run_foreground(self, spec: CommandSpec) -> ExecutionResult:
        # ``input=`` opens the stdin pipe for us; passing stdin=DEVNULL as well
        # would raise, so the two are mutually exclusive on purpose.
        stdin_kwargs = (
            {"input": spec.stdin} if spec.stdin is not None else {"stdin": subprocess.DEVNULL}
        )
        try:
            completed = subprocess.run(  # noqa: S603 - argv only, validated allowlist
                list(spec.argv),
                shell=False,
                capture_output=True,
                text=True,
                timeout=self.config.command_timeout,
                env=os.environ.copy(),
                **stdin_kwargs,
            )
        except FileNotFoundError:
            return ExecutionResult(
                ok=False,
                argv=list(spec.argv),
                error=f"'{spec.argv[0]}' is not installed on this system.",
            )
        except subprocess.TimeoutExpired:
            return ExecutionResult(
                ok=False,
                argv=list(spec.argv),
                error=f"The command took longer than {self.config.command_timeout:g}s and was stopped.",
            )
        except OSError as exc:
            return ExecutionResult(ok=False, argv=list(spec.argv), error=f"Could not run the command: {exc}")

        limit = self.config.max_output_chars
        # A stdin-fed command (tee) echoes its input back; that is noise here.
        stdout = "" if spec.stdin is not None else completed.stdout
        return ExecutionResult(
            ok=completed.returncode == 0,
            exit_code=completed.returncode,
            stdout=_clip(stdout, limit),
            stderr=_clip(completed.stderr, limit),
            error=None if completed.returncode == 0 else (completed.stderr.strip() or None),
            argv=list(spec.argv),
        )

    def _run_background(self, spec: CommandSpec) -> ExecutionResult:
        """Launch a GUI app without blocking the assistant."""
        try:
            process = subprocess.Popen(  # noqa: S603 - argv only, validated allowlist
                list(spec.argv),
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
                env=os.environ.copy(),
            )
        except FileNotFoundError:
            return ExecutionResult(
                ok=False,
                argv=list(spec.argv),
                error=f"'{spec.argv[0]}' is not installed on this system.",
            )
        except OSError as exc:
            return ExecutionResult(ok=False, argv=list(spec.argv), error=f"Could not launch the app: {exc}")

        try:
            stdout, stderr = process.communicate(timeout=_LAUNCH_GRACE)
        except subprocess.TimeoutExpired:
            # Still running after the grace period: the launch worked.
            return ExecutionResult(ok=True, argv=list(spec.argv), stdout="Started.")

        if process.returncode == 0:
            return ExecutionResult(ok=True, exit_code=0, argv=list(spec.argv), stdout=stdout.strip())

        limit = self.config.max_output_chars
        detail = _clip(stderr or stdout, limit)
        return ExecutionResult(
            ok=False,
            exit_code=process.returncode,
            stdout=_clip(stdout, limit),
            stderr=detail,
            error=detail or f"The app exited with code {process.returncode}.",
            argv=list(spec.argv),
        )
