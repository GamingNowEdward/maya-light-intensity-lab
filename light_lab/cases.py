"""Deterministic experiment case definitions.

Every case is one rendered frame of a per-renderer scene.  The scene geometry,
camera and receiver stay fixed; only the light's intensity/exposure and (for
the size check) the light's uniform scale change between frames.

Generic Area cases come from ``light_lab.experiments`` using renderer configs.
Historical validation cases stay a fixed checked-in JSON file; the Redshift
fresh-default diagnostic remains a specialized legacy phase.
"""

from __future__ import annotations

import json
import math
import os
import re

from . import experiments
from . import registry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALIDATION_CASES_PATH = os.path.join(ROOT, "data", "validation_cases.json")
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.+-]*$")

# Four independent Arnold-equivalent brightness levels (not on the calibration
# grid) used to validate all conversion directions and the two-parameter split.
VALIDATION_LEVELS = {
    "v012": 12.0,
    "v048": 48.0,
    "v192": 192.0,
    "v768": 768.0,
}


def _legacy_real_size_shapes():
    shapes = registry.area_experiment_config().get("real_size_shapes", [])
    return tuple((item["label"], item["width_cm"], item["height_cm"]) for item in shapes)


REAL_SIZE_SHAPES = _legacy_real_size_shapes()
REAL_SIZE_PARAMS = {}
for _renderer in registry.renderer_ids("area"):
    _real = (registry.experiment_config(_renderer, "area") or {}).get("real_size") or {}
    if "params" in _real:
        REAL_SIZE_PARAMS[_renderer] = (
            float(_real["params"]["intensity"]),
            float(_real["params"].get("exposure", 0.0)),
        )


def pilot_cases(renderers=None):
    """Small three-level brightness check used to choose the full sweep range."""
    return experiments.area_pilot_cases(renderers)


def calibration_cases(renderers=None):
    """Factorial law check + cross-renderer calibration + light-size probes."""
    return experiments.area_calibration_cases(renderers)


def validation_cases():
    """Independent conversion-validation frames; fixed JSON generated once from the model."""
    with open(VALIDATION_CASES_PATH, "r", encoding="utf-8") as handle:
        cases = json.load(handle)
    if not isinstance(cases, list) or not cases:
        raise ValueError("validation cases JSON must be a non-empty list")
    return cases


def calibration_redshift_normalized_cases():
    """Secondary calibration: RedshiftPhysicalLight with normalize=True explicitly enabled."""
    return [case for case in calibration_cases() if case["renderer"] == "redshift"]


def real_size_cases(renderers=None):
    return experiments.area_real_size_cases(renderers)


def probe_redshift_default_cases():
    """Diagnostic low-value sweep for Redshift with its fresh-node default normalize=False."""
    cases = []
    for i, e in ((1.0, 0.0), (1.0, 1.0), (1.0, 2.0), (1.0, 4.0), (10.0, 0.0), (100.0, 0.0)):
        cases.append({
            "id": "rsdefault_i%g_e%g" % (i, e),
            "renderer": "redshift", "role": "probe_redshift_default",
            "intensity": i, "exposure": e, "light_scale": 1.0,
        })
    for scale in (0.5, 2.0):
        cases.append({
            "id": "rsdefault_size_s%.2f" % scale,
            "renderer": "redshift", "role": "probe_redshift_default",
            "intensity": 1.0, "exposure": 1.0, "light_scale": scale,
        })
    return cases


def cases_for_phase(phase, renderers=None):
    if phase == "pilot":
        return pilot_cases(renderers)
    if phase == "calibration":
        return calibration_cases(renderers)
    if phase == "validation":
        cases = validation_cases()
        if renderers is not None:
            selected = set(renderers)
            cases = [case for case in cases if case.get("renderer") in selected]
        return cases
    if phase == "calibration_redshift_normalized":
        return calibration_redshift_normalized_cases()
    if phase == "probe_redshift_default":
        return probe_redshift_default_cases()
    if phase == "real_size":
        return real_size_cases(renderers)
    raise ValueError("unknown phase: %r" % (phase,))


def cases_for_renderer(cases, renderer):
    return [case for case in cases if case["renderer"] == renderer]


def _finite_number(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


def _vector3(value):
    return (isinstance(value, (list, tuple)) and len(value) == 3
            and all(_finite_number(item) for item in value))


def _validate_case_identity(case, index, kind, seen, config=None):
    reg = registry.get_registry(config)
    if not isinstance(case, dict):
        raise ValueError("case %d must be an object" % index)
    case_id = case.get("id")
    if not isinstance(case_id, str) or not CASE_ID_RE.fullmatch(case_id):
        raise ValueError(
            "case %d has invalid id %r (expected a safe identifier)" % (index, case_id))
    renderer = case.get("renderer")
    if not isinstance(renderer, str) or renderer not in reg.renderer_ids():
        raise ValueError("case %s has unknown renderer %r" % (case_id, renderer))
    if not reg.supports_light(renderer, kind):
        raise ValueError("case %s renderer %r does not support light kind %r" % (
            case_id, renderer, kind))
    if not reg.supports(renderer, "experiment", kind):
        raise ValueError("case %s renderer %r does not support %s experiments" % (
            case_id, renderer, kind))
    key = (renderer, case_id)
    if key in seen:
        raise ValueError("duplicate case id %r for renderer %s" % (case_id, renderer))
    seen.add(key)
    return case_id


def _validate_common_numbers(case, case_id):
    if "intensity" not in case or not _finite_number(case.get("intensity")):
        raise ValueError("case %s bad intensity: %r" % (case_id, case.get("intensity")))
    exposure = case.get("exposure", 0.0)
    if not _finite_number(exposure):
        raise ValueError("case %s bad exposure: %r" % (case_id, exposure))


def validate_area_cases(cases, config=None):
    """Validate a non-empty Area case list before any run output is written."""
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases JSON must contain a non-empty case list")
    seen = set()
    for index, case in enumerate(cases, 1):
        case_id = _validate_case_identity(case, index, "area", seen, config=config)
        _validate_common_numbers(case, case_id)
        scale = case.get("light_scale", 1.0)
        if not _finite_number(scale) or scale <= 0:
            raise ValueError("case %s bad light_scale: %r" % (case_id, scale))
        for key in ("scale_x", "scale_y", "scale_z"):
            if key in case:
                value = case[key]
                if not _finite_number(value) or value <= 0:
                    raise ValueError("case %s bad %s: %r" % (case_id, key, value))
        for key in ("light_position", "light_target"):
            if key in case and not _vector3(case[key]):
                raise ValueError("case %s bad %s: %r" % (case_id, key, case[key]))
    return cases


def validate_dome_cases(cases, config=None):
    """Validate a non-empty Dome case list before any run output is written."""
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases JSON must contain a non-empty case list")
    seen = set()
    for index, case in enumerate(cases, 1):
        case_id = _validate_case_identity(case, index, "dome", seen, config=config)
        _validate_common_numbers(case, case_id)
        scene_kind = case.get("scene_kind", "illumination")
        if scene_kind not in ("illumination", "orientation"):
            raise ValueError("case %s bad scene_kind: %r" % (case_id, scene_kind))
        material = case.get("material")
        if scene_kind == "orientation":
            if material != "hdri":
                raise ValueError("case %s orientation cases require material 'hdri'" % case_id)
        elif material not in ("white", "color", "hdri"):
            raise ValueError("case %s bad material: %r" % (case_id, material))
        color = case.get("color", [1.0, 1.0, 1.0])
        if not _vector3(color):
            raise ValueError("case %s bad color: %r" % (case_id, color))
        if "normalize" in case and not isinstance(case["normalize"], bool):
            raise ValueError("case %s bad normalize: %r" % (case_id, case["normalize"]))
        for key in ("yaw_world_degrees", "yaw_degrees"):
            if key in case and not _finite_number(case[key]):
                raise ValueError("case %s bad %s: %r" % (case_id, key, case[key]))
    return cases
