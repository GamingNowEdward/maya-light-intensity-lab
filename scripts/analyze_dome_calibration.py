#!/usr/bin/env python
"""Analyze dome calibration and orientation runs into curated data.

Inputs are the isolated runs produced by scripts/run_dome_experiment.py. The
analysis is pure Python (stdlib + light_lab modules), never imports Maya.
Outputs are plain JSON/CSV under data/.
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
from light_lab.pfm import read_pfm  # noqa: E402

SCHEMA = "maya_light_lab_dome_calibration_v2"
ILLUMINATION_RUN_ID = "dome_illumination"
ORIENTATION_RUN_ID = "dome_orientation"
PROBE_RUN_ID_SUFFIX = {"em1": "neg1", "e1": "pos1"}


def exposure_probe_run_id(mode, label):
    return "dome_exposure_probe_%s_%s" % (mode, PROBE_RUN_ID_SUFFIX[label])


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def rel_pct(actual, reference):
    if reference == 0:
        return None
    return 100.0 * (actual - reference) / reference


def mode_label(record):
    renderer = record["renderer"]
    if renderer == "vray":
        return "default"
    return "normalize=true" if record.get("normalize") else "normalize=false"


def fit_material(records):
    """Fit response per record channel and luma for one renderer/mode/material."""
    color = records[0].get("color") or [1.0, 1.0, 1.0]
    material = records[0]["material"]
    renderer = records[0]["renderer"]
    exposure_applies = not (renderer == "redshift" and material == "hdri")
    js = []
    for r in records:
        if "exposure_applies" in r:
            exposure_applies = bool(r["exposure_applies"])
        else:
            # Legacy raw files predate exposure_applies; the primary run used
            # the Shader map source, which ignores exposure0 for HDRI.
            exposure_applies = not (renderer == "redshift" and material == "hdri")
        if renderer == "vray" or not exposure_applies:
            js.append(float(r["intensity"]))
        else:
            js.append(float(r["intensity"]) * (2.0 ** float(r.get("exposure", 0.0))))
    ys = [float(r["stats"]["full"]["mean_luma"]) for r in records]
    denom = sum(j * j for j in js)
    h_luma = sum(j * y for j, y in zip(js, ys)) / denom
    rel_luma = [(y - h_luma * j) / y for j, y in zip(js, ys)]
    per_channel = {}
    for index, channel in enumerate(("r", "g", "b")):
        vals = []
        for record in records:
            value = float(record["stats"]["full"]["mean_rgb"][index])
            if material == "color":
                value /= float(color[index])
            vals.append(value)
        h = sum(j * v for j, v in zip(js, vals)) / denom
        rel = [(v - h * j) / v if v else 0.0 for j, v in zip(js, vals)]
        per_channel[channel] = {
            "h": h,
            "max_abs_rel_error": max(abs(x) for x in rel),
            "mean_abs_rel_error": sum(abs(x) for x in rel) / len(rel),
        }
    free = analysis.fit_free_law(records) if len(records) >= 3 else None
    return {
        "sample_count": len(records),
        "exposure_applies": exposure_applies,
        "native_effective": js,
        "mean_luma": ys,
        "h_luma": h_luma,
        "max_abs_rel_error": max(abs(x) for x in rel_luma),
        "mean_abs_rel_error": sum(abs(x) for x in rel_luma) / len(rel_luma),
        "channels": per_channel,
        "free_law": free,
    }


def analyze_illumination(run_dir):
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    groups = {}
    rows = []
    for record in raw["measurements"]:
        key = (record["material"], record["renderer"], mode_label(record))
        groups.setdefault(key, []).append(record)
        rows.append(record)
    fits = {}
    for key in sorted(groups):
        material, renderer, mode = key
        fits.setdefault(material, {}).setdefault(renderer, {})[mode] = fit_material(groups[key])
    ratios = {}
    for material, renderers in fits.items():
        reference = renderers["arnold"]["normalize=true"]["h_luma"]
        ratios[material] = {}
        for renderer, modes in renderers.items():
            ratios[material][renderer] = {}
            for mode, fit in modes.items():
                ratios[material][renderer][mode] = {
                    "relative_to_arnold_default": fit["h_luma"] / reference,
                    "relative_deviation_pct": rel_pct(fit["h_luma"], reference),
                    "channel_h_relative_to_arnold_default": {
                        ch: fit["channels"][ch]["h"] / renderers["arnold"]["normalize=true"]["channels"][ch]["h"]
                        for ch in ("r", "g", "b")
                    },
                }
    # Cross-renderer max deviation per renderer/mode across available materials.
    summary = {}
    for renderer in ("arnold", "redshift", "vray"):
        modes = set()
        for material in ratios:
            if renderer in ratios[material]:
                modes.update(ratios[material][renderer])
        summary[renderer] = {}
        for mode in sorted(modes):
            values = [ratios[m][renderer][mode]["relative_to_arnold_default"]
                      for m in ratios if renderer in ratios[m] and mode in ratios[m][renderer]]
            summary[renderer][mode] = {
                "materials": sorted(m for m in ratios if renderer in ratios[m] and mode in ratios[m][renderer]),
                "mean_relative_to_arnold_default": sum(values) / len(values),
                "min_relative_to_arnold_default": min(values),
                "max_relative_to_arnold_default": max(values),
                "max_abs_deviation_from_arnold_pct": max(abs(v - 1.0) for v in values) * 100.0,
            }
    return {
        "run_id": ILLUMINATION_RUN_ID,
        "schema": raw.get("schema"),
        "case_count": raw.get("case_count"),
        "hdr_asset": raw.get("hdr_asset"),
        "hdr_color_space": raw.get("hdr_color_space"),
        "fits": fits,
        "ratios": ratios,
        "summary": summary,
    }, rows


def _luma_list(rgb):
    return [0.2126 * rgb[i] + 0.7152 * rgb[i + 1] + 0.0722 * rgb[i + 2]
            for i in range(0, len(rgb), 3)]


def _compare_rgb(a, b):
    channels = len(a)
    if channels != len(b):
        raise ValueError("pixel count mismatch")
    mean_abs = sum(abs(x - y) for x, y in zip(a, b)) / channels
    max_abs = max(abs(x - y) for x, y in zip(a, b))
    l1_rel = sum(abs(x - y) for x, y in zip(a, b)) / max(sum(abs(y) for y in b), 1e-30)
    la, lb = _luma_list(a), _luma_list(b)
    pixels = len(la)
    if pixels == 0:
        raise ValueError("empty image")
    ma, mb = sum(la) / pixels, sum(lb) / pixels
    cov = sum((x - ma) * (y - mb) for x, y in zip(la, lb))
    va = sum((x - ma) ** 2 for x in la)
    vb = sum((y - mb) ** 2 for y in lb)
    pearson = cov / math.sqrt(va * vb) if va > 0 and vb > 0 else None
    log_pearson = None
    if va > 0 and vb > 0:
        lla = [math.log(max(x, 1e-6)) for x in la]
        llb = [math.log(max(y, 1e-6)) for y in lb]
        m1, m2 = sum(lla) / pixels, sum(llb) / pixels
        c = sum((x - m1) * (y - m2) for x, y in zip(lla, llb))
        v1 = sum((x - m1) ** 2 for x in lla)
        v2 = sum((y - m2) ** 2 for y in llb)
        log_pearson = c / math.sqrt(v1 * v2) if v1 > 0 and v2 > 0 else None
    return {
        "pixel_count": pixels,
        "mean_abs_diff": mean_abs,
        "max_abs_diff": max_abs,
        "l1_relative_to_reference": l1_rel,
        "luma_pearson": pearson,
        "log_luma_pearson": log_pearson,
    }


def analyze_orientation(run_dir):
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    manifest = read_json(os.path.join(run_dir, "json", "render_manifest.json"))
    records = raw["measurements"]
    by_key = {(r["renderer"], float(r["yaw_world_degrees"])): r for r in records}
    images = {}
    for r in records:
        pfm = r.get("pfm_path")
        if not pfm or not os.path.isfile(pfm):
            rel = os.path.relpath(r["exr_relpath"], ".").replace("\\", "/")
            # pfm path mirrors run_dir/pfm/<renderer>_orientation/<case>.pfm
            candidate = os.path.join(run_dir, "pfm", "%s_orientation" % r["renderer"],
                                     "%s.pfm" % r["case_id"])
            pfm = candidate
        w, h, rgb = read_pfm(pfm)
        images[(r["renderer"], float(r["yaw_world_degrees"]))] = list(rgb)
    resolutions = {(r["renderer"]): tuple(manifest["groups"][
        "%s_orientation" % r["renderer"]]["resolution"]) for r in records}
    yaw_set = sorted({float(r["yaw_world_degrees"]) for r in records})
    comparisons = {}
    for yaw in yaw_set:
        ref = images[("vray", yaw)]
        comparisons["yaw_%g" % yaw] = {}
        for renderer in ("arnold", "redshift", "vray"):
            if (renderer, yaw) in images:
                comparisons["yaw_%g" % yaw][renderer] = _compare_rgb(images[(renderer, yaw)], ref)
    rotations = {}
    for renderer in ("arnold", "redshift", "vray"):
        if (renderer, yaw_set[0]) in images and (renderer, yaw_set[-1]) in images:
            rotations[renderer] = _compare_rgb(images[(renderer, yaw_set[-1])],
                                               images[(renderer, yaw_set[0])])
    return {
        "run_id": ORIENTATION_RUN_ID,
        "case_count": raw.get("case_count"),
        "hdr_asset": raw.get("hdr_asset"),
        "hdr_color_space": raw.get("hdr_color_space"),
        "resolutions": {k: list(v) for k, v in resolutions.items()},
        "yaws_world_degrees": yaw_set,
        "against_vray_reference": comparisons,
        "rotation_change_last_vs_first": rotations,
        "keyframe_yaw_readbacks": {
            "%s_yaw%g" % (r["renderer"], float(r["yaw_world_degrees"])): (
                r.get("keyframe_readback") or {}).get("readback", {}).get("rotateY")
            for r in records
        },
    }


def write_measurements_csv(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fields = ["case_id", "renderer", "group", "scene_kind", "role", "material",
              "normalize", "color", "intensity", "exposure", "native_effective",
              "yaw_world_degrees", "mean_luma", "mean_r", "mean_g", "mean_b",
              "min_rgb", "max_rgb", "exr_relpath", "exr_sha256"]
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for r in rows:
            full = r["stats"]["full"]
            writer.writerow({
                "case_id": r["case_id"],
                "renderer": r["renderer"],
                "group": r.get("group"),
                "scene_kind": r.get("scene_kind"),
                "role": r.get("role"),
                "material": r.get("material"),
                "normalize": r.get("normalize"),
                "color": r.get("color"),
                "intensity": r["intensity"],
                "exposure": r["exposure"],
                "native_effective": r["native_effective"],
                "yaw_world_degrees": r.get("yaw_world_degrees"),
                "mean_luma": full["mean_luma"],
                "mean_r": full["mean_rgb"][0],
                "mean_g": full["mean_rgb"][1],
                "mean_b": full["mean_rgb"][2],
                "min_rgb": full["min_rgb"],
                "max_rgb": full["max_rgb"],
                "exr_relpath": r["exr_relpath"],
                "exr_sha256": r["exr_sha256"],
            })


def analyze_redshift_exposure_probe(probe_root):
    if not probe_root or not os.path.isdir(probe_root):
        return None
    out = {}
    for mode in ("shader", "texture"):
        runs = {}
        for label, exposure in (("em1", -1.0), ("e1", 1.0)):
            run_dir = os.path.join(probe_root, "run_%s_%s" % (mode, label))
            raw_path = os.path.join(run_dir, "json", "measurements_raw.json")
            if not os.path.isfile(raw_path):
                continue
            raw = read_json(raw_path)
            rec = raw["measurements"][0]
            runs[str(exposure)] = {
                "case_id": rec["case_id"],
                "exposure": exposure,
                "intensity": rec["intensity"],
                "mean_luma": rec["stats"]["full"]["mean_luma"],
                "exposure0_readback": (
                    rec.get("keyframe_readback") or {}).get("readback", {}).get("exposure0"),
                "exposure_applies": rec.get("exposure_applies"),
                "run_id": exposure_probe_run_id(mode, label),
                "exr_relpath": rec["exr_relpath"],
                "exr_sha256": rec["exr_sha256"],
            }
        if len(runs) == 2:
            luma_neg = runs["-1.0"]["mean_luma"]
            luma_pos = runs["1.0"]["mean_luma"]
            ratio = luma_pos / luma_neg
            out[mode] = {
                "runs": runs,
                "ratio_pos_over_neg": ratio,
                "resolved_exposure_applies": bool(abs(ratio - 4.0) < 0.05),
                "shader_ignores_exposure0": bool(abs(ratio - 1.0) < 0.05),
                "note": (
                    "RedshiftDomeLight mapSource=Shader ignores exposure0; "
                    "mapSource=Texture applies exposure0 (measured at intensity=1)."
                ),
            }
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--illumination-run", required=True)
    parser.add_argument("--orientation-run", required=True)
    parser.add_argument("--redshift-exposure-probe", default=None,
                        help="optional Redshift exposure-probe run root")
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    illumination, rows = analyze_illumination(args.illumination_run)
    orientation = analyze_orientation(args.orientation_run)
    redshift_probe = analyze_redshift_exposure_probe(args.redshift_exposure_probe)
    scope_asset = dict(illumination.get("hdr_asset") or {})
    for key, value in (orientation.get("hdr_asset") or {}).items():
        scope_asset.setdefault(key, value)
    output_payload = {
        "schema": SCHEMA,
        "scope": {
            "luminance_proxy": "full-frame mean of Rec.709-weighted raw linear EXR RGB (not ACEScg physical luminance)",
            "illumination_scene": "lab gray diffuse card (albedo 0.5), orthographic camera, direct dome lighting, GI off",
            "orientation_scene": "perspective camera inside the dome, rendered HDRI background only",
            "hdr_color_space": illumination.get("hdr_color_space"),
            "hdr_asset": scope_asset,
        },
        "illumination": illumination,
        "orientation": orientation,
        "redshift_exposure_mode_probe": redshift_probe,
    }
    dome_path = os.path.join(args.out_dir, "dome_calibration.json")
    existing_dome = read_json_or_none(dome_path)
    if isinstance(existing_dome, dict) and "renderers" in existing_dome:
        output_payload["renderers"] = existing_dome["renderers"]
    write_json(dome_path, output_payload)
    write_measurements_csv(os.path.join(args.out_dir, "dome_measurements.csv"), rows)
    print("wrote %s/dome_calibration.json and dome_measurements.csv" % args.out_dir)


if __name__ == "__main__":
    sys.exit(main())
