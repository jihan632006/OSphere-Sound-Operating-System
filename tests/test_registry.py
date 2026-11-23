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
