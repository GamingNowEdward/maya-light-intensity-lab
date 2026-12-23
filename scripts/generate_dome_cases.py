#!/usr/bin/env python
"""Generate deterministic P1 dome case lists.

Writes the case JSON files consumed by scripts/run_dome_experiment.py. The
cases cover white and colored constant domes plus an HDRI, varying intensity
and exposure (for Arnold and Redshift) as well as both normalize modes where
the node exposes one. Orientation cases rotate the same HDRI about world +Y.
"""

from __future__ import annotations

import argparse
import json
import os

COLOR = [0.8, 0.35, 0.15]
RENDERERS = ("arnold", "redshift", "vray")


def illumination_cases():
    cases = []
    for material in ("white", "color", "hdri"):
        color = [1.0, 1.0, 1.0] if material != "color" else COLOR
        for renderer in RENDERERS:
            modes = (True, False) if renderer in ("arnold", "redshift") else (None,)
            for normalize in modes:
                suffix = "default" if normalize is None else ("normT" if normalize else "normF")
                if renderer == "vray":
                    points = [(0.5, 0.0), (1.0, 0.0), (2.0, 0.0), (4.0, 0.0)]
                else:
                    points = [(1.0, -1.0), (1.0, 1.0), (0.5, 0.0), (2.0, 0.0)]
                for intensity, exposure in points:
                    case = {
                        "id": "ill_%s_%s_%s_i%g_e%g" % (
                            material, renderer, suffix, intensity, exposure),
                        "renderer": renderer,
                        "role": "dome_calibration",
                        "scene_kind": "illumination",
                        "material": material,
                        "color": color,
                        "intensity": float(intensity),
                        "exposure": float(exposure),
                        "yaw_world_degrees": 0.0,
                    }
                    if normalize is not None:
                        case["normalize"] = bool(normalize)
                    cases.append(case)
    return cases


def orientation_cases():
    cases = []
    for renderer in RENDERERS:
        for yaw in (0.0, 30.0):
            cases.append({
                "id": "ori_%s_yaw%g" % (renderer, yaw),
                "renderer": renderer,
                "role": "dome_orientation",
                "scene_kind": "orientation",
                "material": "hdri",
                "color": [1.0, 1.0, 1.0],
                "intensity": 1.0,
                "exposure": 0.0,
                "yaw_world_degrees": float(yaw),
            })
    return cases


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
    args = parser.parse_args()
    illumination = illumination_cases()
    orientation = orientation_cases()
    write_json(os.path.join(args.out_dir, "dome_illumination_cases.json"), illumination)
    write_json(os.path.join(args.out_dir, "dome_orientation_cases.json"), orientation)
    print("wrote %d illumination cases and %d orientation cases" % (
        len(illumination), len(orientation)))


if __name__ == "__main__":
    main()
