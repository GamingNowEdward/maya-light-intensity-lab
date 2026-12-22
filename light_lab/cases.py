"""Deterministic experiment case definitions.

Every case is one rendered frame of a per-renderer scene.  The scene geometry,
camera and receiver stay fixed; only the light's intensity/exposure and (for
the size check) the light's uniform scale change between frames.
"""

from __future__ import annotations

import json
import os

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


def pilot_cases():
    """Small three-level brightness check used to choose the full sweep range."""
    cases = []
    for ev in (6.0, 8.0, 10.0):
        cases.append({
            "id": "pilot_arnold_e%02d" % int(ev),
            "renderer": "arnold", "role": "pilot",
            "intensity": 1.0, "exposure": float(ev), "light_scale": 1.0,
        })
    for ev in (0.0, 2.0, 4.0):
        cases.append({
            "id": "pilot_redshift_e%02d" % int(ev),
            "renderer": "redshift", "role": "pilot",
            "intensity": 100.0, "exposure": float(ev), "light_scale": 1.0,
        })
    for intensity in (10.0, 30.0, 100.0):
        cases.append({
            "id": "pilot_vray_i%03d" % int(intensity),
            "renderer": "vray", "role": "pilot",
            "intensity": float(intensity), "exposure": 0.0, "light_scale": 1.0,
        })
    return cases


def calibration_cases():
    """Factorial law check + cross-renderer calibration + light-size probes."""
    cases = []
    # Arnold: intensity {32, 128, 512} x exposure {-2, 0, 2} -> J 8 .. 2048.
    for intensity in (32.0, 128.0, 512.0):
        for ev in (-2.0, 0.0, 2.0):
            cases.append({
                "id": "cal_arnold_i%03d_e%+03d" % (int(intensity), int(ev)),
                "renderer": "arnold", "role": "calibration",
                "intensity": intensity, "exposure": ev, "light_scale": 1.0,
            })
    # Redshift (normalize=False, primary): intensity {10, 40, 160} x exposure
    # {-2, 0, 2} -> J 2.5 .. 640. Kept below Redshift's measured output cap
    # (~21.1 luma / fp16 range); J=1600 would saturate and is excluded.
    for intensity in (10.0, 40.0, 160.0):
        for ev in (-2.0, 0.0, 2.0):
            cases.append({
                "id": "cal_redshift_i%03d_e%+03d" % (int(intensity), int(ev)),
                "renderer": "redshift", "role": "calibration",
                "intensity": intensity, "exposure": ev, "light_scale": 1.0,
            })
    # V-Ray: 8 log2-spaced intensityMult levels 2.5 .. 320.
    for intensity in (2.5, 5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 320.0):
        cases.append({
            "id": "cal_vray_i%05.2f" % intensity,
            "renderer": "vray", "role": "calibration",
            "intensity": intensity, "exposure": 0.0, "light_scale": 1.0,
        })
    # Light-size probes at a mid brightness level (light_scale multiplies x,y,z).
    # Redshift probes stay below its output cap at both 0.5x and 2x scale.
    size_probes = [
        ("arnold", 128.0, 0.0), ("redshift", 100.0, 0.0), ("vray", 30.0, 0.0),
    ]
    for renderer, intensity, ev in size_probes:
        for scale in (0.5, 2.0):
            cases.append({
                "id": "size_%s_s%.2f" % (renderer, scale),
                "renderer": renderer, "role": "size_probe",
                "intensity": intensity, "exposure": ev, "light_scale": scale,
            })
    return cases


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


# Real-size cm scene (10x10 cm card, light ~34.4 cm away). Fixed native
# parameters chosen so that at 5x5 cm (area 25 cm2) all three renderers should
# have equal brightness under the area-aware model:
#   Arnold   I=1, E=log2(4.0003743165*25*2) = 7.6439911896
#   Redshift I=1, E=1  (J_R=2)
#   V-Ray    I=1.9967379377 (J_R = 1.0016336958 * I_V)
REAL_SIZE_SHAPES = (
    ("sq2p5", 2.5, 2.5),
    ("sq5", 5.0, 5.0),
    ("sq10", 10.0, 10.0),
    ("sq20", 20.0, 20.0),
    ("rect10x2p5", 10.0, 2.5),
    ("rect2p5x10", 2.5, 10.0),
    ("rect20x5", 20.0, 5.0),
    ("rect5x20", 5.0, 20.0),
)
REAL_SIZE_PARAMS = {
    "arnold": (1.0, 7.643991189605316),
    "redshift": (1.0, 1.0),
    "vray": (1.9967379376575718, 0.0),
}


def real_size_cases():
    cases = []
    for label, width_cm, height_cm in REAL_SIZE_SHAPES:
        for renderer in ("arnold", "redshift", "vray"):
            intensity, exposure = REAL_SIZE_PARAMS[renderer]
            cases.append({
                "id": "real_%s_%s" % (renderer, label),
                "renderer": renderer,
                "role": "real_size",
                "shape_label": label,
                "intensity": intensity,
                "exposure": exposure,
                "scale_x": width_cm,
                "scale_y": height_cm,
                "scale_z": 1.0,
                "light_width_cm": width_cm,
                "light_height_cm": height_cm,
                "light_area_cm2": width_cm * height_cm,
            })
    return cases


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
