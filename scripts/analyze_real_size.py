#!/usr/bin/env python
"""Analyze the real-size cm scene run: validate area-aware cross-renderer mapping.

Usage:
  python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.model import load_mapping  # noqa: E402
from light_lab.curated_store import read_json_or_none  # noqa: E402

RENDERERS = ("arnold", "redshift", "vray")


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(tmp, path)


def write_csv(path, rows, fieldnames):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def fit_slope(xs, ys):
    """OLS y = a + b x; return intercept, slope, max abs residual."""
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    resid = [y - (intercept + slope * x) for x, y in zip(xs, ys)]
    return intercept, slope, max(abs(r) for r in resid)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", default=os.path.join(ROOT, "outputs", "real_size_primary"))
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    args = parser.parse_args(argv)
    run_dir = os.path.abspath(args.run_dir)
    out_dir = os.path.abspath(args.out_dir)
    cases = read_json(os.path.join(run_dir, "cases.json"))
    measurements = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    mapping = load_mapping()
    c = mapping["constants"]
    case_by_id = {case["id"]: case for case in cases}
    shape_order = []
    by_shape = defaultdict(dict)
    rows = []
    for rec in measurements["measurements"]:
        case = case_by_id[rec["case_id"]]
        renderer = rec["renderer"]
        y = float(rec["stats"]["full"]["mean_luma"])
        j = float(rec["native_effective"])
        label = case["shape_label"]
        if label not in shape_order:
            shape_order.append(label)
        by_shape[label][renderer] = {
            "case_id": rec["case_id"], "intensity": rec["intensity"],
            "exposure": rec["exposure"], "native_effective": j,
            "measured_mean_luma": y, "per_effective": y / j,
            "max_rgb": rec["stats"]["full"]["max_rgb"],
            "patch_rel_std": rec["stats"]["patch_grid"]["cell_rel_std"],
        }
        rows.append({
            "shape_label": label,
            "width_cm": case["light_width_cm"],
            "height_cm": case["light_height_cm"],
            "area_cm2": case["light_area_cm2"],
            "renderer": renderer,
            "case_id": rec["case_id"],
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "native_effective": j,
            "measured_mean_luma": y,
            "normalized_per_effective": y / j,
            "max_rgb": rec["stats"]["full"]["max_rgb"],
            "exr_relpath": rec["exr_relpath"],
            "exr_sha256": rec["exr_sha256"],
        })

    shapes = []
    for label in shape_order:
        item = by_shape[label]
        for renderer in RENDERERS:
            if renderer not in item:
                raise RuntimeError("shape %s missing renderer %s" % (label, renderer))
        # case geometry from any renderer's case
        any_case = case_by_id[item["arnold"]["case_id"]]
        width_cm = float(any_case["light_width_cm"])
        height_cm = float(any_case["light_height_cm"])
        area_cm2 = float(any_case["light_area_cm2"])
        fa = item["arnold"]["per_effective"]
        fr = item["redshift"]["per_effective"]
        fv = item["vray"]["per_effective"]
        measured_ra = fr / fa
        measured_va = fv / fa
        measured_rv = fr / fv
        expected_ra = c["arnold_per_redshift"] * area_cm2
        expected_va = c["arnold_per_vray"] * area_cm2
        expected_rv = c["redshift_per_vray"]
        rec_item = {
            "shape_label": label,
            "width_cm": width_cm,
            "height_cm": height_cm,
            "area_cm2": area_cm2,
            "renderers": item,
            "measured_per_effective_ratio": {
                "redshift_over_arnold": measured_ra,
                "vray_over_arnold": measured_va,
                "redshift_over_vray": measured_rv,
            },
            "expected_per_effective_ratio": {
                "redshift_over_arnold": expected_ra,
                "vray_over_arnold": expected_va,
                "redshift_over_vray": expected_rv,
            },
            "relative_error_pct": {
                "redshift_over_arnold": (measured_ra / expected_ra - 1.0) * 100.0,
                "vray_over_arnold": (measured_va / expected_va - 1.0) * 100.0,
                "redshift_over_vray": (measured_rv / expected_rv - 1.0) * 100.0,
            },
        }
        shapes.append(rec_item)

    # Cross-renderer brightness match at 5x5 cm (the parameters were chosen to
    # predict equal brightness there).
    match = {}
    for shape in shapes:
        if shape["width_cm"] == 5.0 and shape["height_cm"] == 5.0:
            ys = [shape["renderers"][r]["measured_mean_luma"] for r in RENDERERS]
            mean_y = sum(ys) / len(ys)
            match = {
                "shape_label": shape["shape_label"],
                "measured_mean_luma": {r: shape["renderers"][r]["measured_mean_luma"] for r in RENDERERS},
                "mean": mean_y,
                "spread_pct": (max(ys) - min(ys)) / mean_y * 100.0,
                "relative_to_mean_pct": {
                    r: (shape["renderers"][r]["measured_mean_luma"] / mean_y - 1.0) * 100.0
                    for r in RENDERERS
                },
            }

    # Log-log area law check across all shapes (for R/A and V/A) and over
    # squares only (where shape geometry is identical).
    def area_fit(predicate):
        subset = [s for s in shapes if predicate(s)]
        xs = [math.log(s["area_cm2"]) for s in subset]
        ra = [math.log(s["measured_per_effective_ratio"]["redshift_over_arnold"]) for s in subset]
        va = [math.log(s["measured_per_effective_ratio"]["vray_over_arnold"]) for s in subset]
        ir, sr, maxr = fit_slope(xs, ra)
        iv, sv, maxv = fit_slope(xs, va)
        return {
            "count": len(subset),
            "redshift_over_arnold": {
                "log_log_intercept": ir, "area_exponent": sr, "implied_k_at_1cm2": math.exp(ir),
                "max_abs_log_residual": maxr,
                "expected_area_exponent": 1.0,
                "expected_k_at_1cm2": c["arnold_per_redshift"],
            },
            "vray_over_arnold": {
                "log_log_intercept": iv, "area_exponent": sv, "implied_k_at_1cm2": math.exp(iv),
                "max_abs_log_residual": maxv,
                "expected_area_exponent": 1.0,
                "expected_k_at_1cm2": c["arnold_per_vray"],
            },
        }

    def max_abs_err(key):
        return max(abs(s["relative_error_pct"][key]) for s in shapes)

    summary = {
        "schema": "maya_light_lab_real_size_validation_v1",
        "description": "Real-size cm scene (10x10 cm diffuse card, light ~34.4 cm away). Fixed native params: Arnold I=1,E=7.643991 (J_A=200.0187), Redshift default I=1,E=1 (J_R=2), V-Ray intensityMult=1.996738; all three target equal brightness at 5x5 cm under the area-aware model.",
        "scene_profile": "real_cm",
        "run_dir_rel": os.path.relpath(run_dir, ROOT).replace("\\", "/"),
        "constants_used": {
            "arnold_per_redshift": c["arnold_per_redshift"],
            "arnold_per_vray": c["arnold_per_vray"],
            "redshift_per_vray": c["redshift_per_vray"],
        },
        "shapes": shapes,
        "matched_5x5_cm": match,
        "summary": {
            "shape_count": len(shapes),
            "area_range_cm2": [min(s["area_cm2"] for s in shapes), max(s["area_cm2"] for s in shapes)],
            "aspect_ratios": sorted(set(round(s["width_cm"] / s["height_cm"], 6) for s in shapes)),
            "max_abs_relative_error_pct": {
                "redshift_over_arnold": max_abs_err("redshift_over_arnold"),
                "vray_over_arnold": max_abs_err("vray_over_arnold"),
                "redshift_over_vray": max_abs_err("redshift_over_vray"),
            },
            "log_log_fit_all_shapes": area_fit(lambda s: True),
            "log_log_fit_squares_only": area_fit(lambda s: abs(s["width_cm"] - s["height_cm"]) < 1e-9),
        },
    }
    real_size_path = os.path.join(out_dir, "real_size_validation.json")
    existing_real = read_json_or_none(real_size_path)
    if isinstance(existing_real, dict) and "renderers" in existing_real:
        summary["renderers"] = existing_real["renderers"]
    write_json(real_size_path, summary)
    fields = [
        "shape_label", "width_cm", "height_cm", "area_cm2", "renderer", "case_id",
        "intensity", "exposure", "native_effective", "measured_mean_luma",
        "normalized_per_effective", "max_rgb", "exr_relpath", "exr_sha256",
    ]
    write_csv(os.path.join(out_dir, "real_size_measurements.csv"), rows, fields)
    print("REAL_SIZE_OK shapes=%d max_err_pct=%s match_5x5_spread_pct=%s" % (
        len(shapes), summary["summary"]["max_abs_relative_error_pct"], match.get("spread_pct")))
    for s in shapes:
        e = s["relative_error_pct"]
        print("%-12s %5.1fx%-5.1f area=%6.1f  R/A err=%+7.3f%%  V/A err=%+7.3f%%  R/V err=%+7.3f%%" % (
            s["shape_label"], s["width_cm"], s["height_cm"], s["area_cm2"],
            e["redshift_over_arnold"], e["vray_over_arnold"], e["redshift_over_vray"]))
    print("5x5 match:", json.dumps(match, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
