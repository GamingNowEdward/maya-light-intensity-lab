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
import os

from . import experiments
from . import registry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VALIDATION_CASES_PATH = os.path.join(ROOT, "data", "validation_cases.json")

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


def cases_for_phase(phase):
    if phase == "pilot":
        return pilot_cases()
    if phase == "calibration":
        return calibration_cases()
    if phase == "validation":
        return validation_cases()
    if phase == "calibration_redshift_normalized":
        return calibration_redshift_normalized_cases()
    if phase == "probe_redshift_default":
        return probe_redshift_default_cases()
    if phase == "real_size":
        return real_size_cases()
    raise ValueError("unknown phase: %r" % (phase,))


def cases_for_renderer(cases, renderer):
    return [case for case in cases if case["renderer"] == renderer]
