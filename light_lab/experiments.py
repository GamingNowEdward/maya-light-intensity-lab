"""Configuration-driven experiment case generation for Area and Dome lights.

Experiment definitions (grid points, probes, ID patterns, shapes) live in
renderer configs and the shared experiment sections of config/renderers.json.
No measured calibration constants are duplicated here; cases use configured
experiment inputs and only reference renderer ids/modes through the registry.
"""

from __future__ import annotations

from . import registry


def _selected_renderers(renderers, kind, capability="experiment", config=None):
    reg = registry.get_registry(config)
    all_ids = reg.renderer_ids()
    if renderers is None:
        return [r for r in all_ids
                if reg.supports_light(r, kind) and reg.supports(r, capability, kind)
                and not reg.experiment_opt_in(r)]
    if isinstance(renderers, str):
        renderers = [item.strip().lower() for item in renderers.split(",") if item.strip()]
    selected = []
    for renderer in renderers:
        if renderer not in all_ids:
            raise ValueError("unknown renderer %r (expected one of %s)" % (
                renderer, ", ".join(all_ids)))
        if not reg.supports_light(renderer, kind):
            raise ValueError("renderer %r does not support light kind %r" % (renderer, kind))
        if not reg.supports(renderer, capability, kind):
            raise ValueError("renderer %r does not support %s capability for light kind %r" % (
                renderer, capability, kind))
        selected.append(renderer)
    return selected


def _experiment_section(renderer, kind, config=None):
    exp = registry.experiment_config(renderer, kind, config=config)
    if exp is None:
        raise ValueError("renderer %r has no %r experiment configuration" % (renderer, kind))
    return exp


def _point_id(pattern, renderer, role, index, point, **extra):
    context = {"renderer": renderer, "role": role, "index": index}
    context.update(point)
    context.update(extra)
    if not pattern:
        pattern = "{role}_{renderer}_{index:02d}"
    return pattern.format(**context)


def _point_case(renderer, role, index, point, pattern):
    if "intensity" not in point:
        raise ValueError("experiment point missing intensity for %s/%s" % (renderer, role))
    case_id = _point_id(pattern, renderer, role, index, point)
    case = {
        "id": case_id,
        "renderer": renderer,
        "role": role,
        "intensity": float(point["intensity"]),
        "exposure": float(point.get("exposure", 0.0)),
        "light_scale": float(point.get("light_scale", 1.0)),
    }
    for key, value in point.items():
        if key in ("intensity", "exposure", "light_scale"):
            continue
        case[key] = value
    return case


def _section_cases(renderer, role, section_cfg, exp_section):
    if section_cfg is None:
        return []
    points = section_cfg.get("points", [])
    if not isinstance(points, list):
        raise ValueError("experiment points must be a list for %s/%s" % (renderer, role))
    pattern = section_cfg.get("id_pattern", exp_section.get("id_pattern"))
    return [
        _point_case(renderer, role, index, point, pattern)
        for index, point in enumerate(points, 1)
    ]


def area_pilot_cases(renderers=None, config=None):
    """Small pilot brightness cases for registered area-capable renderers."""
    selected = _selected_renderers(renderers, "area", "experiment", config=config)
    cases = []
    for renderer in selected:
        exp = _experiment_section(renderer, "area", config=config)
        cases.extend(_section_cases(renderer, "pilot", exp.get("pilot"), exp))
    return cases


def area_calibration_cases(renderers=None, config=None):
    """Calibration grid plus light-size probes for registered area renderers."""
    selected = _selected_renderers(renderers, "area", "experiment", config=config)
    cases = []
    for renderer in selected:
        exp = _experiment_section(renderer, "area", config=config)
        if exp.get("calibration") is None:
            raise ValueError("renderer %r has no area calibration points" % renderer)
        cases.extend(_section_cases(renderer, "calibration", exp["calibration"], exp))
    for renderer in selected:
        exp = _experiment_section(renderer, "area", config=config)
        cases.extend(_section_cases(renderer, "size_probe", exp.get("size_probes"), exp))
    return cases


def area_real_size_cases(renderers=None, shapes=None, config=None):
    """Real-size rectangular area-light cases from shared shapes and per-mode inputs."""
    selected = _selected_renderers(renderers, "area", "experiment", config=config)
    root_cfg = registry.area_experiment_config(config=config)
    if shapes is None:
        shapes = root_cfg.get("real_size_shapes")
    if not isinstance(shapes, list) or not shapes:
        raise ValueError("area_real_size_cases requires configured real_size_shapes")
    normalized_shapes = []
    for shape in shapes:
        if isinstance(shape, dict):
            label = shape["label"]
            width_cm = float(shape["width_cm"])
            height_cm = float(shape["height_cm"])
        else:
            label, width_cm, height_cm = shape
            width_cm, height_cm = float(width_cm), float(height_cm)
        normalized_shapes.append((label, width_cm, height_cm))
    renderer_params = {}
    for renderer in selected:
        exp = _experiment_section(renderer, "area", config=config)
        real_size = exp.get("real_size") or {}
        params = real_size.get("params")
        if not isinstance(params, dict) or "intensity" not in params:
            raise ValueError("renderer %r has no experiment.area.real_size.params" % renderer)
        renderer_params[renderer] = (
            float(params["intensity"]), float(params.get("exposure", 0.0)))
    cases = []
    for label, width_cm, height_cm in normalized_shapes:
        for renderer in selected:
            intensity, exposure = renderer_params[renderer]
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


def _dome_experiment(renderer, config=None):
    exp = _experiment_section(renderer, "dome", config=config)
    if not isinstance(exp.get("points"), list):
        raise ValueError("renderer %r dome experiment missing points" % renderer)
    return exp


def dome_illumination_cases(renderers=None, config=None):
    """Constant-color and HDRI dome illumination cases for dome-capable renderers."""
    selected = _selected_renderers(renderers, "dome", "experiment", config=config)
    root_cfg = registry.dome_experiment_config(config=config)
    materials = root_cfg.get("materials")
    if not isinstance(materials, list) or not materials:
        raise ValueError("dome experiment requires shared materials configuration")
    cases = []
    for material_cfg in materials:
        material = material_cfg["name"]
        color = [float(v) for v in material_cfg.get("color", [1.0, 1.0, 1.0])]
        for renderer in selected:
            exp = _dome_experiment(renderer, config=config)
            modes = exp.get("modes") or [{"normalize": None, "label": "default"}]
            pattern = exp.get("id_pattern") or "ill_{material}_{renderer}_{label}_i{intensity:g}_e{exposure:g}"
            for mode in modes:
                label = mode.get("label", "default")
                for index, point in enumerate(exp["points"], 1):
                    case_id = _point_id(
                        pattern, renderer, "dome_calibration", index, point,
                        material=material, label=label)
                    case = {
                        "id": case_id,
                        "renderer": renderer,
                        "role": "dome_calibration",
                        "scene_kind": "illumination",
                        "material": material,
                        "color": color,
                        "intensity": float(point["intensity"]),
                        "exposure": float(point.get("exposure", 0.0)),
                        "yaw_world_degrees": 0.0,
                    }
                    if mode.get("normalize") is not None:
                        case["normalize"] = bool(mode["normalize"])
                    cases.append(case)
    return cases


def dome_orientation_cases(renderers=None, config=None):
    """HDRI dome orientation cases driven by shared yaw values."""
    selected = _selected_renderers(renderers, "dome", "experiment", config=config)
    root_cfg = registry.dome_experiment_config(config=config)
    yaws = root_cfg.get("orientation_yaws")
    if not isinstance(yaws, list) or not yaws:
        raise ValueError("dome experiment requires shared orientation_yaws configuration")
    cases = []
    for renderer in selected:
        exp = _dome_experiment(renderer, config=config)
        pattern = exp.get("orientation_id_pattern") or "ori_{renderer}_yaw{yaw:g}"
        for yaw in yaws:
            yaw_value = float(yaw)
            case_id = pattern.format(renderer=renderer, yaw=yaw_value)
            cases.append({
                "id": case_id,
                "renderer": renderer,
                "role": "dome_orientation",
                "scene_kind": "orientation",
                "material": "hdri",
                "color": [1.0, 1.0, 1.0],
                "intensity": 1.0,
                "exposure": 0.0,
                "yaw_world_degrees": yaw_value,
            })
    return cases
