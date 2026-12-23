"""Light intensity mapping model (Arnold / Redshift / V-Ray).

Measured scope (see docs/FINDINGS_zh.md): a 1x1 white rectangular area light
with Arnold normalize=True, Redshift fresh-node default normalize=False and
V-Ray units=0 (Default/image), same transform/geometry, raw linear output.

Primary renderer tokens:
  arnold    aiAreaLight (normalize=True):        J_A = intensity * 2**exposure
  redshift  RedshiftPhysicalLight normalize=False: J_R = intensity * 2**exposure
  vray      VRayLightRectShape (units=0):        J_V = intensityMult

Secondary pseudo-renderer token:
  redshift_normalized  RedshiftPhysicalLight with normalize=True explicitly set.

Common Arnold-equivalent brightness scale S:
  S = J_A = arnold_per_redshift * area_cm2 * J_R
          = arnold_per_vray * area_cm2 * J_V                           (primary)
  S = J_A = arnold_per_redshift_normalized * J_R_norm                  (variant)

area_cm2 is the rectangular light's emitting area in Maya cm^2 relative to
the 1x1 cm reference light (default 1.0); it scales the two area-sensitive
(radiance-family) tokens `redshift` (normalize=False) and `vray` (units=0),
while `arnold` and `redshift_normalized` are area-normalized.

Tokens, intensity models, area behavior and calibration references are read
from ``config/renderers.json`` / renderer configs via ``light_lab.registry``.
Measured factors continue to live in ``data/mapping.json`` (or a renderer's
configured calibration data file); configuration never embeds measured values.
"""

from __future__ import annotations

import json
import math
import os

from . import registry as _registry

RENDERERS = _registry.renderer_ids()
RENDERER_TOKENS = _registry.token_names()
TWO_PARAM_TOKENS = tuple(
    token for token in RENDERER_TOKENS
    if _registry.intensity_model(
        _registry.resolve_token(token)[0], "area",
        mode=_registry.resolve_token(token)[1])["type"] == "intensity_exposure"
)
MAPPING_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "mapping.json")
_CACHE = {}
SPLIT_MODES = ("exposure", "intensity", "fixed_exposure", "fixed_intensity")


def _validate_mapping_doc(doc, path):
    constants = doc.get("constants")
    if not isinstance(constants, dict):
        raise ValueError("mapping document missing constants: %s" % path)
    for key in ("arnold_per_redshift", "arnold_per_vray", "redshift_per_vray"):
        value = constants.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError("invalid mapping constant %s: %r" % (key, value))
    if abs(constants["arnold_per_redshift"] * constants["redshift_per_vray"] -
           constants["arnold_per_vray"]) > 1e-9 * constants["arnold_per_vray"]:
        raise ValueError("mapping constants are not self-consistent")
    variant_section = (doc.get("variants") or {}).get("redshift_normalize_true")
    if variant_section is not None:
        variant = variant_section.get("constants", variant_section)
        keys = ("arnold_per_redshift_normalized", "redshift_normalized_per_vray")
        for key in keys:
            value = variant.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError("invalid variant constant %s: %r" % (key, value))
        if abs(variant["arnold_per_redshift_normalized"] * variant["redshift_normalized_per_vray"] -
               constants["arnold_per_vray"]) > 1e-9 * constants["arnold_per_vray"]:
            raise ValueError("redshift normalize=True variant constants are not self-consistent")


def load_mapping(path=None):
    path = os.path.abspath(path or MAPPING_PATH)
    if path not in _CACHE:
        with open(path, "r", encoding="utf-8") as handle:
            doc = json.load(handle)
        _validate_mapping_doc(doc, path)
        _CACHE[path] = doc
    return _CACHE[path]


def _check_renderer(renderer):
    tokens = _registry.token_names()
    if renderer not in tokens:
        raise ValueError("unknown renderer %r (expected one of %s)" % (renderer, ", ".join(tokens)))
    return renderer


def _positive(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("%s must be numeric" % name)
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError("%s must be finite and > 0, got %r" % (name, value))
    return value


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("%s must be numeric" % name)
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("%s must be finite, got %r" % (name, value))
    return value


def _is_legacy_mapping_token(renderer):
    if renderer in ("arnold", "redshift", "vray"):
        return True
    spec = _registry.token_spec(renderer)
    renderer_id, mode = spec["renderer"], spec["mode"]
    mode_cfg = _registry.mode_config(renderer_id, mode)
    return mode_cfg.get("calibration_key") == "redshift_normalize_true"


def _legacy_scale_with_mapping(renderer, mapping, area_cm2):
    constants = mapping["constants"]
    if renderer == "arnold":
        return 1.0
    if renderer == "redshift":
        return constants["arnold_per_redshift"] * area_cm2
    if renderer == "vray":
        return constants["arnold_per_vray"] * area_cm2
    variant_section = (mapping.get("variants") or {}).get("redshift_normalize_true")
    if not variant_section:
        raise ValueError("mapping document has no redshift normalize=True variant constants")
    variant = variant_section.get("constants", variant_section)
    if "arnold_per_redshift_normalized" not in variant:
        raise ValueError("mapping document has no redshift normalize=True variant constants")
    return variant["arnold_per_redshift_normalized"]


def native_effective(renderer, intensity, exposure=0.0):
    """Native effective intensity J_r in the token's own parameter units."""
    _check_renderer(renderer)
    intensity = _positive(intensity, "intensity")
    renderer_id, mode = _registry.resolve_token(renderer)
    model = _registry.intensity_model(renderer_id, "area", mode=mode)
    if model["type"] == "intensity_exposure":
        exposure = _finite(exposure, "exposure")
        base = float(model.get("exposure_base", 2.0))
        return intensity * (base ** exposure)
    return intensity


def arnold_scale_for(renderer, mapping=None, area_cm2=1.0):
    """Arnold-equivalent scale S per native effective unit J_r.

    area_cm2 is the rectangular light's emitting area in Maya scene units
    squared (default unit cm -> cm^2) relative to the 1x1 reference light.
    Arnold normalize=True and Redshift normalize=True are area-normalized;
    Redshift fresh default normalize=False and V-Ray units=0 scale with area.
    """
    _check_renderer(renderer)
    area_cm2 = _positive(area_cm2, "area_cm2")
    if mapping is not None and _is_legacy_mapping_token(renderer):
        return _legacy_scale_with_mapping(renderer, mapping, area_cm2)
    status = _registry.calibration_factor(renderer)
    factor = status["factor"]
    if status["area_power"] == 1:
        return factor * area_cm2
    return factor


def to_arnold_equivalent(renderer, intensity, exposure=0.0, mapping=None, area_cm2=1.0):
    """Arnold-equivalent effective scale S = J_A (for equal linear brightness)."""
    _check_renderer(renderer)
    j = native_effective(renderer, intensity, exposure)
    return arnold_scale_for(renderer, mapping=mapping, area_cm2=area_cm2) * j


def split_effective(renderer, j_native, mode="exposure", fixed=None):
    """Split a native effective intensity J_r into intensity / exposure.

    V-Ray only has intensity, so any valid mode returns intensity=J_r, exposure=0.
    Arnold / Redshift:
      - exposure:          intensity=1.0, exposure=log2(J)
      - intensity:         exposure=0.0, intensity=J
      - fixed_exposure:    keep target exposure=fixed, intensity=J / 2**fixed
      - fixed_intensity:   keep target intensity=fixed, exposure=log2(J / fixed)
    """
    _check_renderer(renderer)
    j_native = _positive(j_native, "effective intensity")
    if mode not in SPLIT_MODES:
        raise ValueError("unknown split mode %r" % (mode,))
    renderer_id, token_mode = _registry.resolve_token(renderer)
    model = _registry.intensity_model(renderer_id, "area", mode=token_mode)
    if not model.get("supports_split", model["type"] == "intensity_exposure"):
        return {"intensity": j_native, "exposure": 0.0}
    if mode == "exposure":
        return {"intensity": 1.0, "exposure": math.log2(j_native)}
    if mode == "intensity":
        return {"intensity": j_native, "exposure": 0.0}
    if mode == "fixed_exposure":
        exposure = _finite(fixed, "fixed exposure")
        return {"intensity": j_native / (2.0 ** exposure), "exposure": exposure}
    intensity_fixed = _positive(fixed, "fixed intensity")
    return {"intensity": intensity_fixed, "exposure": math.log2(j_native / intensity_fixed)}


def params_for_arnold_equivalent(renderer, arnold_equivalent, mode="exposure", fixed=None,
                                 mapping=None, area_cm2=1.0):
    """Convert desired Arnold-equivalent brightness S into native target params."""
    _check_renderer(renderer)
    s = _positive(arnold_equivalent, "arnold_equivalent")
    j_native = s / arnold_scale_for(renderer, mapping=mapping, area_cm2=area_cm2)
    return split_effective(renderer, j_native, mode=mode, fixed=fixed)


def convert(from_renderer, intensity, exposure=0.0, to_renderer="arnold",
            mode="exposure", fixed=None, mapping=None, area_cm2=1.0):
    """Convert source light params to target renderer params (equal brightness)."""
    _check_renderer(from_renderer)
    _check_renderer(to_renderer)
    s = to_arnold_equivalent(from_renderer, intensity, exposure, mapping=mapping, area_cm2=area_cm2)
    return params_for_arnold_equivalent(to_renderer, s, mode=mode, fixed=fixed,
                                        mapping=mapping, area_cm2=area_cm2)
