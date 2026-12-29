"""Read-only renderer registry backed by ``config/renderers.json``.

The registry separates three concepts:

* renderers   - installed renderer plugins (Arnold, Redshift, V-Ray, ...)
* light kinds - ``area`` and ``dome`` (a renderer may support only one)
* modes       - renderer operating modes (normalization, unit modes, ...)

Renderer configuration files describe node types, attributes, plugins,
intensity models, area behavior, experiment parameters and capabilities.
Measured calibration factors are loaded from data files, never from config.

Set ``LIGHT_LAB_RENDERERS_CONFIG`` to a manifest path (or a directory that
contains ``renderers.json``) to load an alternative configuration tree.
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MANIFEST_PATH = os.path.join(ROOT, "config", "renderers.json")
ENV_VAR = "LIGHT_LAB_RENDERERS_CONFIG"
MANIFEST_SCHEMA = "maya_light_lab_renderers_v1"
RENDERER_SCHEMA = "maya_light_lab_renderer_v1"
LIGHT_KINDS = ("area", "dome")
RENDERER_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
ADAPTER_FUNCTIONS = (
    "create_light",
    "configure_light",
    "create_receiver_material",
    "wire_dome_hdri",
    "configure_renderer",
)
_CACHE = {}


def _read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _require_dict(value, label):
    if not isinstance(value, dict):
        raise ValueError("%s must be an object" % label)
    return value


def _require_string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s must be a non-empty string" % label)
    return value


def _require_bool(value, label):
    if not isinstance(value, bool):
        raise ValueError("%s must be a boolean" % label)
    return value


def _validate_renderer_id(value, label="renderer id"):
    if not isinstance(value, str) or not value:
        raise ValueError("%s must be a non-empty lowercase identifier" % label)
    if not RENDERER_ID_RE.fullmatch(value):
        raise ValueError(
            "%s %r must be a lowercase identifier starting with a letter and containing "
            "only [a-z0-9_-]" % (label, value))
    return value


def _require_number(value, label, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("%s must be numeric" % label)
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("%s must be finite" % label)
    if positive and number <= 0.0:
        raise ValueError("%s must be > 0" % label)
    return number


def _resolve_manifest_path(path=None):
    if path is None:
        path = os.environ.get(ENV_VAR) or DEFAULT_MANIFEST_PATH
    path = os.path.abspath(path)
    if os.path.isdir(path):
        path = os.path.join(path, "renderers.json")
    if not os.path.isfile(path):
        raise FileNotFoundError("renderer manifest not found: %s" % path)
    return path


def _project_root(manifest_path):
    manifest_dir = os.path.dirname(manifest_path)
    parent = os.path.dirname(manifest_dir)
    if os.path.basename(manifest_dir) == "config" and parent:
        return parent
    return manifest_dir


def _validate_intensity_model(model, label):
    _require_dict(model, label)
    kind = model.get("type")
    if kind not in ("intensity_exposure", "intensity_only"):
        raise ValueError("%s.type must be 'intensity_exposure' or 'intensity_only'" % label)
    _require_string(model.get("intensity_attr"), "%s.intensity_attr" % label)
    if kind == "intensity_exposure":
        _require_string(model.get("exposure_attr"), "%s.exposure_attr" % label)
        if "exposure_base" in model:
            base = _require_number(model["exposure_base"], "%s.exposure_base" % label, positive=True)
            if abs(base - 1.0) < 1e-12:
                raise ValueError("%s.exposure_base must differ from 1" % label)
    ignored = model.get("exposure_ignored_when")
    if ignored is not None:
        ignored = _require_dict(ignored, "%s.exposure_ignored_when" % label)
        for key, value in ignored.items():
            _require_string(key, "%s.exposure_ignored_when key" % label)
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError("%s.exposure_ignored_when[%s] must be scalar" % (label, key))


def _validate_area_behavior(behavior, label, conversion_capable):
    _require_dict(behavior, label)
    kind = behavior.get("type")
    if kind not in ("normalized", "scaled", "unknown"):
        raise ValueError("%s.type must be 'normalized', 'scaled' or 'unknown'" % label)
    power = behavior.get("area_power")
    if kind == "normalized":
        if power != 0:
            raise ValueError("%s.area_power must be 0 for normalized behavior" % label)
    elif kind == "scaled":
        if power != 1:
            raise ValueError("%s.area_power must be 1 for scaled behavior" % label)
    else:
        if conversion_capable:
            raise ValueError("%s.area_power cannot be unknown for a conversion-capable mode" % label)
        if power not in (0, 1, None):
            raise ValueError("%s.area_power must be 0, 1 or null for unknown behavior" % label)
    if "area_sensitive" in behavior and not isinstance(behavior["area_sensitive"], (bool, type(None))):
        raise ValueError("%s.area_sensitive must be boolean or null" % label)


def _validate_configure(configure, label):
    _require_dict(configure, label)
    for key in ("static", "required_static", "option_attrs"):
        if key in configure:
            _require_dict(configure[key], "%s.%s" % (label, key))
    if "required_option_attrs" in configure:
        attrs = configure["required_option_attrs"]
        if not isinstance(attrs, list) or any(not isinstance(a, str) for a in attrs):
            raise ValueError("%s.required_option_attrs must be a list of strings" % label)


def _validate_renderer(config, expected_id, path):
    _require_dict(config, "renderer config %s" % expected_id)
    if config.get("schema") != RENDERER_SCHEMA:
        raise ValueError("unsupported renderer config schema in %s" % path)
    config_id = _validate_renderer_id(config.get("id"), "renderer config id")
    if config_id != expected_id:
        raise ValueError("renderer config id %r does not match key %r" % (config.get("id"), expected_id))
    if "experiment_opt_in" in config:
        _require_bool(config["experiment_opt_in"], "renderer.experiment_opt_in")
    _require_string(config.get("adapter"), "renderer.adapter")
    plugin = _require_dict(config.get("plugin"), "renderer.plugin")
    _require_string(plugin.get("name"), "renderer.plugin.name")
    capabilities = _require_dict(config.get("capabilities"), "renderer.capabilities")
    lights = _require_dict(config.get("lights"), "renderer.lights")
    supported_lights = capabilities.get("lights")
    if (not isinstance(supported_lights, list) or not supported_lights
            or any(kind not in LIGHT_KINDS for kind in supported_lights)):
        raise ValueError("renderer.capabilities.lights must be a non-empty list of supported light kinds")
    if len(set(supported_lights)) != len(supported_lights):
        raise ValueError("renderer.capabilities.lights must not contain duplicates")
    for kind in supported_lights:
        if kind not in lights:
            raise ValueError("renderer declares light kind %r but has no light config" % kind)
    for kind in lights:
        if kind not in LIGHT_KINDS:
            raise ValueError("unknown light kind %r in renderer.lights" % kind)
        if kind not in supported_lights:
            raise ValueError(
                "renderer.lights.%s is not listed in capabilities.lights" % kind)
    for capability in ("experiment", "analysis", "conversion"):
        values = capabilities.get(capability, [])
        if not isinstance(values, list) or any(kind not in LIGHT_KINDS for kind in values):
            raise ValueError("renderer.capabilities.%s must list light kinds" % capability)
        if len(set(values)) != len(values):
            raise ValueError("renderer.capabilities.%s must not contain duplicates" % capability)
        unsupported = [kind for kind in values if kind not in supported_lights]
        if unsupported:
            raise ValueError(
                "renderer.capabilities.%s lists unsupported light kind(s): %s"
                % (capability, ", ".join(unsupported)))
    for kind, light_cfg in lights.items():
        light_label = "renderer.lights.%s" % kind
        _require_dict(light_cfg, light_label)
        _require_string(light_cfg.get("node_type"), "%s.node_type" % light_label)
        creation = light_cfg.get("creation", "shading_node")
        if creation not in ("shading_node", "transform_node"):
            raise ValueError("%s.creation must be 'shading_node' or 'transform_node'" % light_label)
        attrs = _require_dict(light_cfg.get("attributes"), "%s.attributes" % light_label)
        for attr_name in ("intensity", "color"):
            _require_string(attrs.get(attr_name), "%s.attributes.%s" % (light_label, attr_name))
        _validate_intensity_model(light_cfg.get("intensity_model"), "%s.intensity_model" % light_label)
        _validate_configure(light_cfg.get("configure", {}), "%s.configure" % light_label)
        if "size_mapping" in light_cfg:
            size_mapping = _require_dict(
                light_cfg["size_mapping"], "%s.size_mapping" % light_label)
            multiplier = _require_dict(
                size_mapping.get("scale_multiplier"),
                "%s.size_mapping.scale_multiplier" % light_label)
            axis_values = {}
            for axis in ("x", "y", "z"):
                axis_values[axis] = _require_number(
                    multiplier.get(axis),
                    "%s.size_mapping.scale_multiplier.%s" % (light_label, axis),
                    positive=True)
            factor = size_mapping.get("reference_area_to_physical_area_factor")
            if factor is not None:
                factor = _require_number(
                    factor,
                    "%s.size_mapping.reference_area_to_physical_area_factor" % light_label,
                    positive=True)
                if abs(factor - axis_values["x"] * axis_values["y"]) > 1e-9 * factor:
                    raise ValueError(
                        "%s.size_mapping.reference_area_to_physical_area_factor must "
                        "equal scale_multiplier.x * scale_multiplier.y" % light_label)
            for key in ("reference_convention", "target_convention",
                        "reference_area_definition", "physical_area_definition",
                        "basis", "status"):
                if key in size_mapping:
                    _require_string(size_mapping[key],
                                    "%s.size_mapping.%s" % (light_label, key))
        if kind == "dome":
            _require_number(light_cfg.get("yaw_baseline_degrees", 0.0), "%s.yaw_baseline_degrees" % light_label)
    modes = _require_dict(config.get("modes"), "renderer.modes")
    if not modes:
        raise ValueError("renderer.modes must not be empty")
    default_mode = config.get("default_mode")
    if default_mode not in modes:
        raise ValueError("renderer.default_mode %r is not defined in modes" % default_mode)
    for mode_name, mode in modes.items():
        label = "renderer.modes.%s" % mode_name
        _require_dict(mode, label)
        _require_dict(mode.get("options", {}), "%s.options" % label)
        mode_caps = _require_dict(mode.get("capabilities", {}), "%s.capabilities" % label)
        conversion_capable = bool(mode_caps.get("conversion", False))
        _validate_area_behavior(mode.get("area_behavior", {}), "%s.area_behavior" % label, conversion_capable)
        if "calibration_key" in mode:
            _require_string(mode["calibration_key"], "%s.calibration_key" % label)
        for key in ("area_basis", "calibration_status"):
            if key in mode:
                _require_string(mode[key], "%s.%s" % (label, key))
    calibration = config.get("calibration")
    if calibration is not None:
        _require_dict(calibration, "renderer.calibration")
        if calibration.get("format") not in ("mapping_v2", "scales_v1"):
            raise ValueError("renderer.calibration.format must be 'mapping_v2' or 'scales_v1'")
        _require_string(calibration.get("file"), "renderer.calibration.file")
    if "receiver_material" in config:
        material = _require_dict(config["receiver_material"], "renderer.receiver_material")
        _require_string(material.get("node_type"), "renderer.receiver_material.node_type")
        _require_dict(material.get("params", {}), "renderer.receiver_material.params")
    if "renderer_settings" in config:
        _require_dict(config["renderer_settings"], "renderer.renderer_settings")
    if "maya_versions" in plugin:
        versions = plugin["maya_versions"]
        if (not isinstance(versions, list) or not versions
                or any(not isinstance(item, str) or not item.strip() for item in versions)):
            raise ValueError("renderer.plugin.maya_versions must be a non-empty list of strings")
    if "build_cli" in config:
        build_cli = _require_dict(config["build_cli"], "renderer.build_cli")
        options = _require_dict(build_cli.get("options", {}), "renderer.build_cli.options")
        for option_key, spec in options.items():
            _require_dict(spec, "renderer.build_cli.options.%s" % option_key)
            _require_string(spec.get("flag"), "renderer.build_cli.options.%s.flag" % option_key)
            if spec.get("type") not in ("bool", "int", "float", "string"):
                raise ValueError("renderer.build_cli.options.%s.type is invalid" % option_key)
    return config


def _mapping_v2_entry(doc, key):
    if not isinstance(doc, dict):
        raise ValueError("mapping_v2 calibration data must be an object")
    constants = doc.get("constants")
    if not isinstance(constants, dict):
        raise ValueError("mapping_v2 calibration data missing constants")
    if key in ("arnold_normalized", "arnold"):
        g_arnold = _require_number(constants.get("g_arnold"), "constants.g_arnold", positive=True)
        return {"arnold_per_effective": 1.0, "g_arnold": g_arnold}
    if key == "redshift_default":
        return {"arnold_per_effective": _require_number(
            constants.get("arnold_per_redshift"), "constants.arnold_per_redshift", positive=True)}
    if key == "vray_default":
        return {"arnold_per_effective": _require_number(
            constants.get("arnold_per_vray"), "constants.arnold_per_vray", positive=True)}
    if key == "redshift_normalize_true":
        section = (doc.get("variants") or {}).get("redshift_normalize_true")
        if not isinstance(section, dict):
            raise ValueError("mapping_v2 calibration data missing variants.redshift_normalize_true")
        variant = section.get("constants", section)
        if not isinstance(variant, dict) or "arnold_per_redshift_normalized" not in variant:
            raise ValueError("mapping_v2 calibration data missing arnold_per_redshift_normalized")
        return {"arnold_per_effective": _require_number(
            variant["arnold_per_redshift_normalized"],
            "variants.redshift_normalize_true.arnold_per_redshift_normalized", positive=True)}
    if key in ("renderman_default", "renderman_normalized"):
        section = (doc.get("renderers") or {}).get("renderman")
        if not isinstance(section, dict):
            raise ValueError("mapping_v2 calibration data missing renderers.renderman")
        mode = key.split("_", 1)[1]
        scales = section.get("scales")
        if not isinstance(scales, dict) or not isinstance(scales.get(mode), dict):
            raise ValueError("mapping_v2 renderers.renderman missing scales.%s" % mode)
        entry = dict(scales[mode])
        _require_number(entry.get("arnold_per_effective"),
                        "renderers.renderman.scales.%s.arnold_per_effective" % mode,
                        positive=True)
        if entry.get("area_power") not in (0, 1):
            raise ValueError("renderers.renderman.scales.%s.area_power must be 0 or 1" % mode)
        return entry
    raise ValueError("unknown mapping_v2 calibration key %r" % key)


def _mapping_v2_factor(doc, key):
    entry = _mapping_v2_entry(doc, key)
    return float(entry["arnold_per_effective"])


def _scales_v1_entry(doc, key):
    if not isinstance(doc, dict) or not isinstance(doc.get("scales"), dict):
        raise ValueError("scales_v1 calibration data must contain a scales object")
    if key not in doc["scales"]:
        raise ValueError("scales_v1 calibration data missing scale key %r" % key)
    entry = doc["scales"][key]
    if isinstance(entry, dict):
        if "arnold_per_effective" not in entry:
            raise ValueError("scales_v1 entry %r missing arnold_per_effective" % key)
        value = entry["arnold_per_effective"]
    else:
        entry = {"arnold_per_effective": entry}
        value = entry["arnold_per_effective"]
    _require_number(value, "scales.%s.arnold_per_effective" % key, positive=True)
    return entry


def _scales_v1_factor(doc, key):
    return float(_scales_v1_entry(doc, key)["arnold_per_effective"])


class Registry:
    """Validated, immutable renderer configuration view."""

    def __init__(self, manifest_path):
        self.path = manifest_path
        self.root = _project_root(manifest_path)
        self._manifest_dir = os.path.dirname(manifest_path)
        manifest = _read_json(manifest_path)
        _require_dict(manifest, "renderer manifest")
        if manifest.get("schema") != MANIFEST_SCHEMA:
            raise ValueError("unsupported renderer manifest schema in %s" % manifest_path)
        renderer_entries = _require_dict(manifest.get("renderers"), "renderer manifest.renderers")
        if not renderer_entries:
            raise ValueError("renderer manifest.renderers must not be empty")
        self._manifest = copy.deepcopy(manifest)
        self._renderers = {}
        for renderer_id, relpath in renderer_entries.items():
            _validate_renderer_id(renderer_id, "renderer manifest key")
            _require_string(relpath, "renderer path for %s" % renderer_id)
            cfg_path = os.path.abspath(os.path.join(self._manifest_dir, relpath))
            if not os.path.isfile(cfg_path):
                raise FileNotFoundError("renderer config missing for %s: %s" % (renderer_id, relpath))
            cfg = _validate_renderer(_read_json(cfg_path), renderer_id, relpath)
            self._renderers[renderer_id] = copy.deepcopy(cfg)
        self._renderer_ids = tuple(renderer_entries.keys())
        tokens = _require_dict(manifest.get("tokens", {}), "renderer manifest.tokens")
        self._tokens = {}
        for token, spec in tokens.items():
            _require_string(token, "token name")
            _require_dict(spec, "token %s" % token)
            renderer_id = spec.get("renderer")
            mode = spec.get("mode")
            if renderer_id not in self._renderers:
                raise ValueError("token %r refers to unknown renderer %r" % (token, renderer_id))
            modes = self._renderers[renderer_id]["modes"]
            resolved_mode = mode if mode is not None else self._renderers[renderer_id]["default_mode"]
            if resolved_mode not in modes:
                raise ValueError("token %r refers to unknown mode %r for %s" % (token, resolved_mode, renderer_id))
            self._tokens[token] = {"renderer": renderer_id, "mode": resolved_mode}
        self._token_specs_by_renderer_mode = {}
        for token, spec in self._tokens.items():
            self._token_specs_by_renderer_mode.setdefault((spec["renderer"], spec["mode"]), token)
        self._calibration_cache = {}
        self._adapter_cache = {}

    # ---- basic queries -----------------------------------------------------

    @property
    def manifest(self):
        return copy.deepcopy(self._manifest)

    def section(self, name, default=None):
        return copy.deepcopy(self._manifest.get(name, default))

    def renderer_ids(self, kind=None):
        if kind is None:
            return self._renderer_ids
        return tuple(r for r in self._renderer_ids if self.supports_light(r, kind))

    def token_names(self):
        return tuple(self._tokens.keys())

    def unknown_token_message(self):
        return "unknown renderer %r (expected one of %s)" % (
            None, ", ".join(self._tokens.keys()))

    def resolve_token(self, token):
        if token not in self._tokens:
            raise ValueError("unknown renderer %r (expected one of %s)" % (
                token, ", ".join(self._tokens.keys())))
        spec = self._tokens[token]
        return spec["renderer"], spec["mode"]

    def token_spec(self, token):
        if token not in self._tokens:
            raise ValueError("unknown renderer %r (expected one of %s)" % (
                token, ", ".join(self._tokens.keys())))
        return copy.deepcopy(self._tokens[token])

    def token_for(self, renderer, mode=None):
        mode = self.mode_name(renderer, mode)
        return self._token_specs_by_renderer_mode.get((renderer, mode))

    def renderer_config(self, renderer):
        if renderer not in self._renderers:
            raise ValueError("unknown renderer %r (expected one of %s)" % (
                renderer, ", ".join(self._renderer_ids)))
        return copy.deepcopy(self._renderers[renderer])

    def _renderer(self, renderer):
        if renderer not in self._renderers:
            raise ValueError("unknown renderer %r (expected one of %s)" % (
                renderer, ", ".join(self._renderer_ids)))
        return self._renderers[renderer]

    def capabilities(self, renderer):
        return copy.deepcopy(self._renderer(renderer).get("capabilities", {}))

    def supports_light(self, renderer, kind):
        cfg = self._renderer(renderer)
        caps = cfg.get("capabilities", {})
        lights = caps.get("lights", [])
        return kind in lights and kind in cfg.get("lights", {})

    def supports(self, renderer, capability, kind="area"):
        cfg = self._renderer(renderer)
        values = cfg.get("capabilities", {}).get(capability, [])
        return kind in values and self.supports_light(renderer, kind)

    def plugin(self, renderer):
        return copy.deepcopy(self._renderer(renderer).get("plugin", {}))

    def plugin_name(self, renderer):
        return self._renderer(renderer)["plugin"]["name"]

    def maya_versions(self, renderer):
        plugin = self._renderer(renderer).get("plugin", {})
        versions = plugin.get("maya_versions")
        if versions is None:
            return None
        return tuple(str(item) for item in versions)

    def supports_maya_version(self, renderer, version):
        versions = self.maya_versions(renderer)
        if versions is None:
            return True
        return str(version) in versions

    def render_command(self, renderer):
        plugin = self._renderer(renderer).get("plugin", {})
        return plugin.get("render_command", renderer)

    def render_one_frame_per_process(self, renderer):
        plugin = self._renderer(renderer).get("plugin", {})
        return bool(plugin.get("render_one_frame_per_process", False))

    def experiment_opt_in(self, renderer):
        """True when experiments must be requested explicitly for this renderer."""
        return bool(self._renderer(renderer).get("experiment_opt_in", False))

    def default_mode(self, renderer):
        return self._renderer(renderer)["default_mode"]

    def mode_names(self, renderer):
        return tuple(self._renderer(renderer)["modes"].keys())

    def mode_name(self, renderer, mode=None):
        cfg = self._renderer(renderer)
        resolved = mode if mode is not None else cfg["default_mode"]
        if resolved not in cfg["modes"]:
            raise ValueError("unknown mode %r for renderer %r (expected one of %s)" % (
                resolved, renderer, ", ".join(cfg["modes"].keys())))
        return resolved

    def mode_config(self, renderer, mode=None):
        resolved = self.mode_name(renderer, mode)
        return copy.deepcopy(self._renderer(renderer)["modes"][resolved])

    def mode_options(self, renderer, mode=None):
        return copy.deepcopy(self.mode_config(renderer, mode).get("options", {}))

    def area_behavior(self, renderer, mode=None):
        return copy.deepcopy(self.mode_config(renderer, mode).get("area_behavior", {}))

    def area_size_mapping(self, renderer):
        """Return the area light reference-to-target physical size mapping, if any."""
        cfg = self._renderer(renderer)
        light_cfg = cfg.get("lights", {}).get("area", {})
        mapping = light_cfg.get("size_mapping")
        return copy.deepcopy(mapping) if isinstance(mapping, dict) else None

    def light_config(self, renderer, kind):
        cfg = self._renderer(renderer)
        if not self.supports_light(renderer, kind):
            raise ValueError("renderer %r does not support light kind %r" % (renderer, kind))
        return copy.deepcopy(cfg["lights"][kind])

    def intensity_model(self, renderer, kind, mode=None):
        if not self.supports_light(renderer, kind):
            raise ValueError("renderer %r does not support light kind %r" % (renderer, kind))
        # Area behavior and model can be mode-scoped via mode["intensity_model"];
        # dome uses the renderer's light config directly.
        cfg = self._renderer(renderer)
        if kind == "area" and mode is not None:
            mode_cfg = cfg["modes"][self.mode_name(renderer, mode)]
            if "intensity_model" in mode_cfg:
                return copy.deepcopy(mode_cfg["intensity_model"])
        return copy.deepcopy(cfg["lights"][kind]["intensity_model"])

    def experiment_config(self, renderer, kind):
        cfg = self._renderer(renderer)
        experiments = cfg.get("experiment", {})
        if kind not in experiments:
            return None
        return copy.deepcopy(experiments[kind])

    def workspace_section(self, name, default=None):
        return copy.deepcopy(self._manifest.get(name, default))

    def scene_profile(self, name):
        profiles = self._manifest.get("scene_profiles")
        if not isinstance(profiles, dict) or name not in profiles:
            raise ValueError("unknown scene profile %r" % name)
        return copy.deepcopy(profiles[name])

    def yaw_baseline(self, renderer):
        light_cfg = self.light_config(renderer, "dome")
        return float(light_cfg.get("yaw_baseline_degrees", 0.0))

    def adapter(self, renderer, module_path=None):
        cfg = self._renderer(renderer)
        if module_path is None:
            module_path = cfg["adapter"]
        if renderer not in self._adapter_cache or self._adapter_cache[renderer][0] != module_path:
            try:
                module = importlib.import_module(module_path)
            except Exception as exc:
                raise ImportError("cannot import adapter %r for renderer %r: %s" % (
                    module_path, renderer, exc)) from exc
            missing = [name for name in ADAPTER_FUNCTIONS if not callable(getattr(module, name, None))]
            if missing:
                raise RuntimeError("adapter %r for renderer %r missing callables: %s" % (
                    module_path, renderer, ", ".join(missing)))
            self._adapter_cache[renderer] = (module_path, module)
        return self._adapter_cache[renderer][1]

    # ---- intensity / exposure semantics -----------------------------------

    def _exposure_applies(self, model, context):
        if context is not None:
            if "exposure_applies" in context and context["exposure_applies"] is not None:
                return bool(context["exposure_applies"])
        ignored = model.get("exposure_ignored_when")
        if isinstance(ignored, dict):
            check = dict(context or {})
            if "material" in ignored and "map_source" not in check:
                check["map_source"] = "shader"
            if all(key in check and check[key] == value for key, value in ignored.items()):
                return False
        return True

    def exposure_applies(self, renderer, kind="area", mode=None, context=None):
        model = self.intensity_model(renderer, kind, mode=mode if kind == "area" else None)
        return self._exposure_applies(model, context)

    def effective_intensity(self, renderer, intensity, exposure=0.0, kind="area", mode=None,
                            context=None):
        model = self.intensity_model(renderer, kind, mode=mode if kind == "area" else None)
        value = float(intensity)
        if model.get("type") == "intensity_only":
            return value
        if not self._exposure_applies(model, context):
            return value
        base = float(model.get("exposure_base", 2.0))
        return value * (base ** float(exposure))

    # ---- calibration -------------------------------------------------------

    def _load_calibration_doc(self, cfg, calibration):
        relpath = calibration["file"]
        path = relpath if os.path.isabs(relpath) else os.path.join(self.root, relpath)
        if not os.path.isfile(path):
            raise FileNotFoundError("calibration data file not found: %s" % relpath)
        stat = os.stat(path)
        signature = (stat.st_mtime_ns, stat.st_size)
        cached = self._calibration_cache.get(path)
        if cached is None or cached[0] != signature:
            doc = _read_json(path)
            self._calibration_cache[path] = (signature, doc)
            return doc
        return cached[1]

    def calibration_status(self, name, mode=None):
        """Return calibration availability and measured scale for a token or renderer/mode."""
        if isinstance(name, str) and name in self._tokens:
            token_renderer, token_mode = self.resolve_token(name)
            if mode is None or mode == token_mode:
                renderer, resolved_mode = token_renderer, token_mode
            elif name in self._renderers:
                renderer = name
                resolved_mode = self.mode_name(renderer, mode)
            else:
                raise ValueError("token %r is bound to mode %r, not %r" % (name, token_mode, mode))
        else:
            renderer = name
            resolved_mode = self.mode_name(renderer, mode)
        cfg = self._renderer(renderer)
        mode_cfg = cfg["modes"][resolved_mode]
        status = {
            "renderer": renderer,
            "mode": resolved_mode,
            "token": self.token_for(renderer, resolved_mode),
            "calibrated": False,
            "factor": None,
            "area_power": None,
            "area_behavior": copy.deepcopy(mode_cfg.get("area_behavior", {})),
            "area_basis": mode_cfg.get("area_basis"),
            "measurement_status": mode_cfg.get("calibration_status", "unknown"),
            "directly_validated": None,
            "legacy_factor": None,
            "size_mapping": self.area_size_mapping(renderer),
            "reason": None,
        }
        if not self.supports(renderer, "conversion", "area"):
            status["reason"] = "renderer/mode does not declare area conversion capability"
            return status
        if not mode_cfg.get("capabilities", {}).get("conversion", False):
            status["reason"] = "mode %r does not declare conversion capability" % resolved_mode
            return status
        calibration = cfg.get("calibration")
        key = mode_cfg.get("calibration_key")
        if not isinstance(calibration, dict) or not key:
            status["reason"] = "no calibration data source/key configured"
            return status
        behavior = mode_cfg.get("area_behavior", {})
        power = behavior.get("area_power")
        if power not in (0, 1):
            status["reason"] = "area behavior power is not calibrated for mode %r" % resolved_mode
            return status
        entry = {}
        try:
            doc = self._load_calibration_doc(cfg, calibration)
            fmt = calibration["format"]
            if fmt == "mapping_v2":
                entry = _mapping_v2_entry(doc, key)
                factor = float(entry["arnold_per_effective"])
            else:
                entry = _scales_v1_entry(doc, key)
                factor = _scales_v1_factor(doc, key)
        except Exception as exc:
            status["reason"] = str(exc)
            return status
        if (fmt == "mapping_v2" and key.startswith("renderman_")
                and entry.get("area_power") != int(power)):
            status["reason"] = (
                "mapping_v2 area_power %r does not match configured mode area_power %r"
                % (entry.get("area_power"), power))
            return status
        status.update({
            "calibrated": True,
            "factor": factor,
            "area_power": int(power),
            "format": calibration.get("format"),
            "file": calibration.get("file"),
            "calibration_key": key,
            "reason": None,
        })
        if isinstance(entry, dict):
            if entry.get("area_basis") is not None:
                status["area_basis"] = entry["area_basis"]
            if entry.get("measurement_status") is not None:
                status["measurement_status"] = entry["measurement_status"]
            if entry.get("directly_validated") is not None:
                status["directly_validated"] = bool(entry["directly_validated"])
            if entry.get("validation_status") is not None:
                status["validation_status"] = entry["validation_status"]
            for key_name in ("legacy_factor", "legacy_arnold_per_effective",
                             "reference_area_to_physical_area_factor",
                             "base_normalized_constant"):
                if key_name in entry:
                    status[key_name] = entry[key_name]
        return status

    def is_calibrated(self, name, mode=None):
        return bool(self.calibration_status(name, mode=mode)["calibrated"])

    def calibration_factor(self, name, mode=None):
        status = self.calibration_status(name, mode=mode)
        if not status["calibrated"]:
            raise ValueError("not calibrated for conversion: %s%s: %s" % (
                name, " mode %r" % mode if mode is not None else "", status["reason"]))
        return status

    def exposure_base(self, name, mode=None):
        if name in self._tokens:
            renderer, resolved_mode = self.resolve_token(name)
        else:
            renderer = name
            resolved_mode = self.mode_name(renderer, mode)
        model = self.intensity_model(renderer, "area", mode=resolved_mode)
        return float(model.get("exposure_base", 2.0))


# ---- module-level cache and convenience API -------------------------------

def _signature(manifest_path):
    manifest = _read_json(manifest_path)
    entries = manifest.get("renderers") or {}
    parts = [manifest_path, os.stat(manifest_path).st_mtime_ns]
    for renderer_id, relpath in entries.items():
        cfg_path = os.path.abspath(os.path.join(os.path.dirname(manifest_path), relpath))
        if not os.path.isfile(cfg_path):
            raise FileNotFoundError("renderer config missing for %s: %s" % (renderer_id, relpath))
        parts.extend([renderer_id, cfg_path, os.stat(cfg_path).st_mtime_ns])
    return tuple(parts)


def load_registry(path=None):
    manifest_path = _resolve_manifest_path(path)
    signature = _signature(manifest_path)
    cached = _CACHE.get(manifest_path)
    if cached is not None and cached[0] == signature:
        return cached[1]
    registry = Registry(manifest_path)
    _CACHE[manifest_path] = (signature, registry)
    return registry


def clear_cache():
    _CACHE.clear()


def get_registry(path=None):
    return load_registry(path)


def renderer_ids(kind=None, config=None):
    return get_registry(config).renderer_ids(kind=kind)


def token_names(config=None):
    return get_registry(config).token_names()


def renderer_config(renderer, config=None):
    return get_registry(config).renderer_config(renderer)


def mode_config(renderer, mode=None, config=None):
    return get_registry(config).mode_config(renderer, mode)


def mode_options(renderer, mode=None, config=None):
    return get_registry(config).mode_options(renderer, mode)


def default_mode(renderer, config=None):
    return get_registry(config).default_mode(renderer)


def mode_names(renderer, config=None):
    return get_registry(config).mode_names(renderer)


def light_config(renderer, kind, config=None):
    return get_registry(config).light_config(renderer, kind)


def intensity_model(renderer, kind, mode=None, config=None):
    return get_registry(config).intensity_model(renderer, kind, mode=mode)


def area_behavior(renderer, mode=None, config=None):
    return get_registry(config).area_behavior(renderer, mode)


def area_size_mapping(renderer, config=None):
    return get_registry(config).area_size_mapping(renderer)


def experiment_config(renderer, kind, config=None):
    return get_registry(config).experiment_config(renderer, kind)


def capabilities(renderer, config=None):
    return get_registry(config).capabilities(renderer)


def supports_light(renderer, kind, config=None):
    return get_registry(config).supports_light(renderer, kind)


def supports(renderer, capability, kind="area", config=None):
    return get_registry(config).supports(renderer, capability, kind)


def resolve_token(token, config=None):
    return get_registry(config).resolve_token(token)


def token_spec(token, config=None):
    return get_registry(config).token_spec(token)


def token_for(renderer, mode=None, config=None):
    return get_registry(config).token_for(renderer, mode)


def plugin(renderer, config=None):
    return get_registry(config).plugin(renderer)


def plugin_name(renderer, config=None):
    return get_registry(config).plugin_name(renderer)


def maya_versions(renderer, config=None):
    return get_registry(config).maya_versions(renderer)


def supports_maya_version(renderer, version, config=None):
    return get_registry(config).supports_maya_version(renderer, version)


def adapter(renderer, config=None):
    return get_registry(config).adapter(renderer)


def render_command(renderer, config=None):
    return get_registry(config).render_command(renderer)


def render_one_frame_per_process(renderer, config=None):
    return get_registry(config).render_one_frame_per_process(renderer)


def experiment_opt_in(renderer, config=None):
    return get_registry(config).experiment_opt_in(renderer)


def scene_profile(name, config=None):
    return get_registry(config).scene_profile(name)


def area_experiment_config(config=None):
    return get_registry(config).section("area_experiment", {})


def dome_experiment_config(config=None):
    return get_registry(config).section("dome_experiment", {})


def yaw_baseline(renderer, config=None):
    return get_registry(config).yaw_baseline(renderer)


def exposure_applies(renderer, kind="area", mode=None, context=None, config=None):
    return get_registry(config).exposure_applies(renderer, kind, mode=mode, context=context)


def effective_intensity(renderer, intensity, exposure=0.0, kind="area", mode=None,
                        context=None, config=None):
    return get_registry(config).effective_intensity(
        renderer, intensity, exposure, kind=kind, mode=mode, context=context)


def calibration_status(name, mode=None, config=None):
    return get_registry(config).calibration_status(name, mode=mode)


def is_calibrated(name, mode=None, config=None):
    return get_registry(config).is_calibrated(name, mode=mode)


def calibration_factor(name, mode=None, config=None):
    return get_registry(config).calibration_factor(name, mode=mode)


def exposure_base(name, mode=None, config=None):
    return get_registry(config).exposure_base(name, mode=mode)
