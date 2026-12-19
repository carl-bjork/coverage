"""Model library: presets/*.json, format_version 1 (decision: spec ticket 09).

A Model is a datasheet preset for a loudspeaker (sensitivity, power ratings,
directivity, LF rolloff) — today's engine.SPEAKER_PRESETS entry. Models are
defined once as JSON files in the presets/ directory and referenced by name
from Sources in Project files, so Project files stay small and presets are
reused across Projects.

This module is the loader + file schema only; the preset editing UI and the
migration of all built-in presets are ticket 11.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .jsonval import (
    FormatError,
    check_format_version,
    fail,
    optional_number,
    require_dict,
    require_key,
    require_number,
    require_str,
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
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise FormatError(f"{path}: cannot read file: {e}") from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise FormatError(f"{path}: invalid JSON: {e}") from e
    return model_from_dict(data, source=str(path))


def save_model(model: Model, path: Path) -> None:
    """Validate and write a Model file (JSON, indent 2, UTF-8).

    Used by tests and by the ticket-11 preset editor; the Model is validated
    with the same rules as on load before anything is written.
    """
    data = model_to_dict(model)
    model_from_dict(data, source=str(path))  # validate before writing
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as e:
        raise FormatError(f"{path}: cannot write file: {e}") from e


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
