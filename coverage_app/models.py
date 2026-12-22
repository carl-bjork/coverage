"""Model library: presets/*.json, format_version 1 (decision: spec ticket 09).

A Model is a datasheet preset for a loudspeaker (sensitivity, power ratings,
directivity, LF rolloff) — today's engine.SPEAKER_PRESETS entry. Models are
defined once as JSON files in the presets/ directory and referenced by name
from Sources in Project files, so Project files stay small and presets are
reused across Projects.

This module is the loader + file schema + the file operations the preset
editing UI uses (ticket 11: create / duplicate / edit / delete). The editing
UI itself lives in main.py (ProjectPage's Preset library card); the built-in
engine presets are migrated into presets/ files pinned by parity tests.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .jsonval import (
    FormatError,
    check_format_version,
    fail,
    load_json_file,
    optional_number,
    require_dict,
    require_key,
    require_number,
    require_str,
    save_json_file,
)

FORMAT_VERSION = 1


@dataclass
class Model:
    """A datasheet preset for a loudspeaker, referenced by name from Sources.

    Field meanings mirror engine.SPEAKER_PRESETS (see engine.py's module
    docstring for the max-SPL convention and the LF rolloff model).
    """

    name: str
    sensitivity_db: float
    power_w: float  # continuous/AES power rating
    peak_power_w: float | None
    max_spl_continuous_db: float
    max_spl_peak_db: float | None
    datasheet_max_spl_db: float | None  # quoted figure, reference only
    pattern_h_deg: float
    pattern_v_deg: float
    lf_f10_hz: float | None  # published -10 dB LF point (4th-order high-pass anchor)
    pattern_full_hz: float  # spec pattern applies at/above this frequency
    pattern_omni_hz: float  # omnidirectional at/below this frequency
    band_max_spl_db: dict[str, float] | None  # measured per-band max SPL, if present


def default_model(name: str) -> Model:
    """A starter Model under ``name`` with schema-valid arbitrary defaults.

    The single factory for "a Model whose values nobody cares about": the
    New Model dialog (main.py) and the tests that need a Model without
    pinning its values all build it here instead of repeating the field
    list. The defaults (98 dB / 100 W / 90°x60°) are arbitrary but valid —
    accepted and documented in the ticket-11 delivery notes;
    max_spl_continuous_db follows sensitivity + power (98 + 10log10(100 W)).
    """
    return Model(
        name=name,
        sensitivity_db=98.0,
        power_w=100.0,
        peak_power_w=None,
        max_spl_continuous_db=118.0,
        max_spl_peak_db=None,
        datasheet_max_spl_db=None,
        pattern_h_deg=90.0,
        pattern_v_deg=60.0,
        lf_f10_hz=None,
        pattern_full_hz=1000.0,
        pattern_omni_hz=125.0,
        band_max_spl_db=None,
    )


def model_to_dict(model: Model) -> dict[str, Any]:
    """Serialize a Model; key order is fixed so output is deterministic."""
    return {
        "format_version": FORMAT_VERSION,
        "name": model.name,
        "sensitivity_db": model.sensitivity_db,
        "power_w": model.power_w,
        "peak_power_w": model.peak_power_w,
        "max_spl_continuous_db": model.max_spl_continuous_db,
        "max_spl_peak_db": model.max_spl_peak_db,
        "datasheet_max_spl_db": model.datasheet_max_spl_db,
        "pattern_h_deg": model.pattern_h_deg,
        "pattern_v_deg": model.pattern_v_deg,
        "lf_f10_hz": model.lf_f10_hz,
        "pattern_full_hz": model.pattern_full_hz,
        "pattern_omni_hz": model.pattern_omni_hz,
        "band_max_spl_db": model.band_max_spl_db,
    }


def _parse_band_max_spl(data: Any, source: str) -> dict[str, float] | None:
    if data is None:
        return None
    d = require_dict(data, source, "band_max_spl_db")
    result = {}
    for key, value in d.items():
        if not isinstance(key, str) or not key.strip():
            fail(source, "band_max_spl_db", f"expected a frequency key, got {key!r}")
        result[key] = require_number(value, source, f"band_max_spl_db[{key!r}]")
    return result


def model_from_dict(data: Any, *, source: str = "<dict>") -> Model:
    """Validate a parsed JSON document and build a Model; raises FormatError."""
    d = require_dict(data, source, "")
    check_format_version(d, source, FORMAT_VERSION)
    name = require_str(require_key(d, "name", source, "name"), source, "name")
    sensitivity = require_number(
        require_key(d, "sensitivity_db", source, "sensitivity_db"), source, "sensitivity_db"
    )
    power = require_number(require_key(d, "power_w", source, "power_w"), source, "power_w")
    if power <= 0:
        fail(source, "power_w", f"must be > 0, got {power!r}")
    peak = optional_number(
        require_key(d, "peak_power_w", source, "peak_power_w"), source, "peak_power_w"
    )
    if peak is not None and peak <= 0:
        fail(source, "peak_power_w", f"must be > 0, got {peak!r}")
    max_continuous = require_number(
        require_key(d, "max_spl_continuous_db", source, "max_spl_continuous_db"),
        source,
        "max_spl_continuous_db",
    )
    max_peak = optional_number(
        require_key(d, "max_spl_peak_db", source, "max_spl_peak_db"), source, "max_spl_peak_db"
    )
    datasheet = optional_number(
        require_key(d, "datasheet_max_spl_db", source, "datasheet_max_spl_db"),
        source,
        "datasheet_max_spl_db",
    )
    pattern_h = require_number(
        require_key(d, "pattern_h_deg", source, "pattern_h_deg"), source, "pattern_h_deg"
    )
    pattern_v = require_number(
        require_key(d, "pattern_v_deg", source, "pattern_v_deg"), source, "pattern_v_deg"
    )
    for key, angle in (("pattern_h_deg", pattern_h), ("pattern_v_deg", pattern_v)):
        if not 0.0 < angle <= 360.0:
            fail(source, key, f"must be in (0, 360], got {angle!r}")
    lf_f10 = optional_number(require_key(d, "lf_f10_hz", source, "lf_f10_hz"), source, "lf_f10_hz")
    if lf_f10 is not None and lf_f10 <= 0:
        fail(source, "lf_f10_hz", f"must be > 0, got {lf_f10!r}")
    pattern_full = require_number(
        require_key(d, "pattern_full_hz", source, "pattern_full_hz"), source, "pattern_full_hz"
    )
    pattern_omni = require_number(
        require_key(d, "pattern_omni_hz", source, "pattern_omni_hz"), source, "pattern_omni_hz"
    )
    for key, freq in (("pattern_full_hz", pattern_full), ("pattern_omni_hz", pattern_omni)):
        if freq <= 0:
            fail(source, key, f"must be > 0, got {freq!r}")
    band_max_spl = _parse_band_max_spl(
        require_key(d, "band_max_spl_db", source, "band_max_spl_db"), source
    )
    return Model(
        name=name,
        sensitivity_db=sensitivity,
        power_w=power,
        peak_power_w=peak,
        max_spl_continuous_db=max_continuous,
        max_spl_peak_db=max_peak,
        datasheet_max_spl_db=datasheet,
        pattern_h_deg=pattern_h,
        pattern_v_deg=pattern_v,
        lf_f10_hz=lf_f10,
        pattern_full_hz=pattern_full,
        pattern_omni_hz=pattern_omni,
        band_max_spl_db=band_max_spl,
    )


class PresetLibrary:
    """The Models loaded from a presets/ directory, indexed by Model name."""

    def __init__(self, models: dict[str, Model]) -> None:
        self._models = dict(models)

    @property
    def names(self) -> list[str]:
        return list(self._models)

    def get(self, name: str) -> Model | None:
        return self._models.get(name)

    def require(self, name: str) -> Model:
        """Return the Model or raise FormatError listing the known names."""
        model = self._models.get(name)
        if model is None:
            raise FormatError(f"unknown Model {name!r}; known Models: {self.names}")
        return model

    def __contains__(self, name: str) -> bool:
        return name in self._models

    def __len__(self) -> int:
        return len(self._models)

    def __iter__(self):  # type: ignore[no-untyped-def]
        return iter(self._models.values())


def load_model(path: Path) -> Model:
    """Read and validate one Model file; raises FormatError on any problem."""
    return model_from_dict(load_json_file(path), source=str(path))


def save_model(model: Model, path: Path) -> None:
    """Validate and write a Model file (JSON, indent 2, UTF-8).

    Used by tests and by the ticket-11 preset editor; the Model is validated
    with the same rules as on load before anything is written.
    """
    data = model_to_dict(model)
    model_from_dict(data, source=str(path))  # validate before writing
    save_json_file(data, path)


def load_preset_library(directory: Path) -> PresetLibrary:
    """Load every *.json Model file in a presets/ directory, indexed by name."""
    if not directory.is_dir():
        raise FormatError(
            f"{directory}: not a directory (expected a presets/ directory with Model JSON files)"
        )
    models: dict[str, Model] = {}
    origins: dict[str, Path] = {}
    for path in sorted(directory.glob("*.json")):
        model = load_model(path)
        if model.name in models:
            raise FormatError(
                f"{path}: duplicate Model name {model.name!r} (already defined in {origins[model.name]})"
            )
        models[model.name] = model
        origins[model.name] = path
    return PresetLibrary(models)


# ---------------------------------------------------------------------------
# File operations for the preset editing UI (ticket 11)
# ---------------------------------------------------------------------------
#
# Model names are unique across the library (load_preset_library refuses
# duplicates), and a Model file is named after its Model ("<name>.json" — the
# seeded presets/ files set the precedent). The operations below re-scan the
# directory on every call, so they always work on the current disk state and
# never trust a possibly stale in-memory library.


def unique_model_name(base: str, taken: Collection[str]) -> str:
    """A Model name not in ``taken``: ``base`` itself, else ``base copy``, ``base copy 2``…"""
    if base not in taken:
        return base
    n = 1
    while True:
        candidate = f"{base} copy" if n == 1 else f"{base} copy {n}"
        if candidate not in taken:
            return candidate
        n += 1


def _check_filename_safe(name: str, source: str) -> None:
    """Refuse Model names that cannot be a file name (path separators, dot names)."""
    if name in (".", "..") or "/" in name or "\\" in name:
        fail(source, "name", f"cannot be used as a Model file name: {name!r}")


def _find_model_file(directory: Path, name: str) -> Path:
    """The *.json file in ``directory`` whose Model is named ``name``.

    Scans by Model name (not file name), so files whose file name differs
    from the Model name are found too. Raises FormatError when absent.
    """
    matches = [path for path in sorted(directory.glob("*.json")) if load_model(path).name == name]
    if not matches:
        raise FormatError(f"{directory}: no Model file defines a Model named {name!r}")
    if len(matches) > 1:
        raise FormatError(
            f"{directory}: multiple Model files define {name!r}: "
            f"{', '.join(str(p) for p in matches)}"
        )
    return matches[0]


def _model_file_path(directory: Path, name: str) -> Path:
    """The "<name>.json" path for a new or renamed Model.

    Refuses an existing file that does not define a Model named ``name`` —
    one file per Model, and Model names are unique across the library.
    """
    path = directory / f"{name}.json"
    if path.exists():
        raise FormatError(f"{path}: file exists but does not define a Model named {name!r}")
    return path


def create_model(directory: Path, model: Model) -> Path:
    """Write a new Model file ("<name>.json"); refuses duplicate Model names.

    Unique-name enforcement lives here (not only in the UI): a Model name is
    the reference key Sources use, so two Models may never share one.
    """
    _check_filename_safe(model.name, source=f"{directory} (new Model file)")
    library = load_preset_library(directory)
    if model.name in library:
        raise FormatError(f"a Model named {model.name!r} already exists in {directory}")
    path = _model_file_path(directory, model.name)
    save_model(model, path)  # validates with the load rules before writing
    return path


def update_model(directory: Path, model: Model, *, original_name: str) -> Path:
    """Overwrite the Model file for ``original_name`` with ``model``.

    A changed Model name renames the file ("<new name>.json"); the old file is
    removed only after the new one is written. Renaming onto an existing Model
    name is refused (unique names). A plain edit keeps the existing file name,
    even when it differs from the Model name.
    """
    path = _find_model_file(directory, original_name)
    if model.name == original_name:
        save_model(model, path)
        return path
    _check_filename_safe(model.name, source=str(path))
    library = load_preset_library(directory)
    if model.name in library:
        raise FormatError(
            f"cannot rename Model {original_name!r} to {model.name!r}: "
            f"a Model named {model.name!r} already exists in {directory}"
        )
    new_path = _model_file_path(directory, model.name)
    save_model(model, new_path)
    try:
        path.unlink()
    except OSError as e:
        raise FormatError(f"{path}: cannot remove the old Model file after rename: {e}") from e
    return new_path


def duplicate_model(directory: Path, name: str) -> Model:
    """Copy a Model under a unique new name; returns the copy (written to disk)."""
    model = load_model(_find_model_file(directory, name))
    library = load_preset_library(directory)
    copy = replace(model, name=unique_model_name(name, library.names))
    create_model(directory, copy)
    return copy


def delete_model(directory: Path, name: str) -> None:
    """Delete the Model file defining ``name``; FormatError when it does not exist.

    Reference safety (a Model referenced by an open Project must not be
    deleted) is the UI's job — this function only handles the file.
    """
    path = _find_model_file(directory, name)
    try:
        path.unlink()
    except OSError as e:
        raise FormatError(f"{path}: cannot delete file: {e}") from e
