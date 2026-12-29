#!/usr/bin/env python
"""Analyze area geometry-applicability runs (area, distance, incidence)."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from light_lab.curated_store import read_json_or_none  # noqa: E402

from light_lab.model import load_mapping  # noqa: E402

MODES = (
    ("arnold_norm_true", "arnold"),
    ("arnold_norm_false", "arnold"),
    ("redshift_default", "redshift"),
    ("redshift_norm_true", "redshift"),
    ("vray_units0", "vray"),
    ("vray_units1", "vray"),
    ("vray_units2", "vray"),
    ("vray_units3", "vray"),
    ("vray_units4", "vray"),
)
SCHEMA = "maya_light_lab_area_geometry_v2"


def run_id_for_mode(mode):
    return "area_geometry_%s" % mode


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def load_mode(run_dir, run_id):
    cases = {case["id"]: case for case in read_json(os.path.join(run_dir, "cases.json"))}
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    rows = []
    for rec in raw["measurements"]:
        case = cases.get(rec["case_id"]) or {}
        rows.append({
            "case_id": rec["case_id"],
            "axis": case.get("geometry_axis"),
            "condition_label": case.get("condition_label"),
            "width_cm": case.get("light_width_cm"),
            "height_cm": case.get("light_height_cm"),
            "area_cm2": case.get("light_area_cm2"),
            "distance_cm": case.get("distance_cm"),
            "incidence_angle_deg": case.get("incidence_angle_deg"),
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "native_effective": rec["native_effective"],
            "mean_luma": rec["stats"]["full"]["mean_luma"],
            "max_rgb": rec["stats"]["full"]["max_rgb"],
            "exr_relpath": rec["exr_relpath"],
            "exr_sha256": rec["exr_sha256"],
        })
    return {
        "run_id": run_id,
        "rows": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-root", required=True,
        help="area geometry run root containing geometry_<mode> subdirectories "
             "for the nine geometry modes")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    args = parser.parse_args(argv)
    mapping = load_mapping()
    modes = {}
    for name, renderer in MODES:
        run_dir = os.path.join(args.run_root, "geometry_%s" % name)
        if not os.path.isdir(run_dir):
            continue
        loaded = load_mode(run_dir, run_id_for_mode(name))
        loaded["renderer"] = renderer
        modes[name] = loaded

    baseline_name = "arnold_norm_true"
    if baseline_name not in modes:
        raise RuntimeError("geometry baseline %s is missing" % baseline_name)
    baseline = {row["condition_label"]: row for row in modes[baseline_name]["rows"]}
    requested_conditions = []
    for row in modes[baseline_name]["rows"]:
        requested_conditions.append(row["condition_label"])

    output = {
        "schema": SCHEMA,
        "description": "Synthetic 40x40 cm gray diffuse card, 3 cm orthographic view, GI off, 256x256 linear EXR. Each mode keeps S_ref=48 at the reference condition using the calibrated model; area-axis native parameters are adjusted by the model and distance/incidence keep fixed area=4 cm2 and reference parameters.",
        "scene": {
            "receiver_cm": [40.0, 40.0],
            "orthographic_width_cm": 3.0,
            "camera_position_cm": [0.0, 0.0, 35.0],
            "reference_distance_cm": 8.0,
            "reference_side_cm": 2.0,
            "reference_area_cm2": 4.0,
            "reference_incidence_deg": 0.0,
            "S_ref": 48.0,
            "axes": {
                "distance_cm": [4.0, 8.0, 16.0],
                "area_cm2": [1.0, 4.0, 16.0],
                "incidence_angle_deg": [0.0, 30.0, 60.0, 75.0],
            },
        },
        "existing_mapping_g_arnold": mapping["constants"]["g_arnold"],
        "modes": {},
    }
    csv_rows = []
    for name, loaded in modes.items():
        rows_by_label = {row["condition_label"]: row for row in loaded["rows"]}
        ref = rows_by_label["ref_side2_d8_a0"]
        by_axis = {}
        for label in requested_conditions:
            base = baseline[label]
            row = rows_by_label[label]
            ratio = row["mean_luma"] / base["mean_luma"]
            response_vs_ref = row["mean_luma"] / ref["mean_luma"]
            item = {
                "condition_label": label,
                "axis": row["axis"],
                "width_cm": row["width_cm"],
                "distance_cm": row["distance_cm"],
                "incidence_angle_deg": row["incidence_angle_deg"],
                "area_cm2": row["area_cm2"],
                "mean_luma": row["mean_luma"],
                "arnold_baseline_mean_luma": base["mean_luma"],
                "ratio_to_arnold_default": ratio,
                "response_vs_reference_condition": response_vs_ref,
                "max_rgb": row["max_rgb"],
                "exr_relpath": row["exr_relpath"],
                "exr_sha256": row["exr_sha256"],
            }
            by_axis.setdefault(row["axis"], []).append(item)
            csv_rows.append({
                "mode": name,
                "renderer": loaded["renderer"],
                "axis": row["axis"],
                "condition_label": label,
                "width_cm": row["width_cm"],
                "area_cm2": row["area_cm2"],
                "distance_cm": row["distance_cm"],
                "incidence_angle_deg": row["incidence_angle_deg"],
                "mean_luma": row["mean_luma"],
                "arnold_baseline_mean_luma": base["mean_luma"],
                "ratio_to_arnold_default": ratio,
                "response_vs_reference_condition": response_vs_ref,
                "exr_relpath": row["exr_relpath"],
                "exr_sha256": row["exr_sha256"],
            })
        ref_ratio = ref["mean_luma"] / baseline["ref_side2_d8_a0"]["mean_luma"]
        for axis, items in by_axis.items():
            for item in items:
                item["ratio_change_vs_reference_pct"] = (
                    item["ratio_to_arnold_default"] / ref_ratio - 1.0) * 100.0
        summaries = {}
        for axis, items in by_axis.items():
            deviations = [item["ratio_change_vs_reference_pct"] for item in items]
            summaries[axis] = {
                "conditions": [item["condition_label"] for item in items],
                "ratio_to_arnold_reference_condition": ref_ratio,
                "response_vs_reference_range": [
                    min(item["response_vs_reference_condition"] for item in items),
                    max(item["response_vs_reference_condition"] for item in items),
                ],
                "ratio_change_vs_reference_pct_range": [min(deviations), max(deviations)],
                "max_abs_ratio_change_vs_reference_pct": max(abs(v) for v in deviations),
            }
        output["modes"][name] = {
            "renderer": loaded["renderer"],
            "run_id": loaded["run_id"],
            "reference_condition": "ref_side2_d8_a0",
            "reference_mean_luma": ref["mean_luma"],
            "reference_ratio_to_arnold_default_pct": (ref_ratio - 1.0) * 100.0,
            "conditions": by_axis,
            "axis_summaries": summaries,
        }
    out_path = os.path.join(args.out_dir, "area_geometry.json")
    existing_out = read_json_or_none(out_path)
    if isinstance(existing_out, dict) and "renderers" in existing_out:
        output["renderers"] = existing_out["renderers"]
    write_json(out_path, output)
    csv_path = os.path.join(args.out_dir, "area_geometry_measurements.csv")
    fields = list(csv_rows[0].keys()) if csv_rows else []
    with open(csv_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in csv_rows:
            writer.writerow(row)
    for name, info in output["modes"].items():
        print("%-18s ref_vs_arnold=%+0.4f%% area_max=%0.3f%% dist_max=%0.3f%% angle_max=%0.3f%%" % (
            name,
            info["reference_ratio_to_arnold_default_pct"],
            info["axis_summaries"].get("area", {}).get("max_abs_ratio_change_vs_reference_pct", 0.0),
            info["axis_summaries"].get("distance", {}).get("max_abs_ratio_change_vs_reference_pct", 0.0),
            info["axis_summaries"].get("incidence_angle", {}).get("max_abs_ratio_change_vs_reference_pct", 0.0),
        ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
