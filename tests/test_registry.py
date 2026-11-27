"""Registry tests: allowlist, argv shape, risk levels."""

from __future__ import annotations

from pathlib import Path

import pytest

from osphere.commands.registry import CommandError, Risk, allowed_app_names, build_command
from osphere.config import Config
from osphere.intents import Intent, Understanding


@pytest.fixture()
def config(tmp_path: Path) -> Config:
    return Config(sandbox_dir=tmp_path, dry_run=True)


def test_open_app_uses_allowlist(config: Config) -> None:
    spec = build_command(Understanding(Intent.OPEN_APP, {"app": "browser"}), config)
    assert spec.argv == ("firefox",)
    assert spec.background is True
    assert spec.risk is Risk.SAFE


def test_unknown_app_is_rejected(config: Config) -> None:
    with pytest.raises(CommandError, match="Available apps"):
        build_command(Understanding(Intent.OPEN_APP, {"app": "frobnitz"}), config)


def test_create_folder_preview(config: Config, tmp_path: Path) -> None:
    spec = build_command(Understanding(Intent.CREATE_FOLDER, {"name": "Projects"}), config)
    assert spec.argv[0] == "mkdir"
    assert spec.argv[-1] == str((tmp_path / "Projects").resolve())
    assert spec.requires_confirmation is False


def test_create_folder_without_name_asks_for_it(config: Config) -> None:
    with pytest.raises(CommandError, match="name"):
        build_command(Understanding(Intent.CREATE_FOLDER, {}), config)


def test_delete_is_destructive_and_confirmed(config: Config, tmp_path: Path) -> None:
    target = tmp_path / "Projects"
    target.mkdir()
    spec = build_command(Understanding(Intent.DELETE, {"path": "Projects"}), config)
    assert spec.risk is Risk.DESTRUCTIVE
    assert spec.requires_confirmation is True
    assert spec.argv[:2] == ("rm", "-r")


def test_delete_refuses_sandbox_root(config: Config) -> None:
    with pytest.raises(CommandError, match="workspace"):
        build_command(Understanding(Intent.DELETE, {"path": "."}), config)


def test_delete_missing_path_is_reported(config: Config) -> None:
    config = Config(sandbox_dir=config.sandbox_dir, dry_run=False)
    with pytest.raises(CommandError, match="doesn't exist"):
        build_command(Understanding(Intent.DELETE, {"path": "ghost"}), config)


def test_website_is_normalised(config: Config) -> None:
    spec = build_command(Understanding(Intent.OPEN_WEBSITE, {"url": "google.com"}), config)
    assert spec.argv == ("xdg-open", "https://google.com")


def test_unquoted_url_rejected(config: Config) -> None:
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.OPEN_WEBSITE, {"url": "file:///etc/passwd"}), config)


def test_help_is_not_executable(config: Config) -> None:
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.HELP, {}), config)


def test_volume_action_is_validated(config: Config) -> None:
    spec = build_command(Understanding(Intent.VOLUME, {"action": "down"}), config)
    assert spec.argv[3] == "-5%"
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.VOLUME, {"action": "max"}), config)


def test_shutdown_is_privileged(config: Config) -> None:
    spec = build_command(Understanding(Intent.SHUTDOWN, {}), config)
    assert spec.risk is Risk.PRIVILEGED
    assert spec.argv == ("systemctl", "poweroff")


def test_allowed_app_names_are_stable() -> None:
    names = allowed_app_names()
    assert {"firefox", "terminal", "browser"} <= names
    assert {"spotify", "discord", "vs code", "system monitor"} <= names


def test_new_apps_are_launchable(config: Config) -> None:
    spec = build_command(Understanding(Intent.OPEN_APP, {"app": "spotify"}), config)
    assert spec.argv == ("spotify",)
    assert spec.background is True

    viewer = build_command(Understanding(Intent.OPEN_APP, {"app": "image viewer"}), config)
    assert viewer.argv == ("eog",)


def test_close_app_is_destructive_and_exact(config: Config) -> None:
    spec = build_command(Understanding(Intent.CLOSE_APP, {"app": "chrome"}), config)
    assert spec.argv == ("pkill", "-TERM", "-x", "chrome")
    assert spec.risk is Risk.DESTRUCTIVE
    assert spec.requires_confirmation is True


def test_close_unknown_app_is_rejected(config: Config) -> None:
    with pytest.raises(CommandError, match="Available apps"):
        build_command(Understanding(Intent.CLOSE_APP, {"app": "frobnitz"}), config)


def test_search_builds_a_google_url(config: Config) -> None:
    spec = build_command(Understanding(Intent.SEARCH_WEB, {"query": "python tutorials"}), config)
    assert spec.argv == ("xdg-open", "https://www.google.com/search?q=python+tutorials")
    assert spec.background is True


def test_empty_search_is_rejected(config: Config) -> None:
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.SEARCH_WEB, {"query": "   "}), config)


def test_read_file_cats_inside_the_sandbox(config: Config, tmp_path: Path) -> None:
    spec = build_command(Understanding(Intent.READ_FILE, {"path": "notes.txt"}), config)
    assert spec.argv == ("cat", "--", str((tmp_path / "notes.txt").resolve()))
    assert spec.risk is Risk.SAFE


def test_read_file_refuses_escape(config: Config) -> None:
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.READ_FILE, {"path": "../../etc/passwd"}), config)


def test_write_file_sends_content_on_stdin(config: Config, tmp_path: Path) -> None:
    spec = build_command(
        Understanding(Intent.WRITE_FILE, {"path": "notes.txt", "content": "hello"}), config
    )
    assert spec.argv == ("tee", "--", str((tmp_path / "notes.txt").resolve()))
    assert spec.stdin == "hello\n"
    assert "hello" not in spec.preview  # content never leaks into the argv


def test_write_file_append_uses_dash_a(config: Config) -> None:
    spec = build_command(
        Understanding(
            Intent.WRITE_FILE, {"path": "notes.txt", "content": "more", "mode": "append"}
        ),
        config,
    )
    assert spec.argv[:2] == ("tee", "-a")


def test_rename_and_copy_stay_inside_the_sandbox(config: Config, tmp_path: Path) -> None:
    rename = build_command(
        Understanding(Intent.RENAME, {"source": "a", "target": "b"}), config
    )
    assert rename.argv == (
        "mv",
        "--",
        str((tmp_path / "a").resolve()),
        str((tmp_path / "b").resolve()),
    )

    copy = build_command(Understanding(Intent.COPY, {"source": "a", "target": "c"}), config)
    assert copy.argv[0] == "cp" and copy.argv[1] == "-r"

    with pytest.raises(CommandError):
        build_command(
            Understanding(Intent.RENAME, {"source": "a", "target": "../../escape"}), config
        )


def test_find_file_is_bounded(config: Config, tmp_path: Path) -> None:
    spec = build_command(Understanding(Intent.FIND_FILE, {"name": "notes"}), config)
    assert spec.argv == (
        "find",
        str(tmp_path.resolve()),
        "-maxdepth",
        "6",
        "-iname",
        "*notes*",
    )


def test_find_rejects_glob_injection(config: Config) -> None:
    with pytest.raises(CommandError):
        build_command(Understanding(Intent.FIND_FILE, {"name": "*"}), config)


@pytest.mark.parametrize(
    "argv_case",
    [
        (Intent.BRIGHTNESS, {"action": "up"}, ("brightnessctl", "set", "+10%")),
        (Intent.BRIGHTNESS, {"action": "down"}, ("brightnessctl", "set", "10%-")),
        (Intent.MEDIA, {"action": "play"}, ("playerctl", "play")),
        (Intent.MEDIA, {"action": "next"}, ("playerctl", "next")),
        (Intent.MEMORY_USAGE, {}, ("free", "-h")),
        (Intent.NETWORK, {}, ("hostname", "-I")),
        (
            Intent.BATTERY,
            {},
            ("upower", "-i", "/org/freedesktop/UPower/devices/DisplayDevice"),
        ),
    ],
)
def test_new_fixed_commands(argv_case: tuple) -> None:
    intent, slots, expected = argv_case
    config = Config(sandbox_dir=Path("/tmp/osphere-test"), dry_run=True)
    spec = build_command(Understanding(intent, slots), config)
    assert spec.argv == expected
