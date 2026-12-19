"""Shared JSON validation helpers for the Project and Model file formats.

Both formats (decision: docs/spec/issues/09-project-format.md) are validated
with these helpers. Every failure raises FormatError with a message naming
the file and the exact key path, so the app can show it directly to the user.

Numbers are returned unchanged (ints stay ints) so that loading and re-saving
a file preserves every value exactly. Formatting normalizes to indent 2 on
save, so the guarantee is value-exact round-trip, not byte-exact.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, NoReturn


class FormatError(ValueError):
    """A Project or Model file is invalid or cannot be read/written.

    Raised instead of sys.exit so app code can catch and present the error.
    """


def fail(source: str, path: str, message: str) -> NoReturn:
    """Raise FormatError with a 'source: path: message' text."""
    location = f"{source}: {path}" if path else source
    raise FormatError(f"{location}: {message}")


def require_dict(value: Any, source: str, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        fail(source, path, f"expected an object, got {value!r}")
    return value


def require_list(value: Any, source: str, path: str) -> list[Any]:
    if not isinstance(value, list):
        fail(source, path, f"expected a list, got {value!r}")
    return value


def require_str(value: Any, source: str, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        fail(source, path, f"expected a non-empty string, got {value!r}")
    return value


def require_bool(value: Any, source: str, path: str) -> bool:
    if not isinstance(value, bool):
        fail(source, path, f"expected true/false, got {value!r}")
    return value


def require_number(value: Any, source: str, path: str) -> float:
    """A JSON number (int or float, but not bool), returned unchanged."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(source, path, f"expected a number, got {value!r}")
    return value


def optional_number(value: Any, source: str, path: str) -> float | None:
    """null or a JSON number."""
    if value is None:
        return None
    return require_number(value, source, path)


def require_enum(value: Any, source: str, path: str, allowed: tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in allowed:
        fail(source, path, f"expected one of {list(allowed)}, got {value!r}")
    return value


def require_key(data: dict[str, Any], key: str, source: str, path: str) -> Any:
    """Return data[key]; fail at `path` (the key's own path) when missing.

    Every key of the format is required — missing keys are errors, never
    silent code defaults (spec ticket 09: fully self-describing files).
    """
    if key not in data:
        fail(source, path, "missing required key")
    return data[key]


def check_format_version(data: dict[str, Any], source: str, supported: int) -> None:
    """Validate the format_version field; clear error on unknown versions."""
    if "format_version" not in data:
        fail(source, "format_version", f"missing required key (expected {supported})")
    version = data["format_version"]
    if isinstance(version, bool) or not isinstance(version, int):
        fail(source, "format_version", f"expected the integer {supported}, got {version!r}")
    if version != supported:
        fail(
            source,
            "format_version",
            f"unknown format_version {version} (this app supports format_version {supported})",
        )


def load_json_file(path: Path) -> Any:
    """Read and parse a JSON file; raises FormatError naming the path on any problem."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise FormatError(f"{path}: cannot read file: {e}") from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise FormatError(f"{path}: invalid JSON: {e}") from e


def save_json_file(data: Any, path: Path) -> None:
    """Write a JSON document (indent 2, UTF-8, trailing newline); FormatError on failure."""
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as e:
        raise FormatError(f"{path}: cannot write file: {e}") from e
