#!/usr/bin/env python
"""Build curated data/ artifacts from headless experiment run directories.

Primary runs use fresh-node defaults: Arnold normalize=True, Redshift
normalize=False (RedshiftPhysicalLight default), V-Ray units=0.

Usage:
  python scripts/build_curated_data.py \
      --calibration-run <calibration-run-dir> \
      --validation-run <validation-run-dir> \
      --redshift-normalized-run <redshift-normalized-run-dir> \
      --out-dir data
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.analysis import (  # noqa: E402
    calibration_report, fit_free_law, fit_through_origin, native_effective,
)
from light_lab.cases import calibration_cases, calibration_redshift_normalized_cases  # noqa: E402
from light_lab.curated_store import (  # noqa: E402
    merge_case_list, read_json_or_none,
)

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


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_run(run_dir):
    run_dir = os.path.abspath(run_dir)
    measurements = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    manifest = read_json(os.path.join(run_dir, "json", "render_manifest.json"))
    cases = read_json(os.path.join(run_dir, "cases.json"))
    builds = {}
    for renderer in RENDERERS:
        path = os.path.join(run_dir, "json", "build_report_%s.json" % renderer)
        if os.path.isfile(path) and renderer in manifest.get("renderers", {}):
            builds[renderer] = read_json(path)
    return {
        "run_dir": run_dir,
        "measurements": measurements,
        "manifest": manifest,
        "cases": cases,
        "builds": builds,
    }


def constants_from_report(report):
    c = report["constants"]
    return {
        "g_arnold": c["g_arnold"],
        "g_redshift": c["g_redshift"],
        "g_vray": c["g_vray"],
        "arnold_per_redshift": c["arnold_per_redshift"],
        "arnold_per_vray": c["arnold_per_vray"],
        "redshift_per_vray": c["redshift_per_vray"],
        "redshift_per_arnold": c["redshift_per_arnold"],
        "vray_per_arnold": c["vray_per_arnold"],
        "vray_per_redshift": c["vray_per_redshift"],
    }


def arnold_equivalent_of(renderer, intensity, exposure, constants):
    j = native_effective({"renderer": renderer, "intensity": intensity, "exposure": exposure})
    if renderer == "arnold":
        return j
    if renderer == "redshift":
        return constants["arnold_per_redshift"] * j
    return constants["arnold_per_vray"] * j


def measurement_rows(phase, records, constants, case_meta=None):
    rows = []
    for rec in records:
        stats = rec["stats"]
        full = stats["full"]
        case_meta = case_meta or {}
        meta = case_meta.get(rec["case_id"], {})
        expected_s = meta.get("arnold_equivalent")
        if expected_s is None:
            expected_s = arnold_equivalent_of(rec["renderer"], rec["intensity"], rec["exposure"], constants)
        rows.append({
            "phase": phase,
            "role": rec.get("role", ""),
            "group": meta.get("group", ""),
            "split_mode": meta.get("split_mode", ""),
            "renderer": rec["renderer"],
            "case_id": rec["case_id"],
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "light_scale": rec.get("light_scale", 1.0),
            "native_effective": rec["native_effective"],
            "arnold_equivalent": expected_s,
            "width": stats["width"],
            "height": stats["height"],
            "mean_r": full["mean_rgb"][0],
            "mean_g": full["mean_rgb"][1],
            "mean_b": full["mean_rgb"][2],
            "mean_luma": full["mean_luma"],
            "center_mean_luma": stats["center"]["mean_luma"],
            "min_rgb": full["min_rgb"],
            "max_rgb": full["max_rgb"],
            "patch_cell_mean_luma": stats["patch_grid"]["cell_mean_luma"],
            "patch_cell_rel_std": stats["patch_grid"]["cell_rel_std"],
            "exr_relpath": rec["exr_relpath"],
            "exr_sha256": rec["exr_sha256"],
        })
    return rows


MEASUREMENT_FIELDS = [
    "phase", "role", "group", "split_mode", "renderer", "case_id", "intensity", "exposure",
    "light_scale", "native_effective", "arnold_equivalent", "width", "height",
    "mean_r", "mean_g", "mean_b", "mean_luma", "center_mean_luma", "min_rgb", "max_rgb",
    "patch_cell_mean_luma", "patch_cell_rel_std", "exr_relpath", "exr_sha256",
]


def size_probe_summary(records, gs):
    groups = defaultdict(list)
    for rec in records:
        if rec.get("role") == "size_probe":
            groups[rec["renderer"]].append(rec)
    out = {}
    for renderer, recs in groups.items():
        recs = sorted(recs, key=lambda r: float(r.get("light_scale", 1.0)))
        g = gs[renderer]
        items = []
        for rec in recs:
            j = float(rec["native_effective"])
            ratio = float(rec["stats"]["full"]["mean_luma"]) / (g * j)
            items.append({
                "case_id": rec["case_id"],
                "intensity": rec["intensity"],
                "exposure": rec["exposure"],
                "light_scale": rec.get("light_scale", 1.0),
                "native_effective": j,
                "measured_mean_luma": rec["stats"]["full"]["mean_luma"],
                "predicted_unit_scale_mean_luma": g * j,
                "ratio_to_unit_scale_prediction": ratio,
            })
        scales = [item["light_scale"] for item in items]
        ratios = [item["ratio_to_unit_scale_prediction"] for item in items]
        exponent = None
        if len(items) == 2 and scales[0] > 0 and scales[1] > 0 and ratios[0] > 0 and ratios[1] > 0:
            exponent = math.log(ratios[1] / ratios[0]) / math.log(scales[1] / scales[0])
        out[renderer] = {
            "probes": items,
            "ratio_to_unit_scale_prediction": ratios,
            "brightness_scale_exponent": exponent,
        }
    return out


def clean_free(free):
    out = dict(free)
    out.pop("residuals_rel", None)
    return out


def clean_origin(origin):
    out = dict(origin)
    for key in ("residuals_rel", "native_effective", "measured_mean_luma"):
        out.pop(key, None)
    return out


def build_validation(val, constants, g_arnold):
    case_meta = {case["id"]: case for case in val["cases"]}
    rows = []
    groups = defaultdict(list)
    for rec in val["measurements"]["measurements"]:
        meta = case_meta.get(rec["case_id"], {})
        target_s = meta.get("arnold_equivalent")
        if target_s is None:
            target_s = arnold_equivalent_of(rec["renderer"], rec["intensity"], rec["exposure"], constants)
        measured = float(rec["stats"]["full"]["mean_luma"])
        predicted = g_arnold * float(target_s)
        rel_pct = (measured - predicted) / predicted * 100.0
        row = {
            "case_id": rec["case_id"],
            "renderer": rec["renderer"],
            "group": meta.get("group", ""),
            "split_mode": meta.get("split_mode", ""),
            "intensity": rec["intensity"],
            "exposure": rec["exposure"],
            "light_scale": rec.get("light_scale", 1.0),
            "native_effective": rec["native_effective"],
            "target_arnold_equivalent": float(target_s),
            "measured_mean_luma": measured,
            "predicted_mean_luma": predicted,
            "rel_error_pct": rel_pct,
        }
        rows.append(row)
        groups[row["group"]].append(row)
    group_summary = {}
    for group, items in sorted(groups.items()):
        measured = [item["measured_mean_luma"] for item in items]
        rels = [abs(item["rel_error_pct"]) for item in items]
        mean_y = sum(measured) / len(measured)
        spread_pct = (max(measured) - min(measured)) / mean_y * 100.0 if mean_y else None
        canonical = [item for item in items if item["split_mode"] in ("exposure", "intensity_only")]
        canonical_ymn = None
        if canonical:
            cm = [item["measured_mean_luma"] for item in canonical]
            cmean = sum(cm) / len(cm)
            canonical_ymn = {
                "renderers": sorted(item["renderer"] for item in canonical),
                "spread_pct": (max(cm) - min(cm)) / cmean * 100.0 if cmean else None,
                "max_abs_rel_error_pct": max(abs(item["rel_error_pct"]) for item in canonical),
            }
        group_summary[group] = {
            "target_arnold_equivalent": items[0]["target_arnold_equivalent"],
            "case_count": len(items),
            "measured_mean_overall": mean_y,
            "spread_pct_all": spread_pct,
            "max_abs_rel_error_pct": max(rels),
            "mean_abs_rel_error_pct": sum(rels) / len(rels),
            "canonical_cases": canonical_ymn,
        }
    summary = {
        "schema": "maya_light_lab_validation_v1",
        "case_count": len(rows),
        "max_abs_rel_error_pct": max(abs(r["rel_error_pct"]) for r in rows) if rows else None,
        "mean_abs_rel_error_pct": (sum(abs(r["rel_error_pct"]) for r in rows) / len(rows)) if rows else None,
        "groups": group_summary,
    }
    return summary, rows


def build_native_defaults(cal, val=None, rsnorm=None):
    source = val if (val and val.get("builds")) else cal
    out = {"schema": "maya_light_lab_native_defaults_v1", "renderers": {}}
    for renderer in RENDERERS:
        build = source["builds"].get(renderer)
        if not build:
            continue
        fresh = build["light"]["fresh"]
        rs = build["renderer_settings"]
        if "readback" in rs:
            settings_readback = rs["readback"]
        elif "readback_opts" in rs:
            settings_readback = {
                "options": rs.get("readback_opts"),
                "driver": rs.get("readback_driver"),
            }
        else:
            settings_readback = {}
        out["renderers"][renderer] = {
            "plugin": build["environment"]["plugin"],
            "node_type": fresh["node_type"],
            "light_transform": build["light"]["transform"],
            "light_shape": build["light"]["shape"],
            "fresh_defaults": fresh["attributes"],
            "enums": fresh.get("enums", {}),
            "attribute_presence": fresh.get("aliases", {}),
            "experiment_configured": build["light"]["configured"],
            "options": build.get("options"),
            "receiver_material_type": build["receiver"]["material_type"],
            "receiver_material_readback": build["receiver"]["material_readback"],
            "renderer_settings_readback": settings_readback,
        }
    if rsnorm and rsnorm.get("builds"):
        build = rsnorm["builds"].get("redshift")
        if build:
            out.setdefault("variants", {})["redshift_normalize_true"] = {
                "options": build.get("options"),
                "experiment_configured": build["light"]["configured"],
                "keyframes_sample_first": build["keyframes"][0] if build.get("keyframes") else None,
            }
    return out


def build_provenance(cal, val=None, rsnorm=None, realsize=None, lookdev_manifest=None):
    out = {
        "schema": "maya_light_lab_provenance_v2",
        "runs": {},
    }
    named = [("calibration", cal), ("validation", val), ("redshift_normalized_calibration", rsnorm),
             ("real_size_validation", realsize)]
    for name, run in named:
        if not run:
            continue
        manifest = run["manifest"]
        entry = {
            "run_relpath": os.path.relpath(run["run_dir"], ROOT).replace("\\", "/"),
            "phase": manifest.get("phase"),
            "redshift_normalize": manifest.get("redshift_normalize"),
            "resolution": manifest.get("resolution"),
            "scene_profiles": sorted({b.get("scene_profile", "lab") for b in run["builds"].values()}),
            "started_utc": manifest.get("started_utc"),
            "finished_utc": manifest.get("finished_utc"),
            "elapsed_sec": manifest.get("elapsed_sec"),
            "case_count": len(run["cases"]),
            "renderers": {},
            "processes": {},
        }
        for key, proc in manifest.get("processes", {}).items():
            entry["processes"][key] = {
                "returncode": proc.get("returncode"),
                "elapsed_sec": proc.get("elapsed_sec"),
                "watermark_license_hits": proc.get("watermark_license_hits", []),
            }
        for renderer, build in run["builds"].items():
            env = build["environment"]
            scene_path = build["scene_out"]
            entry["renderers"][renderer] = {
                "maya_version": env.get("maya_version"),
                "maya_api_version": env.get("maya_api_version"),
                "plugin": env.get("plugin"),
                "ocio_config": env.get("ocio_config"),
                "color_management": env.get("color_management"),
                "camera_shape": build["camera"]["shape"],
                "resolution": build["resolution"],
                "light_shape": build["light"]["shape"],
                "options": build.get("options"),
                "scene_relpath": os.path.relpath(scene_path, run["run_dir"]).replace("\\", "/"),
                "scene_sha256": sha256_file(scene_path),
                "renderer_settings_missing_optional": build["renderer_settings"].get("missing_optional", []),
                "case_ids": build["case_ids"],
            }
        out["runs"][name] = entry
    if lookdev_manifest:
        out["lookdev_scene_test"] = {
            "run_relpath": lookdev_manifest.get("_run_relpath"),
            "source_scene": lookdev_manifest.get("source_scene"),
            "status": lookdev_manifest.get("status"),
            "elapsed_sec": lookdev_manifest.get("elapsed_sec"),
            "processes": {
                key: {"returncode": proc.get("returncode"), "elapsed_sec": proc.get("elapsed_sec"),
                      "watermark_license_hits": proc.get("watermark_license_hits", [])}
                for key, proc in (lookdev_manifest.get("processes") or {}).items()
            },
        }
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration-run", default=os.path.join(ROOT, "outputs", "calibration_primary"))
    parser.add_argument("--validation-run", default=os.path.join(ROOT, "outputs", "validation_primary"))
    parser.add_argument("--redshift-normalized-run",
                        default=os.path.join(ROOT, "outputs", "calibration_redshift_normalized"))
    parser.add_argument("--real-size-run",
                        default=os.path.join(ROOT, "outputs", "real_size_primary"))
    parser.add_argument("--lookdev-run",
                        default=os.path.join(ROOT, "outputs", "lookdev_scene_test_final"))
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    args = parser.parse_args(argv)
    out_dir = os.path.abspath(args.out_dir)

    def run_ready(path):
        return os.path.isfile(os.path.join(path, "json", "measurements_raw.json"))

    cal = load_run(args.calibration_run)
    val = load_run(args.validation_run) if run_ready(args.validation_run) else None
    rsnorm = load_run(args.redshift_normalized_run) if run_ready(args.redshift_normalized_run) else None
    realsize = load_run(args.real_size_run) if run_ready(args.real_size_run) else None
    lookdev_manifest = None
    lookdev_manifest_path = os.path.join(args.lookdev_run, "json", "manifest.json")
    if os.path.isfile(lookdev_manifest_path):
        lookdev_manifest = read_json(lookdev_manifest_path)
        lookdev_manifest["_run_relpath"] = os.path.relpath(args.lookdev_run, ROOT).replace("\\", "/")

    report = calibration_report(cal["measurements"]["measurements"])
    constants = constants_from_report(report)
    gs = {r: report["per_renderer"][r]["through_origin"]["g"] for r in RENDERERS}

    # 1. calibration_fit.json (primary)
    cal_summary = {"schema": "maya_light_lab_calibration_fit_v2",
                   "mode": "primary: Arnold normalize=True, Redshift normalize=False (fresh default), V-Ray units=0",
                   "constants": constants, "per_renderer": {}}
    for r in RENDERERS:
        cal_summary["per_renderer"][r] = {
            "free_law": clean_free(report["per_renderer"][r]["free_law"]),
            "through_origin": clean_origin(report["per_renderer"][r]["through_origin"]),
        }
    cal_summary["consistency"] = {
        "arnold_per_redshift_times_redshift_per_vray": constants["arnold_per_redshift"] * constants["redshift_per_vray"],
        "arnold_per_vray": constants["arnold_per_vray"],
        "relative_closure_error": abs(constants["arnold_per_redshift"] * constants["redshift_per_vray"] -
                                      constants["arnold_per_vray"]) / constants["arnold_per_vray"],
    }
    cal_fit_path = os.path.join(out_dir, "calibration_fit.json")
    existing_cal_fit = read_json_or_none(cal_fit_path)
    if isinstance(existing_cal_fit, dict):
        preserved = (existing_cal_fit.get("per_renderer") or {}).get("renderman")
        if preserved is not None:
            cal_summary["per_renderer"]["renderman"] = preserved
    write_json(cal_fit_path, cal_summary)

    # 2. secondary normalized Redshift calibration
    variant_section = None
    variant_payload = None
    if rsnorm:
        rs_recs = [r for r in rsnorm["measurements"]["measurements"]
                   if r.get("role") == "calibration" and float(r.get("light_scale", 1.0)) == 1.0
                   and r["renderer"] == "redshift"]
        rs_free = fit_free_law(rs_recs)
        rs_origin = fit_through_origin(rs_recs)
        g_rn = rs_origin["g"]
        g_a = gs["arnold"]
        g_v = gs["vray"]
        vc = {
            "g_redshift_normalized": g_rn,
            "arnold_per_redshift_normalized": g_rn / g_a,
            "redshift_normalized_per_arnold": g_a / g_rn,
            "redshift_normalized_per_vray": g_v / g_rn,
            "vray_per_redshift_normalized": g_rn / g_v,
        }
        rs_size = size_probe_summary(rsnorm["measurements"]["measurements"], {"redshift": g_rn})
        variant_section = {
            "description": "RedshiftPhysicalLight with normalize=True explicitly enabled (not the fresh-node default).",
            "constants": vc,
            "fit_quality": {
                "through_origin_max_abs_rel_error": rs_origin["max_abs_rel_error"],
                "through_origin_rms_rel_error": rs_origin["rms_rel_error"],
                "free_law_intensity_exponent": rs_free["intensity_exponent"],
                "free_law_intensity_exponent_stderr": rs_free["intensity_exponent_stderr"],
                "free_law_rms_ln_residual": rs_free["rms_ln_residual"],
                "free_law_max_abs_rel_residual": rs_free["max_abs_rel_residual"],
                "free_law_exposure_coefficient": rs_free["exposure_coefficient"],
                "free_law_exposure_coefficient_stderr": rs_free["exposure_coefficient_stderr"],
                "free_law_implied_exposure_base": rs_free["implied_exposure_base"],
            },
            "size_probe": rs_size.get("redshift"),
        }
        variant_payload = {
            "schema": "maya_light_lab_redshift_normalized_v1",
            "variants": {"redshift_normalize_true": variant_section},
            "calibration_fit": {"free_law": clean_free(rs_free), "through_origin": clean_origin(rs_origin)},
        }
        write_json(os.path.join(out_dir, "redshift_normalize_true.json"), variant_payload)

    # 3. mapping.json
    mapping = {
        "schema": "maya_light_lab_mapping_v2",
        "scope": {
            "light": "1x1 unit white rectangular area light (same transform in all renderers)",
            "receiver": "4x4 pure diffuse plane, linear albedo 0.5; orthographic camera; direct lighting only",
            "normalization": "Primary: Arnold aiAreaLight.normalize=True; Redshift RedshiftPhysicalLight.normalize=False (fresh-node default, unitsType=0); V-Ray VRayLightRectShape.units=0 (default/image), shapeType=0 (Rectangle). Secondary variant: Redshift normalize=True in variants.redshift_normalize_true. Area-aware calibration files: data/real_size_validation.json + data/real_size_measurements.csv (rectangular lights 6.25-400 cm^2, aspect 1:1/4:1/1:4, 10x10 cm diffuse card at ~34.4 cm).",
            "output": "un-tone-mapped 32-bit float linear EXR; measured as mean scene-linear luminance over the full frame",
            "versions": "Maya 2024 (API 20240200); Arnold 7.4.5.2 / MtoA 5.5.6.2; Redshift 2027.1.0; V-Ray 7 update 4 (7.40.02)",
        },
        "formulas": {
            "native_effective": {
                "arnold": "J_A = intensity * 2**exposure",
                "redshift": "J_R = intensity * 2**exposure  (RedshiftPhysicalLight normalize=False, fresh default)",
                "vray": "J_V = intensity (Maya attribute: intensityMult; no exposure)",
            },
            "common_scale": "S = J_A = arnold_per_redshift * area_cm2 * J_R = arnold_per_vray * area_cm2 * J_V (Redshift normalize=False; area_cm2 = rectangular light area in Maya cm^2 relative to the 1x1 cm reference; area_cm2=1 gives the 1x1 constants)",
            "redshift_normalize_true": "S = J_A = arnold_per_redshift_normalized * J_R when RedshiftPhysicalLight.normalize=True (area-normalized, no area_cm2)",
            "equal_brightness": [
                "intensity_A * 2**exposure_A = arnold_per_redshift * area_cm2 * intensity_R * 2**exposure_R  (Redshift normalize=False)",
                "intensity_A * 2**exposure_A = arnold_per_vray * area_cm2 * intensity_V  (V-Ray units=0)",
                "intensity_R * 2**exposure_R = redshift_per_vray * intensity_V  (Redshift normalize=False, area_cm2 cancels)",
                "when Redshift normalize=True: intensity_A * 2**exposure_A = arnold_per_redshift_normalized * intensity_R * 2**exposure_R",
            ],
            "area_coefficient": "area_cm2 = light_width_cm * light_height_cm for a rectangular light (Maya default unit cm); relative to the 1x1 cm reference light. Validated on 6.25-400 cm^2 rectangles (aspect 1:1, 4:1, 1:4) in data/real_size_validation.json.",
            "maya_attribute_names": {
                "arnold": {"intensity": "intensity", "exposure": "exposure (alias aiExposure)", "node": "aiAreaLight"},
                "redshift": {"intensity": "intensity", "exposure": "exposure", "node": "RedshiftPhysicalLight", "normalize_default": False},
                "vray": {"intensity": "intensityMult (alias intensity)", "node": "VRayLightRectShape"},
            },
            "split_rule": "For Arnold/Redshift, one effective scale maps to two attributes: default intensity=1 and exposure=log2(J_target); alternatively keep target intensity or exposure and solve the other. V-Ray only accepts intensityMult.",
        },
        "constants": constants,
        "variants": {"redshift_normalize_true": variant_section} if variant_section else {},
        "fit_quality": {
            r: {
                "through_origin_max_abs_rel_error": report["per_renderer"][r]["through_origin"]["max_abs_rel_error"],
                "through_origin_rms_rel_error": report["per_renderer"][r]["through_origin"]["rms_rel_error"],
                "free_law_intensity_exponent": report["per_renderer"][r]["free_law"]["intensity_exponent"],
                "free_law_intensity_exponent_stderr": report["per_renderer"][r]["free_law"]["intensity_exponent_stderr"],
                "free_law_rms_ln_residual": report["per_renderer"][r]["free_law"]["rms_ln_residual"],
                "free_law_max_abs_rel_residual": report["per_renderer"][r]["free_law"]["max_abs_rel_residual"],
                **({"free_law_exposure_coefficient": report["per_renderer"][r]["free_law"]["exposure_coefficient"],
                    "free_law_exposure_coefficient_stderr": report["per_renderer"][r]["free_law"]["exposure_coefficient_stderr"],
                    "free_law_implied_exposure_base": report["per_renderer"][r]["free_law"]["implied_exposure_base"]}
                   if "exposure_coefficient" in report["per_renderer"][r]["free_law"] else {}),
            } for r in RENDERERS
        },
    }
    mapping_path = os.path.join(out_dir, "mapping.json")
    existing_mapping = read_json_or_none(mapping_path)
    if isinstance(existing_mapping, dict) and "renderers" in existing_mapping:
        mapping["renderers"] = existing_mapping["renderers"]
    write_json(mapping_path, mapping)

    # 4. size probe (primary)
    size_probe = size_probe_summary(cal["measurements"]["measurements"], gs)
    write_json(os.path.join(out_dir, "size_probe.json"), {
        "schema": "maya_light_lab_size_probe_v1",
        "description": "Primary calibration: measured brightness ratio relative to unit-scale prediction when uniformly scaling the light transform (area scales with scale^2).",
        "renderers": size_probe,
    })

    # 5. cases (curated copies); preserve renderer namespaces not managed here
    merge_case_list(
        os.path.join(out_dir, "calibration_cases.json"),
        calibration_cases(), managed_renderers=RENDERERS)
    write_json(os.path.join(out_dir, "redshift_normalized_cases.json"),
               calibration_redshift_normalized_cases())

    # 6. measurement rows
    rows = measurement_rows("calibration", cal["measurements"]["measurements"], constants)
    if val:
        case_meta = {c["id"]: c for c in val["cases"]}
        rows += measurement_rows("validation", val["measurements"]["measurements"], constants, case_meta)
    write_csv(os.path.join(out_dir, "measurements.csv"), rows, MEASUREMENT_FIELDS)

    if rsnorm and variant_section:
        row_constants = dict(constants)
        row_constants["arnold_per_redshift"] = variant_section["constants"]["arnold_per_redshift_normalized"]
        rs_rows = measurement_rows("redshift_normalized_calibration",
                                   rsnorm["measurements"]["measurements"], row_constants)
        write_csv(os.path.join(out_dir, "measurements_redshift_normalized.csv"),
                  rs_rows, MEASUREMENT_FIELDS)

    # 7. validation summary; preserve other-renderer namespaces
    if val:
        val_summary, val_rows = build_validation(val, constants, gs["arnold"])
        val_path = os.path.join(out_dir, "validation.json")
        existing_validation = read_json_or_none(val_path)
        if isinstance(existing_validation, dict) and "renderers" in existing_validation:
            val_summary["renderers"] = existing_validation["renderers"]
        write_json(val_path, val_summary)
        fields = [
            "case_id", "renderer", "group", "split_mode", "intensity", "exposure", "light_scale",
            "native_effective", "target_arnold_equivalent", "measured_mean_luma",
            "predicted_mean_luma", "rel_error_pct",
        ]
        write_csv(os.path.join(out_dir, "validation.csv"), val_rows, fields)

    # 8. native defaults + provenance (preserve other-renderer namespaces)
    write_json(os.path.join(out_dir, "native_defaults.json"),
               build_native_defaults(cal, val, rsnorm))
    provenance = build_provenance(cal, val, rsnorm, realsize, lookdev_manifest)
    provenance_path = os.path.join(out_dir, "provenance.json")
    existing_provenance = read_json_or_none(provenance_path)
    if isinstance(existing_provenance, dict) and "renderers" in existing_provenance:
        provenance["renderers"] = existing_provenance["renderers"]
    write_json(provenance_path, provenance)

    print("CURATED_OK out=%s constants=%s" % (out_dir, json.dumps(constants, ensure_ascii=True)))
    if variant_section:
        print("VARIANT redshift normalize=True constants=%s" % json.dumps(
            variant_section["constants"], ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
