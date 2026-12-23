#!/usr/bin/env python
"""Generate case JSON files for the P1 area geometry-applicability sweep.

The synthetic geometry scene is a 40x40 cm gray diffuse card with a 3 cm
orthographic view. Each mode keeps one common predicted brightness S_ref=48
at the reference condition (2x2 cm light, 8 cm distance, 0 degree incidence)
and adjusts native parameters by the calibrated area model when the area
changes. Distance and incidence sweeps keep the light area fixed.
"""

from __future__ import annotations

import argparse
import json
import math
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S_REF = 48.0
REFERENCE_DISTANCE = 8.0
REFERENCE_SIDE = 2.0

MODES = {
    "arnold_norm_true": {
        "renderer": "arnold", "k": 1.0, "power": 0,
    },
    "arnold_norm_false": {
        "renderer": "arnold", "k": 4.0, "power": 1,
    },
    "redshift_default": {
        "renderer": "redshift", "k": 4.000374316520818, "power": 1,
    },
    "redshift_norm_true": {
        "renderer": "redshift", "k": 1.000093578058513, "power": 0,
    },
    "vray_units0": {
        "renderer": "vray", "k": 4.0069097111599605, "power": 1,
    },
    "vray_units1": {
        "renderer": "vray", "k": 6.377634195707588, "power": 0,
    },
    "vray_units2": {
        "renderer": "vray", "k": 0.008014286109283243, "power": 1,
    },
    "vray_units3": {
        "renderer": "vray", "k": 4355.871291817964, "power": 0,
    },
    "vray_units4": {
        "renderer": "vray", "k": 5.473848845179782, "power": 1,
    },
}


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def native_params(mode, area_cm2):
    j = S_REF / (float(mode["k"]) * (float(area_cm2) ** float(mode["power"])))
    if mode["renderer"] == "vray":
        return j, 0.0
    return 1.0, math.log2(j)


def geometry_conditions():
    conditions = [{
        "axis": "reference", "label": "ref_side2_d8_a0",
        "side": REFERENCE_SIDE, "distance": REFERENCE_DISTANCE, "angle": 0.0,
        "position": [0.0, 0.0, REFERENCE_DISTANCE],
    }]
    for distance in (4.0, 16.0):
        conditions.append({
            "axis": "distance", "label": "side2_d%g_a0" % distance,
            "side": REFERENCE_SIDE, "distance": distance, "angle": 0.0,
            "position": [0.0, 0.0, distance],
        })
    for side in (1.0, 4.0):
        conditions.append({
            "axis": "area", "label": "side%g_d8_a0" % side,
            "side": side, "distance": REFERENCE_DISTANCE, "angle": 0.0,
            "position": [0.0, 0.0, REFERENCE_DISTANCE],
        })
    for angle in (30.0, 60.0, 75.0):
        rad = math.radians(angle)
        conditions.append({
            "axis": "incidence_angle", "label": "side2_d8_a%g" % angle,
            "side": REFERENCE_SIDE, "distance": REFERENCE_DISTANCE, "angle": angle,
            "position": [
                REFERENCE_DISTANCE * math.sin(rad),
                0.0,
                REFERENCE_DISTANCE * math.cos(rad),
            ],
        })
    return conditions


def cases_for_mode(key, mode):
    cases = []
    for condition in geometry_conditions():
        side = condition["side"]
        area = side * side
        intensity, exposure = native_params(mode, area)
        cases.append({
            "id": "geom_%s_%s_%s" % (key, condition["axis"], condition["label"]),
            "renderer": mode["renderer"],
            "role": "geometry",
            "geometry_axis": condition["axis"],
            "condition_label": condition["label"],
            "intensity": float(intensity),
            "exposure": float(exposure),
            "scale_x": float(side),
            "scale_y": float(side),
            "scale_z": 1.0,
            "light_width_cm": float(side),
            "light_height_cm": float(side),
            "light_area_cm2": float(area),
            "distance_cm": float(condition["distance"]),
            "incidence_angle_deg": float(condition["angle"]),
            "light_position": [float(v) for v in condition["position"]],
            "light_target": [0.0, 0.0, 0.0],
        })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "outputs", "p1_geometry", "cases"))
    args = parser.parse_args()
    out_dir = os.path.abspath(args.out_dir)
    for key, mode in MODES.items():
        write_json(os.path.join(out_dir, "geometry_%s.json" % key),
                   cases_for_mode(key, mode))
    print("wrote %d geometry sweep files to %s" % (len(MODES), out_dir))


if __name__ == "__main__":
    main()
