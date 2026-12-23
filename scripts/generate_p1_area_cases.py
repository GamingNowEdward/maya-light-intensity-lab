#!/usr/bin/env python
"""Generate case JSON files for the P1 area-mode follow-up runs.

Covers:
  - Arnold normalize=false (lab calibration grid + size probes, real_cm shapes)
  - V-Ray units=1..4 (lab calibration grid + size probes, real_cm shapes)

The generated files are consumed by scripts/run_experiment.py --phase custom.
Fixed native parameters for real_cm are chosen so that the calibrated common
brightness predicts the same target at 5x5 cm under each mode.
"""

from __future__ import annotations

import argparse
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REAL_SHAPES = (
    ("sq2p5", 2.5, 2.5),
    ("sq5", 5.0, 5.0),
    ("sq10", 10.0, 10.0),
    ("sq20", 20.0, 20.0),
    ("rect10x2p5", 10.0, 2.5),
    ("rect2p5x10", 2.5, 10.0),
    ("rect20x5", 20.0, 5.0),
    ("rect5x20", 5.0, 20.0),
)

VRAY_LAB_INTENSITIES = {
    1: (1.0, 3.0, 10.0, 30.0),
    2: (1000.0, 3000.0, 10000.0, 30000.0),
    3: (0.01, 0.03, 0.1, 0.3),
    4: (1.0, 3.0, 10.0, 30.0),
}
VRAY_SIZE_PROBE_INTENSITY = {1: 3.0, 2: 3000.0, 3: 0.03, 4: 3.0}
# Chosen so the calibrated common brightness S_ref=200 at 5x5 cm predicts
# the same target under each mode (u1/u3 are area-normalized p=0, u2/u4 p=1).
VRAY_REAL_PARAMS = {
    1: (31.373, 0.0),
    2: (998.3, 0.0),
    3: (0.04593, 0.0),
    4: (1.4614, 0.0),
}
ARNOLD_UNNORM_LAB_GRID = ((8.0, -2.0), (8.0, 0.0), (8.0, 2.0),
                          (32.0, -2.0), (32.0, 0.0), (32.0, 2.0),
                          (128.0, -2.0), (128.0, 0.0), (128.0, 2.0))
ARNOLD_UNNORM_REAL_PARAMS = (1.0, 1.0)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def lab_case(renderer, role, cid, intensity, exposure, **extra):
    case = {
        "id": cid, "renderer": renderer, "role": role,
        "intensity": float(intensity), "exposure": float(exposure),
        "light_scale": 1.0,
    }
    case.update(extra)
    return case


def real_cases(renderer, intensity, exposure):
    cases = []
    for label, width, height in REAL_SHAPES:
        cases.append({
            "id": "real_%s_%s" % (renderer, label),
            "renderer": renderer,
            "role": "real_size",
            "shape_label": label,
            "intensity": float(intensity),
            "exposure": float(exposure),
            "scale_x": float(width),
            "scale_y": float(height),
            "scale_z": 1.0,
            "light_width_cm": float(width),
            "light_height_cm": float(height),
            "light_area_cm2": float(width * height),
        })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "outputs", "p1_area_modes", "cases"))
    args = parser.parse_args()
    out_dir = os.path.abspath(args.out_dir)

    arnold_lab = []
    for intensity, exposure in ARNOLD_UNNORM_LAB_GRID:
        arnold_lab.append(lab_case(
            "arnold", "calibration",
            "cal_arnold_unnorm_i%03d_e%+03d" % (int(intensity), int(exposure)),
            intensity, exposure))
    for scale in (0.5, 2.0):
        arnold_lab.append(lab_case(
            "arnold", "size_probe", "size_arnold_unnorm_s%.2f" % scale,
            32.0, 0.0, light_scale=scale))
    write_json(os.path.join(out_dir, "arnold_unnorm_lab.json"), arnold_lab)
    write_json(os.path.join(out_dir, "arnold_unnorm_real.json"),
               real_cases("arnold", *ARNOLD_UNNORM_REAL_PARAMS))

    for units in (1, 2, 3, 4):
        vray_lab = []
        for intensity in VRAY_LAB_INTENSITIES[units]:
            vray_lab.append(lab_case(
                "vray", "calibration",
                "cal_vray_u%d_i%g" % (units, intensity), intensity, 0.0))
        probe_i = VRAY_SIZE_PROBE_INTENSITY[units]
        for scale in (0.5, 2.0):
            vray_lab.append(lab_case(
                "vray", "size_probe", "size_vray_u%d_s%.2f" % (units, scale),
                probe_i, 0.0, light_scale=scale))
        write_json(os.path.join(out_dir, "vray_u%d_lab.json" % units), vray_lab)
        write_json(os.path.join(out_dir, "vray_u%d_real.json" % units),
                   real_cases("vray", *VRAY_REAL_PARAMS[units]))
    print("wrote P1 area-mode cases to %s" % out_dir)


if __name__ == "__main__":
    main()
