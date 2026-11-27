"""Validators must stop path traversal, injection and unsafe URLs."""

from __future__ import annotations

from pathlib import Path

import pytest

from osphere.validators import (
    MAX_CONTENT_LENGTH,
    ValidationError,
    normalize_website,
    validate_content,
    validate_name,
    validate_path,
    validate_query,
    validate_url,
)


@pytest.mark.parametrize("name", ["Projects", "my project", "notes.txt", "تقرير", "v1.2_final"])
def test_valid_names(name: str) -> None:
    assert validate_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        "   ",
        "..",
        ".",
        "-rf",
        ".hidden",
        "a/b",
        "../etc/passwd",
        "x; rm -rf /",
        "$(whoami)",
        "`id`",
        "file|cat",
        "a" * 100,
    ],
)
def test_invalid_names(name: str) -> None:
    with pytest.raises(ValidationError):
        validate_name(name)


def test_path_stays_inside_sandbox(tmp_path: Path) -> None:
    inside = validate_path("Projects", tmp_path)
    assert inside == (tmp_path / "Projects").resolve()


@pytest.mark.parametrize("raw", ["../../etc", "/etc/passwd", "/", "~/OSphere-evil"])
def test_path_escape_is_rejected(tmp_path: Path, raw: str) -> None:
    with pytest.raises(ValidationError):
        validate_path(raw, tmp_path)


def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside"
    outside.mkdir(exist_ok=True)
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    link = sandbox / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this platform")
    with pytest.raises(ValidationError):
        validate_path("escape", sandbox)


@pytest.mark.parametrize("url", ["https://example.com", "http://example.com/path?q=1"])
def test_valid_urls(url: str) -> None:
    assert validate_url(url) == url


@pytest.mark.parametrize(
    "url",
    ["", "file:///etc/passwd", "javascript:alert(1)", "ftp://example.com", "no-dot", "https://exa mple.com"],
)
def test_invalid_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        validate_url(url)


def test_content_allows_free_text_but_not_nul() -> None:
    assert validate_content("hello world") == "hello world"
    assert validate_content("line1\r\nline2") == "line1\nline2"
    with pytest.raises(ValidationError):
        validate_content("bad\x00byte")
    with pytest.raises(ValidationError):
        validate_content("x" * (MAX_CONTENT_LENGTH + 1))


def test_query_is_collapsed_and_bounded() -> None:
    assert validate_query("  python   tutorials ") == "python tutorials"
    with pytest.raises(ValidationError):
        validate_query("   ")
    with pytest.raises(ValidationError):
        validate_query("x" * 500)
    with pytest.raises(ValidationError):
        validate_query("a\x00b")


def test_normalize_website_adds_scheme() -> None:
    assert normalize_website("google.com") == "https://google.com"
    assert normalize_website("https://a.dev") == "https://a.dev"
