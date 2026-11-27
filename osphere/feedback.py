"""Stage 6: human-readable (and optionally spoken) feedback."""

from __future__ import annotations

import shutil
import subprocess
from textwrap import dedent

from osphere.commands.registry import CommandSpec
from osphere.config import Config
from osphere.executor import ExecutionResult

HELP_TEXT = dedent(
    """
    I can do these things (say any of them in English or Arabic).
    "help" is itself a command: it prints this list again.

      Help        "help"
      Apps        "open firefox" · "open spotify" · "open vscode"
                  "close firefox"   (asks for confirmation)
      Websites    "open google.com" · "go to github"
                  "search for python tutorials"
      Files       "create a folder called Projects" · "create a file notes.txt"
                  "list files in Projects" · "read notes.txt"
                  "write hello in notes.txt" · "append done to notes.txt"
                  "rename notes.txt to old.txt" · "copy notes.txt to backup.txt"
                  "find notes" · "delete notes.txt"   (delete asks first)
      Info        "what's the date" · "what time is it" · "where am i"
                  "disk space" · "memory usage" · "battery status"
                  "ip address" · "system info" · "top processes"
      Screen      "take a screenshot" · "lock the screen" · "brightness up"
      Sound       "volume up" · "volume down" · "mute"
      Media       "play music" · "pause" · "next song" · "previous song"
      Power       "shutdown" · "restart"   (always asks for confirmation)

    Files are only ever read, written or created inside your OSphere workspace
    folder, so nothing outside it can be touched.
    """
).strip()


def help_text() -> str:
    return HELP_TEXT


def format_result(spec: CommandSpec, result: ExecutionResult) -> str:
    """Turn an execution result into one short message for the user."""
    if result.dry_run:
        return f"🧪 Dry run - I would run:\n    $ {spec.preview}"

    if not result.ok:
        detail = result.error or result.stderr or "unknown error"
        return f"❌ {spec.description} failed: {detail.strip()}"

    body = (result.stdout or "").strip()
    if body and body != "Started.":
        return f"✅ {spec.description}.\n{body}"
    return f"✅ {spec.description}."


def speak(text: str, config: Config | None = None) -> bool:
    """Read a message aloud with espeak-ng / espeak when available."""
    config = config or Config()
    if not config.speak or not text.strip():
        return False
    binary = shutil.which("espeak-ng") or shutil.which("espeak")
    if not binary:
        return False
    try:
        subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [binary, "-s", "165", text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            shell=False,
        )
    except OSError:
        return False
    return True
