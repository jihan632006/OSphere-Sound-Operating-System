"""Slot validation.

This is the boundary between "text the user said" and "an argument handed to a
program".  Two rules make the whole system safe:

1. Only allowlisted patterns get through (no shell metacharacters, no flags).
2. Filesystem paths must resolve inside the sandbox directory.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlparse

MAX_NAME_LENGTH = 64
MAX_URL_LENGTH = 2048
MAX_CONTENT_LENGTH = 2000
MAX_QUERY_LENGTH = 200

# Letters (incl. Arabic), digits, space, and a few safe punctuation marks.
_NAME_RE = re.compile(r"^[\w\u0600-\u06FF .\-]+$", re.UNICODE)
# Anything a shell could interpret, plus path separators and control chars.
_FORBIDDEN_RE = re.compile(r"[;&|`$<>(){}\[\]\\\"'*?!#~\n\r\t%,:=/+]")


class ValidationError(ValueError):
    """Raised when a slot value is not safe or not usable."""


def _collapse_spaces(value: str) -> str:
    return " ".join(value.split())


def validate_name(raw: str, *, field: str = "name") -> str:
    """Validate a single file/folder *name* (not a path)."""
    name = _collapse_spaces(str(raw or "")).strip()
    if not name:
        raise ValidationError(f"I didn't catch the {field}. Please say it again.")
    if len(name) > MAX_NAME_LENGTH:
        raise ValidationError(f"The {field} is too long (max {MAX_NAME_LENGTH} characters).")
    if name in {".", ".."}:
        raise ValidationError(f"'{name}' is not a valid {field}.")
    if name.startswith(("-", ".")):
        raise ValidationError(f"The {field} cannot start with '{name[0]}'.")
    if _FORBIDDEN_RE.search(name) or not _NAME_RE.match(name):
        raise ValidationError(
            f"The {field} contains characters that are not allowed: {raw!r}"
        )
    return name


def sandbox_root(sandbox: Path) -> Path:
    return sandbox.expanduser().resolve()


def validate_path(raw: str, sandbox: Path, *, field: str = "path") -> Path:
    """Resolve ``raw`` and guarantee the result stays inside ``sandbox``.

    Relative paths are resolved against the sandbox.  Absolute paths are only
    accepted when they point inside it.  Symlinks are resolved first, so a
    link pointing outside the sandbox is rejected too.
    """
    text = str(raw or "").strip()
    if not text:
        raise ValidationError(f"I need a {field} to work with.")
    if "\x00" in text:
        raise ValidationError(f"The {field} contains a null byte.")

    root = sandbox_root(sandbox)
    expanded = Path(os.path.expanduser(text))
    candidate = expanded if expanded.is_absolute() else root / expanded

    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:  # pragma: no cover - platform specific
        raise ValidationError(f"I couldn't resolve that {field}.") from exc

    if resolved != root and root not in resolved.parents:
        raise ValidationError(
            f"Sorry, I can only work inside {root}, not {resolved}."
        )
    return resolved


def validate_url(raw: str) -> str:
    """Only plain http(s) URLs may reach ``xdg-open``."""
    url = str(raw or "").strip()
    if not url:
        raise ValidationError("I didn't catch the website address.")
    if len(url) > MAX_URL_LENGTH:
        raise ValidationError("That URL is too long.")
    if any(ch.isspace() for ch in url) or "\x00" in url:
        raise ValidationError("That URL contains invalid characters.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValidationError("I can only open http or https links.")
    if not parsed.netloc or "." not in parsed.netloc:
        raise ValidationError(f"'{url}' doesn't look like a website address.")
    return url


def validate_content(raw: str) -> str:
    """Text that will be written *into* a file inside the sandbox.

    Content is never part of an argv: it travels to ``tee`` on stdin, so the
    only things to reject are NUL bytes (which ``tee`` would choke on) and
    absurd sizes.
    """
    text = str(raw or "")
    if "\x00" in text:
        raise ValidationError("That text contains a null byte.")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if len(text) > MAX_CONTENT_LENGTH:
        raise ValidationError(
            f"That text is too long to write by voice (max {MAX_CONTENT_LENGTH} characters)."
        )
    return text


def validate_query(raw: str, *, field: str = "search") -> str:
    """A search query: free text, but bounded and shell-inert by construction."""
    query = _collapse_spaces(str(raw or "")).strip(" \"'.,;:!?")
    if not query:
        raise ValidationError(f"I didn't catch what to {field} for.")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValidationError("That search is too long.")
    if "\x00" in query:
        raise ValidationError("That search contains a null byte.")
    return query


def normalize_website(raw: str) -> str:
    """Turn "google.com" or "www.google.com" into a usable URL."""
    text = str(raw or "").strip().rstrip(".,;:!?")
    if not text:
        raise ValidationError("I didn't catch the website address.")
    if "://" in text:
        return validate_url(text)
    return validate_url(f"https://{text}")
