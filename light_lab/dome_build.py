#!/usr/bin/env python
"""Build one keyframed dome-light test scene per renderer (run under mayapy).

Two scene kinds are supported:
  illumination - a diffuse gray card illuminated by a constant-color or HDRI dome;
                 each frame changes intensity/exposure, normalize mode and, for
                 constant cases, the dome color.
  orientation  - a perspective camera inside the dome; no geometry; each frame
                 changes the world orientation of an HDRI lat-long map so the
                 rendered background can be compared across renderers.

The builder only writes synthetic scenes and reports to the caller-selected
paths. The supplied HDR asset is referenced read-only; no asset is modified.

Renderer configuration is read through ``light_lab.registry`` and Maya-specific
node/HDRI/renderer settings live in the configured lightweight adapters.

Usage:
  mayapy -B light_lab/dome_build.py --renderer arnold --cases cases.json \
      --scene-kind illumination --scene-out scene.ma --report-out report.json \
      [--width 256 --height 256 --hdr path --hdr-color-space "Linear Rec.709 (sRGB)"]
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
from light_lab import maya_build as mb  # noqa: E402

# Measured lat-long yaw baselines are stored in each renderer's dome config;
# this dict is kept as a compatibility snapshot of the default configuration.
YAW_BASELINE = {r: registry.yaw_baseline(r) for r in registry.renderer_ids(kind="dome")}
DEFAULT_HDR_COLOR_SPACE = registry.dome_experiment_config().get(
    "default_hdr_color_space", "Linear Rec.709 (sRGB)")


def _dome_renderer_ids():
    reg = registry.get_registry()
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "dome")
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", required=True, choices=_dome_renderer_ids())
    parser.add_argument("--cases", required=True)
    parser.add_argument("--scene-kind", required=True, choices=("illumination", "orientation"))
    parser.add_argument("--scene-out", required=True)
    parser.add_argument("--report-out", required=True)
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--hdr", default=None)
    parser.add_argument("--hdr-color-space", default=DEFAULT_HDR_COLOR_SPACE)
    parser.add_argument("--redshift-map-source", choices=("shader", "texture"), default="shader")
    return parser.parse_args(argv)


def load_cases(path, renderer, scene_kind):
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
        if scene_kind == "illumination":
            for key in ("intensity",):
                value = case[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError("case %s bad %s: %r" % (cid, key, value))
            exposure = case.get("exposure", 0.0)
            if isinstance(exposure, bool) or not isinstance(exposure, (int, float)) or not math.isfinite(exposure):
                raise ValueError("case %s bad exposure: %r" % (cid, exposure))
            material = case.get("material")
            if material not in ("white", "color", "hdri"):
                raise ValueError("case %s bad material: %r" % (cid, material))
            color = case.get("color", [1.0, 1.0, 1.0])
            if not isinstance(color, (list, tuple)) or len(color) != 3:
                raise ValueError("case %s bad color: %r" % (cid, color))
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in color):
                raise ValueError("case %s bad color: %r" % (cid, color))
            if "normalize" in case and not isinstance(case["normalize"], bool):
                raise ValueError("case %s bad normalize: %r" % (cid, case["normalize"]))
        else:
            if case.get("material") != "hdri":
                raise ValueError("orientation cases require material 'hdri'")
            yaw = case.get("yaw_world_degrees", case.get("yaw_degrees", 0.0))
            if isinstance(yaw, bool) or not isinstance(yaw, (int, float)) or not math.isfinite(yaw):
                raise ValueError("case %s bad yaw: %r" % (cid, yaw))
    return selected


# Compatibility aliases for the old local helper names.
_set_attr = mu.set_attr_value
_set_optional = mu.set_optional_attr_value
_read = mu.readback


def create_dome(cmds, renderer, color=(1.0, 1.0, 1.0)):
    if not registry.supports_light(renderer, "dome"):
        raise ValueError("renderer %r does not support dome lights" % renderer)
    renderer_cfg = registry.renderer_config(renderer)
    adapter = registry.adapter(renderer)
    transform, shape = adapter.create_light(cmds, renderer_cfg, "dome")
    adapter.configure_light(cmds, renderer_cfg, "dome", transform, shape,
                            options={}, color=color)
    return transform, shape


def wire_hdri(cmds, renderer, transform, shape, hdr_path, color_space,
              redshift_map_source="shader"):
    if not registry.supports_light(renderer, "dome"):
        raise ValueError("renderer %r does not support dome lights" % renderer)
    renderer_cfg = registry.renderer_config(renderer)
    adapter = registry.adapter(renderer)
    return adapter.wire_dome_hdri(
        cmds, renderer_cfg, transform, shape, hdr_path, color_space,
        options={"redshift_map_source": redshift_map_source})


def create_orientation_camera(cmds, width, height):
    camera_cfg = registry.dome_experiment_config().get("orientation_camera", {})
    position = list(camera_cfg.get("position", [0.0, 0.0, 0.0]))
    rotation = list(camera_cfg.get("rotation", [0.0, 0.0, 0.0]))
    focal_length = float(camera_cfg.get("focal_length", 8.0))
    near_clip = float(camera_cfg.get("near_clip", 0.1))
    far_clip = float(camera_cfg.get("far_clip", 100000.0))
    cam_transform, cam_shape = cmds.camera(name="domeBackgroundCam")
    cmds.xform(cam_transform, worldSpace=True, translation=tuple(position),
               rotation=tuple(rotation))
    cmds.setAttr(cam_shape + ".orthographic", False)
    cmds.setAttr(cam_shape + ".focalLength", focal_length)
    cmds.setAttr(cam_shape + ".filmFit", 0)
    cmds.setAttr(cam_shape + ".nearClipPlane", near_clip)
    cmds.setAttr(cam_shape + ".farClipPlane", far_clip)
    for shape in (cmds.ls(type="camera") or []):
        cmds.setAttr(shape + ".renderable", shape == cam_shape)
    return {
        "transform": cam_transform,
        "shape": cam_shape,
        "orthographic": False,
        "focalLength": focal_length,
        "filmFit": 0,
        "translation": position,
        "rotation": rotation,
        "resolution": [width, height],
    }


def _dome_yaw(renderer, world_yaw):
    return float(world_yaw) + registry.yaw_baseline(renderer)


def _dome_light_config(renderer):
    return registry.renderer_config(renderer)["lights"]["dome"]


def _light_keys(cmds, renderer, shape, case, frame):
    dome_cfg = _dome_light_config(renderer)
    model = dome_cfg["intensity_model"]
    attributes = dome_cfg["attributes"]
    intensity = float(case["intensity"])
    exposure = float(case.get("exposure", 0.0))
    normalize = case.get("normalize")
    intensity_attr = model["intensity_attr"]
    mu.set_attr_value(cmds, shape, intensity_attr, intensity)
    cmds.setKeyframe(shape, attribute=intensity_attr, time=frame, value=intensity)
    if model["type"] == "intensity_exposure":
        exposure_attr = model["exposure_attr"]
        mu.set_attr_value(cmds, shape, exposure_attr, exposure)
        cmds.setKeyframe(shape, attribute=exposure_attr, time=frame, value=exposure)
    if normalize is not None:
        normalize_attr = attributes.get("normalize")
        if normalize_attr and cmds.objExists("%s.%s" % (shape, normalize_attr)):
            mu.set_attr_value(cmds, shape, normalize_attr, bool(normalize))
            cmds.setKeyframe(shape, attribute=normalize_attr, time=frame, value=bool(normalize))


def _color_keys(cmds, shape, color, frame, channels=("colorR", "colorG", "colorB")):
    values = [float(v) for v in color]
    for channel, value in zip(channels, values):
        if cmds.objExists("%s.%s" % (shape, channel)):
            cmds.setKeyframe(shape, attribute=channel, time=frame, value=value)
        else:
            raise RuntimeError("missing color channel %s.%s" % (shape, channel))


def _check_light_readback(cmds, renderer, shape, case, frame):
    dome_cfg = _dome_light_config(renderer)
    model = dome_cfg["intensity_model"]
    attributes = dome_cfg["attributes"]
    rec = {"frame": frame, "case_id": case["id"]}
    readback_attrs = dome_cfg.get("readback_attrs") or [model["intensity_attr"]]
    rec["readback"] = mu.readback(cmds, shape, readback_attrs)
    display_name = registry.renderer_config(renderer).get("display_name", renderer)
    intensity_attr = model["intensity_attr"]
    actual_i = cmds.getAttr(shape + "." + intensity_attr)
    if abs(float(actual_i) - float(case["intensity"])) > 1e-6 * max(1.0, abs(float(case["intensity"]))):
        raise RuntimeError("%s intensity readback mismatch at frame %d" % (display_name, frame))
    if model["type"] == "intensity_exposure":
        exposure_attr = model["exposure_attr"]
        actual_e = rec["readback"].get(exposure_attr)
        if actual_e is None:
            actual_e = cmds.getAttr(shape + "." + exposure_attr)
        if abs(float(actual_e) - float(case.get("exposure", 0.0))) > 1e-6:
            raise RuntimeError("%s exposure readback mismatch at frame %d" % (display_name, frame))
    normalize = case.get("normalize")
    normalize_attr = attributes.get("normalize")
    if normalize is not None and normalize_attr and cmds.objExists("%s.%s" % (shape, normalize_attr)):
        actual_n = rec["readback"].get(normalize_attr)
        if actual_n is None:
            actual_n = cmds.getAttr(shape + "." + normalize_attr)
        if bool(actual_n) != bool(normalize):
            raise RuntimeError("%s normalize readback mismatch at frame %d" % (display_name, frame))
    return rec


def _matrix(cmds, plug):
    value = cmds.getAttr(plug)
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], (list, tuple)):
        value = value[0]
    return [float(v) for v in value]


def _read_intensity(cmds, renderer, shape):
    attrs = _dome_light_config(renderer).get("orientation_readback_attrs", [])
    return mu.readback(cmds, shape, attrs)


def _read_connections(cmds, shape, attrs=None):
    if attrs is None:
        attrs = ("color", "mapShader", "tex0", "domeTex", "useDomeTex")
    out = {}
    for attr in attrs:
        plug = shape + "." + attr
        if cmds.objExists(plug):
            try:
                out[attr] = cmds.listConnections(plug, source=True, destination=False,
                                                 plugs=True) or []
            except Exception as exc:
                out[attr] = repr(exc)
    return out


def main(argv=None):
    args = parse_args(argv)
    renderer = args.renderer
    scene_out = os.path.abspath(args.scene_out)
    report_out = os.path.abspath(args.report_out)
    os.makedirs(os.path.dirname(scene_out), exist_ok=True)
    os.makedirs(os.path.dirname(report_out), exist_ok=True)
    cases = load_cases(args.cases, renderer, args.scene_kind)
    report = {
        "schema": "maya_light_lab_dome_build_report_v1",
        "renderer": renderer,
        "scene_kind": args.scene_kind,
        "scene_out": scene_out,
        "cases_path": os.path.abspath(args.cases),
        "case_count": len(cases),
        "case_ids": [c["id"] for c in cases],
        "resolution": {"width": args.width, "height": args.height},
        "options": {
            "hdr_color_space": args.hdr_color_space,
            "redshift_map_source": args.redshift_map_source,
            "yaw_baseline_degrees": registry.yaw_baseline(renderer),
        },
        "status": "starting",
    }
    if args.hdr:
        report["options"]["hdr_basename"] = os.path.basename(args.hdr)
    maya = None
    try:
        import maya.standalone
        maya = maya.standalone
        maya.initialize(name="python")
        import maya.cmds as cmds
        if not registry.supports_light(renderer, "dome"):
            raise ValueError("renderer %r does not support dome lights" % renderer)
        plugin_name = mb.load_renderer_plugin(cmds, renderer)
        report["environment"] = mb.collect_environment(cmds, sys, renderer, plugin_name)
        cmds.file(new=True, force=True)
        mb.configure_color_management(cmds)
        report["color_management_after"] = mb.collect_environment(
            cmds, sys, renderer, plugin_name)["color_management"]
        mb.configure_resolution(cmds, args.width, args.height)

        if args.scene_kind == "illumination":
            report["receiver"] = mb.create_receiver(cmds, renderer, profile="lab")
            report["camera"] = mb.create_camera(cmds, args.width, args.height, profile="lab")
        else:
            report["camera"] = create_orientation_camera(cmds, args.width, args.height)

        transform, shape = create_dome(cmds, renderer)
        dome_cfg = _dome_light_config(renderer)
        attributes = dome_cfg["attributes"]
        report["dome"] = {"transform": transform, "shape": shape,
                          "node_type": cmds.nodeType(shape)}

        use_hdri = any(c.get("material") == "hdri" for c in cases)
        if use_hdri:
            if not args.hdr or not os.path.isfile(args.hdr):
                raise RuntimeError("HDRI cases require --hdr pointing to an existing readable file")
            file_node, place = wire_hdri(cmds, renderer, transform, shape, args.hdr,
                                         args.hdr_color_space, args.redshift_map_source)
            color_space = None
            texture_attr = attributes.get("texture_color_space")
            if file_node and cmds.objExists(file_node + ".colorSpace"):
                color_space = cmds.getAttr(file_node + ".colorSpace")
            elif texture_attr and args.redshift_map_source == "texture" and cmds.objExists(
                    shape + "." + texture_attr):
                color_space = cmds.getAttr(shape + "." + texture_attr)
            texture_info = {
                "file": file_node,
                "place": place,
                "redshift_map_source": args.redshift_map_source,
                "file_texture_name": cmds.getAttr(file_node + ".fileTextureName") if file_node else None,
                "color_space": color_space,
                "connection": _read_connections(
                    cmds, shape, dome_cfg.get("connection_attrs")),
            }
            texture_readback = {}
            for attr in dome_cfg.get("texture_readback_attrs", []):
                if cmds.objExists("%s.%s" % (shape, attr)):
                    texture_readback[attr] = mu.get_attr(cmds, "%s.%s" % (shape, attr))
            if texture_readback:
                texture_info["shape_texture_readback"] = texture_readback
            report["texture"] = texture_info

        renderer_cfg = registry.renderer_config(renderer)
        adapter = registry.adapter(renderer)
        report["renderer_settings"] = adapter.configure_renderer(
            cmds, renderer_cfg, args.width, args.height, len(cases))
        mb.configure_common_globals(cmds, renderer, len(cases))

        color_channels = dome_cfg.get("color_channels", ["colorR", "colorG", "colorB"])
        model = dome_cfg["intensity_model"]
        keyframes = []
        for frame, case in enumerate(cases, start=1):
            world_yaw = float(case.get("yaw_world_degrees", case.get("yaw_degrees", 0.0)))
            renderer_yaw = _dome_yaw(renderer, world_yaw)
            mu.set_optional_attr_value(
                cmds, shape, attributes["color"], case.get("color", [1.0, 1.0, 1.0]))
            if args.scene_kind == "orientation":
                cmds.setAttr(transform + ".rotateY", renderer_yaw)
                cmds.setKeyframe(transform, attribute="rotateY", time=frame, value=renderer_yaw)
                intensity_attr = model["intensity_attr"]
                mu.set_attr_value(cmds, shape, intensity_attr, 1.0)
                cmds.setKeyframe(shape, attribute=intensity_attr, time=frame, value=1.0)
                if model["type"] == "intensity_exposure":
                    exposure_attr = model["exposure_attr"]
                    mu.set_attr_value(cmds, shape, exposure_attr, 0.0)
                    cmds.setKeyframe(shape, attribute=exposure_attr, time=frame, value=0.0)
            else:
                yaw = float(case.get("yaw_world_degrees", 0.0))
                cmds.setAttr(transform + ".rotateY", _dome_yaw(renderer, yaw))
                _light_keys(cmds, renderer, shape, case, frame)
                if case.get("material") in ("white", "color"):
                    _color_keys(cmds, shape, case.get("color", [1.0, 1.0, 1.0]),
                                frame, channels=color_channels)
            keyframes.append({"frame": frame, "case_id": case["id"],
                              "world_yaw_degrees": world_yaw,
                              "renderer_yaw_degrees": renderer_yaw})

        # Read back every frame after all keys exist.
        readbacks = []
        for frame, case in enumerate(cases, start=1):
            cmds.currentTime(frame, edit=True)
            entry = {"frame": frame, "case_id": case["id"]}
            if args.scene_kind == "orientation":
                entry["readback"] = {
                    "rotateY": cmds.getAttr(transform + ".rotateY"),
                    "world_matrix": _matrix(cmds, transform + ".worldMatrix[0]"),
                    "intensity": _read_intensity(cmds, renderer, shape),
                }
                expected_yaw = _dome_yaw(renderer, float(case.get("yaw_world_degrees", 0.0)))
                if abs(float(entry["readback"]["rotateY"]) - expected_yaw) > 1e-5:
                    raise RuntimeError("dome yaw readback mismatch at frame %d" % frame)
            else:
                entry.update(_check_light_readback(cmds, renderer, shape, case, frame))
                if case.get("material") in ("white", "color"):
                    actual_color = cmds.getAttr(shape + "." + attributes["color"])
                    actual = tuple(float(v) for v in (
                        actual_color[0] if isinstance(actual_color[0], (list, tuple)) else actual_color))
                    expected = tuple(float(v) for v in case.get("color", [1.0, 1.0, 1.0]))
                    if any(abs(a - b) > 1e-5 for a, b in zip(actual, expected)):
                        raise RuntimeError("dome color readback mismatch at frame %d: %r vs %r" % (
                            frame, actual, expected))
            readbacks.append(entry)
        keyframes = readbacks
        cmds.currentTime(1, edit=True)

        report["keyframes"] = keyframes
        report["globals_after"] = _read(cmds, "defaultRenderGlobals", [
            "currentRenderer", "startFrame", "endFrame", "animation",
            "imageFilePrefix", "imageFormat", "imfPluginKey", "imfkey"])
        cmds.file(rename=scene_out)
        cmds.file(save=True, type="mayaAscii", force=True)
        report["scene_bytes"] = os.path.getsize(scene_out)
        report["status"] = "ok"
        with open(report_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        print("BUILD_OK %s %s %s" % (renderer, args.scene_kind, scene_out), flush=True)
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
                maya.standalone.uninitialize()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
