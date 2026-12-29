#!/usr/bin/env python
"""Analyze the area-mode calibration runs (Arnold normalize=false, V-Ray units=1..4).

Combines each mode's lab 1x1 calibration run (k at 1x1, linearity check) with
its real_cm shape run (area exponent and area-range check) and compares the
implied constants against the existing Arnold normalized baseline.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from light_lab.curated_store import read_json_or_none  # noqa: E402

from light_lab import analysis  # noqa: E402
from light_lab.model import load_mapping  # noqa: E402

MODES = (
    ("arnold_unnorm", "arnold", {"arnold_normalize": False}),
    ("vray_u1", "vray", {"vray_units": 1}),
    ("vray_u2", "vray", {"vray_units": 2}),
    ("vray_u3", "vray", {"vray_units": 3}),
    ("vray_u4", "vray", {"vray_units": 4}),
)
SCHEMA = "maya_light_lab_area_modes_v2"
BASELINE_RUN_ID = "real_size_arnold_normalize_true"


def lab_run_id(mode):
    return "area_modes_%s_lab" % mode


def real_run_id(mode):
    return "area_modes_%s_real_size" % mode


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def fit_slope(xs, ys):
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    resid = [y - (intercept + slope * x) for x, y in zip(xs, ys)]
    return intercept, slope, max(abs(r) for r in resid)


def analyze_lab(run_dir, run_id):
    cases = read_json(os.path.join(run_dir, "cases.json"))
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    calibration = [r for r in raw["measurements"] if r.get("role") == "calibration"]
    probes = [r for r in raw["measurements"] if r.get("role") == "size_probe"]
    free = analysis.fit_free_law(calibration)
    through = analysis.fit_through_origin(calibration)
    probe_summary = []
    for rec in probes:
        g = through["g"]
        j = float(rec["native_effective"])
        y = float(rec["stats"]["full"]["mean_luma"])
        scale = float(rec["requested"]["light_scale"])
        ratio = y / (g * j)
        probe_summary.append({
            "case_id": rec["case_id"],
            "light_scale": scale,
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "native_effective": j,
            "measured_mean_luma": y,
            "ratio_to_unit_scale_prediction": ratio,
        })
    return {
        "run_id": run_id,
        "case_count": len(raw["measurements"]),
        "free_law": free,
        "through_origin": through,
        "size_probes": {
            "probes": probe_summary,
            "equivalent_area_exponent": (
                math.log(max(min(item["ratio_to_unit_scale_prediction"] for item in probe_summary),
                             1e-30), 2.0) / 2.0
                if len(probe_summary) == 2 else None
            ),
        },
    }


def load_shape_rows(run_dir):
    cases = read_json(os.path.join(run_dir, "cases.json"))
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    case_by_id = {c["id"]: c for c in cases}
    rows = {}
    for rec in raw["measurements"]:
        case = case_by_id[rec["case_id"]]
        label = case.get("shape_label")
        if not label:
            continue
        if label in rows:
            continue
        j = float(rec["native_effective"])
        y = float(rec["stats"]["full"]["mean_luma"])
        rows[label] = {
            "case_id": rec["case_id"],
            "width_cm": float(case["light_width_cm"]),
            "height_cm": float(case["light_height_cm"]),
            "area_cm2": float(case["light_area_cm2"]),
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "native_effective": j,
            "measured_mean_luma": y,
            "per_effective": y / j,
            "max_rgb": rec["stats"]["full"]["max_rgb"],
            "exr_relpath": rec["exr_relpath"],
            "exr_sha256": rec["exr_sha256"],
        }
    return rows


def analyze_real(run_dir, baseline_run_dir, k_lab, run_id,
                 baseline_run_id=BASELINE_RUN_ID):
    mode_rows = load_shape_rows(run_dir)
    baseline_rows = load_shape_rows(baseline_run_dir)
    shapes = []
    for label, row in mode_rows.items():
        if label not in baseline_rows:
            raise RuntimeError("shape %s missing from baseline run %s" % (label, baseline_run_dir))
        base = baseline_rows[label]
        ratio = row["per_effective"] / base["per_effective"]
        shapes.append({
            "shape_label": label,
            "width_cm": row["width_cm"],
            "height_cm": row["height_cm"],
            "area_cm2": row["area_cm2"],
            "mode": row,
            "arnold_normalized_baseline": base,
            "measured_ratio_to_arnold_default": ratio,
        })
    shapes.sort(key=lambda s: s["shape_label"])
    xs = [math.log(s["area_cm2"]) for s in shapes]
    ys = [math.log(s["measured_ratio_to_arnold_default"]) for s in shapes]
    intercept, slope, max_log_res = fit_slope(xs, ys)
    power = 0 if abs(slope) < 0.25 else 1
    k_fit = math.exp(intercept)
    for s in shapes:
        expected = k_lab * (s["area_cm2"] ** power)
        s["expected_ratio_lab_k_rounded_power"] = expected
        s["relative_error_pct_vs_lab_k_rounded_power"] = (
            s["measured_ratio_to_arnold_default"] / expected - 1.0) * 100.0
        s["expected_ratio_real_fit"] = k_fit * (s["area_cm2"] ** slope)
        s["relative_error_pct_vs_real_fit"] = (
            s["measured_ratio_to_arnold_default"] /
            (k_fit * (s["area_cm2"] ** slope)) - 1.0) * 100.0
    return {
        "run_id": run_id,
        "baseline_run_id": baseline_run_id,
        "shapes": shapes,
        "area_range_cm2": [min(s["area_cm2"] for s in shapes), max(s["area_cm2"] for s in shapes)],
        "log_log_fit": {
            "implied_k_at_1cm2": k_fit,
            "area_exponent": slope,
            "max_abs_log_residual": max_log_res,
            "rounded_power": power,
            "k_from_lab_calibration": k_lab,
            "max_abs_relative_error_pct_vs_lab_k_rounded_power": max(
                abs(s["relative_error_pct_vs_lab_k_rounded_power"]) for s in shapes),
            "max_abs_relative_error_pct_vs_real_fit": max(
                abs(s["relative_error_pct_vs_real_fit"]) for s in shapes),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-root", required=True,
        help="area-mode run root containing <mode>_lab and <mode>_real "
             "subdirectories for arnold_unnorm and vray_u1..vray_u4")
    parser.add_argument(
        "--real-baseline-run", required=True,
        help="real_size run directory used as the Arnold normalize=true baseline")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    args = parser.parse_args(argv)
    mapping = load_mapping()
    g_arnold = mapping["constants"]["g_arnold"]
    output = {
        "schema": SCHEMA,
        "description": "Area-mode calibration: Arnold normalize=false and V-Ray units=1..4, lab 1x1 calibration plus real_cm shape validation against the existing Arnold normalize=true real_size baseline.",
        "baseline": {
            "g_arnold_normalized_lab": g_arnold,
            "existing_constants": mapping["constants"],
            "existing_redshift_normalized": mapping["variants"]["redshift_normalize_true"]["constants"],
        },
        "modes": {},
    }
    all_shapes_rows = []
    for name, renderer, options in MODES:
        lab_dir = os.path.join(args.run_root, "%s_lab" % name)
        real_dir = os.path.join(args.run_root, "%s_real" % name)
        lab = analyze_lab(lab_dir, lab_run_id(name))
        k_lab = lab["through_origin"]["g"] / g_arnold
        real = analyze_real(real_dir, args.real_baseline_run, k_lab,
                            real_run_id(name), BASELINE_RUN_ID)
        fit = real["log_log_fit"]
        output["modes"][name] = {
            "renderer": renderer,
            "options": options,
            "lab": lab,
            "k_lab_relative_to_arnold_default": k_lab,
            "real_size": real,
            "recommended_profile": {
                "factor": k_lab,
                "power": fit["rounded_power"],
                "factor_source": "lab 1x1 through-origin fit relative to Arnold normalize=true g_arnold",
                "power_source": "real_cm area slope rounded to 0 or 1 (slope=%r)" % fit["area_exponent"],
                "real_size_max_abs_relative_error_pct": fit["max_abs_relative_error_pct_vs_lab_k_rounded_power"],
            },
        }
        for shape in real["shapes"]:
            all_shapes_rows.append({
                "mode": name,
                "renderer": renderer,
                "shape_label": shape["shape_label"],
                "width_cm": shape["width_cm"],
                "height_cm": shape["height_cm"],
                "area_cm2": shape["area_cm2"],
                "mode_mean_luma": shape["mode"]["measured_mean_luma"],
                "baseline_arnold_mean_luma": shape["arnold_normalized_baseline"]["measured_mean_luma"],
                "ratio_to_arnold_default": shape["measured_ratio_to_arnold_default"],
                "expected_ratio_lab_factor_power": shape["expected_ratio_lab_k_rounded_power"],
                "relative_error_pct": shape["relative_error_pct_vs_lab_k_rounded_power"],
                "exr_relpath": shape["mode"]["exr_relpath"],
                "exr_sha256": shape["mode"]["exr_sha256"],
            })
    out_path = os.path.join(args.out_dir, "area_modes.json")
    existing_out = read_json_or_none(out_path)
    if isinstance(existing_out, dict) and "renderers" in existing_out:
        output["renderers"] = existing_out["renderers"]
    write_json(out_path, output)
    csv_path = os.path.join(args.out_dir, "area_modes_real_size.csv")
    os.makedirs(os.path.dirname(os.path.abspath(csv_path)), exist_ok=True)
    fields = list(all_shapes_rows[0].keys()) if all_shapes_rows else []
    with open(csv_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in all_shapes_rows:
            writer.writerow(row)
    for name, info in output["modes"].items():
        rp = info["recommended_profile"]
        print("%-14s k_lab=%.9g power=%d real_max_err=%.3f%% area_slope=%.6f" % (
            name, rp["factor"], rp["power"], rp["real_size_max_abs_relative_error_pct"],
            info["real_size"]["log_log_fit"]["area_exponent"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
