#!/usr/bin/env python3
"""CLI wrapper for the coverage engine (engine.py).

The simulation engine lives in engine.py so the app can import it in-process;
this script keeps the original command-line interface working unchanged during
the transition (the CLI's retirement is tracked in docs/tickets/13).

Usage:
  python coverage_sim.py config.json [--outdir output] [--no-auto-aim] [--no-png]
"""

import argparse
import json
import sys

import engine


def main():
    ap = argparse.ArgumentParser(description="Free-field coverage simulation for RCF C5215-W MKIII")
    ap.add_argument("config", help="Path to JSON config")
    ap.add_argument("--outdir", default="output", help="Output directory (default: output)")
    ap.add_argument("--no-auto-aim", action="store_true", help="Disable pitch auto-aim sweep")
    ap.add_argument("--no-png", action="store_true", help="Skip PNG rendering")
    ap.add_argument(
        "--frequency-hz",
        type=float,
        default=None,
        help="Simulate a single frequency band (default: broadband from config)",
    )
    ap.add_argument(
        "--weighting",
        choices=["none", "A", "C"],
        default=None,
        help="Frequency weighting applied to levels and target (default: config)",
    )
    ap.add_argument(
        "--power-w",
        type=float,
        default=None,
        help="Fixed drive power per speaker in W (disables calibrate_avg_db)",
    )
    ap.add_argument(
        "--bands",
        action="store_true",
        help="Sweep octave bands (config 'frequency_bands' or 63 Hz-8 kHz) and compare",
    )
    args = ap.parse_args()
    with open(args.config) as f:
        config = json.load(f)
    if args.frequency_hz is not None:
        config["frequency_hz"] = args.frequency_hz
    if args.weighting is not None:
        config["weighting"] = args.weighting
    if args.power_w is not None:
        config["amp_power_w"] = args.power_w
        config.pop("calibrate_avg_db", None)
    try:
        if args.bands:
            bands = config.get("frequency_bands", engine.DEFAULT_BANDS_HZ)
            print(
                f"Octave-band sweep: {bands} Hz "
                f"(target {config.get('target_spl_db', 85.0):.0f} dB avg)"
            )
            engine.run_bands(
                config, args.outdir, bands, auto_aim=not args.no_auto_aim, make_png=not args.no_png
            )
        else:
            engine.run(config, args.outdir, auto_aim=not args.no_auto_aim, make_png=not args.no_png)
    except engine.ConfigError as e:
        # Library code raises; the CLI exits with the same message as before
        # the refactor (stderr, exit code 1).
        sys.exit(str(e))


if __name__ == "__main__":
    main()
