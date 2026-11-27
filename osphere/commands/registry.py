"""Stage 4: the allowlist that turns an intent into a concrete argv.

Nothing here ever receives a shell string.  Each intent has exactly one
builder, every slot is validated first, and the result is a tuple of arguments
that :mod:`osphere.executor` runs with ``shell=False``.
"""

from __future__ import annotations

import shlex
import shutil
import time
from dataclasses import dataclass
from enum import Enum
from urllib.parse import quote_plus

from osphere.config import Config
from osphere.intents import NON_EXECUTABLE, Intent, Understanding
from osphere.validators import (
    ValidationError,
    normalize_website,
    validate_content,
    validate_name,
    validate_path,
    validate_query,
)

#: Spelling the user may say -> canonical application key.
APP_ALIASES: dict[str, str] = {
    "firefox": "firefox",
    "mozilla firefox": "firefox",
    "browser": "firefox",
    "web browser": "firefox",
    "chrome": "chrome",
    "google chrome": "chrome",
    "terminal": "terminal",
    "console": "terminal",
    "shell": "terminal",
    "files": "files",
    "file manager": "files",
    "nautilus": "files",
    "calculator": "calculator",
    "settings": "settings",
    "control center": "settings",
    "text editor": "text_editor",
    "editor": "text_editor",
    "gedit": "text_editor",
    "code": "vscode",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "spotify": "spotify",
    "discord": "discord",
    "vlc": "vlc",
    "video player": "vlc",
    "thunderbird": "thunderbird",
    "mail": "thunderbird",
    "gimp": "gimp",
    "image viewer": "image_viewer",
    "pictures": "image_viewer",
    "system monitor": "system_monitor",
    "task manager": "system_monitor",
    "software": "software",
    "store": "software",
    "libreoffice": "libreoffice",
    "office": "libreoffice",
}

#: Canonical key -> executable.  Only these programs can ever be launched.
APP_COMMANDS: dict[str, tuple[str, ...]] = {
    "firefox": ("firefox",),
    "chrome": ("google-chrome",),
    "terminal": ("gnome-terminal",),
    "files": ("nautilus",),
    "calculator": ("gnome-calculator",),
    "settings": ("gnome-control-center",),
    "text_editor": ("gedit",),
    "vscode": ("code",),
    "spotify": ("spotify",),
    "discord": ("discord",),
    "vlc": ("vlc",),
    "thunderbird": ("thunderbird",),
    "gimp": ("gimp",),
    "image_viewer": ("eog",),
    "system_monitor": ("gnome-system-monitor",),
    "software": ("gnome-software",),
    "libreoffice": ("libreoffice",),
}

#: Canonical key -> process name, for ``pkill``.  A separate table because the
#: executable and the process name differ for Chrome and friends.
APP_PROCESS_NAMES: dict[str, str] = {
    "firefox": "firefox",
    "chrome": "chrome",
    "terminal": "gnome-terminal",
    "files": "nautilus",
    "calculator": "gnome-calculator",
    "settings": "gnome-control-center",
    "text_editor": "gedit",
    "vscode": "code",
    "spotify": "spotify",
    "discord": "discord",
    "vlc": "vlc",
    "thunderbird": "thunderbird",
    "gimp": "gimp",
    "image_viewer": "eog",
    "system_monitor": "gnome-system-monitor",
    "software": "gnome-software",
    "libreoffice": "soffice",
}

_VOLUME_ARGV = {
    "up": ("pactl", "set-sink-volume", "@DEFAULT_SINK@", "+5%"),
    "down": ("pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"),
    "mute": ("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"),
    "unmute": ("pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"),
}

_BRIGHTNESS_ARGV = {
    "up": ("brightnessctl", "set", "+10%"),
    "down": ("brightnessctl", "set", "10%-"),
}

#: Media verbs -> playerctl argument.
_MEDIA_ARGV = {
    "play": ("playerctl", "play"),
    "pause": ("playerctl", "pause"),
    "toggle": ("playerctl", "play-pause"),
    "next": ("playerctl", "next"),
    "previous": ("playerctl", "previous"),
    "stop": ("playerctl", "stop"),
}

#: Stable upower device that reports the aggregate battery state.
_UPOWER_BATTERY = "/org/freedesktop/UPower/devices/DisplayDevice"

#: Hard cap on ``find`` so a huge home folder cannot stall the assistant.
_FIND_MAXDEPTH = "6"


class Risk(str, Enum):
    SAFE = "SAFE"
    DESTRUCTIVE = "DESTRUCTIVE"
    PRIVILEGED = "PRIVILEGED"


class CommandError(Exception):
    """Raised when an intent cannot be turned into an allowed command."""


@dataclass(frozen=True)
class CommandSpec:
    """A fully validated command, ready to execute or preview."""

    intent: Intent
    argv: tuple[str, ...]
    description: str
    risk: Risk = Risk.SAFE
    background: bool = False
    #: Data handed to the process on stdin (used by WRITE_FILE).  Keeping the
    #: content out of the argv means it never shows up in ``ps`` or in a
    #: shell quote, and it cannot be reinterpreted as an option.
    stdin: str | None = None

    @property
    def requires_confirmation(self) -> bool:
        return self.risk is not Risk.SAFE

    @property
    def preview(self) -> str:
        return shlex.join(self.argv)

    def to_dict(self) -> dict[str, object]:
        return {
            "intent": self.intent.value,
            "argv": list(self.argv),
            "preview": self.preview,
            "description": self.description,
            "risk": self.risk.value,
            "background": self.background,
            "stdin": self.stdin,
        }


def allowed_app_names() -> set[str]:
    """Every app name the user (or an LLM) is allowed to ask for."""
    return set(APP_ALIASES)


def _available(binary: str, config: Config) -> bool:
    # Dry runs and tests must work on any OS, so only check for real.
    return config.dry_run or shutil.which(binary) is not None


def _require(binary: str, config: Config) -> None:
    if not _available(binary, config):
        raise CommandError(
            f"'{binary}' is not installed. Install it first (see README) and try again."
        )


def _slot(understanding: Understanding, name: str) -> str:
    value = understanding.slots.get(name)
    if value is None or str(value).strip() == "":
        raise CommandError(f"I need the {name} for that command. Please say it again.")
    return str(value)


def _build_open_app(understanding: Understanding, config: Config) -> CommandSpec:
    spoken = _slot(understanding, "app").strip().lower()
    key = APP_ALIASES.get(spoken)
    if key is None:
        friendly = ", ".join(sorted(name.replace("_", " ") for name in APP_COMMANDS))
        raise CommandError(
            f"I don't have a safe way to open '{spoken}'. Available apps: {friendly}."
        )
    argv = APP_COMMANDS[key]
    _require(argv[0], config)
    return CommandSpec(
        intent=Intent.OPEN_APP,
        argv=argv,
        description=f"Open {key.replace('_', ' ')}",
        background=True,
    )


def _build_close_app(understanding: Understanding, config: Config) -> CommandSpec:
    spoken = _slot(understanding, "app").strip().lower()
    key = APP_ALIASES.get(spoken)
    if key is None:
        friendly = ", ".join(sorted(name.replace("_", " ") for name in APP_PROCESS_NAMES))
        raise CommandError(
            f"I don't have a safe way to close '{spoken}'. Available apps: {friendly}."
        )
    # ``-x`` matches the process name exactly, so a pattern can never spill
    # over onto an unrelated program.
    _require("pkill", config)
    process = APP_PROCESS_NAMES[key]
    return CommandSpec(
        intent=Intent.CLOSE_APP,
        argv=("pkill", "-TERM", "-x", process),
        description=f"Close {key.replace('_', ' ')}",
        risk=Risk.DESTRUCTIVE,
    )


def _build_search_web(understanding: Understanding, config: Config) -> CommandSpec:
    query = validate_query(_slot(understanding, "query"))
    url = "https://www.google.com/search?q=" + quote_plus(query)
    _require("xdg-open", config)
    return CommandSpec(
        intent=Intent.SEARCH_WEB,
        argv=("xdg-open", url),
        description=f'Search the web for "{query}"',
        background=True,
    )


def _build_open_website(understanding: Understanding, config: Config) -> CommandSpec:
    url = normalize_website(_slot(understanding, "url"))
    _require("xdg-open", config)
    return CommandSpec(
        intent=Intent.OPEN_WEBSITE,
        argv=("xdg-open", url),
        description=f"Open {url} in the default browser",
        background=True,
    )


def _build_create_folder(understanding: Understanding, config: Config) -> CommandSpec:
    name = validate_name(_slot(understanding, "name"), field="folder name")
    target = validate_path(name, config.sandbox_dir, field="folder name")
    if not config.dry_run:
        config.ensure_sandbox()
    return CommandSpec(
        intent=Intent.CREATE_FOLDER,
        argv=("mkdir", "-p", "--", str(target)),
        description=f"Create folder {target.name}",
    )


def _build_create_file(understanding: Understanding, config: Config) -> CommandSpec:
    name = validate_name(_slot(understanding, "name"), field="file name")
    target = validate_path(name, config.sandbox_dir, field="file name")
    if not config.dry_run:
        config.ensure_sandbox()
    return CommandSpec(
        intent=Intent.CREATE_FILE,
        argv=("touch", "--", str(target)),
        description=f"Create file {target.name}",
    )


def _build_read_file(understanding: Understanding, config: Config) -> CommandSpec:
    target = validate_path(_slot(understanding, "path"), config.sandbox_dir, field="path")
    if not config.dry_run:
        if not target.exists():
            raise CommandError(f"{target.name} doesn't exist in your workspace.")
        if target.is_dir():
            raise CommandError(
                f"{target.name} is a folder - try \"list files in {target.name}\"."
            )
    return CommandSpec(
        intent=Intent.READ_FILE,
        argv=("cat", "--", str(target)),
        description=f"Read {target.name}",
    )


def _build_write_file(understanding: Understanding, config: Config) -> CommandSpec:
    target = validate_path(_slot(understanding, "path"), config.sandbox_dir, field="file")
    content = validate_content(_slot(understanding, "content"))
    append = str(understanding.slots.get("mode", "")).strip().lower() == "append"
    if not config.dry_run:
        config.ensure_sandbox()
        if target.exists() and target.is_dir():
            raise CommandError(f"{target.name} is a folder, not a file.")
    argv = ("tee", "-a", "--", str(target)) if append else ("tee", "--", str(target))
    return CommandSpec(
        intent=Intent.WRITE_FILE,
        argv=argv,
        description=f"{'Append to' if append else 'Write to'} {target.name}",
        # Content goes over stdin: it is never an argv element.
        stdin=content.rstrip("\n") + "\n",
    )


def _build_rename(understanding: Understanding, config: Config) -> CommandSpec:
    source = validate_path(_slot(understanding, "source"), config.sandbox_dir, field="source")
    target = validate_path(_slot(understanding, "target"), config.sandbox_dir, field="new name")
    if not config.dry_run:
        if not source.exists():
            raise CommandError(f"{source.name} doesn't exist.")
        if target.exists() and target != source:
            raise CommandError(f"{target.name} already exists - I won't overwrite it.")
    return CommandSpec(
        intent=Intent.RENAME,
        argv=("mv", "--", str(source), str(target)),
        description=f"Rename {source.name} to {target.name}",
    )


def _build_copy(understanding: Understanding, config: Config) -> CommandSpec:
    source = validate_path(_slot(understanding, "source"), config.sandbox_dir, field="source")
    target = validate_path(_slot(understanding, "target"), config.sandbox_dir, field="destination")
    if not config.dry_run:
        if not source.exists():
            raise CommandError(f"{source.name} doesn't exist.")
        if target.exists() and target != source:
            raise CommandError(f"{target.name} already exists - I won't overwrite it.")
    return CommandSpec(
        intent=Intent.COPY,
        argv=("cp", "-r", "--", str(source), str(target)),
        description=f"Copy {source.name} to {target.name}",
    )


def _build_find_file(understanding: Understanding, config: Config) -> CommandSpec:
    name = validate_name(_slot(understanding, "name"), field="file name")
    root = config.sandbox_dir.expanduser().resolve()
    return CommandSpec(
        intent=Intent.FIND_FILE,
        argv=(
            "find",
            str(root),
            "-maxdepth",
            _FIND_MAXDEPTH,
            "-iname",
            f"*{name}*",
        ),
        description=f'Find files matching "{name}"',
    )


def _build_delete(understanding: Understanding, config: Config) -> CommandSpec:
    raw = _slot(understanding, "path")
    target = validate_path(raw, config.sandbox_dir, field="path")
    root = config.sandbox_dir.expanduser().resolve()
    if target == root:
        raise CommandError("I won't delete the whole workspace. Name a file or folder inside it.")
    if not target.exists() and not config.dry_run:
        raise CommandError(f"{target} doesn't exist.")
    return CommandSpec(
        intent=Intent.DELETE,
        argv=("rm", "-r", "--", str(target)),
        description=f"Delete {target.name} (permanently)",
        risk=Risk.DESTRUCTIVE,
    )


def _build_list_files(understanding: Understanding, config: Config) -> CommandSpec:
    raw = understanding.slots.get("path") or str(config.sandbox_dir)
    target = validate_path(raw, config.sandbox_dir)
    return CommandSpec(
        intent=Intent.LIST_FILES,
        argv=("ls", "-lh", "--", str(target)),
        description=f"List files in {target}",
    )


def _build_screenshot(config: Config) -> CommandSpec:
    target = validate_path("screenshots", config.sandbox_dir, field="screenshots folder")
    if not config.dry_run:
        target.mkdir(parents=True, exist_ok=True)
    filename = target / f"screenshot-{time.strftime('%Y%m%d-%H%M%S')}.png"
    _require("gnome-screenshot", config)
    return CommandSpec(
        intent=Intent.TAKE_SCREENSHOT,
        argv=("gnome-screenshot", "-f", str(filename)),
        description="Take a screenshot",
    )


def _build_volume(understanding: Understanding, config: Config) -> CommandSpec:
    action = _slot(understanding, "action").strip().lower()
    argv = _VOLUME_ARGV.get(action)
    if argv is None:
        raise CommandError("I can raise, lower, mute or unmute the volume.")
    _require("pactl", config)
    return CommandSpec(
        intent=Intent.VOLUME,
        argv=argv,
        description=f"Volume {action}",
    )


def _build_brightness(understanding: Understanding, config: Config) -> CommandSpec:
    action = _slot(understanding, "action").strip().lower()
    argv = _BRIGHTNESS_ARGV.get(action)
    if argv is None:
        raise CommandError("I can turn the brightness up or down.")
    _require("brightnessctl", config)
    return CommandSpec(
        intent=Intent.BRIGHTNESS,
        argv=argv,
        description=f"Brightness {action}",
    )


def _build_media(understanding: Understanding, config: Config) -> CommandSpec:
    action = str(understanding.slots.get("action") or "toggle").strip().lower()
    argv = _MEDIA_ARGV.get(action)
    if argv is None:
        raise CommandError("I can play, pause, toggle, skip or go back one track.")
    _require("playerctl", config)
    return CommandSpec(
        intent=Intent.MEDIA,
        argv=argv,
        description=f"Media {action}",
    )


def _command_for(understanding: Understanding, config: Config) -> CommandSpec:
    intent = understanding.intent

    if intent is Intent.OPEN_APP:
        return _build_open_app(understanding, config)
    if intent is Intent.CLOSE_APP:
        return _build_close_app(understanding, config)
    if intent is Intent.OPEN_WEBSITE:
        return _build_open_website(understanding, config)
    if intent is Intent.SEARCH_WEB:
        return _build_search_web(understanding, config)
    if intent is Intent.CREATE_FOLDER:
        return _build_create_folder(understanding, config)
    if intent is Intent.CREATE_FILE:
        return _build_create_file(understanding, config)
    if intent is Intent.DELETE:
        return _build_delete(understanding, config)
    if intent is Intent.READ_FILE:
        return _build_read_file(understanding, config)
    if intent is Intent.WRITE_FILE:
        return _build_write_file(understanding, config)
    if intent is Intent.RENAME:
        return _build_rename(understanding, config)
    if intent is Intent.COPY:
        return _build_copy(understanding, config)
    if intent is Intent.FIND_FILE:
        return _build_find_file(understanding, config)
    if intent is Intent.LIST_FILES:
        return _build_list_files(understanding, config)
    if intent is Intent.TAKE_SCREENSHOT:
        return _build_screenshot(config)
    if intent is Intent.VOLUME:
        return _build_volume(understanding, config)
    if intent is Intent.BRIGHTNESS:
        return _build_brightness(understanding, config)
    if intent is Intent.MEDIA:
        return _build_media(understanding, config)

    fixed: dict[Intent, tuple[tuple[str, ...], str, Risk]] = {
        Intent.SHOW_CWD: (("pwd",), "Show the current directory", Risk.SAFE),
        Intent.SHOW_DATE: (("date", "+%A, %d %B %Y"), "Show the date", Risk.SAFE),
        Intent.SHOW_TIME: (("date", "+%H:%M:%S"), "Show the time", Risk.SAFE),
        Intent.SYSTEM_INFO: (("uname", "-a"), "Show system information", Risk.SAFE),
        Intent.DISK_USAGE: (("df", "-h"), "Show disk usage", Risk.SAFE),
        Intent.MEMORY_USAGE: (("free", "-h"), "Show memory usage", Risk.SAFE),
        Intent.LIST_PROCESSES: (
            ("ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"),
            "Show the busiest processes",
            Risk.SAFE,
        ),
        Intent.BATTERY: (("upower", "-i", _UPOWER_BATTERY), "Show battery status", Risk.SAFE),
        Intent.NETWORK: (("hostname", "-I"), "Show IP addresses", Risk.SAFE),
        Intent.LOCK_SCREEN: (("loginctl", "lock-session"), "Lock the screen", Risk.SAFE),
        Intent.SHUTDOWN: (("systemctl", "poweroff"), "Shut the computer down", Risk.PRIVILEGED),
        Intent.REBOOT: (("systemctl", "reboot"), "Restart the computer", Risk.PRIVILEGED),
    }
    entry = fixed.get(intent)
    if entry is None:
        raise CommandError(f"There is no allowed command for {intent.value}.")
    argv, description, risk = entry
    _require(argv[0], config)
    return CommandSpec(intent=intent, argv=argv, description=description, risk=risk)


def build_command(understanding: Understanding, config: Config | None = None) -> CommandSpec:
    """Validate an understanding and return the command it is allowed to run."""
    config = config or Config()
    if understanding.intent in NON_EXECUTABLE:
        raise CommandError(
            "That isn't something I can execute - ask for help to see what I can do."
        )
    try:
        return _command_for(understanding, config)
    except ValidationError as exc:
        raise CommandError(str(exc)) from exc
