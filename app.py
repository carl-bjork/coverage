#!/usr/bin/env python3
"""Launch the Coverage app — one command opens a browser tab (spec ticket 03).

Usage:
    uv run python app.py        # or: .venv/bin/python app.py

Environment overrides:
    COVERAGE_PORT         port to serve on (default 8080; avoid 8765/8766, old prototype ports)
    COVERAGE_PRESETS_DIR  Model library directory (default: presets/ next to this file)
"""

import os
from pathlib import Path

from nicegui import ui

from coverage_app.main import DEFAULT_PRESETS_DIR, create_main

if __name__ == "__main__":
    presets_dir = Path(os.environ.get("COVERAGE_PRESETS_DIR", str(DEFAULT_PRESETS_DIR)))
    port = int(os.environ.get("COVERAGE_PORT", "8080"))
    ui.run(create_main(presets_dir), title="Coverage", port=port, reload=False)
