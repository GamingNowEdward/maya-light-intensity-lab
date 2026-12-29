#!/usr/bin/env python
"""Generate supplementary RenderMan case files for size-aligned closure runs.

All measured constants and source exposures are read from the shared curated
data files; conversion parameters come from ``light_lab.model`` so the same
formal mapping used by the CLI and curators generates these cases.  RenderMan
transform scale is written as ``xy = 2 x source``, ``z`` unchanged, with both
reference and physical area metadata.  Output files are intended for ignored
run directories while executing explicit RenderMan experiments.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import model  # noqa: E402
from light_lab.curated_store import read_json, write_json  # noqa: E402


def _load_json(path):
    return read_json(path)


def real_size_cases(kind):
    """Return size-aligned real-size RenderMan cases for one target token."""
    source = _load_json(os.path.join(ROOT, "data", "real_size_validation.json"))
    token = "renderman" if kind == "default" else "renderman_normalized"
    cases = []
    for shape in source["shapes"]:
        label = shape["shape_label"]
        w = float(shape["width_cm"])
        h = float(shape["height_cm"])
        ref_area = w * h
        arnold = shape["renderers"]["arnold"]
        source_i = float(arnold["intensity"])
        source_e = float(arnold["exposure"])
        params = model.convert(
            "arnold", source_i, source_e, token, mode="exposure", area_cm2=ref_area)
        # Round-trip check against the shared formal mapping.
        source_s = source_i * (2.0 ** source_e)
        target_s = model.to_arnold_equivalent(
            token, params["intensity"], params["exposure"], area_cm2=ref_area)
        if abs(target_s / source_s - 1.0) > 1e-12:
            raise RuntimeError("conversion round-trip mismatch for %s/%s" % (kind, label))
        cases.append({
            "id": "real_size_size_aligned_%s_%s" % (kind, label),
            "renderer": "renderman",
            "role": "real_size_size_aligned_%s" % kind,
            "mode": kind,
            "shape_label": label,
            "intensity": float(params["intensity"]),
            "exposure": float(params["exposure"]),
            "scale_x": 2.0 * w,
            "scale_y": 2.0 * h,
            "scale_z": 1.0,
            "reference_width_cm": w,
            "reference_height_cm": h,
            "reference_area_cm2": ref_area,
            "physical_width_cm": 2.0 * w,
            "physical_height_cm": 2.0 * h,
            "physical_area_cm2": 4.0 * ref_area,
            "light_width_cm": 2.0 * w,
            "light_height_cm": 2.0 * h,
            "light_area_cm2": 4.0 * ref_area,
            "source_arnold_intensity": source_i,
            "source_arnold_exposure": source_e,
            "conversion_token": token,
            "conversion_area_parameter": "reference_area_cm2",
        })
    return cases


def geometry_cases(kind):
    """Return corrected size-aligned geometry-sweep cases for one target token."""
    geometry = _load_json(os.path.join(ROOT, "data", "area_geometry.json"))
    base_cases = geometry["renderers"]["renderman"]["cases"]["normalized"]
    token = "renderman" if kind == "default" else "renderman_normalized"
    s_ref = float(geometry["scene"]["S_ref"])
    source = model.params_for_arnold_equivalent("arnold", s_ref, mode="exposure")
    source_i = float(source["intensity"])
    source_e = float(source["exposure"])
    cases = []
    for base in base_cases:
        side = float(base["light_width_cm"])
        height = float(base.get("light_height_cm", side))
        ref_area = side * height
        params = model.convert(
            "arnold", source_i, source_e, token, mode="exposure", area_cm2=ref_area)
        source_s = source_i * (2.0 ** source_e)
        target_s = model.to_arnold_equivalent(
            token, params["intensity"], params["exposure"], area_cm2=ref_area)
        if abs(target_s / source_s - 1.0) > 1e-12:
            raise RuntimeError("conversion round-trip mismatch for geometry %s/%s" % (
                kind, base["condition_label"]))
        cases.append({
            "id": "geom_size_aligned_%s_%s_%s" % (
                kind, base.get("geometry_axis"), base["condition_label"]),
            "renderer": "renderman",
            "role": "geometry_size_aligned_%s" % kind,
            "mode": kind,
            "geometry_axis": base.get("geometry_axis"),
            "condition_label": base["condition_label"],
            "intensity": float(params["intensity"]),
            "exposure": float(params["exposure"]),
            "scale_x": 2.0 * side,
            "scale_y": 2.0 * height,
            "scale_z": 1.0,
            "reference_width_cm": side,
            "reference_height_cm": height,
            "reference_area_cm2": ref_area,
            "physical_width_cm": 2.0 * side,
            "physical_height_cm": 2.0 * height,
            "physical_area_cm2": 4.0 * ref_area,
            "light_width_cm": 2.0 * side,
            "light_height_cm": 2.0 * height,
            "light_area_cm2": 4.0 * ref_area,
            "distance_cm": float(base["distance_cm"]),
            "incidence_angle_deg": float(base["incidence_angle_deg"]),
            "light_position": [float(v) for v in base["light_position"]],
            "light_target": [float(v) for v in base["light_target"]],
            "source_arnold_intensity": source_i,
            "source_arnold_exposure": source_e,
            "source_arnold_equivalent": s_ref,
            "conversion_token": token,
            "conversion_area_parameter": "reference_area_cm2",
        })
    return cases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    out_dir = os.path.abspath(args.out_dir)
    groups = {
        "real_size_size_aligned_default.json": real_size_cases("default"),
        "real_size_size_aligned_normalized_formal.json": real_size_cases("normalized"),
        "geometry_size_aligned_default.json": geometry_cases("default"),
        "geometry_size_aligned_normalized_formal.json": geometry_cases("normalized"),
    }
    for name, cases in groups.items():
        write_json(os.path.join(out_dir, name), cases)
        print("WROTE %s (%d cases)" % (os.path.join(out_dir, name), len(cases)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
