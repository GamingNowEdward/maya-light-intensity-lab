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

# Measured lat-long yaw baselines used only to align the same world direction
# across the three renderers in this independent dome lab.
YAW_BASELINE = {"arnold": -90.0, "redshift": 180.0, "vray": 0.0}
DEFAULT_HDR_COLOR_SPACE = "Linear Rec.709 (sRGB)"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", required=True, choices=("arnold", "redshift", "vray"))
    parser.add_argument("--cases", required=True)
    parser.add_argument("--scene-kind", required=True, choices=("illumination", "orientation"))
    parser.add_argument("--scene-out", required=True)
    parser.add_argument("--report-out", required=True)
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--hdr", default=None)
    parser.add_argument("--hdr-color-space", default=DEFAULT_HDR_COLOR_SPACE)
    parser.add_argument("--redshift-map-source", choices=("shader", "texture"), default="shader")
    return parser.parse_args()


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


def _set_attr(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        raise RuntimeError("required attribute missing: %s" % plug)
    if isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    elif isinstance(value, (list, tuple)):
        if len(value) == 3:
            cmds.setAttr(plug, *[float(v) for v in value], type="double3")
        else:
            cmds.setAttr(plug, *[float(v) for v in value])
    elif isinstance(value, bool):
        cmds.setAttr(plug, bool(value))
    else:
        cmds.setAttr(plug, value)


def _set_optional(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        return False
    try:
        _set_attr(cmds, node, attr, value)
        return True
    except Exception:
        return False


def _read(cmds, node, attrs):
    out = {}
    for attr in attrs:
        plug = "%s.%s" % (node, attr)
        if not cmds.objExists(plug):
            out[attr] = {"missing": True}
            continue
        try:
            out[attr] = cmds.getAttr(plug)
        except Exception as exc:
            out[attr] = {"read_error": repr(exc)}
    return out


def create_dome(cmds, renderer, color=(1.0, 1.0, 1.0)):
    plugin_name = {"arnold": "mtoa", "redshift": "redshift4maya", "vray": "vrayformaya"}[renderer]
    if not cmds.pluginInfo(plugin_name, query=True, loaded=True):
        cmds.loadPlugin(plugin_name, quiet=True)
    node_type = {"arnold": "aiSkyDomeLight", "redshift": "RedshiftDomeLight",
                 "vray": "VRayLightDomeShape"}[renderer]
    result = cmds.shadingNode(node_type, asLight=True, name="domeLight")
    shapes = cmds.listRelatives(result, shapes=True, fullPath=True) or [result]
    shape = shapes[0]
    parents = cmds.listRelatives(shape, parent=True, fullPath=True)
    transform = parents[0] if parents else result
    try:
        transform = cmds.rename(transform, "domeLight")
    except Exception:
        pass
    shapes = cmds.listRelatives(transform, shapes=True, fullPath=True) or [shape]
    shape = shapes[0]
    _set_attr(cmds, shape, "color", [float(v) for v in color])
    if renderer == "arnold":
        _set_optional(cmds, shape, "aiNormalize", True)
        _set_optional(cmds, shape, "aiSamples", 4)
        _set_optional(cmds, shape, "format", 2)
        _set_optional(cmds, shape, "aiUseColorTemperature", False)
        _set_optional(cmds, shape, "camera", 1.0)
        _set_optional(cmds, shape, "aiDiffuse", 1.0)
        _set_optional(cmds, shape, "aiSpecular", 1.0)
        _set_attr(cmds, shape, "aiCastShadows", True)
    elif renderer == "redshift":
        _set_optional(cmds, shape, "normalize", False)
        _set_optional(cmds, shape, "envType", 0)
        _set_optional(cmds, shape, "flipHorizontal", False)
        _set_optional(cmds, shape, "mapSource", 0)
        _set_optional(cmds, shape, "on", True)
        _set_optional(cmds, shape, "affectsDiffuse", True)
        _set_optional(cmds, shape, "affectsSpecular", True)
        _set_optional(cmds, shape, "background_enable", True)
        _set_optional(cmds, shape, "samples", 16)
        _set_optional(cmds, shape, "shadow", True)
    else:
        _set_optional(cmds, shape, "colorMode", 0)
        _set_optional(cmds, shape, "domeSpherical", True)
        _set_optional(cmds, shape, "useDomeTex", False)
        _set_optional(cmds, shape, "multiplyByTheLightColor", False)
        _set_optional(cmds, shape, "shadows", True)
        _set_optional(cmds, shape, "affectDiffuse", True)
        _set_optional(cmds, shape, "affectSpecular", True)
        _set_optional(cmds, shape, "subdivs", 8)
        _set_optional(cmds, shape, "enabled", True)
    return transform, shape


def wire_hdri(cmds, renderer, transform, shape, hdr_path, color_space,
              redshift_map_source="shader"):
    if renderer == "redshift" and redshift_map_source == "texture":
        _set_optional(cmds, shape, "mapSource", 0)
        _set_attr(cmds, shape, "tex0", hdr_path)
        _set_optional(cmds, shape, "tex0_colorSpace", color_space)
        _set_optional(cmds, shape, "flipHorizontal", False)
        _set_optional(cmds, shape, "envType", 0)
        return None, None
    file_node = cmds.shadingNode("file", asTexture=True, name="domeHdrFile")
    _set_attr(cmds, file_node, "fileTextureName", hdr_path)
    _set_optional(cmds, file_node, "colorSpace", color_space)
    _set_optional(cmds, file_node, "colorManagementEnabled", True)
    place = None
    if renderer == "arnold":
        place = cmds.shadingNode("place2dTexture", asUtility=True, name="domeUvPlace")
        cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
        cmds.connectAttr(file_node + ".outColor", shape + ".color", force=True)
        _set_optional(cmds, shape, "format", 2)
    elif renderer == "redshift":
        place = cmds.shadingNode("place2dTexture", asUtility=True, name="domeUvPlace")
        cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
        _set_optional(cmds, shape, "mapSource", 1)
        cmds.connectAttr(file_node + ".outColor", shape + ".mapShader", force=True)
        _set_optional(cmds, shape, "flipHorizontal", False)
        _set_optional(cmds, shape, "envType", 0)
    else:
        place = cmds.shadingNode("VRayPlaceEnvTex", asUtility=True, name="domeEnvPlace")
        _set_attr(cmds, place, "mappingType", 2)
        _set_attr(cmds, place, "useTransform", True)
        _set_optional(cmds, place, "horFlip", False)
        _set_optional(cmds, place, "verFlip", False)
        cmds.connectAttr(transform + ".worldMatrix[0]", place + ".transform", force=True)
        cmds.connectAttr(place + ".outUV", file_node + ".uvCoord", force=True)
        cmds.connectAttr(file_node + ".outColor", shape + ".domeTex", force=True)
        _set_optional(cmds, shape, "useDomeTex", True)
        _set_optional(cmds, shape, "multiplyByTheLightColor", False)
        _set_optional(cmds, shape, "domeSpherical", True)
    return file_node, place


def create_orientation_camera(cmds, width, height):
    cam_transform, cam_shape = cmds.camera(name="domeBackgroundCam")
    cmds.xform(cam_transform, worldSpace=True, translation=(0.0, 0.0, 0.0),
               rotation=(0.0, 0.0, 0.0))
    cmds.setAttr(cam_shape + ".orthographic", False)
    cmds.setAttr(cam_shape + ".focalLength", 8.0)
    cmds.setAttr(cam_shape + ".filmFit", 0)
    cmds.setAttr(cam_shape + ".nearClipPlane", 0.1)
    cmds.setAttr(cam_shape + ".farClipPlane", 100000.0)
    for shape in (cmds.ls(type="camera") or []):
        cmds.setAttr(shape + ".renderable", shape == cam_shape)
    return {
        "transform": cam_transform,
        "shape": cam_shape,
        "orthographic": False,
        "focalLength": 8.0,
        "filmFit": 0,
        "translation": [0.0, 0.0, 0.0],
        "rotation": [0.0, 0.0, 0.0],
        "resolution": [width, height],
    }


def _dome_yaw(renderer, world_yaw):
    return float(world_yaw) + YAW_BASELINE[renderer]


def _light_keys(cmds, renderer, shape, case, frame):
    intensity = float(case["intensity"])
    exposure = float(case.get("exposure", 0.0))
    normalize = case.get("normalize")
    if renderer == "arnold":
        _set_attr(cmds, shape, "intensity", intensity)
        _set_attr(cmds, shape, "aiExposure", exposure)
        if normalize is not None:
            _set_attr(cmds, shape, "aiNormalize", bool(normalize))
        cmds.setKeyframe(shape, attribute="intensity", time=frame, value=intensity)
        cmds.setKeyframe(shape, attribute="aiExposure", time=frame, value=exposure)
        if normalize is not None:
            cmds.setKeyframe(shape, attribute="aiNormalize", time=frame, value=bool(normalize))
    elif renderer == "redshift":
        _set_attr(cmds, shape, "multiplier", intensity)
        _set_attr(cmds, shape, "exposure0", exposure)
        if normalize is not None:
            _set_attr(cmds, shape, "normalize", bool(normalize))
        cmds.setKeyframe(shape, attribute="multiplier", time=frame, value=intensity)
        cmds.setKeyframe(shape, attribute="exposure0", time=frame, value=exposure)
        if normalize is not None:
            cmds.setKeyframe(shape, attribute="normalize", time=frame, value=bool(normalize))
    else:
        _set_attr(cmds, shape, "intensityMult", intensity)
        cmds.setKeyframe(shape, attribute="intensityMult", time=frame, value=intensity)


def _color_keys(cmds, shape, color, frame):
    values = [float(v) for v in color]
    for channel, value in zip(("colorR", "colorG", "colorB"), values):
        if cmds.objExists("%s.%s" % (shape, channel)):
            cmds.setKeyframe(shape, attribute=channel, time=frame, value=value)
        else:
            raise RuntimeError("missing color channel %s.%s" % (shape, channel))


def _check_light_readback(cmds, renderer, shape, case, frame):
    rec = {"frame": frame, "case_id": case["id"]}
    if renderer == "vray":
        actual = cmds.getAttr(shape + ".intensityMult")
        expected = float(case["intensity"])
        rec["readback"] = {"intensityMult": actual}
    elif renderer == "arnold":
        i = cmds.getAttr(shape + ".intensity")
        e = cmds.getAttr(shape + ".aiExposure")
        rec["readback"] = {"intensity": i, "aiExposure": e,
                           "aiNormalize": cmds.getAttr(shape + ".aiNormalize"),
                           "color": cmds.getAttr(shape + ".color"),
                           "format": cmds.getAttr(shape + ".format")}
        if abs(float(i) - float(case["intensity"])) > 1e-6 * max(1.0, abs(float(case["intensity"]))):
            raise RuntimeError("Arnold intensity readback mismatch at frame %d" % frame)
        if abs(float(e) - float(case.get("exposure", 0.0))) > 1e-6:
            raise RuntimeError("Arnold exposure readback mismatch at frame %d" % frame)
        if "normalize" in case and bool(rec["readback"]["aiNormalize"]) != bool(case["normalize"]):
            raise RuntimeError("Arnold normalize readback mismatch at frame %d" % frame)
    else:
        i = cmds.getAttr(shape + ".multiplier")
        e = cmds.getAttr(shape + ".exposure0")
        rec["readback"] = {"multiplier": i, "exposure0": e,
                           "normalize": cmds.getAttr(shape + ".normalize"),
                           "color": cmds.getAttr(shape + ".color")}
        if abs(float(i) - float(case["intensity"])) > 1e-6 * max(1.0, abs(float(case["intensity"]))):
            raise RuntimeError("Redshift multiplier readback mismatch at frame %d" % frame)
        if abs(float(e) - float(case.get("exposure", 0.0))) > 1e-6:
            raise RuntimeError("Redshift exposure0 readback mismatch at frame %d" % frame)
        if "normalize" in case and bool(rec["readback"]["normalize"]) != bool(case["normalize"]):
            raise RuntimeError("Redshift normalize readback mismatch at frame %d" % frame)
    if case.get("material") in ("white", "color") and renderer != "vray":
        pass
    return rec


def main():
    args = parse_args()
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
            "yaw_baseline_degrees": YAW_BASELINE[renderer],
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
        from light_lab import maya_build as mb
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
        report["dome"] = {"transform": transform, "shape": shape,
                          "node_type": cmds.nodeType(shape)}

        use_hdri = any(c.get("material") == "hdri" for c in cases)
        if use_hdri:
            if not args.hdr or not os.path.isfile(args.hdr):
                raise RuntimeError("HDRI cases require --hdr pointing to an existing readable file")
            file_node, place = wire_hdri(cmds, renderer, transform, shape, args.hdr,
                                         args.hdr_color_space, args.redshift_map_source)
            texture_info = {
                "file": file_node,
                "place": place,
                "redshift_map_source": args.redshift_map_source,
                "file_texture_name": cmds.getAttr(file_node + ".fileTextureName") if file_node else None,
                "color_space": cmds.getAttr(file_node + ".colorSpace") if file_node and cmds.objExists(file_node + ".colorSpace") else (
                    cmds.getAttr(shape + ".tex0_colorSpace") if renderer == "redshift" and args.redshift_map_source == "texture" else None),
                "connection": _read_connections(cmds, shape),
            }
            report["texture"] = texture_info
        elif any(c.get("material") in ("white", "color") for c in cases):
            # Constant scenes never touch a texture.
            pass

        if renderer == "arnold":
            report["renderer_settings"] = mb.configure_arnold(cmds, args.width, args.height, len(cases))
        elif renderer == "redshift":
            report["renderer_settings"] = mb.configure_redshift(cmds, args.width, args.height, len(cases))
        else:
            report["renderer_settings"] = mb.configure_vray(cmds, args.width, args.height, len(cases))
        mb.configure_common_globals(cmds, renderer, len(cases))

        keyframes = []
        for frame, case in enumerate(cases, start=1):
            world_yaw = float(case.get("yaw_world_degrees", case.get("yaw_degrees", 0.0)))
            renderer_yaw = _dome_yaw(renderer, world_yaw)
            _set_optional(cmds, shape, "color", case.get("color", [1.0, 1.0, 1.0]))
            if args.scene_kind == "orientation":
                cmds.setAttr(transform + ".rotateY", renderer_yaw)
                cmds.setKeyframe(transform, attribute="rotateY", time=frame, value=renderer_yaw)
                _set_attr(cmds, shape, "intensity", 1.0) if renderer == "arnold" else None
                if renderer == "arnold":
                    _set_optional(cmds, shape, "aiExposure", 0.0)
                    cmds.setKeyframe(shape, attribute="intensity", time=frame, value=1.0)
                    cmds.setKeyframe(shape, attribute="aiExposure", time=frame, value=0.0)
                elif renderer == "redshift":
                    _set_attr(cmds, shape, "multiplier", 1.0)
                    _set_attr(cmds, shape, "exposure0", 0.0)
                    cmds.setKeyframe(shape, attribute="multiplier", time=frame, value=1.0)
                    cmds.setKeyframe(shape, attribute="exposure0", time=frame, value=0.0)
                else:
                    _set_attr(cmds, shape, "intensityMult", 1.0)
                    cmds.setKeyframe(shape, attribute="intensityMult", time=frame, value=1.0)
            else:
                yaw = float(case.get("yaw_world_degrees", 0.0))
                cmds.setAttr(transform + ".rotateY", _dome_yaw(renderer, yaw))
                _light_keys(cmds, renderer, shape, case, frame)
                if case.get("material") in ("white", "color"):
                    _color_keys(cmds, shape, case.get("color", [1.0, 1.0, 1.0]), frame)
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
                    actual_color = cmds.getAttr(shape + ".color")
                    actual = tuple(float(v) for v in (actual_color[0] if isinstance(actual_color[0], (list, tuple)) else actual_color))
                    expected = tuple(float(v) for v in case.get("color", [1.0, 1.0, 1.0]))
                    if any(abs(a - b) > 1e-5 for a, b in zip(actual, expected)):
                        raise RuntimeError("dome color readback mismatch at frame %d: %r vs %r" % (frame, actual, expected))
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


def _matrix(cmds, plug):
    value = cmds.getAttr(plug)
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], (list, tuple)):
        value = value[0]
    return [float(v) for v in value]


def _read_intensity(cmds, renderer, shape):
    if renderer == "vray":
        return {"intensityMult": cmds.getAttr(shape + ".intensityMult")}
    if renderer == "arnold":
        return {"intensity": cmds.getAttr(shape + ".intensity"),
                "aiExposure": cmds.getAttr(shape + ".aiExposure")}
    return {"multiplier": cmds.getAttr(shape + ".multiplier"),
            "exposure0": cmds.getAttr(shape + ".exposure0")}


def _read_connections(cmds, shape):
    out = {}
    for attr in ("color", "mapShader", "tex0", "domeTex", "useDomeTex"):
        plug = shape + "." + attr
        if cmds.objExists(plug):
            try:
                out[attr] = cmds.listConnections(plug, source=True, destination=False,
                                                 plugs=True) or []
            except Exception as exc:
                out[attr] = repr(exc)
    return out


if __name__ == "__main__":
    sys.exit(main())
