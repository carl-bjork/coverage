#!/usr/bin/env python3
"""Compare speaker models x layouts in the same room, one compiled PNG each.

For every (model, layout) combination this produces:
  compare/<model>_<layout>.png   metrics table + 63 Hz dB(A) map + broadband map
plus compare/comparison_table.csv and comparison_table.md with all rows.

Both maps are calibrated so the average level = 85 dB (dB(A) for the 63 Hz
map, unweighted for the broadband map), making them directly comparable.

Edit COMPARE below to choose models and layouts. Run:
  .venv/bin/python compare_speakers.py
"""

import csv
import json
import math
import os
import sys

import engine

COMPARE = {
    "models": [
        "C5215-W MKIII",
        "COMPACT C 45",
        "C5212-W MKIII",
        "VEXO115",
        "PRX415",
        "AC566",
        "COMPACT A 15",
    ],
    "layouts": {
        "2per_side": "config_example.json",
    },
    "outdir": "compare",
    "low_band_hz": 63.0,
    "calibrate_db": 85.0,
}


def simulate(config, model, freq_hz, weighting, power_w=None):
    cfg = json.loads(json.dumps(config))  # deep copy; caller's config untouched
    cfg.pop("calibrate_avg_db", None)
    for sp in cfg["speakers"]:
        sp["model"] = model
    engine.validate_config(cfg)
    room = cfg["room"]
    listener_z = cfg.get("listener_height", 1.2)
    step = cfg.get("grid_step", 0.5)
    target = cfg.get("target_spl_db", 85.0)
    color_range = cfg.get("color_range_db", [70.0, 100.0])
    speakers = cfg["speakers"]
    preset = engine.SPEAKER_PRESETS[model]
    presets = [preset] * len(speakers)
    xs, ys = engine.build_grid(room, step)
    mask = engine.audience_mask(xs, ys, cfg.get("audience_area"))
    air = cfg.get("air_absorption_db_per_m", 0.0)
    summation = engine.resolve_summation(cfg, freq_hz)  # WI-11: coherent default at LF

    calibrating = power_w is None
    if calibrating:
        power_w = engine.solve_power_for_avg_db(
            speakers,
            presets,
            xs,
            ys,
            listener_z,
            freq_hz,
            weighting,
            COMPARE["calibrate_db"],
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )
    aa = cfg.get("auto_aim", {})
    if aa.get("enabled", True):
        # Same greedy pitch sweep as coverage_sim.run() (WI-07), over the
        # audience area when one is configured (WI-08).
        engine.auto_aim_sweep(
            speakers,
            presets,
            xs,
            ys,
            listener_z,
            power_w,
            freq_hz,
            weighting,
            target,
            aa,
            quiet=True,
            mask=mask,
            air_db_per_m=air,
            summation=summation,
        )
        if calibrating:
            # re-solve power at the final aim angles, as run() does
            power_w = engine.solve_power_for_avg_db(
                speakers,
                presets,
                xs,
                ys,
                listener_z,
                freq_hz,
                weighting,
                COMPARE["calibrate_db"],
                mask=mask,
                air_db_per_m=air,
                summation=summation,
            )
    raw_maps = engine.speaker_maps(
        speakers, presets, xs, ys, listener_z, power_w, freq_hz, weighting, air, summation
    )
    total = engine.combine_maps(raw_maps, summation)
    m = engine.metrics(total, xs, ys, target, mask=mask)
    return total, m, power_w, xs, ys, speakers, room, color_range, target, listener_z, mask


def render_png(model, layout_name, low, broad, max63, out_path, title, notes=None):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    (low_map, low_m, low_w, xs, ys, speakers, room, color_range, target, lz, mask) = low
    (b_map, b_m, b_w, *_) = broad
    fig = plt.figure(figsize=(13, 9), constrained_layout=True)
    gs = fig.add_gridspec(2, 2, width_ratios=[1.0, 1.6], height_ratios=[1, 1])

    ax_t = fig.add_subplot(gs[:, 0])
    ax_t.axis("off")
    rows = [
        ["Modell", model],
        ["Layout", layout_name],
        [
            f"Täckning ≥ {engine._sv(target, 0)} dB (bredband)",
            f"{engine._sv(b_m['coverage_pct'])} %",
        ],
        [
            "Min / snitt / max (bredband)",
            f"{engine._sv(b_m['min_db'])} / {engine._sv(b_m['avg_db'])} / {engine._sv(b_m['max_db'])} dB",
        ],
        ["Uniformitet (bredband)", f"{engine._sv(b_m['uniformity_db'])} dB"],
        [
            f"Effekt/högtalare @ {engine._sv(COMPARE['calibrate_db'], 0)} dB",
            f"{engine._sv(b_w, 1)} W",
        ],
        ["Täckning 63 Hz dB(A)", f"{engine._sv(low_m['coverage_pct'])} %"],
        [
            "Min / snitt / max 63 Hz dB(A) vid märkeffekt",
            f"{engine._sv(low_m['min_db'])} / {engine._sv(low_m['avg_db'])} / {engine._sv(max63)} dB(A)",
        ],
        ["Uniformitet 63 Hz dB(A)", f"{engine._sv(low_m['uniformity_db'])} dB"],
    ]
    if notes:
        rows.extend(notes)
    tbl = ax_t.table(cellText=rows, loc="center", cellLoc="left")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    tbl.scale(1, 1.6)
    ax_t.set_title("Nyckeltal", fontsize=11)

    rated_w = engine.SPEAKER_PRESETS[model]["power_w"]
    map_axes = [fig.add_subplot(gs[0, 1]), fig.add_subplot(gs[1, 1])]
    for ax, (m, label) in zip(
        map_axes,
        [
            (low, f"63 Hz, dB(A), märkeffekt {engine._sv(rated_w, 0)} W/högtalare"),
            (broad, f"Bredband, {engine._sv(b_w, 1)} W/högtalare (kalibrerad)"),
        ],
        strict=True,
    ):
        im = ax.imshow(
            m[0],
            origin="lower",
            extent=[xs[0], xs[-1], ys[0], ys[-1]],
            cmap="inferno",
            aspect="equal",
            vmin=color_range[0],
            vmax=color_range[1],
        )
        gx, gy = np.meshgrid(xs, ys, indexing="xy")
        if mask is not None and not mask.all():
            # shade non-audience area and outline the audience boundary (WI-08)
            overlay = np.zeros((*mask.shape, 4))
            overlay[~mask] = (1.0, 1.0, 1.0, 0.45)
            ax.imshow(
                overlay,
                origin="lower",
                extent=[xs[0], xs[-1], ys[0], ys[-1]],
                aspect="equal",
                zorder=2,
            )
            ax.contour(
                gx,
                gy,
                mask.astype(float),
                levels=[0.5],
                colors="white",
                linewidths=1.0,
                linestyles="dashed",
                zorder=3,
            )
        ax.contour(gx, gy, m[0], levels=[target], colors="cyan", linewidths=1.2)
        for sp in speakers:
            ax.plot(
                sp["position"][0],
                sp["position"][1],
                marker="s",
                color="cyan",
                markersize=7,
                markeredgecolor="white",
            )
        ax.set_title(label, fontsize=10)
        ax.set_xlabel(f"x (m) | snitt {engine._sv(m[1]['avg_db'])} dB")
        ax.set_ylabel("y (m)")
    fig.colorbar(im, ax=map_axes, shrink=0.7, label="SPL (dB)")
    fig.suptitle(title, fontsize=12)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def main():
    os.makedirs(COMPARE["outdir"], exist_ok=True)
    table_rows = []
    for model in COMPARE["models"]:
        for layout_name, cfg_path in COMPARE["layouts"].items():
            config = json.load(open(cfg_path))
            # 63 Hz map drawn at full rated power (the physical ceiling);
            # broadband map calibrated to the 85 dB target for comparability
            low = simulate(
                config,
                model,
                COMPARE["low_band_hz"],
                "A",
                power_w=engine.SPEAKER_PRESETS[model]["power_w"],
            )
            broad = simulate(config, model, None, "none")
            # Decision metrics (WI-09): worst-seat power and rated-power coverage
            b_presets = [engine.SPEAKER_PRESETS[model]] * len(broad[5])
            rated = engine.rated_power_metrics(
                broad[5],
                b_presets,
                broad[3],
                broad[4],
                broad[9],
                None,
                "none",
                broad[8],
                mask=broad[10],
                air_db_per_m=config.get("air_absorption_db_per_m", 0.0),
                summation=engine.resolve_summation(config, None),
            )
            w_worst = broad[2] * 10 ** ((broad[8] - broad[1]["min_db"]) / 10)
            max63 = float(low[1]["max_db"])
            title = f"{model} – {layout_name} ({len(config['speakers'])} st)"
            out_png = os.path.join(
                COMPARE["outdir"], f"{model.replace(' ', '_')}_{layout_name}.png"
            )
            aa = config.get("auto_aim", {})
            notes = [["Auto-aim (pitch)", "aktiverad" if aa.get("enabled", True) else "av"]]
            if config.get("audience_area"):
                notes.append(["Publikyta", "definierad (vitt = utanför)"])
            notes.append(
                [
                    f"Effekt sämsta plats ≥ {engine._sv(broad[8], 0)} dB",
                    f"{engine._sv(w_worst, 1)} W/högtalare",
                ]
            )
            notes.append(["Täckning vid märkeffekt", f"{engine._sv(rated['coverage_pct'])} %"])
            render_png(model, layout_name, low, broad, max63, out_png, title, notes=notes)
            table_rows.append(
                {
                    "model": model,
                    "layout": layout_name,
                    "coverage_pct_broadband": round(broad[1]["coverage_pct"], 1),
                    "min_db": round(broad[1]["min_db"], 1),
                    "avg_db": round(broad[1]["avg_db"], 1),
                    "max_db": round(broad[1]["max_db"], 1),
                    "uniformity_db": round(broad[1]["uniformity_db"], 1),
                    "w_per_box_at_85": round(broad[2], 2),
                    "std_db": round(broad[1]["std_db"], 2),
                    "w_per_box_worst_seat_at_target": round(w_worst, 2),
                    "coverage_at_rated_power_pct": round(rated["coverage_pct"], 1),
                    "min_db_at_rated_power": round(rated["min_db"], 1),
                    "headroom_at_worst_seat_db": round(rated["min_db"] - broad[8], 1),
                    "headroom_db": round(
                        engine.SPEAKER_PRESETS[model]["max_spl_continuous_db"]
                        - engine.SPEAKER_PRESETS[model]["sensitivity_db"]
                        - 10 * math.log10(broad[2]),
                        1,
                    ),
                    "min_63hz_dba_at_rated_power": round(low[1]["min_db"], 1),
                    "avg_63hz_dba_at_rated_power": round(low[1]["avg_db"], 1),
                    "max_63hz_dba_at_rated_power": round(max63, 1),
                    "uniformity_63hz_db": round(low[1]["uniformity_db"], 1),
                    "png": os.path.basename(out_png),
                }
            )
            print(
                f"{title}: coverage {broad[1]['coverage_pct']:.1f}%, "
                f"{broad[2]:.1f} W/box, max63Hz {max63:.1f} dB(A) -> {out_png}"
            )

    with open(os.path.join(COMPARE["outdir"], "comparison_table.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(table_rows[0].keys()))
        w.writeheader()
        w.writerows(table_rows)
    with open(os.path.join(COMPARE["outdir"], "comparison_table.md"), "w") as f:
        cols = list(table_rows[0].keys())
        f.write("| " + " | ".join(cols) + " |\n")
        f.write("|" + "|".join(["---"] * len(cols)) + "|\n")
        for r in table_rows:
            f.write("| " + " | ".join(str(r[c]) for c in cols) + " |\n")
    print(f"Wrote {COMPARE['outdir']}/comparison_table.csv and .md")


if __name__ == "__main__":
    try:
        main()
    except engine.ConfigError as e:
        # Engine raises instead of exiting; keep the script's clean-error behavior.
        sys.exit(str(e))
