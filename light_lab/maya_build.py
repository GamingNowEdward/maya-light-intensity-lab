#!/usr/bin/env python
"""Build one keyframed light-intensity test scene per renderer (run under mayapy).

Usage:
  mayapy -B light_lab/maya_build.py --renderer arnold --cases cases.json \
      --scene-out scene.ma --report-out build_report.json [--width 256 --height 256]

The scene contains one 1x1 rectangular area light (white), one 4x4 pure
diffuse receiver plane (albedo 0.5), and one orthographic camera looking at
the receiver center. Frame 1..N correspond to the cases in --cases; only the
light intensity/exposure (and optional light_scale for size probes) changes.

Renderer selection, node/attribute names, intensity models and experiment
criteria come from ``config/renderers.json`` and per-renderer configs.
Renderer-specific Maya operations are isolated in ``light_lab.adapters``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import maya_util as mu  # noqa: E402
from light_lab import registry  # noqa: E402

# Compatibility re-exports for existing callers (lookdev_build, dome_build, ...).
get_attr = mu.get_attr
readback = mu.readback
set_optional = mu.set_optional
set_required = mu.set_required
connect_material = mu.connect_material
aim_transform = mu.aim_transform
collect_environment = mu.collect_environment
configure_color_management = mu.configure_color_management
configure_resolution = mu.configure_resolution
configure_common_globals = mu.configure_common_globals


def _area_renderer_ids():
    reg = registry.get_registry()
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "area")
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", required=True, choices=_area_renderer_ids())
    parser.add_argument("--cases", required=True)
    parser.add_argument("--scene-out", required=True)
    parser.add_argument("--report-out", required=True)
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--redshift-normalize", choices=("true", "false"), default="true",
                        help="RedshiftPhysicalLight.normalize value (fresh node default is false)")
    parser.add_argument("--arnold-normalize", choices=("true", "false"), default="true",
                        help="Arnold aiAreaLight normalize value (fresh node default is true)")
    parser.add_argument("--redshift-units", type=int, choices=(0, 1, 2, 3, 4), default=0,
                        help="RedshiftPhysicalLight.unitsType value (default 0 = Image)")
    parser.add_argument("--vray-units", type=int, choices=(0, 1, 2, 3, 4), default=0,
                        help="VRayLightRectShape.units value (default 0 = default/image)")
    parser.add_argument("--renderman-area-normalize", choices=("true", "false"), default="false",
                        help="PxrRectLight.areaNormalize value (fresh node default is false)")
    parser.add_argument("--scene-profile", choices=("lab", "real_cm", "geometry"), default="lab",
                        help="lab: 1x1 reference light at 5.3 units; real_cm: 10x10 cm card, light at ~34 cm; "
                             "geometry: 40x40 cm card, narrow ortho view, case-driven light position/size")
    return parser.parse_args(argv)


def load_cases(path, renderer):
    with open(path, "r", encoding="utf-8") as handle:
        cases = json.load(handle)
    if not isinstance(cases, list) or not cases:
        raise ValueError("cases JSON must be a non-empty list")
    selected = [case for case in cases if case.get("renderer") == renderer]
    if not selected:
        raise ValueError("no cases for renderer %s" % renderer)
    seen = set()
    for case in selected:
        cid = case["id"]
        if cid in seen:
            raise ValueError("duplicate case id %r" % cid)
        seen.add(cid)
        for key in ("intensity",):
            value = case[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("case %s bad %s: %r" % (cid, key, value))
        exposure = case.get("exposure", 0.0)
        if isinstance(exposure, bool) or not isinstance(exposure, (int, float)) or not math.isfinite(exposure):
            raise ValueError("case %s bad exposure: %r" % (cid, exposure))
        scale = case.get("light_scale", 1.0)
        if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or scale <= 0:
            raise ValueError("case %s bad light_scale: %r" % (cid, scale))
        for key in ("scale_x", "scale_y", "scale_z"):
            if key in case:
                value = case[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                    raise ValueError("case %s bad %s: %r" % (cid, key, value))
    return selected


# ----------------------------- scene components -----------------------------

def load_renderer_plugin(cmds, renderer):
    plugin_name = registry.plugin_name(renderer)
    loaded = bool(cmds.pluginInfo(plugin_name, query=True, loaded=True))
    if not loaded:
        cmds.loadPlugin(plugin_name, quiet=True)
    if not cmds.pluginInfo(plugin_name, query=True, loaded=True):
        raise RuntimeError("renderer plugin failed to load: %s" % plugin_name)
    return plugin_name


def create_receiver(cmds, renderer, profile="lab"):
    profile_cfg = registry.scene_profile(profile)
    plane_size = float(profile_cfg["receiver_size"])
    receiver = cmds.polyPlane(
        name="receiver", width=plane_size, height=plane_size, axis=(0.0, 0.0, 1.0),
        sx=1, sy=1, ch=False)[0]
    cmds.xform(receiver, worldSpace=True, translation=(0.0, 0.0, 0.0))
    albedo = 0.5
    report = {"albedo": albedo, "mesh": receiver, "materials": {},
              "plane_size_cm": plane_size}
    renderer_cfg = registry.renderer_config(renderer)
    adapter = registry.adapter(renderer)
    material_report = adapter.create_receiver_material(
        cmds, renderer_cfg, receiver, albedo=albedo, name="receiver_mat")
    report.update(material_report)
    return report


def create_camera(cmds, width, height, profile="lab"):
    profile_cfg = registry.scene_profile(profile)
    cam_pos = tuple(float(v) for v in profile_cfg["camera_position"])
    ortho_width = float(profile_cfg["orthographic_width"])
    near_clip = float(profile_cfg.get("near_clip", 0.1))
    far_clip = float(profile_cfg.get("far_clip", 100.0))
    cam_transform, cam_shape = cmds.camera(name="lab_ortho")
    cmds.xform(cam_transform, worldSpace=True, translation=cam_pos,
               rotation=(0.0, 0.0, 0.0))
    cmds.setAttr(cam_shape + ".orthographic", True)
    cmds.setAttr(cam_shape + ".orthographicWidth", ortho_width)
    cmds.setAttr(cam_shape + ".filmFit", 0)
    cmds.setAttr(cam_shape + ".nearClipPlane", near_clip)
    cmds.setAttr(cam_shape + ".farClipPlane", far_clip)
    for shape in (cmds.ls(type="camera") or []):
        cmds.setAttr(shape + ".renderable", shape == cam_shape)
    half = ortho_width / 2.0
    return {
        "transform": cam_transform, "shape": cam_shape,
        "orthographic": True, "orthographicWidth": ortho_width, "filmFit": 0,
        "translation": cam_pos, "rotation": (0.0, 0.0, 0.0),
        "resolution": [width, height], "ortho_view": [-half, half, -half, half],
    }


def create_light(cmds, renderer, profile="lab"):
    """Create the area light and return (transform, shape, fresh native info)."""
    profile_cfg = registry.scene_profile(profile)
    position = tuple(float(v) for v in profile_cfg["light_position"])
    renderer_cfg = registry.renderer_config(renderer)
    light_cfg = renderer_cfg["lights"]["area"]
    adapter = registry.adapter(renderer)
    transform, shape = adapter.create_light(cmds, renderer_cfg, "area")
    fresh = {"node_type": cmds.nodeType(shape), "shape": shape, "transform": transform}
    fresh["attributes"] = readback(cmds, shape, light_cfg.get("fresh_readback_attrs", []))
    fresh["all_attr_names_sample"] = sorted((cmds.listAttr(shape) or []))[:200]
    enums = {}
    for attr in light_cfg.get("enum_attrs", []):
        if cmds.objExists("%s.%s" % (shape, attr)):
            try:
                enum = cmds.attributeQuery(attr, node=shape, listEnum=True)
                if enum:
                    enums[attr] = enum[0]
            except Exception:
                pass
    fresh["enums"] = enums
    aliases = {}
    for attr in light_cfg.get("alias_attrs", []):
        plug = "%s.%s" % (shape, attr)
        if cmds.objExists(plug):
            try:
                nice = cmds.attributeQuery(attr, node=shape, niceName=True)
            except Exception:
                nice = None
            aliases[attr] = {"exists": True, "niceName": nice}
        else:
            aliases[attr] = {"exists": False}
    fresh["aliases"] = aliases
    rotation = aim_transform(cmds, transform, position)
    fresh["position"] = position
    fresh["target"] = (0.0, 0.0, 0.0)
    fresh["rotation_xyz"] = rotation
    fresh["world_translation"] = cmds.xform(transform, query=True, worldSpace=True, translation=True)
    fresh["world_rotation"] = cmds.xform(transform, query=True, worldSpace=True, rotation=True)
    return transform, shape, fresh


def _parse_cli_option(value, kind):
    if value is None:
        return None
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() == "true"
        return bool(value)
    if kind == "int":
        return int(value)
    if kind == "float":
        return float(value)
    return str(value)


def resolve_build_options(renderer, args):
    """Resolve default-mode options overridden by legacy build CLI flags."""
    renderer_cfg = registry.renderer_config(renderer)
    options = registry.mode_options(renderer, registry.default_mode(renderer))
    build_cli = renderer_cfg.get("build_cli", {}).get("options", {})
    for option_key, spec in build_cli.items():
        flag = spec["flag"]
        if hasattr(args, flag):
            parsed = _parse_cli_option(getattr(args, flag), spec.get("type", "string"))
            if parsed is not None:
                options[option_key] = parsed
    return options


def configure_light(cmds, renderer, transform, shape, redshift_normalize=True,
                    arnold_normalize=True, redshift_units=0, vray_units=0,
                    renderman_area_normalize="false"):
    """Static (non-animated) light setup. Returns readback of configured values."""
    renderer_cfg = registry.renderer_config(renderer)
    adapter = registry.adapter(renderer)
    legacy_values = {
        "arnold_normalize": "true" if arnold_normalize else "false",
        "redshift_normalize": "true" if redshift_normalize else "false",
        "redshift_units": redshift_units,
        "vray_units": vray_units,
        "renderman_area_normalize": (
            "true" if renderman_area_normalize is True else
            "false" if renderman_area_normalize is False else renderman_area_normalize),
    }
    options = registry.mode_options(renderer, registry.default_mode(renderer))
    for option_key, spec in renderer_cfg.get("build_cli", {}).get("options", {}).items():
        flag = spec["flag"]
        if flag in legacy_values:
            parsed = _parse_cli_option(legacy_values[flag], spec.get("type", "string"))
            if parsed is not None:
                options[option_key] = parsed
    return adapter.configure_light(cmds, renderer_cfg, "area", transform, shape, options=options)


# ---------------- renderer settings (compatibility wrappers) -----------------

def configure_arnold(cmds, width, height, frame_count):
    return registry.adapter("arnold").configure_renderer(
        cmds, registry.renderer_config("arnold"), width, height, frame_count)


def configure_redshift(cmds, width, height, frame_count):
    return registry.adapter("redshift").configure_renderer(
        cmds, registry.renderer_config("redshift"), width, height, frame_count)


def configure_vray(cmds, width, height, frame_count):
    return registry.adapter("vray").configure_renderer(
        cmds, registry.renderer_config("vray"), width, height, frame_count)


# ----------------------------- keyframes and main -----------------------------

def case_scales(case):
    """Return (scale_x, scale_y, scale_z) for a case.

    Old cases use uniform light_scale; real-size cases may provide scale_x /
    scale_y (cm widths) and optional scale_z.
    """
    if any(key in case for key in ("scale_x", "scale_y", "scale_z")):
        sx = float(case.get("scale_x", 1.0))
        sy = float(case.get("scale_y", sx))
        sz = float(case.get("scale_z", 1.0))
        return sx, sy, sz
    scale = float(case.get("light_scale", 1.0))
    return scale, scale, scale


def animate_cases(cmds, renderer, cases, transform, shape):
    renderer_cfg = registry.renderer_config(renderer)
    light_cfg = renderer_cfg["lights"]["area"]
    model = light_cfg["intensity_model"]
    intensity_attr = model["intensity_attr"]
    exposure_attr = model.get("exposure_attr") if model["type"] == "intensity_exposure" else None
    exposure_alias = light_cfg.get("attributes", {}).get("exposure_alias") if exposure_attr else None
    readback_scale = bool(light_cfg.get(
        "keyframe_readback_scale", model["type"] == "intensity_exposure"))
    keyframe_records = []
    for frame, case in enumerate(cases, start=1):
        sx, sy, sz = case_scales(case)
        for attr, value in zip(("scaleX", "scaleY", "scaleZ"), (sx, sy, sz)):
            cmds.setAttr("%s.%s" % (transform, attr), value)
            cmds.setKeyframe(transform, attribute=attr, time=frame, value=value)
        if "light_position" in case:
            pos = [float(v) for v in case["light_position"]]
            target = [float(v) for v in case.get("light_target", (0.0, 0.0, 0.0))]
            rotation = aim_transform(cmds, transform, tuple(pos), tuple(target))
            for attr, value in zip(("translateX", "translateY", "translateZ"), pos):
                cmds.setAttr("%s.%s" % (transform, attr), value)
                cmds.setKeyframe(transform, attribute=attr, time=frame, value=value)
            for attr, value in zip(("rotateX", "rotateY", "rotateZ"), rotation):
                cmds.setAttr("%s.%s" % (transform, attr), float(value))
                cmds.setKeyframe(transform, attribute=attr, time=frame, value=float(value))
        intensity_value = float(case["intensity"])
        cmds.setAttr("%s.%s" % (shape, intensity_attr), intensity_value)
        cmds.setKeyframe(shape, attribute=intensity_attr, time=frame, value=intensity_value)
        if exposure_attr:
            exposure_value = float(case.get("exposure", 0.0))
            cmds.setAttr("%s.%s" % (shape, exposure_attr), exposure_value)
            cmds.setKeyframe(shape, attribute=exposure_attr, time=frame, value=exposure_value)
    # Read back every frame after all keys exist.
    for frame, case in enumerate(cases, start=1):
        cmds.currentTime(frame, edit=True)
        expected_scales = case_scales(case)
        rec = {"frame": frame, "case_id": case["id"], "requested": {
            "intensity": case["intensity"], "exposure": case.get("exposure", 0.0),
            "light_scale": case.get("light_scale", expected_scales[0]),
            "scale": list(expected_scales)}}
        expected = float(case["intensity"])
        rec["readback"] = {}
        rec["readback"][intensity_attr] = get_attr(cmds, "%s.%s" % (shape, intensity_attr))
        actual = rec["readback"][intensity_attr]
        if exposure_attr:
            rec["readback"][exposure_attr] = get_attr(cmds, "%s.%s" % (shape, exposure_attr))
            expected_exposure = float(case.get("exposure", 0.0))
            if abs(float(rec["readback"][exposure_attr]) - expected_exposure) > 1e-6:
                raise RuntimeError("%s exposure keyframe readback mismatch at frame %d" % (
                    renderer, frame))
            if exposure_alias:
                rec["readback"][exposure_alias] = get_attr(
                    cmds, "%s.%s" % (shape, exposure_alias))
                if abs(float(rec["readback"][exposure_alias]) - expected_exposure) > 1e-6:
                    raise RuntimeError("%s exposure keyframe readback mismatch at frame %d" % (
                        renderer, frame))
        if readback_scale:
            rec["readback"]["scale"] = [
                get_attr(cmds, transform + "." + a) for a in ("scaleX", "scaleY", "scaleZ")]
        if "light_position" in case:
            rec["readback"]["translation"] = [
                get_attr(cmds, transform + "." + a) for a in ("translateX", "translateY", "translateZ")]
            rec["readback"]["rotation"] = [
                get_attr(cmds, transform + "." + a) for a in ("rotateX", "rotateY", "rotateZ")]
            want = [float(v) for v in case["light_position"]]
            got = rec["readback"]["translation"]
            if any(abs(float(g) - w) > 1e-5 * max(1.0, abs(w)) for g, w in zip(got, want)):
                raise RuntimeError("light position readback mismatch at frame %d: got=%r want=%r" % (
                    frame, got, want))
        if abs(float(actual) - expected) > 1e-6 * max(1.0, abs(expected)):
            raise RuntimeError("intensity keyframe readback mismatch at frame %d: %r" % (
                frame, rec["readback"]))
        if readback_scale:
            sc = rec["readback"]["scale"]
            if any(abs(float(got) - float(want)) > 1e-6 * max(1.0, abs(want))
                   for got, want in zip(sc, expected_scales)):
                raise RuntimeError("scale keyframe readback mismatch at frame %d: got=%r want=%r" % (
                    frame, sc, expected_scales))
        keyframe_records.append(rec)
    cmds.currentTime(1, edit=True)
    return keyframe_records


def main(argv=None):
    args = parse_args(argv)
    renderer = args.renderer
    scene_out = os.path.abspath(args.scene_out)
    report_out = os.path.abspath(args.report_out)
    os.makedirs(os.path.dirname(scene_out), exist_ok=True)
    os.makedirs(os.path.dirname(report_out), exist_ok=True)
    cases = load_cases(args.cases, renderer)
    report = {
        "schema": "maya_light_lab_build_report_v1",
        "renderer": renderer,
        "scene_out": scene_out,
        "cases_path": os.path.abspath(args.cases),
        "case_count": len(cases),
        "case_ids": [c["id"] for c in cases],
        "resolution": {"width": args.width, "height": args.height},
        "status": "starting",
    }
    maya = None
    try:
        import maya.standalone
        maya = maya.standalone
        maya.initialize(name="python")
        import maya.cmds as cmds
        plugin_name = load_renderer_plugin(cmds, renderer)
        report["environment"] = collect_environment(cmds, sys, renderer, plugin_name)
        cmds.file(new=True, force=True)
        configure_color_management(cmds)
        report["color_management_after"] = collect_environment(
            cmds, sys, renderer, plugin_name)["color_management"]
        report["color_management_globals"] = readback(cmds, "defaultColorMgtGlobals", [
            "cmEnabled", "renderingSpaceName", "workingSpaceName", "displayName", "viewTransformName"])
        report["scene_profile"] = args.scene_profile
        report["resolution_readback"] = configure_resolution(cmds, args.width, args.height)
        report["receiver"] = create_receiver(cmds, renderer, profile=args.scene_profile)
        report["camera"] = create_camera(cmds, args.width, args.height, profile=args.scene_profile)
        transform, shape, light_fresh = create_light(cmds, renderer, profile=args.scene_profile)
        report["light"] = {"fresh": light_fresh, "transform": transform, "shape": shape}
        report["options"] = {"redshift_normalize": args.redshift_normalize == "true",
                             "arnold_normalize": args.arnold_normalize == "true",
                             "redshift_units": args.redshift_units,
                             "vray_units": args.vray_units,
                             "renderman_area_normalize": args.renderman_area_normalize == "true",
                             "scene_profile": args.scene_profile}
        renderer_cfg = registry.renderer_config(renderer)
        adapter = registry.adapter(renderer)
        mode_options = resolve_build_options(renderer, args)
        report["light"]["configured"] = adapter.configure_light(
            cmds, renderer_cfg, "area", transform, shape, options=mode_options)
        report["renderer_settings"] = adapter.configure_renderer(
            cmds, renderer_cfg, args.width, args.height, len(cases))
        configure_common_globals(cmds, renderer, len(cases))
        report["keyframes"] = animate_cases(cmds, renderer, cases, transform, shape)
        report["globals_after"] = readback(cmds, "defaultRenderGlobals", [
            "currentRenderer", "startFrame", "endFrame", "animation", "putFrameBeforeExt",
            "imagePrefix", "imageFilePrefix", "imageFormat", "imfPluginKey", "imfkey"])
        cmds.file(rename=scene_out)
        cmds.file(save=True, type="mayaAscii", force=True)
        if not os.path.isfile(scene_out):
            raise RuntimeError("scene file was not written: %s" % scene_out)
        report["scene_bytes"] = os.path.getsize(scene_out)
        report["status"] = "ok"
        with open(report_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        print("BUILD_OK %s %s" % (renderer, scene_out), flush=True)
        return 0
    except Exception:
        report["status"] = "error"
        report["error"] = traceback.format_exc()
        try:
            with open(report_out, "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2, ensure_ascii=True)
                handle.write("\n")
        except Exception:
            pass
        traceback.print_exc()
        return 1
    finally:
        if maya is not None:
            try:
                maya.uninitialize()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
