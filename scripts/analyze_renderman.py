#!/usr/bin/env python
"""Curate RenderMan measurements into the shared curated data files.

Historical Arnold/Redshift/V-Ray fields, values, coefficients and semantics in
``data/`` are read-only baselines.  RenderMan results are appended under
namespaced sections (``mapping.json`` -> ``renderers.renderman``,
``calibration_fit.json`` -> ``per_renderer.renderman``, etc.) so regenerating
RenderMan data never overwrites another renderer's data, and legacy-only
curation scripts preserve the RenderMan namespace.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import analysis, registry  # noqa: E402
from light_lab import renderman_size as rsize  # noqa: E402
from light_lab.curated_store import (  # noqa: E402
    merge_case_list, merge_namespace, read_json, read_json_or_none, write_json,
)
from light_lab.model import load_mapping  # noqa: E402
from light_lab.pfm import read_pfm  # noqa: E402

REAL_SIZE_LIGHT_POSITION = (-16.0, 12.0, 28.0)
REAL_SIZE_LIGHT_ROTATION = (-20.41044552165851, -29.744881296942214, 0.0)
REAL_SIZE_VIEW_WIDTH = 10.0
GEOMETRY_VIEW_WIDTH = 3.0


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def frozen_input_hashes():
    paths = [
        "data/mapping.json",
        "data/validation.csv",
        "data/real_size_validation.json",
        "data/area_geometry.json",
        "data/dome_calibration.json",
        "data/real_scene_validation.json",
    ]
    # Resolve frozen historical payloads through the shared files' legacy sections
    # when the file exists; hashes are of the checked-in files at analysis time.
    return {rel: sha256_file(os.path.join(ROOT, rel))
            for rel in paths if os.path.isfile(os.path.join(ROOT, rel))}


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


def load_run(run_dir):
    raw = read_json(os.path.join(run_dir, "json", "measurements_raw.json"))
    cases_path = os.path.join(run_dir, "cases.json")
    cases = {}
    if os.path.isfile(cases_path):
        cases = {case["id"]: case for case in read_json(cases_path)}
    else:
        input_dir = os.path.join(run_dir, "input")
        if os.path.isdir(input_dir):
            for name in sorted(os.listdir(input_dir)):
                if name.startswith("cases_") and name.endswith(".json"):
                    for case in read_json(os.path.join(input_dir, name)):
                        cases[case["id"]] = case
    build_reports = {}
    json_dir = os.path.join(run_dir, "json")
    if os.path.isdir(json_dir):
        for name in os.listdir(json_dir):
            if name.startswith("build_report_") and name.endswith(".json"):
                build_reports[name] = read_json(os.path.join(json_dir, name))
    return raw, cases, build_reports


def slim_record(rec, case=None):
    out = {
        "case_id": rec["case_id"],
        "intensity": float(rec["intensity"]),
        "exposure": float(rec.get("exposure", 0.0)),
        "native_effective": float(rec.get("native_effective", 0.0)),
        "measured_mean_luma": float(rec["stats"]["full"]["mean_luma"]),
        "exr_relpath": rec.get("exr_relpath"),
        "exr_sha256": rec.get("exr_sha256"),
    }
    if "requested" in rec:
        out["requested"] = rec["requested"]
    if "keyframe_readback" in rec:
        out["keyframe_readback"] = rec["keyframe_readback"]
    if case is not None:
        for key in ("role", "light_scale", "scale_x", "scale_y", "shape_label",
                    "light_width_cm", "light_height_cm", "light_area_cm2",
                    "geometry_axis", "condition_label", "distance_cm",
                    "incidence_angle_deg", "material", "color", "normalize",
                    "yaw_world_degrees", "group", "split_mode", "arnold_equivalent",
                    "mode"):
            if key in case:
                out[key] = case[key]
    return out


def _real_size_pfm_path(run_dir, rec):
    path = os.path.join(run_dir, "pfm", "renderman", "%s.pfm" % rec["case_id"])
    return path if os.path.isfile(path) else None


def _shape_run_map(run_dir):
    raw, cases, _ = load_run(run_dir)
    rows = {}
    for rec in raw["measurements"]:
        case = cases.get(rec["case_id"]) or {}
        label = case.get("shape_label") or rec.get("shape_label")
        if not label:
            continue
        pfm_path = _real_size_pfm_path(run_dir, rec)
        row = slim_record(rec, case)
        row["mean_luma"] = float(rec["stats"]["full"]["mean_luma"])
        row["per_effective"] = row["mean_luma"] / row["native_effective"]
        row["exr_sha256"] = rec.get("exr_sha256")
        row["pfm_sha256"] = sha256_file(pfm_path) if pfm_path else None
        row["_pfm_path"] = pfm_path
        rows[label] = row
    return rows


def _all_logs_have_20_threads(log_paths):
    if not log_paths:
        return None
    pattern = re.compile(r"Rendering with [^\r\n]*?(\d+)\s+render threads")
    observed = []
    for path in log_paths:
        if not os.path.isfile(path):
            return False
        text = open(path, "r", encoding="utf-8", errors="replace").read()
        observed.extend(int(match.group(1)) for match in pattern.finditer(text))
    return bool(observed) and all(value == 20 for value in observed)


def _observed_render_threads(log_paths):
    pattern = re.compile(r"Rendering with [^\r\n]*?(\d+)\s+render threads")
    observed = []
    for path in log_paths:
        if not os.path.isfile(path):
            continue
        text = open(path, "r", encoding="utf-8", errors="replace").read()
        observed.extend(int(match.group(1)) for match in pattern.finditer(text))
    return observed


def _measurement_run_audit(run_dir, label, expected_area_normalize=None):
    """Verify preflight thread readback, per-frame logs and XYx2/Z1 readbacks."""
    raw, cases, reports = load_run(run_dir)
    report = reports.get("build_report_renderman.json")
    if report is None:
        report = read_json(os.path.join(run_dir, "json", "build_report_renderman.json"))
    settings = report.get("renderer_settings", {}) or {}
    options = report.get("options", {}) or {}
    configured = ((report.get("light") or {}).get("configured") or {})
    readback_area = (configured.get("readback") or {}).get("areaNormalize")
    configured_area = (configured.get("configured") or {}).get("areaNormalize")
    hooks = settings.get("readback_globals_pre") or {}
    hook_present = bool(hooks) and any(
        isinstance(value, str) and "install_thread_limit" in value
        for value in hooks.values())
    logs = []
    logs_dir = os.path.join(run_dir, "logs")
    if os.path.isdir(logs_dir):
        logs = [os.path.join(logs_dir, name) for name in sorted(os.listdir(logs_dir))
                if re.match(r"render_renderman_f\d+\.log$", name)]
    observed = _observed_render_threads(logs)
    case_by_id = cases if isinstance(cases, dict) else {
        case.get("id"): case for case in cases if isinstance(case, dict)}
    max_scale_err = 0.0
    max_exp_err = 0.0
    z_values = set()
    alignment_errors = []
    for keyframe in report.get("keyframes", []):
        case = case_by_id.get(keyframe.get("case_id")) or {}
        readback = keyframe.get("readback", {}) or {}
        scale = readback.get("scale")
        if scale is not None and len(scale) == 3:
            z_values.add(round(float(scale[2]), 9))
            for index, field in enumerate(("scale_x", "scale_y", "scale_z")):
                if field in case:
                    max_scale_err = max(
                        max_scale_err, abs(float(scale[index]) - float(case[field])))
            if "reference_width_cm" in case and "reference_height_cm" in case:
                alignment_errors.append(abs(float(scale[0]) - 2.0 * float(case["reference_width_cm"])))
                alignment_errors.append(abs(float(scale[1]) - 2.0 * float(case["reference_height_cm"])))
                alignment_errors.append(abs(float(scale[2]) - 1.0))
            if "physical_area_cm2" in case and "reference_area_cm2" in case:
                alignment_errors.append(abs(
                    float(case["physical_area_cm2"]) - 4.0 * float(case["reference_area_cm2"])))
        if "exposure" in readback and "exposure" in case:
            max_exp_err = max(max_exp_err, abs(float(readback["exposure"]) - float(case["exposure"])))
    option_area = options.get("renderman_area_normalize")
    if expected_area_normalize is not None:
        option_matches = option_area == bool(expected_area_normalize)
        readback_matches = readback_area == bool(expected_area_normalize)
        configured_matches = configured_area == bool(expected_area_normalize)
    else:
        option_matches = readback_matches = configured_matches = None
    return {
        "label": label,
        "render_count": len(raw.get("measurements", [])),
        "case_count": len(case_by_id),
        "frame_logs_checked": len(logs),
        "observed_render_threads": sorted(set(observed)),
        "all_logs_20_render_threads": bool(observed) and all(v == 20 for v in observed),
        "thread_limit_preflight": settings.get("thread_limit"),
        "pre_render_hook_readback_present": hook_present,
        "thread_preflight_verified": settings.get("thread_limit") == 20 and hook_present,
        "area_normalize_option": option_area,
        "area_normalize_readback": readback_area,
        "area_normalize_configured": configured_area,
        "area_normalize_matches_expected": (option_matches and readback_matches and
                                            configured_matches
                                            if expected_area_normalize is not None else None),
        "scale_readback_z_values": sorted(z_values),
        "max_scale_readback_error_cm": max_scale_err,
        "max_exposure_readback_error": max_exp_err,
        "all_scales_match_cases": max_scale_err < 1e-6,
        "all_exposures_match_cases": max_exp_err < 1e-5,
        "all_cases_xy_2x_z_1_and_physical_4x_reference": (
            bool(alignment_errors) and max(alignment_errors) < 1e-6),
        "max_alignment_error": max(alignment_errors) if alignment_errors else None,
        "double_compensation_single_mapping_check": (
            bool(alignment_errors) and max(alignment_errors) < 1e-6
            and max_exp_err < 1e-5 and option_matches is not False),
    }


def _geometry_run_map(run_dir):
    raw, cases, _ = load_run(run_dir)
    rows = {}
    for rec in raw["measurements"]:
        case = cases.get(rec["case_id"]) or {}
        label = case.get("condition_label") or rec.get("condition_label")
        if not label:
            continue
        pfm_path = _real_size_pfm_path(run_dir, rec)
        row = slim_record(rec, case)
        row["mean_luma"] = float(rec["stats"]["full"]["mean_luma"])
        row["intensity"] = float(rec["intensity"])
        row["exposure"] = float(rec.get("exposure", 0.0))
        row["native_effective"] = float(rec.get("native_effective", 0.0))
        row["exr_sha256"] = rec.get("exr_sha256")
        row["pfm_sha256"] = sha256_file(pfm_path) if pfm_path else None
        for key in ("geometry_axis", "condition_label", "distance_cm", "incidence_angle_deg",
                    "reference_width_cm", "reference_height_cm", "reference_area_cm2",
                    "physical_width_cm", "physical_height_cm", "physical_area_cm2"):
            if key in case:
                row[key] = case[key]
        rows[label] = row
    return rows


def calibration_analysis(run_dir, run_id):
    raw, cases, reports = load_run(run_dir)
    measurements = raw["measurements"]
    cal = [r for r in measurements
           if r.get("role") == "calibration" and float(r.get("light_scale", 1.0)) == 1.0]
    probes = [r for r in measurements if r.get("role") == "size_probe"]
    through = analysis.fit_through_origin(cal)
    free = analysis.fit_free_law(cal)
    probe_rows = []
    for rec in probes:
        case = cases[rec["case_id"]]
        j = float(rec["native_effective"])
        y = float(rec["stats"]["full"]["mean_luma"])
        probe_rows.append({
            "case_id": rec["case_id"],
            "light_scale": float(case.get("light_scale", rec["requested"].get("light_scale", 1.0))),
            "intensity": float(rec["intensity"]),
            "exposure": float(rec["exposure"]),
            "native_effective": j,
            "measured_mean_luma": y,
            "ratio_to_unit_scale_prediction": y / (through["g"] * j),
            "exr_relpath": rec.get("exr_relpath"),
            "exr_sha256": rec.get("exr_sha256"),
        })
    return {
        "run_id": run_id,
        "case_count": len(measurements),
        "calibration": {
            "through_origin": through,
            "free_law": free,
            "cases": [slim_record(rec, cases.get(rec["case_id"])) for rec in cal],
        },
        "size_probes": {
            "probes": probe_rows,
            "equivalent_exponent_from_probes": (
                math.log(max(min(p["ratio_to_unit_scale_prediction"] for p in probe_rows), 1e-30), 2.0) / 2.0
                if len(probe_rows) == 2 else None
            ),
        },
        "_raw": raw,
        "_reports": reports,
    }


def _lab_probe_derivation(cm_default, cm_normalized, legacy_k, ratio):
    lab_position = (-2.8, 2.8, 3.5)
    lab_rotation = (-31.99281700018172, -38.65980825409009, 0.0)
    lab_view = 1.6
    unit_rm = rsize.kernel_average(lab_position, lab_rotation, 1.0, 1.0, lab_view)
    unit_arn = rsize.kernel_average(lab_position, lab_rotation, 2.0, 2.0, lab_view)
    probes = {}
    def probe_obs(mode, scale):
        for probe in mode["size_probes"]["probes"]:
            if abs(float(probe["light_scale"]) - float(scale)) < 1e-9:
                return float(probe["ratio_to_unit_scale_prediction"])
        return None
    arnold_probe_path = os.path.join(ROOT, "data", "size_probe.json")
    arnold_probe = read_json(arnold_probe_path) if os.path.isfile(arnold_probe_path) else {}
    arnold_obs = ((arnold_probe.get("renderers") or {}).get("arnold") or {}).get(
        "ratio_to_unit_scale_prediction") or []
    for scale in (0.5, 2.0):
        avg_rm = rsize.kernel_average(lab_position, lab_rotation, scale, scale, lab_view)
        norm_pred = avg_rm / unit_rm
        default_pred = (scale * scale) * norm_pred
        avg_arn = rsize.kernel_average(lab_position, lab_rotation, 2.0 * scale, 2.0 * scale, lab_view)
        arn_pred = avg_arn / unit_arn
        rm_norm_obs = probe_obs(cm_normalized, scale)
        rm_default_obs = probe_obs(cm_default, scale)
        arn_obs = arnold_obs[0 if scale == 0.5 else 1] if len(arnold_obs) == 2 else None
        probes[str(scale)] = {
            "light_scale_transform": scale,
            "render_man_physical_side_cm": scale,
            "arnold_physical_side_cm": 2.0 * scale,
            "normalized_predicted_ratio_to_unit": norm_pred,
            "normalized_observed_ratio_to_unit": rm_norm_obs,
            "normalized_residual_pct": ((rm_norm_obs / norm_pred - 1.0) * 100.0
                                        if rm_norm_obs is not None else None),
            "default_predicted_ratio_to_unit": default_pred,
            "default_observed_ratio_to_unit": rm_default_obs,
            "default_residual_pct": ((rm_default_obs / default_pred - 1.0) * 100.0
                                     if rm_default_obs is not None else None),
            "arnold_predicted_ratio_to_unit": arn_pred,
            "arnold_observed_ratio_to_unit": arn_obs,
            "arnold_residual_pct": ((arn_obs / arn_pred - 1.0) * 100.0
                                    if arn_obs is not None else None),
        }
    return probes


def _mapping_scale_entries(ratio, legacy_k, default_validated=False,
                           normalized_formal_validated=False):
    base = float(ratio)
    default_status = "measured_validated" if default_validated else "derived_unverified"
    normalized_status = "measured_validated"
    default_validation = (
        "validated_by_size_aligned_default_real_cm_8_shapes_and_geometry_8_conditions"
        if default_validated else
        "derived_from_measured_area_scaling_and_normalized_alignment; "
        "size-aligned default-mode render not directly measured")
    normalized_validation = (
        "validated_by_controlled_source_exposure_and_formal_exposure_size_aligned_"
        "real_cm_real_scene_and_geometry_renders"
        if normalized_formal_validated else
        "validated_by_controlled_real_cm_and_real_scene_size_aligned_renders")
    return {
        "default": {
            "arnold_per_effective": base * 4.0,
            "area_power": 1,
            "area_basis": "reference_area_cm2",
            "base_normalized_constant": base,
            "reference_area_to_physical_area_factor": 4.0,
            "measurement_status": default_status,
            "directly_validated": bool(default_validated),
            "validation_status": default_validation,
            "previous_status": "derived_unverified",
            "legacy_factor": legacy_k,
            "legacy_arnold_per_effective": legacy_k,
            "run_id": "renderman_calibration_default",
        },
        "normalized": {
            "arnold_per_effective": base,
            "area_power": 0,
            "area_basis": "none",
            "base_normalized_constant": base,
            "reference_area_to_physical_area_factor": 4.0,
            "measurement_status": normalized_status,
            "directly_validated": True,
            "validation_status": normalized_validation,
            "legacy_factor": legacy_k,
            "legacy_arnold_per_effective": legacy_k,
            "run_id": "renderman_calibration_normalized",
        },
    }


def curate_calibration(default_dir, normalized_dir, out_dir, default_validated=False,
                       normalized_formal_validated=False):
    mapping = load_mapping()
    g_arnold = mapping["constants"]["g_arnold"]
    default = calibration_analysis(default_dir, "renderman_calibration_default")
    normalized = calibration_analysis(normalized_dir, "renderman_calibration_normalized")
    g_default = default["calibration"]["through_origin"]["g"]
    g_normalized = normalized["calibration"]["through_origin"]["g"]
    legacy_k = g_default / g_arnold
    legacy_k_normalized = g_normalized / g_arnold
    derivation = rsize.derive_lab_normalized_ratio(
        g_normalized, g_arnold, n_view=24, n_light=32)
    ratio = derivation["C_R_over_C_A"]
    hi = rsize.derive_lab_normalized_ratio(
        g_normalized, g_arnold, n_view=32, n_light=48)
    probes = _lab_probe_derivation(default, normalized, legacy_k, ratio)
    build_report = next(iter(default["_reports"].values()))
    settings = build_report.get("renderer_settings", {}) or {}
    plugin_info = dict(build_report.get("environment", {}).get("plugin") or {})
    plugin_info.pop("file", None)
    size_mapping = registry.area_size_mapping("renderman")
    common = {
        "renderer": "renderman",
        "maya_version": (build_report.get("environment") or {}).get("maya_version"),
        "maya_api_version": (build_report.get("environment") or {}).get("maya_api_version"),
        "plugin": plugin_info,
        "settings": {
            "render_variant": settings.get("readback_rman_globals", {}).get("renderVariant"),
            "hider_min_samples": settings.get("readback_rman_globals", {}).get("hiderMinSamples"),
            "hider_max_samples": settings.get("readback_rman_globals", {}).get("hiderMaxSamples"),
            "pixel_variance": settings.get("readback_rman_globals", {}).get("ri_pixelVariance"),
            "integrator": settings.get("integrator_type"),
            "integrator_settings": settings.get("readback_integrator"),
            "display_driver": settings.get("readback_driver"),
            "thread_limit": settings.get("thread_limit"),
            "thread_hook_readback_present": any(
                isinstance(value, str) and "install_thread_limit" in value
                for value in (settings.get("readback_globals_pre") or {}).values()),
            "camera_film_aperture": settings.get("camera_film_aperture"),
        },
    }
    for mode, item in (("default", default), ("normalized", normalized)):
        item.pop("_raw", None)
        item["mode"] = mode
        item["legacy_arnold_per_effective_same_scale"] = legacy_k
        validated = default_validated if mode == "default" else True
        item["measurement_status"] = "measured_validated" if validated else "derived_unverified"
        item["directly_validated"] = bool(validated)
    legacy_summary = {
        "g_renderman_1x1_default": g_default,
        "g_renderman_1x1_normalized": g_normalized,
        "arnold_per_renderman_default": legacy_k,
        "arnold_per_renderman_normalized": legacy_k_normalized,
        "historical_note": (
            "Published 1x1 same-transform-scale factors absorbed the 2x Arnold vs "
            "RenderMan light-size geometry difference; retained for historical comparison."),
    }
    summary = {
        "g_renderman_1x1_default": g_default,
        "g_renderman_1x1_normalized": g_normalized,
        "legacy_arnold_per_renderman_same_scale": legacy_k,
        "legacy_arnold_per_renderman_normalized_same_scale": legacy_k_normalized,
        "historical_published_arnold_per_renderman_default": legacy_k,
        "historical_published_arnold_per_renderman_normalized": legacy_k_normalized,
        "normalized_constant_measured_derived": ratio,
        "arnold_per_renderman_normalized_size_aligned": ratio,
        "arnold_per_renderman_default_size_aligned_derived_reference_area": ratio * 4.0,
        "reference_area_to_physical_area_factor": 4.0,
        "default_vs_normalized_g_relative": g_normalized / g_default - 1.0,
        "fit_max_abs_rel_error_default": default["calibration"]["through_origin"]["max_abs_rel_error"],
        "fit_max_abs_rel_error_normalized": normalized["calibration"]["through_origin"]["max_abs_rel_error"],
        "decomposition_check_pct": derivation["decomposition_residual_pct"],
    }
    output = {
        "schema": "maya_light_lab_renderman_calibration_v1",
        "scope": {
            "light": "1x1 cm white PxrRectLight at [-2.8, 2.8, 3.5] cm, aimed at origin",
            "receiver": "4x4 cm PxrDiffuse plane (diffuseColor 0.5), orthographic width 1.6 cm, 256x256",
            "lighting": "RIS PxrPathTracer, maxIndirectBounces=0 (direct only), fixed 64 samples/pixel, no tone map/denoise",
            "output": "un-tone-mapped 32-bit float linear EXR, Rec.709-weighted mean luma over full frame",
            "historical_reference": "Arnold normalize=True g_arnold from data/mapping.json (unchanged)",
            "size_convention": (
                "At equal transform scale historical Arnold aiAreaLight has 2x the "
                "physical edge length of PxrRectLight; lab 1x1 values were measured at "
                "the same transform scale and therefore include the 1x1 vs 2x2 kernel ratio."),
        },
        "historical_arnold_reference": {
            "g_arnold": g_arnold,
            "mapping_source": "data/mapping.json",
        },
        "renderer_and_settings": common,
        "size_mapping": size_mapping,
        "size_alignment": {
            "status": ("normalized_measured_validated; default_measured_validated"
                       if default_validated else
                       "normalized_measured_validated; default_derived_unverified"),
            "previous_status": "normalized_measured_validated; default_derived_unverified",
            "derivation": derivation,
            "quadrature_convergence": {
                "primary": {"n_view": 24, "n_light": 32},
                "reference": {"n_view": 32, "n_light": 48},
                "C_R_over_C_A_reference": hi["C_R_over_C_A"],
                "relative_difference": ratio / hi["C_R_over_C_A"] - 1.0,
            },
            "lab_scale_probes": probes,
        },
        "modes": {
            "default": {
                "pxr_rect_light_areaNormalize": False,
                "run_id": "renderman_calibration_default",
                "through_origin_g": g_default,
                "legacy_arnold_per_effective_same_scale": legacy_k,
                "area_power_measured_from_cases": 1,
                "measurement_status": "measured_validated" if default_validated else "derived_unverified",
                "directly_validated": bool(default_validated),
                "validation_status": (
                    "validated_by_size_aligned_default_real_cm_8_shapes_and_geometry_8_conditions"
                    if default_validated else
                    "derived_from_measured_area_scaling_and_normalized_alignment; "
                    "size-aligned default-mode render not directly measured"),
                "case_count": default["case_count"],
                "calibration": default["calibration"],
                "size_probes": default["size_probes"],
            },
            "normalized": {
                "pxr_rect_light_areaNormalize": True,
                "run_id": "renderman_calibration_normalized",
                "through_origin_g": g_normalized,
                "legacy_arnold_per_effective_same_scale": legacy_k_normalized,
                "area_power_measured_from_cases": 0,
                "measurement_status": "measured_validated",
                "directly_validated": True,
                "case_count": normalized["case_count"],
                "calibration": normalized["calibration"],
                "size_probes": normalized["size_probes"],
            },
        },
        "summary": summary,
        "historical_published_summary": legacy_summary,
    }
    scales = _mapping_scale_entries(
        ratio, legacy_k, default_validated=default_validated,
        normalized_formal_validated=normalized_formal_validated)
    default_note = (
        "Default areaNormalize=False size-aligned conversion is measured/validated "
        "across 8 real_cm areas and 8 geometry-sweep conditions with reference area "
        "mapping x4 applied once (xy scale x2, z unchanged)."
        if default_validated else
        "Default areaNormalize=False conversion is derived from measured p=1 area "
        "scaling and the normalized constant but has not been directly rendered in "
        "a size-aligned default-mode run.")
    mapping_ns = {
        "schema": "maya_light_lab_renderman_mapping_v1",
        "source": "calibration_fit.json#per_renderer.renderman",
        "reference_area_cm2": 1.0,
        "size_mapping": size_mapping,
        "scales": scales,
        "legacy_factor": legacy_k,
        "notes": (
            "Normalized conversion is size-aligned (xy transform scale x2, z unchanged) "
            "and validated by controlled source-exposure and formal-exposure renders; " +
            default_note),
    }
    merge_namespace(os.path.join(out_dir, "mapping.json"), "renderers", "renderman", mapping_ns)
    calibration_fit_ns = dict(output)
    # convenience aliases for calibration_fit.per_renderer compatibility
    calibration_fit_ns["free_law"] = normalized["calibration"]["free_law"]
    calibration_fit_ns["through_origin"] = normalized["calibration"]["through_origin"]
    merge_namespace(
        os.path.join(out_dir, "calibration_fit.json"),
        "per_renderer", "renderman", calibration_fit_ns)
    return output, g_arnold, legacy_k, ratio


def curate_validation(run_dir, g_arnold, legacy_k, ratio, out_dir):
    raw, cases, _ = load_run(run_dir)
    records = raw["measurements"]
    rows = []
    abs_errors = []
    by_group = {}
    for rec in records:
        case = cases[rec["case_id"]]
        level = float(case["arnold_equivalent"])
        predicted = g_arnold * level
        measured = float(rec["stats"]["full"]["mean_luma"])
        rel = (measured / predicted - 1.0) * 100.0
        abs_errors.append(abs(rel))
        row = slim_record(rec, case)
        row["predicted_mean_luma"] = predicted
        row["relative_error_pct"] = rel
        rows.append(row)
        by_group.setdefault(case["group"], []).append(row)
    historical_rows = {}
    csv_path = os.path.join(ROOT, "data", "validation.csv")
    if os.path.isfile(csv_path):
        import csv
        with open(csv_path, "r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["renderer"] == "arnold":
                    historical_rows.setdefault(row["group"], []).append(
                        float(row["measured_mean_luma"]))
    hist_summary = {}
    for group, items in by_group.items():
        target = float(items[0]["arnold_equivalent"])
        hist = historical_rows.get(group, [])
        hist_mean = sum(hist) / len(hist) if hist else None
        hist_summary[group] = {
            "target_arnold_equivalent": target,
            "predicted_mean_luma": g_arnold * target,
            "renderman_mean_luma": sum(item["measured_mean_luma"] for item in items) / len(items),
            "historical_arnold_mean_luma": hist_mean,
            "relative_error_vs_historical_arnold_pct": (
                (sum(item["measured_mean_luma"] for item in items) / len(items) / hist_mean - 1.0) * 100.0
                if hist_mean else None),
        }
    summary = {
        "schema": "maya_light_lab_renderman_validation_v1",
        "scope_status": "historical_same_transform_scale_1x1_lab_validation",
        "description": (
            "Independent RenderMan lab validation at Arnold-equivalent levels 12/48/192/768 "
            "with exposure, fixed-intensity and fixed-exposure splits, rendered at the "
            "same 1x1 transform scale. Native J = level / historical_k; predicted Y = "
            "g_arnold * level. This validates native intensity/exposure linearity and the "
            "historical 1x1 same-scale lab reference only; size-aligned normalized "
            "conversion is validated by the real-size and real-scene sections."),
        "constants_used": {
            "g_arnold": g_arnold,
            "historical_reference_scale_k": legacy_k,
            "normalized_size_aligned_constant": ratio,
        },
        "case_count": len(rows),
        "max_abs_rel_error_pct": max(abs_errors) if abs_errors else None,
        "mean_abs_rel_error_pct": sum(abs_errors) / len(abs_errors) if abs_errors else None,
        "groups": hist_summary,
        "cases": rows,
    }
    merge_namespace(os.path.join(out_dir, "validation.json"), "renderers", "renderman", summary)
    return summary


def _legacy_real_size_section(historical, default_rows, normalized_rows, legacy_k):
    baseline = {shape["shape_label"]: shape["renderers"]["arnold"]
                for shape in historical["shapes"]}
    order = [shape["shape_label"] for shape in historical["shapes"]]
    shapes = []
    summary_modes = {}
    for label in order:
        shape = next(item for item in historical["shapes"] if item["shape_label"] == label)
        meta = {"shape_label": label, "width_cm": float(shape["width_cm"]),
                "height_cm": float(shape["height_cm"]), "area_cm2": float(shape["area_cm2"])}
        arnold = baseline[label]
        item = {
            "shape_label": label,
            "width_cm": meta["width_cm"],
            "height_cm": meta["height_cm"],
            "area_cm2": meta["area_cm2"],
            "historical_arnold": {
                "case_id": arnold["case_id"],
                "intensity": arnold["intensity"],
                "exposure": arnold["exposure"],
                "native_effective": arnold["native_effective"],
                "measured_mean_luma": arnold["measured_mean_luma"],
                "per_effective": arnold["per_effective"],
            },
            "modes": {},
        }
        for mode, rows, power in (("default", default_rows, 1), ("normalized", normalized_rows, 0)):
            row = rows[label]
            ratio = row["per_effective"] / arnold["per_effective"]
            expected = legacy_k * (meta["area_cm2"] ** power)
            item["modes"][mode] = {
                "measured": {key: value for key, value in row.items() if not key.startswith("_")},
                "measured_per_effective_ratio_to_arnold": ratio,
                "expected_ratio_k_area_power": expected,
                "relative_error_pct": (ratio / expected - 1.0) * 100.0,
                "measured_mean_luma_ratio_to_arnold": row["mean_luma"] / arnold["measured_mean_luma"],
            }
        shapes.append(item)
    for mode, power in (("default", 1), ("normalized", 0)):
        xs = [math.log(s["area_cm2"]) for s in shapes]
        ys = [math.log(s["modes"][mode]["measured_per_effective_ratio_to_arnold"]) for s in shapes]
        intercept, slope, maxres = fit_slope(xs, ys)
        errs = [abs(s["modes"][mode]["relative_error_pct"]) for s in shapes]
        summary_modes[mode] = {
            "area_power_expected": power,
            "max_abs_relative_error_pct": max(errs),
            "mean_abs_relative_error_pct": sum(errs) / len(errs),
            "relative_error_pct_by_shape": {
                s["shape_label"]: s["modes"][mode]["relative_error_pct"] for s in shapes},
            "log_log_fit_relative_to_arnold": {
                "implied_k_at_1cm2": math.exp(intercept),
                "area_exponent": slope,
                "max_abs_log_residual": maxres,
                "expected_area_exponent": power,
                "expected_k_at_1cm2": legacy_k,
            },
        }
    internal_errs = []
    for label in order:
        ratio = default_rows[label]["per_effective"] / normalized_rows[label]["per_effective"]
        area = float(next(item for item in historical["shapes"]
                          if item["shape_label"] == label)["area_cm2"])
        internal_errs.append(abs(ratio / area - 1.0) * 100.0)
    match = {}
    for mode, rows in (("default", default_rows), ("normalized", normalized_rows)):
        if "sq5" in rows:
            match[mode] = {
                "shape_label": "sq5",
                "measured_mean_luma": rows["sq5"]["mean_luma"],
                "historical_arnold_mean_luma": baseline["sq5"]["measured_mean_luma"],
                "relative_error_pct": (
                    rows["sq5"]["mean_luma"] / baseline["sq5"]["measured_mean_luma"] - 1.0) * 100.0,
            }
    return {
        "schema": "maya_light_lab_renderman_real_size_validation_v1",
        "description": (
            "Historical published real-size comparison at source transform scale (xy scale x1) "
            "with the legacy 1x1 same-scale factor; measurements preserved for comparison."),
        "scene_profile": "real_cm",
        "constants_used": {
            "arnold_per_renderman_default": legacy_k,
            "arnold_per_renderman_normalized": legacy_k,
        },
        "shapes": shapes,
        "matched_5x5_cm": match,
        "summary": {
            "shape_count": len(shapes),
            "area_range_cm2": [min(s["area_cm2"] for s in shapes),
                               max(s["area_cm2"] for s in shapes)],
            "aspect_ratios": sorted(set(round(s["width_cm"] / s["height_cm"], 6) for s in shapes)),
            "modes": summary_modes,
            "internal_areaNormalize_consistency": {
                "description": "default per-effective divided by normalized per-effective equals emitting area",
                "max_abs_relative_error_pct": max(internal_errs),
            },
        },
    }


def spatial_metrics(rgb_a, rgb_b):
    la, lb = luma_list(rgb_a), luma_list(rgb_b)
    n = len(la)
    mean_a = sum(la) / n
    mean_b = sum(lb) / n
    mean_abs = sum(abs(x - y) for x, y in zip(la, lb)) / n
    max_abs = max(abs(x - y) for x, y in zip(la, lb))
    rmse = math.sqrt(sum((x - y) ** 2 for x, y in zip(la, lb)) / n)
    ma = mean_a
    mb = mean_b
    cov = sum((x - ma) * (y - mb) for x, y in zip(la, lb))
    va = sum((x - ma) ** 2 for x in la)
    vb = sum((y - mb) ** 2 for y in lb)
    return {
        "pixel_count": n,
        "mean_a": mean_a,
        "mean_b": mean_b,
        "ratio_a_over_b": mean_a / mean_b,
        "relative_pct": (mean_a / mean_b - 1.0) * 100.0,
        "pearson": cov / math.sqrt(va * vb) if va > 0 and vb > 0 else None,
        "mean_abs_luma_diff": mean_abs,
        "max_abs_luma_diff": max_abs,
        "luma_rmse": rmse,
        "scaled_mean_abs_ratio": mean_abs / mean_b,
        "scaled_rmse_ratio": rmse / mean_b,
        "max_abs_ratio": max_abs / mean_b,
    }


def luma_list(rgb):
    return [0.2126 * rgb[i] + 0.7152 * rgb[i + 1] + 0.0722 * rgb[i + 2]
            for i in range(0, len(rgb), 3)]


def compare_rgb_scalar(a, b):
    return spatial_metrics(a, b)


def _weighted_clip(value):
    return float(value)


def curate_real_size(default_dir, normalized_dir, only_size_dir, only_exposure_dir,
                     joint_dir, arnold_pfm_dir, out_dir, ratio, legacy_k,
                     normalized_formal_dir=None, default_aligned_dir=None):
    target = os.path.join(out_dir, "real_size_validation.json")
    existing_doc = read_json_or_none(target)
    existing_ns = ((existing_doc or {}).get("renderers") or {}).get("renderman") or {}
    existing_shapes = {
        row.get("shape_label"): row for row in existing_ns.get("shapes", [])
        if isinstance(row, dict)
    }
    historical = read_json(os.path.join(ROOT, "data", "real_size_validation.json"))
    order = [shape["shape_label"] for shape in historical["shapes"]]
    baseline = {shape["shape_label"]: shape["renderers"]["arnold"]
                for shape in historical["shapes"]}
    before_default = _shape_run_map(default_dir)
    before_normalized = _shape_run_map(normalized_dir)
    only_size = _shape_run_map(only_size_dir)
    only_exposure = _shape_run_map(only_exposure_dir)
    joint = _shape_run_map(joint_dir)
    formal_norm = (_shape_run_map(normalized_formal_dir)
                   if normalized_formal_dir else {})
    default_aligned = (_shape_run_map(default_aligned_dir)
                       if default_aligned_dir else {})
    legacy = _legacy_real_size_section(historical, before_default, before_normalized, legacy_k)

    def clean(row, include_pfm_path=False):
        out = {k: v for k, v in row.items() if not k.startswith("_") and k != "pfm_sha256"}
        out["pfm_sha256"] = row.get("pfm_sha256")
        if not include_pfm_path:
            out.pop("_pfm_path", None)
        return out

    def spatial_with_arnold(row, label):
        if not arnold_pfm_dir or not row:
            return None
        arn_pfm = os.path.join(arnold_pfm_dir, "real_arnold_%s.pfm" % label)
        if row.get("_pfm_path") and os.path.isfile(arn_pfm):
            aw, ah, argb = read_pfm(arn_pfm)
            jw, jh, jrgb = read_pfm(row["_pfm_path"])
            return spatial_metrics(list(jrgb), list(argb))
        return None

    shapes = []
    for label in order:
        shape = next(item for item in historical["shapes"] if item["shape_label"] == label)
        w, h = float(shape["width_cm"]), float(shape["height_cm"])
        area = w * h
        arnold = baseline[label]
        arnold_mean = float(arnold["measured_mean_luma"])
        before_row = before_normalized[label]
        size_row = only_size[label]
        exp_row = only_exposure[label]
        joint_row = joint[label]
        rm_kernel_legacy = rsize.kernel_average(
            REAL_SIZE_LIGHT_POSITION, REAL_SIZE_LIGHT_ROTATION, w, h, REAL_SIZE_VIEW_WIDTH)
        arn_kernel = rsize.kernel_average(
            REAL_SIZE_LIGHT_POSITION, REAL_SIZE_LIGHT_ROTATION, 2.0 * w, 2.0 * h,
            REAL_SIZE_VIEW_WIDTH)
        predicted_legacy_per_eff_ratio = ratio * rm_kernel_legacy / arn_kernel
        observed_legacy_per_eff_ratio = (
            before_row["per_effective"] / arnold["per_effective"])
        numeric_residual = (
            observed_legacy_per_eff_ratio / predicted_legacy_per_eff_ratio - 1.0) * 100.0
        joint_spatial = spatial_with_arnold(joint_row, label)
        formal_norm_row = formal_norm.get(label, {})
        default_aligned_row = default_aligned.get(label, {})
        formal_norm_spatial = spatial_with_arnold(formal_norm_row, label)
        default_aligned_spatial = spatial_with_arnold(default_aligned_row, label)
        shape_row = {
            "shape_label": label,
            "width_cm": w,
            "height_cm": h,
            "reference_area_cm2": area,
            "physical_width_cm": 2.0 * w,
            "physical_height_cm": 2.0 * h,
            "physical_area_cm2": 4.0 * area,
            "historical_arnold": {
                "case_id": arnold["case_id"],
                "intensity": arnold["intensity"],
                "exposure": arnold["exposure"],
                "native_effective": arnold["native_effective"],
                "measured_mean_luma": arnold_mean,
                "per_effective": arnold["per_effective"],
            },
            "before_formal_normalized": {
                **clean(before_row),
                "relative_to_arnold_pct": (
                    before_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                "ratio_to_arnold": before_row["mean_luma"] / arnold_mean,
            },
            "controls": {
                "only_exposure_scale1_source_exposure": {
                    **clean(exp_row),
                    "relative_to_arnold_pct": (
                        exp_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                },
                "only_size_scale2x_formal_exposure": {
                    **clean(size_row),
                    "relative_to_arnold_pct": (
                        size_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                },
                "joint_scale2x_source_exposure": {
                    **clean(joint_row),
                    "relative_to_arnold_pct": (
                        joint_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                    "ratio_to_arnold": joint_row["mean_luma"] / arnold_mean,
                    "spatial_vs_arnold": joint_spatial,
                },
            },
            "factors": {
                "exposure_factor_src_over_formal_at_scale1": exp_row["mean_luma"] / before_row["mean_luma"],
                "size_factor_2x_over_1x_at_formal_exposure": size_row["mean_luma"] / before_row["mean_luma"],
                "joint_scale2x_src_exp_over_formal": joint_row["mean_luma"] / before_row["mean_luma"],
                "multiplicative_residual_joint_vs_product": (
                    (joint_row["mean_luma"] / before_row["mean_luma"]) /
                    ((size_row["mean_luma"] / before_row["mean_luma"]) *
                     (exp_row["mean_luma"] / before_row["mean_luma"])) - 1.0),
            },
            "corrected_formal_mapping_prediction": {
                "constant_arnold_per_renderman_normalized": ratio,
                "predicted_mean_luma": joint_row["mean_luma"] / ratio,
                "predicted_relative_to_arnold_pct": (
                    (joint_row["mean_luma"] / ratio) / arnold_mean - 1.0) * 100.0,
            },
            "numeric_geometry": {
                "legacy_render_man_physical_width_height_cm": [w, h],
                "arnold_physical_width_height_cm": [2.0 * w, 2.0 * h],
                "render_man_avg_kernel_legacy_same_scale": rm_kernel_legacy,
                "arnold_avg_kernel_physical_2x": arn_kernel,
                "predicted_legacy_per_effective_ratio_to_arnold": predicted_legacy_per_eff_ratio,
                "observed_legacy_per_effective_ratio_to_arnold": observed_legacy_per_eff_ratio,
                "numeric_model_residual_pct": numeric_residual,
            },
        }
        if formal_norm_row:
            shape_row["normalized_formal_exposure_measured"] = {
                **clean(formal_norm_row),
                "relative_to_arnold_pct": (
                    formal_norm_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                "ratio_to_arnold": formal_norm_row["mean_luma"] / arnold_mean,
                "spatial_vs_arnold": formal_norm_spatial,
            }
        elif existing_shapes.get(label, {}).get("normalized_formal_exposure_measured"):
            shape_row["normalized_formal_exposure_measured"] = existing_shapes[label][
                "normalized_formal_exposure_measured"]
        if default_aligned_row:
            shape_row["default_size_aligned_measured"] = {
                **clean(default_aligned_row),
                "relative_to_arnold_pct": (
                    default_aligned_row["mean_luma"] / arnold_mean - 1.0) * 100.0,
                "ratio_to_arnold": default_aligned_row["mean_luma"] / arnold_mean,
                "spatial_vs_arnold": default_aligned_spatial,
            }
        elif existing_shapes.get(label, {}).get("default_size_aligned_measured"):
            shape_row["default_size_aligned_measured"] = existing_shapes[label][
                "default_size_aligned_measured"]
        shapes.append(shape_row)

    def summary_for(key):
        errors = [s[key]["relative_to_arnold_pct"] for s in shapes]
        return {
            "max_abs_relative_error_pct": max(abs(v) for v in errors),
            "mean_abs_relative_error_pct": sum(abs(v) for v in errors) / len(errors),
            "relative_error_pct_by_shape": {
                s["shape_label"]: s[key]["relative_to_arnold_pct"] for s in shapes},
        }

    def summary_for_measured(field):
        rows = [s for s in shapes if s.get(field)]
        if len(rows) != len(shapes):
            return None
        errors = [s[field]["relative_to_arnold_pct"] for s in rows]
        spatials = [s[field]["spatial_vs_arnold"] for s in rows if s[field].get("spatial_vs_arnold")]
        return {
            "max_abs_relative_error_pct": max(abs(v) for v in errors),
            "mean_abs_relative_error_pct": sum(abs(v) for v in errors) / len(errors),
            "relative_error_pct_by_shape": {
                s["shape_label"]: s[field]["relative_to_arnold_pct"] for s in rows},
            "spatial_pearson_range": [
                min(v["pearson"] for v in spatials),
                max(v["pearson"] for v in spatials),
            ] if spatials else None,
            "spatial_scaled_mean_abs_ratio_range": [
                min(v["scaled_mean_abs_ratio"] for v in spatials),
                max(v["scaled_mean_abs_ratio"] for v in spatials),
            ] if spatials else None,
        }

    joint_spatials = [s["controls"]["joint_scale2x_source_exposure"]["spatial_vs_arnold"]
                      for s in shapes if s["controls"]["joint_scale2x_source_exposure"]["spatial_vs_arnold"]]
    size_factors = [s["factors"]["size_factor_2x_over_1x_at_formal_exposure"] for s in shapes]
    exp_factors = [s["factors"]["exposure_factor_src_over_formal_at_scale1"] for s in shapes]
    residual_factors = [abs(s["factors"]["multiplicative_residual_joint_vs_product"]) for s in shapes]
    summary = {
        "shape_count": len(shapes),
        "reference_area_range_cm2": [6.25, 400.0],
        "physical_area_range_cm2": [25.0, 1600.0],
        "aspect_ratios": sorted(set(round(s["width_cm"] / s["height_cm"], 6) for s in shapes)),
        "before_legacy_same_scale": {
            "max_abs_relative_error_pct_default": legacy["summary"]["modes"]["default"]["max_abs_relative_error_pct"],
            "max_abs_relative_error_pct_normalized": legacy["summary"]["modes"]["normalized"]["max_abs_relative_error_pct"],
            "relative_error_pct_by_shape_normalized": legacy["summary"]["modes"]["normalized"]["relative_error_pct_by_shape"],
        },
        "after_controlled_source_exposure": summary_for("controls_placeholder") if False else None,
        "after_controlled_scale2x_source_exposure": {
            "max_abs_relative_error_pct": max(abs(
                s["controls"]["joint_scale2x_source_exposure"]["relative_to_arnold_pct"])
                for s in shapes),
            "mean_abs_relative_error_pct": sum(abs(
                s["controls"]["joint_scale2x_source_exposure"]["relative_to_arnold_pct"])
                for s in shapes) / len(shapes),
            "relative_error_pct_by_shape": {
                s["shape_label"]: s["controls"]["joint_scale2x_source_exposure"]["relative_to_arnold_pct"]
                for s in shapes},
            "spatial_pearson_range": [
                min(v["pearson"] for v in joint_spatials),
                max(v["pearson"] for v in joint_spatials),
            ] if joint_spatials else None,
            "spatial_scaled_mean_abs_ratio_range": [
                min(v["scaled_mean_abs_ratio"] for v in joint_spatials),
                max(v["scaled_mean_abs_ratio"] for v in joint_spatials),
            ] if joint_spatials else None,
            "numeric_model_residual_pct_range": [
                min(s["numeric_geometry"]["numeric_model_residual_pct"] for s in shapes),
                max(s["numeric_geometry"]["numeric_model_residual_pct"] for s in shapes),
            ],
        },
        "after_formal_constant_prediction": {
            "max_abs_relative_error_pct": max(abs(
                s["corrected_formal_mapping_prediction"]["predicted_relative_to_arnold_pct"])
                for s in shapes),
            "relative_error_pct_by_shape": {
                s["shape_label"]: s["corrected_formal_mapping_prediction"]["predicted_relative_to_arnold_pct"]
                for s in shapes},
            "normalized_constant": ratio,
        },
        "after_formal_normalized_measured": summary_for_measured(
            "normalized_formal_exposure_measured"),
        "after_default_size_aligned_measured": summary_for_measured(
            "default_size_aligned_measured"),
        "factorization": {
            "exposure_factor_range": [min(exp_factors), max(exp_factors)],
            "size_factor_range": [min(size_factors), max(size_factors)],
            "max_abs_multiplicative_residual": max(residual_factors),
        },
        "mode_status": {
            "normalized_size_aligned": "measured_validated",
            "default_size_aligned": (
                "measured_validated"
                if summary_for_measured("default_size_aligned_measured")
                else "derived_unverified"),
        },
    }
    measured_norm = summary_for_measured("normalized_formal_exposure_measured")
    measured_default = summary_for_measured("default_size_aligned_measured")
    if measured_norm and measured_default:
        diffs = []
        for shape in shapes:
            a = shape["normalized_formal_exposure_measured"]["mean_luma"]
            b = shape["default_size_aligned_measured"]["mean_luma"]
            diffs.append(abs(b / a - 1.0) * 100.0)
        summary["default_vs_normalized_measured_max_abs_relative_difference_pct"] = max(diffs)
        summary["default_vs_normalized_measured_relative_difference_pct_by_shape"] = {
            shape["shape_label"]: abs(
                shape["default_size_aligned_measured"]["mean_luma"] /
                shape["normalized_formal_exposure_measured"]["mean_luma"] - 1.0) * 100.0
            for shape in shapes
        }
    supplementary_audits = []
    if normalized_formal_dir:
        supplementary_audits.append(_measurement_run_audit(
            normalized_formal_dir, "normalized_formal_real_size", True))
    if default_aligned_dir:
        supplementary_audits.append(_measurement_run_audit(
            default_aligned_dir, "default_size_aligned_real_size", False))
    if supplementary_audits:
        supplementary_audit = {
            "render_count": sum(a["render_count"] for a in supplementary_audits),
            "runs": supplementary_audits,
            "all_logs_20_render_threads": all(
                a["all_logs_20_render_threads"] for a in supplementary_audits),
            "all_preflight_verified": all(
                a["thread_preflight_verified"] for a in supplementary_audits),
            "all_scales_xy_2x_z_1_physical_4x_reference": all(
                a["all_cases_xy_2x_z_1_and_physical_4x_reference"]
                for a in supplementary_audits),
            "all_exposures_match_requested": all(
                a["all_exposures_match_cases"] for a in supplementary_audits),
            "note": ("New supplementary isolated Maya 2027 / RenderMan 28 RIS renders; "
                     "no existing 40 research render was repeated."),
        }
    else:
        supplementary_audit = existing_ns.get("supplementary_audit")
    del summary["after_controlled_source_exposure"]
    source_render_counts = 0
    for run_dir in (only_size_dir, only_exposure_dir, joint_dir):
        raw, _, _ = load_run(run_dir)
        source_render_counts += len(raw["measurements"])
    logs = []
    for run_dir in (only_size_dir, only_exposure_dir, joint_dir):
        logs_dir = os.path.join(run_dir, "logs")
        if os.path.isdir(logs_dir):
            logs.extend(os.path.join(logs_dir, name) for name in sorted(os.listdir(logs_dir))
                        if re.match(r"render_.*_f\d+\.log$", name))
    # derived formal size-aligned cases (not rendered; reproduction input)
    derived_cases = []
    shift_ev = -math.log2(ratio)
    for label in order:
        shape = next(item for item in historical["shapes"] if item["shape_label"] == label)
        w, h = float(shape["width_cm"]), float(shape["height_cm"])
        arnold = baseline[label]
        derived_cases.append({
            "id": "real_renderman_size_aligned_%s" % label,
            "renderer": "renderman",
            "role": "real_size_size_aligned_derived",
            "mode": "normalized",
            "shape_label": label,
            "source_arnold_case_id": arnold["case_id"],
            "intensity": 1.0,
            "exposure": float(arnold["exposure"]) + shift_ev,
            "source_exposure": float(arnold["exposure"]),
            "reference_width_cm": w,
            "reference_height_cm": h,
            "reference_area_cm2": w * h,
            "scale_x": 2.0 * w,
            "scale_y": 2.0 * h,
            "scale_z": 1.0,
            "physical_width_cm": 2.0 * w,
            "physical_height_cm": 2.0 * h,
            "physical_area_cm2": 4.0 * w * h,
            "light_width_cm": 2.0 * w,
            "light_height_cm": 2.0 * h,
            "light_area_cm2": 4.0 * w * h,
            "status": "derived_not_rendered",
        })
    payload = {
        "schema": "maya_light_lab_renderman_real_size_validation_v2",
        "description": (
            "Real-size cm scene (10x10 cm diffuse card, light at ~34.4 cm). Before: "
            "published RenderMan same-transform-scale runs with the legacy factor. "
            "After: controlled size-aligned runs at xy scale x2 with source exposure, "
            "measured formal normalized constant exposure, measured size-aligned "
            "default areaNormalize=False multi-area conversion, and geometry-based "
            "numeric validation."),
        "status": (
            "size_aligned_validated_normalized_and_default_multi_area"
            if measured_norm and measured_default else
            "size_aligned_validated_normalized; default_derived_unverified"),
        "reference_vs_physical_area": {
            "reference_area_cm2": "Nominal light width_cm * height_cm from the source Arnold transform scale convention.",
            "physical_area_cm2": "Actual emitting rectangle area after size mapping: reference_area_cm2 * 4.",
            "reference_area_to_physical_area_factor": 4.0,
            "scale_multiplier": {"x": 2.0, "y": 2.0, "z": 1.0},
        },
        "constants_used": {
            "arnold_per_renderman_normalized": ratio,
            "historical_legacy_same_scale_k": legacy_k,
            "default_size_aligned_per_reference_area_cm2": ratio * 4.0,
            "default_derived_per_reference_area_cm2": ratio * 4.0,
        },
        "historical_arnold_reference": "data/real_size_validation.json (legacy top-level fields, frozen)",
        "shapes": shapes,
        "summary": summary,
        "derived_size_aligned_cases": derived_cases,
        "historical_before_size_correction": legacy,
        "offline_audit": {
            "research_render_count": source_render_counts,
            "runs": ["only_size_scale2x_formal_exp", "only_exposure_scale1_source_exposure",
                     "joint_scale2x_source_exposure"],
            "all_logs_20_render_threads": _all_logs_have_20_threads(logs),
            "thread_limit": 20,
            "note": "Existing isolated research renders/PFMs were re-analysed offline; no new render was started.",
        },
        "supplementary_audit": supplementary_audit,
    }
    # preserve existing case sections on regeneration and add the new case lists
    target = os.path.join(out_dir, "real_size_validation.json")
    existing = read_json_or_none(target)
    existing_cases = None
    if isinstance(existing, dict):
        existing_cases = ((existing.get("renderers") or {}).get("renderman") or {}).get("cases")
    cases_section = dict(existing_cases or {})
    if normalized_formal_dir:
        case_path = os.path.join(normalized_formal_dir, "input", "cases_renderman.json")
        if os.path.isfile(case_path):
            cases_section["size_aligned_normalized_formal"] = _read_case_file(case_path)
    if default_aligned_dir:
        case_path = os.path.join(default_aligned_dir, "input", "cases_renderman.json")
        if os.path.isfile(case_path):
            cases_section["size_aligned_default"] = _read_case_file(case_path)
    if cases_section:
        payload["cases"] = cases_section
    merge_namespace(target, "renderers", "renderman", payload)
    return payload


def curate_geometry(default_dir, normalized_dir, out_dir, ratio, legacy_k,
                    new_normalized_dir=None, new_default_dir=None):
    target = os.path.join(out_dir, "area_geometry.json")
    existing_doc = read_json_or_none(target)
    existing_ns = ((existing_doc or {}).get("renderers") or {}).get("renderman") or {}
    historical = read_json(os.path.join(ROOT, "data", "area_geometry.json"))
    baseline = {}
    for axis_rows in historical["modes"]["arnold_norm_true"]["conditions"].values():
        for item in axis_rows:
            baseline[item["condition_label"]] = item
    order = list(baseline.keys())
    loaded = {}
    for mode, run_dir in (("default", default_dir), ("normalized", normalized_dir)):
        raw, cases, _ = load_run(run_dir)
        rows = {}
        for rec in raw["measurements"]:
            case = cases[rec["case_id"]]
            label = case["condition_label"]
            row = slim_record(rec, case)
            rows[label] = row
        loaded[mode] = rows
    modes_out = {}
    for mode in ("default", "normalized"):
        rows = loaded[mode]
        ref = rows["ref_side2_d8_a0"]
        ref_ratio = ref["measured_mean_luma"] / baseline["ref_side2_d8_a0"]["mean_luma"]
        by_axis = {}
        for label in order:
            row = rows[label]
            base = baseline[label]
            ratio_to_arnold = row["measured_mean_luma"] / base["mean_luma"]
            item = {
                "condition_label": label,
                "axis": base["axis"],
                "width_cm": row.get("light_width_cm"),
                "distance_cm": row.get("distance_cm"),
                "incidence_angle_deg": row.get("incidence_angle_deg"),
                "area_cm2": row.get("light_area_cm2"),
                "intensity": row["intensity"],
                "exposure": row["exposure"],
                "native_effective": row["native_effective"],
                "mean_luma": row["measured_mean_luma"],
                "arnold_baseline_mean_luma": base["mean_luma"],
                "ratio_to_arnold_default": ratio_to_arnold,
                "response_vs_reference_condition": row["measured_mean_luma"] / ref["measured_mean_luma"],
                "exr_relpath": row["exr_relpath"],
                "exr_sha256": row["exr_sha256"],
            }
            by_axis.setdefault(base["axis"], []).append(item)
        for axis, items in by_axis.items():
            for item in items:
                item["ratio_change_vs_reference_pct"] = (
                    item["ratio_to_arnold_default"] / ref_ratio - 1.0) * 100.0
        axis_summaries = {}
        for axis, items in by_axis.items():
            deviations = [item["ratio_change_vs_reference_pct"] for item in items]
            axis_summaries[axis] = {
                "conditions": [item["condition_label"] for item in items],
                "ratio_to_arnold_reference_condition": ref_ratio,
                "response_vs_reference_range": [
                    min(item["response_vs_reference_condition"] for item in items),
                    max(item["response_vs_reference_condition"] for item in items),
                ],
                "ratio_change_vs_reference_pct_range": [min(deviations), max(deviations)],
                "max_abs_ratio_change_vs_reference_pct": max(abs(v) for v in deviations),
            }
        modes_out[mode] = {
            "renderer": "renderman",
            "measurement_scope": "same_transform_scale_historical_before_size_correction",
            "reference_condition": "ref_side2_d8_a0",
            "reference_mean_luma": ref["measured_mean_luma"],
            "reference_ratio_to_arnold_default_pct": (ref_ratio - 1.0) * 100.0,
            "conditions": by_axis,
            "axis_summaries": axis_summaries,
        }
    max_mode_diff = 0.0
    for label in order:
        a = loaded["default"][label]["measured_mean_luma"]
        b = loaded["normalized"][label]["measured_mean_luma"]
        max_mode_diff = max(max_mode_diff, abs(a / b - 1.0))
    # Numeric size-convention derivation for each geometry condition.
    numeric_rows = {}
    for label in order:
        row = loaded["normalized"][label]
        base = baseline[label]
        side = float(row.get("light_width_cm"))
        angle = float(row.get("incidence_angle_deg") or 0.0)
        distance = float(row.get("distance_cm") or 8.0)
        if base["axis"] == "incidence_angle":
            position = (distance * math.sin(math.radians(angle)), 0.0,
                        distance * math.cos(math.radians(angle)))
            rotation = (0.0, angle, 0.0)
        else:
            position = (0.0, 0.0, distance)
            rotation = (0.0, 0.0, 0.0)
        rm_kernel_legacy = rsize.kernel_average(
            position, rotation, side, side, GEOMETRY_VIEW_WIDTH)
        arn_kernel = rsize.kernel_average(
            position, rotation, 2.0 * side, 2.0 * side, GEOMETRY_VIEW_WIDTH)
        kernel_ratio = rm_kernel_legacy / arn_kernel
        legacy_numeric_ratio = kernel_ratio * ratio / legacy_k
        measured_row = next(
            item for items in modes_out["normalized"]["conditions"].values()
            for item in items if item["condition_label"] == label)
        measured_ratio = measured_row["ratio_to_arnold_default"]
        numeric_rows[label] = {
            "condition_label": label,
            "axis": base["axis"],
            "reference_width_cm": side,
            "legacy_render_man_physical_side_cm": side,
            "arnold_physical_side_cm": 2.0 * side,
            "render_man_avg_kernel_legacy_same_scale": rm_kernel_legacy,
            "arnold_avg_kernel_physical_2x": arn_kernel,
            "numeric_legacy_ratio_to_arnold": legacy_numeric_ratio,
            "measured_legacy_ratio_to_arnold": measured_ratio,
            "numeric_model_residual_pct": (measured_ratio / legacy_numeric_ratio - 1.0) * 100.0,
            "predicted_ratio_after_size_mapping": 1.0,
            "empirical_corrected_ratio_estimate": measured_ratio / legacy_numeric_ratio,
            "size_mapping_xy_multiplier": 2.0,
            "corrected_render_man_physical_side_cm": 2.0 * side,
            "validation_status": "derived_from_measured_same_scale_sweep_and_numeric_kernel_not_directly_rendered_at_2x",
        }
    residuals = [row["numeric_model_residual_pct"] for row in numeric_rows.values()]
    size_aligned_sweep = existing_ns.get("size_aligned_correction_sweep")
    supplementary_audits = []
    if new_normalized_dir or new_default_dir:
        measured_modes = {}
        for kind, run_dir in (("normalized", new_normalized_dir), ("default", new_default_dir)):
            if not run_dir:
                continue
            rows = _geometry_run_map(run_dir)
            conditions = {}
            for label in order:
                row = rows[label]
                base = baseline[label]
                arnold_mean = float(base["mean_luma"])
                rel_pct = (row["mean_luma"] / arnold_mean - 1.0) * 100.0
                conditions[label] = {
                    "condition_label": label,
                    "axis": base["axis"],
                    "reference_width_cm": row.get("reference_width_cm"),
                    "physical_width_cm": row.get("physical_width_cm"),
                    "reference_area_cm2": row.get("reference_area_cm2"),
                    "physical_area_cm2": row.get("physical_area_cm2"),
                    "distance_cm": row.get("distance_cm"),
                    "incidence_angle_deg": row.get("incidence_angle_deg"),
                    "intensity": row["intensity"],
                    "exposure": row["exposure"],
                    "native_effective": row["native_effective"],
                    "measured_mean_luma": row["mean_luma"],
                    "historical_arnold_baseline_mean_luma": arnold_mean,
                    "ratio_to_arnold": row["mean_luma"] / arnold_mean,
                    "relative_pct": rel_pct,
                    "numeric_predicted_ratio_after_size_mapping": 1.0,
                    "numeric_model_residual_pct": numeric_rows[label]["numeric_model_residual_pct"],
                    "measured_minus_numeric_model_residual_pct": (
                        rel_pct - numeric_rows[label]["numeric_model_residual_pct"]),
                    "exr_relpath": row.get("exr_relpath"),
                    "exr_sha256": row.get("exr_sha256"),
                    "pfm_sha256": row.get("pfm_sha256"),
                }
            errors = [conditions[label]["relative_pct"] for label in order]
            mode_summary = {
                "max_abs_relative_error_pct": max(abs(v) for v in errors),
                "mean_abs_relative_error_pct": sum(abs(v) for v in errors) / len(errors),
                "relative_error_pct_by_condition": {
                    label: conditions[label]["relative_pct"] for label in order},
                "max_abs_measured_minus_numeric_model_residual_pct": max(
                    abs(conditions[label]["measured_minus_numeric_model_residual_pct"])
                    for label in order),
            }
            measured_modes[kind] = {
                "run_label": "geometry_size_aligned_%s" % kind,
                "area_normalize": kind == "normalized",
                "conditions": conditions,
                "summary": mode_summary,
            }
            supplementary_audits.append(_measurement_run_audit(
                run_dir, "geometry_size_aligned_%s" % kind, kind == "normalized"))
        mode_comparison = None
        if "normalized" in measured_modes and "default" in measured_modes:
            diffs = {}
            for label in order:
                a = measured_modes["normalized"]["conditions"][label]["measured_mean_luma"]
                b = measured_modes["default"]["conditions"][label]["measured_mean_luma"]
                diffs[label] = abs(b / a - 1.0) * 100.0
            mode_comparison = {
                "relative_difference_pct_by_condition": diffs,
                "max_abs_relative_difference_pct": max(diffs.values()),
            }
        size_aligned_sweep = {
            "status": ("measured_validated_both_modes" if len(measured_modes) == 2
                       else "measured_validated_normalized; default_missing"),
            "previous_status": (
                "derived_from_measured_same_scale_sweep_and_numeric_kernel_not_directly_rendered_at_2x"),
            "description": (
                "Direct size-aligned 2x geometry sweep for normalized and default "
                "modes at xy scale x2, z unchanged; reference and physical area "
                "metadata and single mapping applied once."),
            "constants_used": {
                "normalized_constant": ratio,
                "default_per_reference_area_cm2_factor": ratio * 4.0,
            },
            "modes": measured_modes,
            "mode_comparison": mode_comparison,
            "supplementary_audit": {
                "render_count": sum(a["render_count"] for a in supplementary_audits),
                "runs": supplementary_audits,
                "all_logs_20_render_threads": all(
                    a["all_logs_20_render_threads"] for a in supplementary_audits),
                "all_preflight_verified": all(
                    a["thread_preflight_verified"] for a in supplementary_audits),
                "all_scales_xy_2x_z_1_physical_4x_reference": all(
                    a["all_cases_xy_2x_z_1_and_physical_4x_reference"]
                    for a in supplementary_audits),
                "all_exposures_match_requested": all(
                    a["all_exposures_match_cases"] for a in supplementary_audits),
                "note": ("New supplementary isolated Maya 2027 / RenderMan 28 RIS "
                         "renders; previous same-scale sweep was not repeated."),
            },
        }
    size_correction = {
        "status": ("measured_validated_both_modes_plus_numeric_derivation"
                   if size_aligned_sweep else
                   "derived_numerically_validated_for_same_scale_sweep; corrected_2x_geometry_sweep_not_directly_rendered"),
        "previous_status": "derived_numerically_validated_for_same_scale_sweep; corrected_2x_geometry_sweep_not_directly_rendered",
        "constants_used": {
            "normalized_constant": ratio,
            "legacy_same_scale_k": legacy_k,
        },
        "formula": (
            "Legacy ratio = (C_R/C_A) * K_avg(RM side) / (K_avg(ARN 2*side) * k_legacy). "
            "After size mapping RM physical side = 2*side and J_R = J_A/(C_R/C_A), so "
            "the predicted normalized ratio to Arnold is 1.0; measured/model residual "
            "quantifies numeric kernel model accuracy. Default mode additionally uses "
            "reference area x4 -> physical area with areaNormalize=False and exposure "
            "J_R = J_A / (C_R/C_A * physical_area_cm2 / reference_area_cm2 per unit)."),
        "conditions": numeric_rows,
        "summary": {
            "max_abs_numeric_model_residual_pct": max(abs(v) for v in residuals),
            "predicted_ratio_after_size_mapping_to_arnold": 1.0,
            "direct_size_aligned_geometry_sweep_renders": (
                sum(a["render_count"] for a in supplementary_audits)
                if supplementary_audits else 0),
            "direct_size_aligned_geometry_sweep_renders_by_mode": {
                kind: mode["summary"] for kind, mode in
                ((size_aligned_sweep or {}).get("modes") or {}).items()
            } if size_aligned_sweep else {},
            "note": (
                "Size-aligned geometry sweep measured directly in both modes at xy "
                "scale x2, z unchanged; prior same-scale sweep retained for history."
                if supplementary_audits else
                "Normalized size alignment is directly validated by the real_cm 8-shape "
                "and real-scene A-D controlled renders; this geometry sweep itself was "
                "not re-rendered at 2x."),
        },
    }
    summary = {
        "default_vs_normalized_max_abs_relative_mean_difference": max_mode_diff,
        "reference_ratio_to_arnold_pct": modes_out["default"]["reference_ratio_to_arnold_default_pct"],
        "axis_max_abs_ratio_change_pct": {
            axis: modes_out["default"]["axis_summaries"][axis]["max_abs_ratio_change_vs_reference_pct"]
            for axis in ("area", "distance", "incidence_angle")
        },
        "legacy_measurement_scope": "same_transform_scale_before_size_correction",
        "numeric_size_correction_max_abs_residual_pct": size_correction["summary"]["max_abs_numeric_model_residual_pct"],
        "predicted_ratio_after_size_mapping_to_arnold": 1.0,
        "size_aligned_geometry_status": (
            size_aligned_sweep["status"] if size_aligned_sweep else "derived_not_rendered"),
    }
    if size_aligned_sweep:
        modes = size_aligned_sweep.get("modes") or {}
        if "normalized" in modes:
            summary["size_aligned_normalized_max_abs_relative_error_pct"] = modes[
                "normalized"]["summary"]["max_abs_relative_error_pct"]
        if "default" in modes:
            summary["size_aligned_default_max_abs_relative_error_pct"] = modes[
                "default"]["summary"]["max_abs_relative_error_pct"]
        if size_aligned_sweep.get("mode_comparison"):
            summary["size_aligned_default_vs_normalized_max_abs_relative_pct"] = (
                size_aligned_sweep["mode_comparison"]["max_abs_relative_difference_pct"])
    payload = {
        "schema": "maya_light_lab_renderman_geometry_v1",
        "description": (
            "Synthetic 40x40 cm gray diffuse card, 3 cm orthographic view, direct "
            "lighting only, 256x256 linear EXR. Measured modes use source transform "
            "scale (legacy same-scale sweep); numeric size-convention analysis shows "
            "the axis variation is explained by the 2x Arnold vs RenderMan physical "
            "size convention."),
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
        "historical_arnold_reference": "data/area_geometry.json mode arnold_norm_true (legacy top-level, frozen)",
        "modes": modes_out,
        "size_correction": size_correction,
        "size_aligned_correction_sweep": size_aligned_sweep,
        "summary": summary,
    }
    target = os.path.join(out_dir, "area_geometry.json")
    existing = read_json_or_none(target)
    existing_cases = None
    if isinstance(existing, dict):
        existing_cases = ((existing.get("renderers") or {}).get("renderman") or {}).get("cases")
    cases_section = dict(existing_cases or {})
    if new_normalized_dir:
        case_path = os.path.join(new_normalized_dir, "input", "cases_renderman.json")
        if os.path.isfile(case_path):
            cases_section["size_aligned_normalized_formal"] = _read_case_file(case_path)
    if new_default_dir:
        case_path = os.path.join(new_default_dir, "input", "cases_renderman.json")
        if os.path.isfile(case_path):
            cases_section["size_aligned_default"] = _read_case_file(case_path)
    if cases_section:
        payload["cases"] = cases_section
    merge_namespace(target, "renderers", "renderman", payload)
    return payload


def curate_dome(illum_dir, orient_dir, hist_orientation_pfm_dir, out_dir):
    raw, cases, reports = load_run(illum_dir)
    historical = read_json(os.path.join(ROOT, "data", "dome_calibration.json"))
    hist_fits = historical["illumination"]["fits"]
    groups = {}
    for rec in raw["measurements"]:
        case = cases.get(rec["case_id"]) or rec.get("requested") or {}
        groups.setdefault(case.get("material", rec.get("material")), []).append((rec, case))
    fits = {}
    comparisons = {}
    for material, items in groups.items():
        js, ys, colors = [], [], []
        for rec, case in items:
            j = float(rec["intensity"]) * (2.0 ** float(rec["exposure"]))
            js.append(j)
            ys.append(float(rec["stats"]["full"]["mean_luma"]))
            colors.append(case.get("color", [1.0, 1.0, 1.0]))
        denom = sum(j * j for j in js)
        h_luma = sum(j * y for j, y in zip(js, ys)) / denom
        rel = [(h_luma * j - y) / y for j, y in zip(js, ys)]
        channels = {}
        for idx, ch in enumerate(("r", "g", "b")):
            vals = []
            for (rec, case), j in zip(items, js):
                v = float(rec["stats"]["full"]["mean_rgb"][idx])
                if material == "color":
                    v /= float(case["color"][idx])
                vals.append(v)
            hc = sum(j * v for j, v in zip(js, vals)) / denom
            channels[ch] = {"h": hc, "max_abs_rel_error": max(abs((hc * j - v) / v) for j, v in zip(js, vals))}
        recs = []
        for (rec, case) in items:
            row = slim_record(rec, case)
            row["mean_rgb"] = rec["stats"]["full"]["mean_rgb"]
            row["mean_luma"] = rec["stats"]["full"]["mean_luma"]
            row["exposure_applies"] = rec.get("exposure_applies")
            recs.append(row)
        fits[material] = {
            "sample_count": len(items),
            "exposure_applies": all(bool(rec.get("exposure_applies", True)) for rec, _ in items),
            "native_effective": js,
            "mean_luma": ys,
            "h_luma": h_luma,
            "max_abs_rel_error": max(abs(x) for x in rel),
            "mean_abs_rel_error": sum(abs(x) for x in rel) / len(rel),
            "channels": channels,
            "cases": recs,
        }
        arnold_h = hist_fits[material]["arnold"]["normalize=true"]["h_luma"]
        arnold_channels = hist_fits[material]["arnold"]["normalize=true"]["channels"]
        vray_h = hist_fits[material]["vray"]["default"]["h_luma"]
        comparisons[material] = {
            "arnold_historical_h_luma": arnold_h,
            "vray_historical_h_luma": vray_h,
            "relative_to_arnold_default": h_luma / arnold_h,
            "relative_deviation_vs_arnold_pct": (h_luma / arnold_h - 1.0) * 100.0,
            "relative_deviation_vs_vray_pct": (h_luma / vray_h - 1.0) * 100.0,
            "channel_h_relative_to_arnold_default": (
                {ch: channels[ch]["h"] / arnold_channels[ch]["h"] for ch in ("r", "g", "b")}
                if material == "color" else None),
        }
    raw_orient, cases_orient, _ = load_run(orient_dir)
    orient_metrics = {}
    orientations = {}
    for rec in raw_orient["measurements"]:
        yaw = float(rec["yaw_world_degrees"])
        pfm_path = rec.get("pfm_path")
        if not pfm_path or not os.path.isfile(pfm_path):
            pfm_path = os.path.join(orient_dir, "pfm", "renderman_orientation", "%s.pfm" % rec["case_id"])
        w, h, rgb = read_pfm(pfm_path)
        orientations[yaw] = list(rgb)
        orient_metrics[str(yaw)] = {
            "case_id": rec["case_id"],
            "yaw_world_degrees": yaw,
            "readback": rec.get("keyframe_readback"),
            "mean_luma": rec["stats"]["full"]["mean_luma"],
            "exr_relpath": rec.get("exr_relpath"),
            "exr_sha256": rec.get("exr_sha256"),
        }
    def compare_rgb(a, b):
        channels = len(a)
        mean_abs = sum(abs(x - y) for x, y in zip(a, b)) / channels
        max_abs = max(abs(x - y) for x, y in zip(a, b))
        l1 = sum(abs(x - y) for x, y in zip(a, b)) / max(sum(abs(y) for y in b), 1e-30)
        la, lb = luma_list(a), luma_list(b)
        n = len(la)
        ma, mb = sum(la) / n, sum(lb) / n
        cov = sum((x - ma) * (y - mb) for x, y in zip(la, lb))
        va = sum((x - ma) ** 2 for x in la)
        vb = sum((y - mb) ** 2 for y in lb)
        pearson = cov / math.sqrt(va * vb) if va > 0 and vb > 0 else None
        return {
            "pixel_count": n,
            "mean_abs_diff": mean_abs,
            "max_abs_diff": max_abs,
            "l1_relative_to_reference": l1,
            "luma_pearson": pearson,
        }
    yaws = sorted(orientations.keys())
    rotation = compare_rgb(orientations[yaws[-1]], orientations[yaws[0]]) if len(yaws) >= 2 else None
    vs_vray = None
    if hist_orientation_pfm_dir and os.path.isdir(hist_orientation_pfm_dir):
        vs_vray = {}
        for yaw in yaws:
            ref_path = os.path.join(hist_orientation_pfm_dir, "ori_vray_yaw%g.pfm" % yaw)
            if os.path.isfile(ref_path):
                w, h, ref = read_pfm(ref_path)
                vs_vray["yaw_%g" % yaw] = compare_rgb(orientations[yaw], list(ref))
    max_dev = max(abs(v["relative_deviation_vs_arnold_pct"]) for v in comparisons.values())
    output = {
        "schema": "maya_light_lab_renderman_dome_v1",
        "scope": {
            "luminance_proxy": "full-frame mean of Rec.709-weighted raw linear EXR RGB (not ACEScg physical luminance)",
            "illumination_scene": "lab gray diffuse card (albedo 0.5), orthographic camera, direct dome lighting, GI off",
            "orientation_scene": "perspective camera inside the dome, rendered HDRI background only",
            "hdr_color_space": raw.get("hdr_color_space"),
            "hdr_asset": raw.get("hdr_asset"),
            "hdri_wiring": "native PxrDomeLight.lightColorMap equirectangular filename; colorMapGamma=(1,1,1); colorMapSaturation=1",
        },
        "illumination": {
            "run_id": "renderman_dome_illumination",
            "case_count": raw.get("case_count"),
            "fits": fits,
            "comparisons": comparisons,
            "summary": {"max_abs_deviation_from_arnold_pct": max_dev},
        },
        "orientation": {
            "run_id": "renderman_dome_orientation",
            "case_count": raw_orient.get("case_count"),
            "yaw_baseline_degrees": -90.0,
            "yaws_world_degrees": yaws,
            "cases": orient_metrics,
            "rotation_change_last_vs_first": rotation,
            "against_vray_historical_reference": vs_vray,
            "against_vray_reference_note": (
                "Pixel comparison uses the frozen historical V-Ray orientation PFMs supplied through "
                "--historical-orientation-pfm-dir; omitted if not supplied."
                if vs_vray is None else
                "Compared against frozen historical V-Ray yaw PFMs supplied through --historical-orientation-pfm-dir."
            ),
        },
    }
    merge_namespace(
        os.path.join(out_dir, "dome_calibration.json"),
        "renderers", "renderman", output)
    return output



def _scene_pfm_path(run_dir, condition):
    for rel in ("pfm_static/rm/rm_%s.pfm" % condition, "pfm/rm/rm_%s.pfm" % condition):
        path = os.path.join(run_dir, rel)
        if os.path.isfile(path):
            return path
    return None


def _scene_metrics(run_dir, hist, arnold_pfm_dir=None):
    pfm_dir = None
    arnold_dir = arnold_pfm_dir or os.path.join(run_dir, "pfm_static", "arnold")
    hist_images = hist["gi_af_matrix"]["images"]["arnold"]
    conditions = hist["gi_af_matrix"]["metadata"]["conditions"]
    images = {}
    rows = []
    for name in ("A", "B", "C", "D"):
        pfm = _scene_pfm_path(run_dir, name)
        if not pfm:
            raise FileNotFoundError("RenderMan real-scene PFM missing: %s" % pfm)
        w, h, rgb = read_pfm(pfm)
        images[name] = list(rgb)
        la = luma_list(rgb)
        mean_y = sum(la) / len(la)
        arnold_mean = hist_images[name]["meanY"]
        row = {
            "condition": name,
            "description": conditions[name],
            "resolution": [w, h],
            "pixels": w * h,
            "renderman_meanY": mean_y,
            "historical_arnold_meanY": arnold_mean,
            "relative_to_historical_arnold_pct": (mean_y / arnold_mean - 1.0) * 100.0,
            "renderman_meanRGB": [
                sum(rgb[i::3]) / (len(rgb) // 3) for i in range(3)
            ],
            "historical_arnold_meanRGB": hist_images[name]["meanRGB"],
            "pfm_sha256": sha256_file(pfm),
        }
        if pfm_dir is None and os.path.isdir(os.path.join(run_dir, "pfm_static", "rm")):
            pfm_dir = os.path.join(run_dir, "pfm_static", "rm")
        if arnold_dir:
            arnold_pfm = os.path.join(arnold_dir, "arnold_%s.pfm" % name)
            if os.path.isfile(arnold_pfm):
                aw, ah, argb = read_pfm(arnold_pfm)
                row["spatial_vs_historical_arnold"] = spatial_metrics(images[name], list(argb))
        rows.append(row)
    additivity = None
    if all(name in images for name in ("A", "B", "C", "D")):
        ra, rb, rc, rd = images["A"], images["B"], images["C"], images["D"]
        n = len(rd)
        max_abs = 0.0
        sum_abs = 0.0
        gt = 0
        for i in range(n):
            diff = rd[i] - (ra[i] + rb[i] + rc[i])
            abs_d = abs(diff)
            if abs_d > max_abs:
                max_abs = abs_d
            sum_abs += abs_d
            if abs_d > 1e-6:
                gt += 1
        additivity = {
            "formula": "D - (A + B + C) per RGB channel",
            "max_abs_diff": max_abs,
            "mean_abs_diff": sum_abs / n,
            "channels_above_1e-6": gt,
            "total_channels": n,
        }
    return {"conditions": rows, "images": images, "additivity": additivity}


def _scene_lights_for_conversion(build, ratio, size_mapping):
    source_lights = build.get("source_lights") or []
    lights = []
    for item in build.get("lights", []) if build else []:
        role = item["role"]
        source = next((s for s in source_lights if s["role"] == role), None)
        reference_scale = (source or {}).get("scale") or item.get("scale")
        if reference_scale is None:
            reference_scale = item.get("reference_scale")
        applied = rsize.apply_size_mapping(reference_scale, size_mapping)
        source_exp = item.get("source_exposure")
        if source_exp is None:
            source_exp = (source or {}).get("source_exposure")
        source_int = item.get("source_intensity", (source or {}).get("source_intensity", 1.0))
        exposure = math.log2(float(source_int) * (2.0 ** float(source_exp)) / float(ratio))
        lights.append({
            "role": role,
            "reference_scale": reference_scale,
            "applied_scale": applied,
            "reference_area_cm2": float(reference_scale[0]) * float(reference_scale[1]),
            "physical_area_cm2": applied[0] * applied[1],
            "source_exposure": source_exp,
            "source_intensity": source_int,
            "exposure_renderman": exposure,
            "areaNormalize": item.get("areaNormalize", True),
            "color": item.get("channel"),
            "in_default_light_set": item.get("in_default_light_set", True),
        })
    return lights


def _formal_real_scene_run_audit(run_dir, ratio, size_mapping, expected_scene_sha):
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
    if not os.path.isfile(manifest_path):
        manifest_path = os.path.join(run_dir, "json", "manifest.json")
    manifest = read_json(manifest_path)
    build_path = os.path.join(run_dir, "json", "build_report.json")
    if not os.path.isfile(build_path):
        build_path = os.path.join(run_dir, "build_report.json")
    build = read_json(build_path)
    settings = build.get("renderer_settings", {}) or {}
    hooks = settings.get("readback_globals_pre") or {}
    hook_present = bool(hooks) and any(
        isinstance(value, str) and "install_thread_limit" in value
        for value in hooks.values())
    logs = [os.path.join(run_dir, "logs", "render_%s.log" % name)
            for name in ("A", "B", "C", "D")]
    observed = _observed_render_threads(logs)
    lights = []
    max_scale_err = 0.0
    max_z_err = 0.0
    max_exp_err = 0.0
    max_area_err = 0.0
    for item in build.get("lights", []):
        reference_scale = item.get("reference_scale") or item.get("source_scale")
        applied = item.get("applied_scale") or item.get("scale")
        source_exp = float(item.get("source_exposure", 0.0))
        source_intensity = float(item.get("source_intensity", 1.0))
        expected_scale = rsize.apply_size_mapping(reference_scale, size_mapping)
        expected_exposure = math.log2(
            source_intensity * (2.0 ** source_exp) / float(ratio))
        expected_ref_area = float(reference_scale[0]) * float(reference_scale[1])
        expected_phys_area = expected_scale[0] * expected_scale[1]
        max_scale_err = max(max_scale_err, abs(float(applied[0]) - expected_scale[0]),
                            abs(float(applied[1]) - expected_scale[1]))
        max_z_err = max(max_z_err, abs(float(applied[2]) - 1.0))
        max_exp_err = max(max_exp_err, abs(float(item["exposure_renderman"]) - expected_exposure))
        max_area_err = max(max_area_err, abs(float(item["physical_area_cm2"]) - 4.0 * expected_ref_area))
        lights.append({
            "role": item["role"],
            "reference_scale": reference_scale,
            "applied_scale": applied,
            "reference_area_cm2": item.get("reference_area_cm2", expected_ref_area),
            "physical_area_cm2": item.get("physical_area_cm2", expected_phys_area),
            "source_exposure": source_exp,
            "exposure_renderman": item["exposure_renderman"],
            "expected_exposure_renderman": expected_exposure,
            "areaNormalize": item.get("areaNormalize"),
        })
    guard_ok = True
    condition_obs = {}
    for name in ("A", "B", "C", "D"):
        condition = (manifest.get("conditions") or {}).get(name) or {}
        guard = condition.get("thread_guard") or {}
        condition_obs[name] = {
            "guard_ok": bool(guard.get("ok")),
            "observed": guard.get("observed"),
            "exposure_sha256": condition.get("exr_sha256"),
            "pfm_sha256": sha256_file(condition["pfm_path"])
            if condition.get("pfm_path") and os.path.isfile(condition["pfm_path"]) else None,
        }
        if not guard.get("ok"):
            guard_ok = False
    return {
        "label": "formal_exposure_scale2x_z_unchanged_real_scene",
        "render_count": len([c for c in (manifest.get("conditions") or {}) if c in "ABCD"]),
        "observed_render_threads": sorted(set(observed)),
        "all_logs_20_render_threads": bool(observed) and all(v == 20 for v in observed),
        "thread_guard_all_conditions_ok": guard_ok,
        "thread_limit_preflight": settings.get("thread_limit"),
        "pre_render_hook_readback_present": hook_present,
        "thread_preflight_verified": settings.get("thread_limit") == 20 and hook_present,
        "conversion_factor": build.get("conversion_factor_arnold_per_renderman"),
        "conversion_factor_matches": abs(
            float(build.get("conversion_factor_arnold_per_renderman", 0.0)) - float(ratio)) < 1e-12,
        "conversion_status": build.get("conversion_status"),
        "source_scene_sha256": manifest.get("source_scene_sha256"),
        "source_scene_sha256_after": manifest.get("source_scene_sha256_after"),
        "source_scene_matches_historical": (
            manifest.get("source_scene_sha256") == expected_scene_sha
            and manifest.get("source_scene_sha256_after") == expected_scene_sha),
        "source_scene_unchanged": bool(manifest.get("source_scene_unchanged")),
        "all_area_normalize_true": all(item.get("areaNormalize") is True for item in lights),
        "scale_readback_z_values": sorted({round(float(item["applied_scale"][2]), 9) for item in lights}),
        "max_xy_scale_error": max_scale_err,
        "max_z_scale_error": max_z_err,
        "max_exposure_error": max_exp_err,
        "max_physical_area_error_cm2": max_area_err,
        "all_lights_xy_2x_z_1": max_scale_err < 1e-9 and max_z_err < 1e-9,
        "all_exposures_formal_formula": max_exp_err < 1e-9,
        "single_mapping_no_double_compensation": (
            max_scale_err < 1e-9 and max_z_err < 1e-9 and max_area_err < 1e-9
            and max_exp_err < 1e-9
            and abs(float(build.get("reference_area_to_physical_area_factor", 0.0)) - 4.0) < 1e-12),
        "lights": lights,
        "conditions": condition_obs,
        "manifest_thread_limits": {
            "renderman_limit": ((manifest.get("thread_limits") or {}).get(
                "renderman") or {}).get("limit"),
            "pre_render_readback_present": bool(((manifest.get("thread_limits") or {}).get(
                "renderman") or {}).get("pre_render_readback")),
            "verified_before_render": bool(((manifest.get("thread_limits") or {}).get(
                "renderman") or {}).get("verified_before_render")),
        },
    }


def curate_real_scene(before_run, only_size_run, only_exposure_run, joint_run,
                      hide_run, arnold_pfm_dir, out_dir, ratio, legacy_k,
                      formal_run_dir=None):
    hist = read_json(os.path.join(ROOT, "data", "real_scene_validation.json"))
    target = os.path.join(out_dir, "real_scene_validation.json")
    existing_doc = read_json_or_none(target)
    existing_ns = ((existing_doc or {}).get("renderers") or {}).get("renderman") or {}
    build_path = os.path.join(before_run, "build_report.json")
    if not os.path.isfile(build_path):
        build_path = os.path.join(before_run, "json", "build_report.json")
    build = read_json(build_path)
    size_mapping = registry.area_size_mapping("renderman")
    arnold_dir = arnold_pfm_dir or os.path.join(before_run, "pfm_static", "arnold")
    before = _scene_metrics(before_run, hist, arnold_dir)
    only_size = _scene_metrics(only_size_run, hist, arnold_dir)
    only_exposure = _scene_metrics(only_exposure_run, hist, arnold_dir)
    joint = _scene_metrics(joint_run, hist, arnold_dir)
    hide = _scene_metrics(hide_run, hist, arnold_dir)
    formal = None
    formal_audit = None
    if formal_run_dir:
        formal_arnold_dir = os.path.join(formal_run_dir, "pfm_static", "arnold")
        formal = _scene_metrics(
            formal_run_dir, hist,
            formal_arnold_dir if os.path.isdir(formal_arnold_dir) else arnold_dir)
        formal_audit = _formal_real_scene_run_audit(
            formal_run_dir, ratio, size_mapping,
            hist["scene_and_lights"]["scene_sha256"])
    else:
        formal_audit = existing_ns.get("supplementary_audit")
    by_name = {
        "before_formal_published": before,
        "only_exposure_scale1_source_exposure": only_exposure,
        "only_size_scale2x_formal_exposure": only_size,
        "joint_scale2x_source_exposure": joint,
        "joint_scale2x_source_exposure_hide_others": hide,
    }
    if formal is not None:
        by_name["formal_exposure_scale2x_z_unchanged"] = formal
    conditions = []
    for idx, name in enumerate(("A", "B", "C", "D")):
        base = before["conditions"][idx]
        arnold_mean = base["historical_arnold_meanY"]
        row = {
            "condition": name,
            "description": base["description"],
            "historical_arnold_meanY": arnold_mean,
            "historical_arnold_meanRGB": base["historical_arnold_meanRGB"],
            "runs": {},
        }
        for label, data in by_name.items():
            cond = data["conditions"][idx]
            row["runs"][label] = cond
        joint_row = joint["conditions"][idx]
        row["corrected_formal_mapping_prediction"] = {
            "constant_arnold_per_renderman_normalized": ratio,
            "predicted_meanY": joint_row["renderman_meanY"] / ratio,
            "predicted_relative_to_historical_arnold_pct": (
                (joint_row["renderman_meanY"] / ratio) / arnold_mean - 1.0) * 100.0,
        }
        if formal is not None:
            formal_cond = formal["conditions"][idx]
            row["formal_exposure_measured"] = {
                "constant_arnold_per_renderman_normalized": ratio,
                "renderman_meanY": formal_cond["renderman_meanY"],
                "historical_arnold_meanY": arnold_mean,
                "relative_to_historical_arnold_pct": (
                    formal_cond["renderman_meanY"] / arnold_mean - 1.0) * 100.0,
                "renderman_meanRGB": formal_cond["renderman_meanRGB"],
                "spatial_vs_historical_arnold": formal_cond.get("spatial_vs_historical_arnold"),
                "pfm_sha256": formal_cond.get("pfm_sha256"),
            }
        elif existing_ns.get("conditions"):
            old_cond = next((item for item in existing_ns["conditions"]
                             if item.get("condition") == name), {})
            if old_cond.get("formal_exposure_measured"):
                row["formal_exposure_measured"] = old_cond["formal_exposure_measured"]
        factors = {}
        for label in ("only_exposure_scale1_source_exposure",
                      "only_size_scale2x_formal_exposure",
                      "joint_scale2x_source_exposure"):
            factors[label] = by_name[label]["conditions"][idx]["renderman_meanY"] / base["renderman_meanY"]
        if formal is not None:
            factors["formal_exposure_scale2x_z_unchanged"] = (
                formal["conditions"][idx]["renderman_meanY"] / base["renderman_meanY"])
        factors["multiplicative_residual_joint_vs_product"] = (
            factors["joint_scale2x_source_exposure"] /
            (factors["only_exposure_scale1_source_exposure"] *
             factors["only_size_scale2x_formal_exposure"]) - 1.0)
        factors["before_over_historical_arnold"] = base["relative_to_historical_arnold_pct"]
        factors["joint_over_historical_arnold"] = joint_row["relative_to_historical_arnold_pct"]
        factors["predicted_formal_over_historical_arnold_pct"] = row[
            "corrected_formal_mapping_prediction"]["predicted_relative_to_historical_arnold_pct"]
        if formal is not None:
            factors["formal_measured_over_historical_arnold_pct"] = (
                formal["conditions"][idx]["relative_to_historical_arnold_pct"])
        row["factors"] = factors
        conditions.append(row)
    # isolation: joint vs hide intensity-zero comparison using PFMs
    isolation = {}
    for name in ("A", "B", "C", "D"):
        a = joint["conditions"][("A", "B", "C", "D").index(name)]
        b = hide["conditions"][("A", "B", "C", "D").index(name)]
        isolation[name] = {
            "intensity_zero_mean": a["renderman_meanY"],
            "hide_others_mean": b["renderman_meanY"],
            "mean_relative_diff_pct": (a["renderman_meanY"] / b["renderman_meanY"] - 1.0) * 100.0,
            "spatial": spatial_metrics(joint["images"][name], hide["images"][name]),
        }
    # per-run artifacts
    def run_artifact_info(run_dir, data, exr_source):
        conditions_hashes = {}
        for idx, name in enumerate(("A", "B", "C", "D")):
            entry = {"pfm_sha256": data["conditions"][idx].get("pfm_sha256")}
            if exr_source:
                entry["exr_sha256"] = exr_source.get(name)
            conditions_hashes[name] = entry
        logs_dir = os.path.join(run_dir, "logs")
        logs = []
        if os.path.isdir(logs_dir):
            logs = [os.path.join(logs_dir, "render_%s.log" % name)
                    for name in ("A", "B", "C", "D")]
        return {"conditions": conditions_hashes, "all_logs_20_render_threads": _all_logs_have_20_threads(logs)}
    def exr_hashes(run_dir):
        manifest_path = os.path.join(run_dir, "json", "manifest.json")
        if not os.path.isfile(manifest_path):
            manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
        if not os.path.isfile(manifest_path):
            return {}
        manifest = read_json(manifest_path)
        return {name: ((manifest.get("conditions") or {}).get(name) or {}).get("exr_sha256")
                for name in ("A", "B", "C", "D")}
    run_artifacts = {}
    artifact_runs = [
        ("before_formal_published", before_run),
        ("only_exposure_scale1_source_exposure", only_exposure_run),
        ("only_size_scale2x_formal_exposure", only_size_run),
        ("joint_scale2x_source_exposure", joint_run),
        ("joint_scale2x_source_exposure_hide_others", hide_run),
    ]
    if formal_run_dir:
        artifact_runs.append(("formal_exposure_scale2x_z_unchanged", formal_run_dir))
    for label, run_dir in artifact_runs:
        if label == "formal_exposure_scale2x_z_unchanged":
            data = formal
        elif label == "before_formal_published":
            data = before
        else:
            data = {
                "only_exposure_scale1_source_exposure": only_exposure,
                "only_size_scale2x_formal_exposure": only_size,
                "joint_scale2x_source_exposure": joint,
                "joint_scale2x_source_exposure_hide_others": hide,
            }[label]
        run_artifacts[label] = run_artifact_info(run_dir, data, exr_hashes(run_dir))

    def rel_err(data):
        return [c["relative_to_historical_arnold_pct"] for c in data["conditions"]]

    summary = {
        "before_formal_published": {
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct": max(abs(v) for v in rel_err(before)),
            "relative_meanY_difference_vs_historical_arnold_pct": {
                c["condition"]: c["relative_to_historical_arnold_pct"] for c in before["conditions"]},
        },
        "after_controlled_scale2x_source_exposure": {
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct": max(abs(v) for v in rel_err(joint)),
            "relative_meanY_difference_vs_historical_arnold_pct": {
                c["condition"]: c["relative_to_historical_arnold_pct"] for c in joint["conditions"]},
            "spatial_pearson": {
                c["condition"]: (c.get("spatial_vs_historical_arnold") or {}).get("pearson")
                for c in joint["conditions"]},
            "spatial_scaled_mean_abs_ratio": {
                c["condition"]: (c.get("spatial_vs_historical_arnold") or {}).get("scaled_mean_abs_ratio")
                for c in joint["conditions"]},
        },
        "after_formal_constant_prediction": {
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct": max(
                abs(row["corrected_formal_mapping_prediction"]["predicted_relative_to_historical_arnold_pct"])
                for row in conditions),
            "relative_meanY_difference_vs_historical_arnold_pct": {
                row["condition"]: row["corrected_formal_mapping_prediction"]["predicted_relative_to_historical_arnold_pct"]
                for row in conditions},
        },
        "after_formal_exposure_measured": ({
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct": max(
                abs(row["formal_exposure_measured"]["relative_to_historical_arnold_pct"])
                for row in conditions),
            "mean_abs_relative_meanY_difference_vs_historical_arnold_pct": sum(
                abs(row["formal_exposure_measured"]["relative_to_historical_arnold_pct"])
                for row in conditions) / len(conditions),
            "relative_meanY_difference_vs_historical_arnold_pct": {
                row["condition"]: row["formal_exposure_measured"]["relative_to_historical_arnold_pct"]
                for row in conditions},
            "spatial_pearson": {
                row["condition"]: (row["formal_exposure_measured"].get(
                    "spatial_vs_historical_arnold") or {}).get("pearson")
                for row in conditions},
            "spatial_scaled_mean_abs_ratio": {
                row["condition"]: (row["formal_exposure_measured"].get(
                    "spatial_vs_historical_arnold") or {}).get("scaled_mean_abs_ratio")
                for row in conditions},
        } if formal is not None else existing_ns.get("summary", {}).get("after_formal_exposure_measured")),
        "mode_status": {
            "normalized_size_aligned": "measured_validated",
            "default_size_aligned": (
                "measured_validated_in_real_size_and_geometry; not_rendered_in_real_scene"),
        },
    }
    lights = _scene_lights_for_conversion(build, ratio, size_mapping)
    conversion = {
        "mode": "RenderMan areaNormalize=True (normalized family, size-aligned)",
        "constant_used": ratio,
        "legacy_constant_for_comparison": legacy_k,
        "size_mapping": size_mapping,
        "scale_multiplier": size_mapping.get("scale_multiplier"),
        "reference_area_to_physical_area_factor": 4.0,
        "formula": (
            "target scale xy = 2 x source aiAreaLight scale (z unchanged); "
            "PxrRectLight exposure = source aiAreaLight exposure - log2(C_R/C_A) "
            "for source intensity 1; areaNormalize=True"),
        "source_exposure_shift_ev": -math.log2(ratio),
        "measured_validation_status": (
            "measured_validated_by_formal_real_scene_render" if formal is not None
            else "derived_prediction_waiting_for_formal_render"),
        "lights": lights,
    }
    old_payload = {
        "schema": "maya_light_lab_renderman_real_scene_validation_v1",
        "description": "Historical published same-scale conversion with legacy factor; preserved for comparison.",
        "source_scene": {
            "scene_sha256": hist["scene_and_lights"]["scene_sha256"],
            "source_scene_unchanged": True,
            "note": "Source scene is external and read-only; derived copies live in an ignored run directory.",
        },
        "conversion": {
            "mode": "RenderMan areaNormalize=True (p=0 normalized family)",
            "constant_used": legacy_k,
            "formula": "J_R = J_A / k_legacy; PxrRectLight exposure = source aiAreaLight exposure - log2(k_legacy)",
            "lights": [
                {
                    "role": item["role"],
                    "exposure_renderman": item.get("exposure_renderman", item.get("exposure")),
                    "areaNormalize": item["areaNormalize"],
                    "color": item["channel"],
                    "transform_scale": item.get("scale") or item.get("reference_scale"),
                    "in_default_light_set": item["in_default_light_set"],
                }
                for item in build.get("lights", [])
            ],
        },
        "lambert": build.get("lambert"),
        "geometry_group": build.get("geometry_groups"),
        "camera": build.get("camera"),
        "conditions": before["conditions"],
        "additivity": before["additivity"],
        "summary": {
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct": summary[
                "before_formal_published"]["max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            "relative_meanY_difference_vs_historical_arnold_pct": summary[
                "before_formal_published"]["relative_meanY_difference_vs_historical_arnold_pct"],
        },
    }
    research_logs_ok = all(info["all_logs_20_render_threads"] for label, info in run_artifacts.items()
                           if label != "before_formal_published")
    payload = {
        "schema": "maya_light_lab_renderman_real_scene_validation_v2",
        "description": (
            "Derived copy of light_conversion_reference.ma (lightConvert sibling reference scene) "
            "converted to RenderMan PxrRectLight, neutral Lambert (color 0.5, diffuse 1.0), "
            "single lambert geometry group, frame 1 CAM_render, 960x540, direct lighting only "
            "(GI off), 32-bit float linear EXR. Before: same-scale legacy conversion. "
            "After: xy scale x2 + source exposure controlled measurement and formal "
            "normalized constant prediction."),
        "status": (
            "size_aligned_validated_normalized_both_controlled_and_formal_exposures"
            if formal is not None else
            "size_aligned_validated_normalized_controlled_source_exposure"),
        "source_scene": old_payload["source_scene"],
        "scene_setup": {
            "lambert": build.get("lambert"),
            "geometry_group": build.get("geometry_groups"),
            "camera": build.get("camera"),
        },
        "size_mapping": size_mapping,
        "reference_vs_physical_area": {
            "reference_area_cm2": "Source transform scale area per light (Key 12.96, Fill 17.64, Rim 3.24 cm^2).",
            "physical_area_cm2": "Converted RenderMan PxrRectLight area = reference area x 4 (Key 51.84, Fill 70.56, Rim 12.96 cm^2).",
            "reference_area_to_physical_area_factor": 4.0,
        },
        "conversion": conversion,
        "conditions": conditions,
        "additivity": {
            "before_formal_published": before["additivity"],
            "joint_scale2x_source_exposure": joint["additivity"],
            "joint_scale2x_source_exposure_hide_others": hide["additivity"],
            **({"formal_exposure_scale2x_z_unchanged": formal["additivity"]}
               if formal is not None else {}),
        },
        "isolation_intensity_zero_vs_hide_others": isolation,
        "summary": summary,
        "run_artifacts": run_artifacts,
        "supplementary_audit": formal_audit,
        "historical_before_size_correction": old_payload,
        "offline_audit": {
            "research_render_count": 16,
            "runs": ["only_exposure_scale1_source_exposure", "only_size_scale2x_formal_exposure",
                     "joint_scale2x_source_exposure", "joint_scale2x_source_exposure_hide_others"],
            "all_logs_20_render_threads": research_logs_ok,
            "thread_limit": 20,
            "research_scale_multiplier_applied_to_z": 2.0,
            "research_z_scale_note": (
                "Controlled research runner scaled x, y and z by 2; PxrRectLight emits "
                "from its local XY plane so z scale does not change the emitting rectangle. "
                "Formal size mapping keeps z unchanged."),
            "note": "Existing isolated research renders/PFMs were re-analysed offline; no new render was started.",
            "supplementary_formal_render_count": len(formal["conditions"]) if formal is not None else 0,
            "total_render_evidence_count": 16 + (len(formal["conditions"]) if formal is not None else 0),
        },
    }
    merge_namespace(
        os.path.join(out_dir, "real_scene_validation.json"),
        "renderers", "renderman", payload)
    return payload


def _area_modes_renderman_payload(out_dir, real_size_payload=None):
    mapping = read_json_or_none(os.path.join(out_dir, "mapping.json")) or {}
    ns = (mapping.get("renderers") or {}).get("renderman") or {}
    scales = ns.get("scales") or {}
    cal_fit = read_json_or_none(os.path.join(out_dir, "calibration_fit.json")) or {}
    cal_ns = (cal_fit.get("per_renderer") or {}).get("renderman") or {}
    rs_summary = (real_size_payload or {}).get("summary") or {}
    default_measured = bool(rs_summary.get("after_default_size_aligned_measured"))
    normalized_formal_measured = bool(rs_summary.get("after_formal_normalized_measured"))
    modes = {
        "default": {
            "renderer": "renderman",
            "areaNormalize": False,
            "area_behavior": {"type": "scaled", "area_power": 1, "area_sensitive": True},
            "area_basis": "reference_area_cm2",
            "physical_area_factor": 4.0,
            "arnold_per_effective": (scales.get("default") or {}).get("arnold_per_effective"),
            "measurement_status": "measured_validated" if default_measured else "derived_unverified",
            "directly_validated": default_measured,
            "previous_status": "derived_unverified",
            "note": (
                "Size-aligned default areaNormalize=False conversion measured across 8 real_cm "
                "areas and 8 geometry-sweep conditions; reference area maps to physical area x4 "
                "once, xy scale x2, z unchanged." if default_measured else
                "Measured lab 1x1 and real-size p=1 scaling; size-aligned conversion "
                "factor derived from normalized constant x reference-to-physical area "
                "factor 4; not directly rendered in a size-aligned default run."),
        },
        "normalized": {
            "renderer": "renderman",
            "areaNormalize": True,
            "area_behavior": {"type": "normalized", "area_power": 0, "area_sensitive": False},
            "area_basis": "none",
            "physical_area_factor": 4.0,
            "arnold_per_effective": (scales.get("normalized") or {}).get("arnold_per_effective"),
            "measurement_status": "measured_validated",
            "directly_validated": True,
            "note": (
                "Area-normalized size-aligned conversion measured directly in controlled source-exposure "
                "and formal constant-exposure real_cm, real-scene A-D and geometry-sweep renders."
                if normalized_formal_measured else
                "Area-normalized size-aligned conversion validated by controlled "
                "real_cm 8-shape and real-scene A-D renders."),
        },
    }
    payload = {
        "schema": "maya_light_lab_renderman_area_modes_v1",
        "renderer": "renderman",
        "description": (
            "RenderMan PxrRectLight modes: fresh default areaNormalize=False (p=1) "
            "and normalized areaNormalize=True (p=0), with size-aligned mapping."),
        "size_mapping": ns.get("size_mapping"),
        "reference_area_cm2": 1.0,
        "reference_area_to_physical_area_factor": 4.0,
        "modes": modes,
        "legacy_factor_comparison": {
            "legacy_same_scale_k": (cal_ns.get("summary") or {}).get(
                "legacy_arnold_per_renderman_same_scale"),
            "normalized_size_aligned": (cal_ns.get("summary") or {}).get(
                "arnold_per_renderman_normalized_size_aligned"),
            "default_derived_reference_area": (cal_ns.get("summary") or {}).get(
                "arnold_per_renderman_default_size_aligned_derived_reference_area"),
        },
    }
    if real_size_payload is not None:
        payload["real_size_summary"] = real_size_payload.get("summary")
        payload["internal_areaNormalize_consistency"] = (
            real_size_payload.get("historical_before_size_correction", {})
            .get("summary", {}).get("internal_areaNormalize_consistency"))
        payload["supplementary_validation"] = {
            "default_size_aligned_measured": default_measured,
            "normalized_formal_exposure_measured": normalized_formal_measured,
            "default_max_abs_relative_error_pct": (
                rs_summary.get("after_default_size_aligned_measured") or {}).get(
                    "max_abs_relative_error_pct"),
            "normalized_formal_max_abs_relative_error_pct": (
                rs_summary.get("after_formal_normalized_measured") or {}).get(
                    "max_abs_relative_error_pct"),
        }
    return payload


def _read_case_file(path):
    payload = read_json(path)
    return payload if isinstance(payload, list) else None


def _preserve_cases_from_existing(out_dir, filename, container_key):
    existing = read_json_or_none(os.path.join(out_dir, filename))
    if isinstance(existing, dict):
        ns = (existing.get("renderers") or {}).get("renderman") or {}
        return ns.get(container_key)
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration-default", default=None)
    parser.add_argument("--calibration-normalized", default=None)
    parser.add_argument("--validation-run", default=None)
    parser.add_argument("--real-size-default", default=None,
                        help="historical same-scale default run (before correction)")
    parser.add_argument("--real-size-normalized", default=None,
                        help="historical same-scale normalized run (before correction)")
    parser.add_argument("--real-size-only-size", default=None,
                        help="size-aligned xy x2 at formal exposure run")
    parser.add_argument("--real-size-only-exposure", default=None,
                        help="same-scale source exposure run")
    parser.add_argument("--real-size-joint", default=None,
                        help="size-aligned xy x2 + source exposure run")
    parser.add_argument("--real-size-normalized-formal", default=None,
                        help="size-aligned normalized formal constant exposure real-size run")
    parser.add_argument("--real-size-default-aligned", default=None,
                        help="size-aligned default areaNormalize=False multi-area real-size run")
    parser.add_argument("--real-size-arnold-pfm-dir", default=None)
    parser.add_argument("--geometry-default", default=None)
    parser.add_argument("--geometry-normalized", default=None)
    parser.add_argument("--geometry-normalized-formal", default=None,
                        help="corrected xy x2 normalized formal exposure geometry sweep run")
    parser.add_argument("--geometry-default-aligned", default=None,
                        help="corrected xy x2 default areaNormalize=False geometry sweep run")
    parser.add_argument("--dome-illumination", default=None)
    parser.add_argument("--dome-orientation", default=None)
    parser.add_argument("--real-scene-run", default=None,
                        help="historical same-scale normalized real-scene run (before correction)")
    parser.add_argument("--real-scene-only-size", default=None)
    parser.add_argument("--real-scene-only-exposure", default=None)
    parser.add_argument("--real-scene-joint", default=None)
    parser.add_argument("--real-scene-hide", default=None)
    parser.add_argument("--real-scene-formal", default=None,
                        help="formal xy x2 z unchanged normalized constant exposure real-scene run")
    parser.add_argument("--historical-orientation-pfm-dir", default=None)
    parser.add_argument("--historical-real-scene-arnold-pfm-dir", default=None)
    parser.add_argument("--real-size-default-cases", default=None,
                        help="optional historical RenderMan real-size default case list to preserve")
    parser.add_argument("--real-size-normalized-cases", default=None,
                        help="optional historical RenderMan real-size normalized case list to preserve")
    parser.add_argument("--geometry-default-cases", default=None)
    parser.add_argument("--geometry-normalized-cases", default=None)
    parser.add_argument("--dome-illumination-cases", default=None,
                        help="optional RenderMan dome illumination case list to merge into shared cases")
    parser.add_argument("--dome-orientation-cases", default=None)
    parser.add_argument("--validation-cases", default=None,
                        help="optional RenderMan validation case list to merge into shared validation_cases.json")
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    args = parser.parse_args(argv)
    out_dir = os.path.abspath(args.out_dir)
    mapping = load_mapping()
    g_arnold = mapping["constants"]["g_arnold"]
    legacy_k = None
    ratio = None
    outputs = []
    runtime = None
    default_validated = bool(args.real_size_default_aligned and args.geometry_default_aligned)
    normalized_formal_validated = bool(
        args.real_size_normalized_formal and args.geometry_normalized_formal
        and args.real_scene_formal)
    if args.calibration_default and args.calibration_normalized:
        calibration, g_arnold, legacy_k, ratio = curate_calibration(
            os.path.abspath(args.calibration_default),
            os.path.abspath(args.calibration_normalized), out_dir,
            default_validated=default_validated,
            normalized_formal_validated=normalized_formal_validated)
        runtime = calibration["renderer_and_settings"]
        outputs.extend(["data/mapping.json#renderers.renderman",
                        "data/calibration_fit.json#per_renderer.renderman"])
        print("RENDERMAN_CALIBRATION_OK legacy_k=%.12g normalized_size_aligned=%.12g derived_default_ref_area=%.12g" % (
            legacy_k, ratio, ratio * 4.0))
    else:
        cal_fit = read_json_or_none(os.path.join(out_dir, "calibration_fit.json"))
        ns = ((cal_fit or {}).get("per_renderer") or {}).get("renderman")
        if not ns:
            parser.error("RenderMan analysis without calibration requires "
                         "calibration_fit.json#per_renderer.renderman")
        legacy_k = float(((ns.get("historical_published_summary") or {}).get(
            "arnold_per_renderman_default")) or ns["summary"]["legacy_arnold_per_renderman_same_scale"])
        ratio = float(ns["summary"]["arnold_per_renderman_normalized_size_aligned"])
        runtime = ns.get("renderer_and_settings")
    if args.validation_run:
        validation = curate_validation(
            os.path.abspath(args.validation_run), g_arnold, legacy_k, ratio, out_dir)
        outputs.append("data/validation.json#renderers.renderman")
        print("RENDERMAN_VALIDATION_OK max_err_pct=%.8g" % validation["max_abs_rel_error_pct"])
    if args.validation_cases:
        cases = _read_case_file(os.path.abspath(args.validation_cases))
        if cases is not None:
            merge_case_list(
                os.path.join(out_dir, "validation_cases.json"), cases,
                managed_renderers=("renderman",))
            outputs.append("data/validation_cases.json[renderman]")
    if (args.real_size_default and args.real_size_normalized
            and args.real_size_only_size and args.real_size_only_exposure
            and args.real_size_joint):
        real_size = curate_real_size(
            os.path.abspath(args.real_size_default),
            os.path.abspath(args.real_size_normalized),
            os.path.abspath(args.real_size_only_size),
            os.path.abspath(args.real_size_only_exposure),
            os.path.abspath(args.real_size_joint),
            os.path.abspath(args.real_size_arnold_pfm_dir)
            if args.real_size_arnold_pfm_dir else None,
            out_dir, ratio, legacy_k,
            normalized_formal_dir=(os.path.abspath(args.real_size_normalized_formal)
                                   if args.real_size_normalized_formal else None),
            default_aligned_dir=(os.path.abspath(args.real_size_default_aligned)
                                 if args.real_size_default_aligned else None))
        target = os.path.join(out_dir, "real_size_validation.json")
        existing = read_json_or_none(target)
        ns = ((existing or {}).get("renderers") or {}).get("renderman") or {}
        cases_ns = dict(ns.get("cases") or {})
        if args.real_size_default_cases:
            cases_ns["default"] = _read_case_file(os.path.abspath(args.real_size_default_cases))
        elif (ns.get("cases") or {}).get("default"):
            cases_ns["default"] = ns["cases"]["default"]
        if args.real_size_normalized_cases:
            cases_ns["normalized"] = _read_case_file(
                os.path.abspath(args.real_size_normalized_cases))
        elif (ns.get("cases") or {}).get("normalized"):
            cases_ns["normalized"] = ns["cases"]["normalized"]
        if cases_ns:
            real_size["cases"] = cases_ns
            merge_namespace(target, "renderers", "renderman", real_size)
        outputs.append("data/real_size_validation.json#renderers.renderman")
        print("RENDERMAN_REAL_SIZE_OK before_max_pct=%.4f after_max_pct=%.4f formal_pred_max_abs_pct=%.4f" % (
            real_size["summary"]["before_legacy_same_scale"]["max_abs_relative_error_pct_normalized"],
            real_size["summary"]["after_controlled_scale2x_source_exposure"]["max_abs_relative_error_pct"],
            real_size["summary"]["after_formal_constant_prediction"]["max_abs_relative_error_pct"]))
        if real_size["summary"].get("after_formal_normalized_measured"):
            print("RENDERMAN_REAL_SIZE_FORMAL_MEASURED max_abs_pct=%.4f" % (
                real_size["summary"]["after_formal_normalized_measured"]["max_abs_relative_error_pct"]))
        if real_size["summary"].get("after_default_size_aligned_measured"):
            print("RENDERMAN_REAL_SIZE_DEFAULT_MEASURED max_abs_pct=%.4f" % (
                real_size["summary"]["after_default_size_aligned_measured"]["max_abs_relative_error_pct"]))
    if args.geometry_default and args.geometry_normalized:
        geometry = curate_geometry(
            os.path.abspath(args.geometry_default),
            os.path.abspath(args.geometry_normalized),
            out_dir, ratio, legacy_k,
            new_normalized_dir=(os.path.abspath(args.geometry_normalized_formal)
                                if args.geometry_normalized_formal else None),
            new_default_dir=(os.path.abspath(args.geometry_default_aligned)
                             if args.geometry_default_aligned else None))
        target = os.path.join(out_dir, "area_geometry.json")
        existing = read_json_or_none(target)
        ns = ((existing or {}).get("renderers") or {}).get("renderman") or {}
        cases_ns = dict(ns.get("cases") or {})
        if args.geometry_default_cases:
            cases_ns["default"] = _read_case_file(
                os.path.abspath(args.geometry_default_cases))
        elif (ns.get("cases") or {}).get("default"):
            cases_ns["default"] = ns["cases"]["default"]
        if args.geometry_normalized_cases:
            cases_ns["normalized"] = _read_case_file(
                os.path.abspath(args.geometry_normalized_cases))
        elif (ns.get("cases") or {}).get("normalized"):
            cases_ns["normalized"] = ns["cases"]["normalized"]
        if cases_ns:
            geometry["cases"] = cases_ns
            merge_namespace(target, "renderers", "renderman", geometry)
        outputs.append("data/area_geometry.json#renderers.renderman")
        print("RENDERMAN_GEOMETRY_OK numeric_max_residual_pct=%.6f" % (
            geometry["summary"]["numeric_size_correction_max_abs_residual_pct"]))
        sweep = geometry.get("size_aligned_correction_sweep")
        if sweep:
            print("RENDERMAN_GEOMETRY_SWEEP_OK status=%s renders=%s" % (
                sweep["status"], sweep["supplementary_audit"]["render_count"]))
            for kind, mode in sweep.get("modes", {}).items():
                print("RENDERMAN_GEOMETRY_SWEEP_%s max_abs_pct=%.4f" % (
                    kind.upper(), mode["summary"]["max_abs_relative_error_pct"]))
    if args.dome_illumination and args.dome_orientation:
        dome = curate_dome(
            os.path.abspath(args.dome_illumination),
            os.path.abspath(args.dome_orientation),
            os.path.abspath(args.historical_orientation_pfm_dir)
            if args.historical_orientation_pfm_dir else None, out_dir)
        outputs.append("data/dome_calibration.json#renderers.renderman")
        print("RENDERMAN_DOME_OK max_dev_arnold_pct=%.4f" % dome["illumination"]["summary"]["max_abs_deviation_from_arnold_pct"])
    if args.dome_illumination_cases:
        cases = _read_case_file(os.path.abspath(args.dome_illumination_cases))
        if cases is not None:
            merge_case_list(os.path.join(out_dir, "dome_illumination_cases.json"),
                            cases, managed_renderers=("renderman",))
            outputs.append("data/dome_illumination_cases.json[renderman]")
    if args.dome_orientation_cases:
        cases = _read_case_file(os.path.abspath(args.dome_orientation_cases))
        if cases is not None:
            merge_case_list(os.path.join(out_dir, "dome_orientation_cases.json"),
                            cases, managed_renderers=("renderman",))
            outputs.append("data/dome_orientation_cases.json[renderman]")
    if (args.real_scene_run and args.real_scene_only_size
            and args.real_scene_only_exposure and args.real_scene_joint
            and args.real_scene_hide):
        real_scene = curate_real_scene(
            os.path.abspath(args.real_scene_run),
            os.path.abspath(args.real_scene_only_size),
            os.path.abspath(args.real_scene_only_exposure),
            os.path.abspath(args.real_scene_joint),
            os.path.abspath(args.real_scene_hide),
            os.path.abspath(args.historical_real_scene_arnold_pfm_dir)
            if args.historical_real_scene_arnold_pfm_dir else None,
            out_dir, ratio, legacy_k,
            formal_run_dir=(os.path.abspath(args.real_scene_formal)
                            if args.real_scene_formal else None))
        outputs.append("data/real_scene_validation.json#renderers.renderman")
        print("RENDERMAN_REAL_SCENE_OK before_max_pct=%.4f after_max_pct=%.4f formal_pred_max_abs_pct=%.4f" % (
            real_scene["summary"]["before_formal_published"][
                "max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            real_scene["summary"]["after_controlled_scale2x_source_exposure"][
                "max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            real_scene["summary"]["after_formal_constant_prediction"][
                "max_abs_relative_meanY_difference_vs_historical_arnold_pct"]))
        if real_scene["summary"].get("after_formal_exposure_measured"):
            print("RENDERMAN_REAL_SCENE_FORMAL_MEASURED max_abs_pct=%.4f" % (
                real_scene["summary"]["after_formal_exposure_measured"][
                    "max_abs_relative_meanY_difference_vs_historical_arnold_pct"]))
    if not outputs:
        parser.error("no analysis group supplied")
    # area_modes namespace: preserve legacy modes and append RenderMan modes.
    real_size_ns = None
    rs_doc = read_json_or_none(os.path.join(out_dir, "real_size_validation.json"))
    if isinstance(rs_doc, dict):
        real_size_ns = ((rs_doc.get("renderers") or {}).get("renderman"))
    if real_size_ns is None:
        # use payload assembled in memory when available
        try:
            real_size_ns = real_size
        except NameError:
            real_size_ns = None
    merge_namespace(
        os.path.join(out_dir, "area_modes.json"), "renderers", "renderman",
        _area_modes_renderman_payload(out_dir, real_size_ns))
    outputs.append("data/area_modes.json#renderers.renderman")
    provenance_path = os.path.join(out_dir, "provenance.json")
    existing_prov = read_json_or_none(provenance_path)
    existing_ns = ((existing_prov or {}).get("renderers") or {}).get("renderman") or {}
    if runtime is None:
        runtime = existing_ns.get("runtime")
    rs_ns = (((read_json_or_none(os.path.join(out_dir, "real_size_validation.json")) or {}
              ).get("renderers") or {}).get("renderman") or {})
    geom_ns = (((read_json_or_none(os.path.join(out_dir, "area_geometry.json")) or {}
              ).get("renderers") or {}).get("renderman") or {})
    scene_ns = (((read_json_or_none(os.path.join(out_dir, "real_scene_validation.json")) or {}
               ).get("renderers") or {}).get("renderman") or {})
    supplementary_renders = existing_ns.get("supplementary_renders")
    if default_validated or normalized_formal_validated:
        rs_audit = rs_ns.get("supplementary_audit") or {}
        rs_runs = {run.get("label"): run for run in rs_audit.get("runs", [])}
        geom_sweep = geom_ns.get("size_aligned_correction_sweep") or {}
        geom_audit = geom_sweep.get("supplementary_audit") or {}
        geom_runs = {run.get("label"): run for run in geom_audit.get("runs", [])}
        scene_audit = scene_ns.get("supplementary_audit")
        if isinstance(scene_audit, dict) and "label" in scene_audit:
            scene_audit = scene_audit
        else:
            scene_audit = None
        render_breakdown = {}
        if "normalized_formal_real_size" in rs_runs:
            render_breakdown["real_size_normalized_formal"] = rs_runs[
                "normalized_formal_real_size"]["render_count"]
        if "default_size_aligned_real_size" in rs_runs:
            render_breakdown["real_size_default_size_aligned"] = rs_runs[
                "default_size_aligned_real_size"]["render_count"]
        for key, label in (("geometry_normalized_formal", "geometry_size_aligned_normalized"),
                           ("geometry_default_size_aligned", "geometry_size_aligned_default")):
            if label in geom_runs:
                render_breakdown[key] = geom_runs[label]["render_count"]
        if scene_audit:
            render_breakdown["real_scene_formal"] = scene_audit["render_count"]
        all_runs = list(rs_runs.values()) + list(geom_runs.values()) + (
            [scene_audit] if scene_audit else [])
        supplementary_renders = {
            "render_count": sum(render_breakdown.values()),
            "render_breakdown": render_breakdown,
            "all_thread_preflight_verified": all(
                run.get("thread_preflight_verified") for run in all_runs),
            "all_logs_20_render_threads": all(
                run.get("all_logs_20_render_threads") for run in all_runs),
            "all_scales_xy_2x_z_1_physical_4x_reference": all(
                run.get("all_cases_xy_2x_z_1_and_physical_4x_reference",
                        run.get("all_lights_xy_2x_z_1")) for run in all_runs),
            "all_exposures_match_requested_or_formal_formula": all(
                run.get("all_exposures_match_cases",
                        run.get("all_exposures_formal_formula")) for run in all_runs),
            "single_mapping_no_double_compensation": all(
                run.get("double_compensation_single_mapping_check",
                        run.get("single_mapping_no_double_compensation"))
                for run in all_runs),
            "all_source_scenes_unchanged": (
                scene_audit.get("source_scene_unchanged")
                if scene_audit else True),
            "note": ("Supplementary isolated Maya 2027 / RenderMan 28 RIS renders "
                     "for size-aligned default multi-area, corrected geometry sweep "
                     "both modes, and formal normalized exposure real-size/real-scene; "
                     "existing 40 research renders were not repeated."),
        }
    if default_validated and normalized_formal_validated:
        validation_scope = {
            "measured_directly": [
                "Maya 2027 / RenderMan 28 RIS lab 1x1 calibration and size probes for default and normalized modes",
                "Lab 1x1 same-scale historical validation (native linearity at historical reference scale)",
                "Real-size cm 8 shapes: size-aligned normalized formal exposure measured (+24 research frames reused from controlled decomposition)",
                "Real-size cm 8 shapes: size-aligned default areaNormalize=False multi-area measured with reference area x4 mapping applied once",
                "Corrected geometry sweep (8 conditions: area/distance/incidence) measured in both normalized and default modes at xy x2, z unchanged",
                "Real-scene A-D formal normalized constant exposure measured with xy x2, z unchanged, single mapping and 20-thread verification",
                "Real-scene A-D controlled source-exposure factorization and intensity_zero vs hide_others isolation (16 research renders)",
                "Dome constants/HDRI/orientation checks",
            ],
            "derived_or_not_directly_measured": [
                "C_R/C_A numeric Lambert kernel ratio derivation from lab measured g_R/g_A (then directly validated by all formal size-aligned renders)",
                "Historical same-scale pre-correction geometry sweep ratios numerically explained but retained as historical measurements",
                "Historical published same-scale summaries/legacy factor retained only for before/after comparison",
            ],
            "not_measured": [
                "Default areaNormalize=False real-scene A-D renders (default mode validated by multi-area real-size and geometry sweeps only)",
                "Indirect/GI, PBR/specular/textured/translucent materials, shadow/occlusion scenarios, animation, multiple cameras, non-rectangular shapes",
                "GPU/XPU, other Maya/RenderMan versions, non-Windows platforms",
                "Re-rendering historical Arnold/Redshift/V-Ray data (frozen baselines only)",
            ],
        }
    else:
        validation_scope = {
            "measured_directly": [
                "Maya 2027 / RenderMan 28 RIS lab 1x1 calibration and size probes for default and normalized modes",
                "Lab 1x1 same-scale validation (native linearity; historical reference scale)",
                "Real-size cm 8 shapes at xy scale x2 with source exposure (24 research renders total including factor controls)",
                "Real-scene A-D at xy scale x2 with source exposure and intensity_zero vs hide_others isolation (16 research renders)",
                "Dome constants/HDRI/orientation and same-scale geometry sweep (legacy measurements)",
            ],
            "derived_or_not_directly_measured": [
                "Normalized constant C_R/C_A from paired numeric Lambert kernels anchored to lab measurements; predicted residual confirmed by controlled 2x renders",
                "Default areaNormalize=False size-aligned conversion (derived from measured p=1 area scaling and normalized constant; no direct size-aligned default render)",
                "Corrected 2x geometry sweep prediction (numeric model applied to same-scale sweep; no direct 2x sweep render)",
                "Formal normalized constant applied on top of controlled source-exposure renders (predicted residual reported separately)",
            ],
            "not_measured": [
                "Indirect/GI, PBR/specular/textured/translucent materials, shadow/occlusion scenarios, animation, multiple cameras, non-rectangular shapes",
                "GPU/XPU, other Maya/RenderMan versions, non-Windows platforms",
                "Re-rendering historical Arnold/Redshift/V-Ray data (frozen baselines only)",
            ],
        }
    provenance = {
        "schema": "maya_light_lab_renderman_provenance_v1",
        "scope": (
            "RenderMan measurements on Maya 2027 merged into the shared curated "
            "data files; historical Arnold/Redshift/V-Ray fields, values, "
            "coefficients and semantics are preserved unchanged."),
        "runtime": runtime,
        "historical_inputs_read_only": {
            "mapping": "data/mapping.json (legacy fields)",
            "validation": "data/validation.csv",
            "real_size": "data/real_size_validation.json (legacy top-level)",
            "area_geometry": "data/area_geometry.json (legacy top-level)",
            "dome": "data/dome_calibration.json (legacy top-level)",
            "real_scene": "data/real_scene_validation.json (legacy top-level)",
        },
        "frozen_input_sha256_at_analysis_time": frozen_input_hashes(),
        "outputs": sorted(set(outputs) | set(existing_ns.get("outputs") or [])),
        "case_inputs": [
            "data/calibration_cases.json[renderer=renderman]",
            "data/validation_cases.json[renderer=renderman]",
            "data/real_size_validation.json#renderers.renderman.cases.default",
            "data/real_size_validation.json#renderers.renderman.cases.normalized",
            "data/real_size_validation.json#renderers.renderman.cases.size_aligned_normalized_formal",
            "data/real_size_validation.json#renderers.renderman.cases.size_aligned_default",
            "data/real_size_validation.json#renderers.renderman.derived_size_aligned_cases",
            "data/area_geometry.json#renderers.renderman.cases.default",
            "data/area_geometry.json#renderers.renderman.cases.normalized",
            "data/area_geometry.json#renderers.renderman.cases.size_aligned_normalized_formal",
            "data/area_geometry.json#renderers.renderman.cases.size_aligned_default",
            "data/dome_illumination_cases.json[renderer=renderman]",
            "data/dome_orientation_cases.json[renderer=renderman]",
        ],
        "standalone_renderman_data_files": [],
        "size_mapping": registry.area_size_mapping("renderman"),
        "validation_scope": validation_scope,
        "supplementary_renders": supplementary_renders,
        "reproduction": {
            "documentation": "docs/renderman/README.md",
            "analysis_script": "scripts/analyze_renderman.py",
            "case_generator": "scripts/renderman_supplement_cases.py",
            "note": (
                "Case files and supplementary render evidence are reproducible from "
                "shared data/config via scripts/renderman_supplement_cases.py and the "
                "documented explicit RenderMan commands; no temporary run directory "
                "paths are stored in formal data."),
        },
    }
    merge_namespace(provenance_path, "renderers", "renderman", provenance)
    print("RENDERMAN_PROVENANCE_OK outputs=%d" % len(set(outputs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
