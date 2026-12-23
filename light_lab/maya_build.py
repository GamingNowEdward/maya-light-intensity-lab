#!/usr/bin/env python
"""Build one keyframed light-intensity test scene per renderer (run under mayapy).

Usage:
  mayapy -B light_lab/maya_build.py --renderer arnold --cases cases.json \
      --scene-out scene.ma --report-out build_report.json [--width 256 --height 256]

The scene contains one 1x1 rectangular area light (white), one 4x4 pure
diffuse receiver plane (albedo 0.5), and one orthographic camera looking at
the receiver center. Frame 1..N correspond to the cases in --cases; only the
light intensity/exposure (and optional light_scale for size probes) changes.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import traceback


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", required=True, choices=("arnold", "redshift", "vray"))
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
    parser.add_argument("--scene-profile", choices=("lab", "real_cm", "geometry"), default="lab",
                        help="lab: 1x1 reference light at 5.3 units; real_cm: 10x10 cm card, light at ~34 cm; "
                             "geometry: 40x40 cm card, narrow ortho view, case-driven light position/size")
    return parser.parse_args()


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


# ----------------------------- small Maya helpers -----------------------------

def get_attr(cmds, plug):
    try:
        return cmds.getAttr(plug)
    except Exception as exc:
        return {"read_error": repr(exc)}


def readback(cmds, node, attrs):
    out = {}
    for attr in attrs:
        if cmds.objExists("%s.%s" % (node, attr)):
            out[attr] = get_attr(cmds, "%s.%s" % (node, attr))
        else:
            out[attr] = {"missing": True}
    return out


def set_optional(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        return False
    try:
        if isinstance(value, (tuple, list)):
            cmds.setAttr(plug, *value)
        elif isinstance(value, str):
            cmds.setAttr(plug, value, type="string")
        else:
            cmds.setAttr(plug, value)
        return True
    except Exception:
        return False


def set_required(cmds, node, attr, value):
    plug = "%s.%s" % (node, attr)
    if not cmds.objExists(plug):
        raise RuntimeError("required attribute missing: %s" % plug)
    if isinstance(value, (tuple, list)):
        cmds.setAttr(plug, *value)
    elif isinstance(value, str):
        cmds.setAttr(plug, value, type="string")
    else:
        cmds.setAttr(plug, value)


def connect_material(cmds, mesh_transform, material, out_attr="outColor"):
    shape = (cmds.listRelatives(mesh_transform, shapes=True, fullPath=True) or [None])[0]
    if not shape:
        raise RuntimeError("receiver mesh has no shape: %s" % mesh_transform)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="receiver_sg")
    if not cmds.objExists("%s.surfaceShader" % sg):
        raise RuntimeError("shading group has no surfaceShader")
    cmds.connectAttr("%s.%s" % (material, out_attr), "%s.surfaceShader" % sg, force=True)
    cmds.sets(mesh_transform, edit=True, forceElement=sg)
    return sg, shape


def aim_transform(cmds, transform, position, target=(0.0, 0.0, 0.0)):
    cmds.xform(transform, worldSpace=True, translation=position)
    loc = cmds.spaceLocator()[0]
    cmds.xform(loc, worldSpace=True, translation=target)
    constraint = cmds.aimConstraint(
        loc, transform, aimVector=(0.0, 0.0, -1.0), upVector=(0.0, 1.0, 0.0),
        worldUpType="scene")[0]
    rotation = cmds.getAttr(transform + ".rotate")[0]
    cmds.delete(constraint)
    cmds.delete(loc)
    cmds.xform(transform, worldSpace=True, rotation=rotation)
    return rotation


def collect_environment(cmds, sys_module, renderer, plugin_name):
    info = {
        "maya_version": cmds.about(version=True),
        "maya_api_version": cmds.about(apiVersion=True),
        "maya_batch": cmds.about(batch=True),
        "python_version": sys_module.version,
        "python_executable": sys_module.executable,
        "maya_app_dir": os.environ.get("MAYA_APP_DIR"),
        "ocio_env": os.environ.get("OCIO"),
        "ocio_config": cmds.colorManagementPrefs(query=True, configFilePath=True),
        "color_management": {
            "cmEnabled": cmds.colorManagementPrefs(query=True, cmEnabled=True),
            "renderingSpaceName": cmds.colorManagementPrefs(query=True, renderingSpaceName=True),
            "displayName": cmds.colorManagementPrefs(query=True, displayName=True),
            "viewTransformName": cmds.colorManagementPrefs(query=True, viewTransformName=True),
            "inputSpaceNames_has_ACEScg": "ACEScg" in list(
                cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or []),
        },
        "plugin": {},
    }
    try:
        info["plugin"] = {
            "name": plugin_name,
            "loaded": bool(cmds.pluginInfo(plugin_name, query=True, loaded=True)),
            "version": cmds.pluginInfo(plugin_name, query=True, version=True),
            "file": cmds.pluginInfo(plugin_name, query=True, path=True),
        }
    except Exception as exc:
        info["plugin"] = {"name": plugin_name, "error": repr(exc)}
    return info


# ----------------------------- scene components -----------------------------

def load_renderer_plugin(cmds, renderer):
    plugin_name = {"arnold": "mtoa", "redshift": "redshift4maya", "vray": "vrayformaya"}[renderer]
    loaded = bool(cmds.pluginInfo(plugin_name, query=True, loaded=True))
    if not loaded:
        cmds.loadPlugin(plugin_name, quiet=True)
    if not cmds.pluginInfo(plugin_name, query=True, loaded=True):
        raise RuntimeError("renderer plugin failed to load: %s" % plugin_name)
    return plugin_name


def create_receiver(cmds, renderer, profile="lab"):
    plane_size = {"lab": 4.0, "real_cm": 10.0, "geometry": 40.0}[profile]
    receiver = cmds.polyPlane(
        name="receiver", width=plane_size, height=plane_size, axis=(0.0, 0.0, 1.0),
        sx=1, sy=1, ch=False)[0]
    cmds.xform(receiver, worldSpace=True, translation=(0.0, 0.0, 0.0))
    albedo = 0.5
    report = {"albedo": albedo, "mesh": receiver, "materials": {},
              "plane_size_cm": plane_size}
    if renderer == "arnold":
        mat = cmds.shadingNode("aiStandardSurface", asShader=True, name="receiver_mat")
        params = {
            "base": 1.0,
            "baseColor": (albedo, albedo, albedo),
            "specular": 0.0,
            "transmission": 0.0,
            "subsurface": 0.0,
            "sheen": 0.0,
            "coat": 0.0,
            "emission": 0.0,
        }
        for attr, value in params.items():
            set_required(cmds, mat, attr, value)
        out_attr = "outColor"
    elif renderer == "redshift":
        mat = cmds.shadingNode("RedshiftMaterial", asShader=True, name="receiver_mat")
        params = {
            "diffuse_weight": 1.0,
            "diffuse_color": (albedo, albedo, albedo),
            "diffuse_roughness": 0.0,
            "diffuse_direct": 1.0,
            "diffuse_indirect": 0.0,
            "refl_weight": 0.0,
            "refr_weight": 0.0,
            "transl_weight": 0.0,
            "sheen_weight": 0.0,
            "coat_weight": 0.0,
            "emission_weight": 0.0,
        }
        for attr, value in params.items():
            set_required(cmds, mat, attr, value)
        out_attr = "outColor"
    else:
        mat = cmds.createNode("VRayMtl", name="receiver_mat")
        params = {
            "color": (albedo, albedo, albedo),
            "diffuseColorAmount": 1.0,
            "reflectionColor": (0.0, 0.0, 0.0),
            "refractionColor": (0.0, 0.0, 0.0),
            "opacityMap": (1.0, 1.0, 1.0),
        }
        for attr, value in params.items():
            set_required(cmds, mat, attr, value)
        set_optional(cmds, mat, "illumColor", (0.0, 0.0, 0.0))
        set_optional(cmds, mat, "traceReflections", False)
        set_optional(cmds, mat, "traceRefractions", False)
        out_attr = "outColor"
    sg, shape = connect_material(cmds, receiver, mat, out_attr=out_attr)
    report.update({
        "material_node": mat, "material_type": cmds.nodeType(mat),
        "material_out": out_attr, "shading_group": sg, "shape": shape,
        "material_readback": readback(cmds, mat, sorted(params)),
    })
    return report


def create_camera(cmds, width, height, profile="lab"):
    cam_transform, cam_shape = cmds.camera(name="lab_ortho")
    if profile == "lab":
        cam_pos = (0.0, 0.0, 6.0)
        ortho_width = 1.6
    elif profile == "real_cm":
        cam_pos = (0.0, 0.0, 35.0)
        ortho_width = 10.0
    else:
        cam_pos = (0.0, 0.0, 35.0)
        ortho_width = 3.0
    cmds.xform(cam_transform, worldSpace=True, translation=cam_pos,
               rotation=(0.0, 0.0, 0.0))
    cmds.setAttr(cam_shape + ".orthographic", True)
    cmds.setAttr(cam_shape + ".orthographicWidth", ortho_width)
    cmds.setAttr(cam_shape + ".filmFit", 0)
    cmds.setAttr(cam_shape + ".nearClipPlane", 0.1)
    cmds.setAttr(cam_shape + ".farClipPlane", 100.0)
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
    if profile == "lab":
        position = (-2.8, 2.8, 3.5)  # well outside the ortho camera frustum
    elif profile == "real_cm":
        # Realistic cm setup: 10x10 cm card, light ~34.4 cm away at (-16,12,28).
        position = (-16.0, 12.0, 28.0)
    else:
        # Geometry profile: 40x40 cm card, 3 cm ortho view, case-driven light.
        position = (0.0, 0.0, 8.0)
    if renderer == "arnold":
        result = cmds.shadingNode("aiAreaLight", asLight=True, name="areaLightShape")
        shapes = cmds.listRelatives(result, shapes=True, fullPath=True) or [result]
        shape = shapes[0]
        transform = cmds.listRelatives(shape, parent=True, fullPath=True)
        transform = transform[0] if transform else result
    elif renderer == "redshift":
        result = cmds.shadingNode("RedshiftPhysicalLight", asLight=True, name="areaLightShape")
        shapes = cmds.listRelatives(result, shapes=True, fullPath=True) or [result]
        shape = shapes[0]
        transform = cmds.listRelatives(shape, parent=True, fullPath=True)
        transform = transform[0] if transform else result
    else:
        transform = cmds.createNode("transform", name="areaLight")
        shape = cmds.createNode("VRayLightRectShape", parent=transform, name="areaLightShape")
    try:
        transform = cmds.rename(transform, "areaLight")
    except Exception:
        pass
    shapes = cmds.listRelatives(transform, shapes=True, fullPath=True) or [shape]
    shape = shapes[0]
    fresh = {"node_type": cmds.nodeType(shape), "shape": shape, "transform": transform}
    if renderer == "arnold":
        key_attrs = ["intensity", "exposure", "aiExposure", "normalize", "aiNormalize",
                     "aiSamples", "color", "aiSpread", "decayRate", "aiDiffuse", "aiSpecular"]
    elif renderer == "redshift":
        key_attrs = ["intensity", "exposure", "normalize", "unitsType", "areaShape",
                     "areaSamples", "areaSpread", "areaVisibleInRender", "legacyNonAreaLightIntensity",
                     "enableLegacyNonAreaLightIntensity", "colorMode", "temperature", "decayType",
                     "shadingSamples", "maxShadingSamples"]
    else:
        key_attrs = ["intensityMult", "uSize", "vSize", "units", "shapeType", "colorMode",
                     "color", "invisible", "decayRate", "noDecay", "useRectTex", "subdivs"]
    fresh["attributes"] = readback(cmds, shape, key_attrs)
    fresh["all_attr_names_sample"] = sorted((cmds.listAttr(shape) or []))[:200]
    enums = {}
    for attr in ("units", "unitsType", "areaShape", "shapeType", "colorMode", "decayType", "samplerType"):
        if cmds.objExists("%s.%s" % (shape, attr)):
            try:
                enum = cmds.attributeQuery(attr, node=shape, listEnum=True)
                if enum:
                    enums[attr] = enum[0]
            except Exception:
                pass
    fresh["enums"] = enums
    aliases = {}
    for attr in ("exposure", "aiExposure", "normalize", "aiNormalize", "intensity",
                 "intensityMult", "uSize", "vSize", "units", "lightIntensity"):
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


def configure_light(cmds, renderer, transform, shape, redshift_normalize=True,
                    arnold_normalize=True, redshift_units=0, vray_units=0):
    """Static (non-animated) light setup. Returns readback of configured values."""
    if renderer == "arnold":
        normalize_value = bool(arnold_normalize)
        settings = {
            "color": (1.0, 1.0, 1.0),
            "normalize": normalize_value,
            "aiNormalize": normalize_value,
            "aiSamples": 4,
            "aiSpread": 1.0,
            "decayRate": 2.0,
            "aiDiffuse": 1.0,
            "aiSpecular": 1.0,
            "aiUseColorTemperature": False,
            "aiColorTemperature": 6500.0,
        }
        for attr, value in settings.items():
            set_optional(cmds, shape, attr, value)
        required = {"normalize": normalize_value, "color": (1.0, 1.0, 1.0)}
        for attr, expected in required.items():
            set_required(cmds, shape, attr, expected)
        key_attrs = ["color", "normalize", "aiNormalize", "aiSamples", "aiSpread", "decayRate", "aiDiffuse", "aiSpecular"]
    elif renderer == "redshift":
        normalize_value = bool(redshift_normalize)
        units_value = int(redshift_units)
        settings = {
            "normalize": normalize_value,
            "unitsType": units_value,
            "areaShape": 0,
            "areaSamples": 16,
            "areaSpread": 1.0,
            "areaVisibleInRender": False,
            "colorMode": 0,
            "temperature": 6500.0,
            "decayType": 0,
            "on": True,
            "visibleInReflections": False,
            "visibleInRefractions": False,
            "areaBidirectional": False,
            "enableLegacyNonAreaLightIntensity": False,
        }
        for attr, value in settings.items():
            set_optional(cmds, shape, attr, value)
        set_required(cmds, shape, "normalize", normalize_value)
        set_required(cmds, shape, "unitsType", units_value)
        set_required(cmds, shape, "areaShape", 0)
        set_required(cmds, shape, "intensity", 100.0)
        set_required(cmds, shape, "exposure", 0.0)
        key_attrs = ["intensity", "exposure", "normalize", "unitsType", "areaShape",
                     "areaSamples", "areaSpread", "areaVisibleInRender", "colorMode",
                     "temperature", "decayType", "on"]
    else:
        units_value = int(vray_units)
        settings = {
            "units": units_value,
            "shapeType": 0,
            "colorMode": 0,
            "uSize": 1.0,
            "vSize": 1.0,
            "invisible": True,
            "decayRate": 2.0,
            "noDecay": False,
            "useRectTex": False,
            "enabled": True,
            "shadows": True,
            "affectDiffuse": True,
            "color": (1.0, 1.0, 1.0),
            "lightColor": (1.0, 1.0, 1.0),
            "temperature": 6500.0,
            "intensityMult": 30.0,
        }
        for attr, value in settings.items():
            set_optional(cmds, shape, attr, value)
        set_required(cmds, shape, "units", units_value)
        set_required(cmds, shape, "uSize", 1.0)
        set_required(cmds, shape, "vSize", 1.0)
        set_required(cmds, shape, "intensityMult", 30.0)
        key_attrs = ["intensityMult", "uSize", "vSize", "units", "shapeType", "colorMode",
                     "color", "invisible", "decayRate", "noDecay", "useRectTex", "enabled", "shadows"]
    return {"configured": settings, "readback": readback(cmds, shape, key_attrs)}


def configure_color_management(cmds):
    available = list(cmds.colorManagementPrefs(query=True, inputSpaceNames=True) or [])
    if "ACEScg" not in available:
        raise RuntimeError("ACEScg not available in OCIO config")
    if not cmds.colorManagementPrefs(query=True, cmEnabled=True):
        cmds.colorManagementPrefs(edit=True, cmEnabled=True)
    if cmds.colorManagementPrefs(query=True, renderingSpaceName=True) != "ACEScg":
        cmds.colorManagementPrefs(edit=True, renderingSpaceName="ACEScg")
    if not cmds.colorManagementPrefs(query=True, cmEnabled=True) or \
            cmds.colorManagementPrefs(query=True, renderingSpaceName=True) != "ACEScg":
        raise RuntimeError("color management configuration failed")


def configure_resolution(cmds, width, height):
    if not cmds.objExists("defaultResolution"):
        cmds.createNode("resolution", name="defaultResolution", shared=True)
    cmds.setAttr("defaultResolution.width", width)
    cmds.setAttr("defaultResolution.height", height)
    cmds.setAttr("defaultResolution.pixelAspect", 1.0)
    cmds.setAttr("defaultResolution.deviceAspectRatio", float(width) / float(height))
    return readback(cmds, "defaultResolution", ["width", "height", "pixelAspect", "deviceAspectRatio"])


def configure_common_globals(cmds, renderer, frame_count):
    info = {}
    cmds.setAttr("defaultRenderGlobals.currentRenderer", renderer, type="string")
    cmds.setAttr("defaultRenderGlobals.startFrame", 1)
    cmds.setAttr("defaultRenderGlobals.endFrame", frame_count)
    cmds.setAttr("defaultRenderGlobals.animation", 1)
    set_optional(cmds, "defaultRenderGlobals", "putFrameBeforeExt", True)
    set_optional(cmds, "defaultRenderGlobals", "useFrameExt", True)
    set_optional(cmds, "defaultRenderGlobals", "outFormatControl", 0)
    set_optional(cmds, "defaultRenderGlobals", "imageFilePrefix", "lightlab")
    info["globals"] = readback(cmds, "defaultRenderGlobals", [
        "currentRenderer", "startFrame", "endFrame", "animation", "putFrameBeforeExt",
        "outFormatControl", "imageFilePrefix", "imageFormat", "imfPluginKey", "imfkey",
        "colorProfileEnabled"])
    return info


def configure_arnold(cmds, width, height, frame_count):
    import mtoa.core
    mtoa.core.createOptions()
    opts = "defaultArnoldRenderOptions"
    driver = "defaultArnoldDriver"
    opts_settings = {
        "AASamples": 5,
        "enableAdaptiveSampling": False,
        "lightSamples": 4,
        "GIDiffuseDepth": 0,
        "GIDiffuseSamples": 0,
        "GISpecularDepth": 0,
        "GISpecularSamples": 0,
        "GITransmissionDepth": 0,
        "GITransmissionSamples": 0,
        "GIVolumeDepth": 0,
        "GIVolumeSamples": 0,
        "GITotalDepth": 0,
        "ignoreImagers": True,
        "abortOnLicenseFail": True,
        "denoiseBeauty": False,
        "use_sample_clamp": False,
        "AA_seed": 0.0,
    }
    driver_settings = {
        "aiTranslator": "exr",
        "halfPrecision": False,
        "colorManagement": 0,
        "exrTiled": False,
        "exrCompression": 3,
    }
    written, missing = {}, []
    for attr, value in opts_settings.items():
        if set_optional(cmds, opts, attr, value):
            written["%s.%s" % (opts, attr)] = value
        else:
            missing.append("%s.%s" % (opts, attr))
    for attr, value in driver_settings.items():
        if set_optional(cmds, driver, attr, value):
            written["%s.%s" % (driver, attr)] = value
        else:
            missing.append("%s.%s" % (driver, attr))
    # Disconnect imagers; keep/hide any imager switches off; never enable license skips.
    imager_connections_before = []
    if cmds.objExists(opts + ".imagers"):
        imager_connections_before = cmds.listConnections(
            opts + ".imagers", source=True, destination=True, plugs=True, connections=True) or []
        pairs = list(zip(imager_connections_before[0::2], imager_connections_before[1::2]))
        for left, right in pairs:
            try:
                if left.startswith(opts + ".imagers"):
                    cmds.disconnectAttr(right, left)
                elif right.startswith(opts + ".imagers"):
                    cmds.disconnectAttr(left, right)
            except Exception:
                pass
    for name in sorted({a.split("[")[0] for a in (cmds.listAttr(opts) or [])
                        if "imager" in a.split("[")[0].lower()}):
        if name.lower() in ("enableimagers", "useimagers", "enableimager"):
            set_optional(cmds, opts, name, False)
    license_guard = {}
    for attr in ("skipLicenseCheck", "skip_license_check"):
        if cmds.objExists("%s.%s" % (opts, attr)):
            license_guard[attr] = get_attr(cmds, "%s.%s" % (opts, attr))
            if license_guard[attr]:
                raise RuntimeError("refusing to run with %s enabled" % attr)
    cmds.setAttr("defaultRenderGlobals.imageFormat", 40)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    readback_attrs = [k.split(".")[1] for k in written]
    return {
        "written": written, "missing_optional": missing,
        "readback_opts": readback(cmds, opts, sorted({a.split(".")[1] for a in written if a.startswith(opts)})),
        "readback_driver": readback(cmds, driver, sorted({a.split(".")[1] for a in written if a.startswith(driver)})),
        "imager_connections_before": imager_connections_before,
        "imager_connections_after": (cmds.listConnections(opts + ".imagers", source=True, destination=True, plugs=True) or []) if cmds.objExists(opts + ".imagers") else [],
        "license_guard": license_guard,
    }


def configure_redshift(cmds, width, height, frame_count):
    if not cmds.objExists("redshiftOptions"):
        try:
            mel_ok = False
            import maya.mel as mel
            mel.eval('createNode -shared -n "redshiftOptions" RedshiftOptions')
            mel_ok = True
        except Exception:
            pass
        if not cmds.objExists("redshiftOptions"):
            cmds.createNode("RedshiftOptions", name="redshiftOptions", shared=True)
    opts = "redshiftOptions"
    settings = {
        "imageFormat": 1,
        "exrBits": 32,
        "exrCompression": 4,
        "exrIsTiled": 0,
        "exrForceMultilayer": False,
        "exrMultipart": False,
        "autocrop": False,
        "noSaveImage": False,
        "denoisingEnabled": False,
        "denoisingEnabledLive": False,
        "progressiveRenderingEnabled": False,
        "applyColorManagementToHdrFiles": False,
        "applyColorManagementToLdrFiles": False,
        "applyColorManagementToMaya": False,
        "applyPostEffectsToHdrFiles": False,
        "applyPostEffectsToLdrFiles": False,
        "applyPostEffectsToMaya": False,
        "applyTonemappingToHdrFiles": False,
        "applyTonemappingToLdrFiles": False,
        "applyTonemappingToMaya": False,
        "gammaCorrectColorInputs": False,
        "gammaCorrectColorAttributes": 0,
        "quantizeTo8BitAndDither": False,
        "fileGammaMode": 0,
        "fileGammaValue": 1.0,
        "useOcioFileRules": False,
        "abortOnLicenseFail": True,
        "logLevel": 2,
        "GIEnabled": False,
        "unifiedMinSamples": 16,
        "unifiedMaxSamples": 16,
    }
    written, missing = {}, []
    for attr, value in settings.items():
        if set_optional(cmds, opts, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    set_optional(cmds, "defaultRenderGlobals", "colorProfileEnabled", False)
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    cmds.setAttr("defaultRenderGlobals.imageFormat", 51)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    return {
        "written": written, "missing_optional": missing,
        "readback": readback(cmds, opts, sorted(written)),
    }


def configure_vray(cmds, width, height, frame_count):
    import maya.mel as mel
    if not cmds.objExists("vraySettings"):
        mel.eval("vrayCreateVRaySettingsNode()")
    vs = "vraySettings"
    settings = {
        "imageFormatStr": "exr",
        "imgOpt_exr_bitsPerChannel": 32,
        "width": width,
        "height": height,
        "cmap_type": 0,
        "cmap_darkMult": 1.0,
        "cmap_brightMult": 1.0,
        "cmap_gamma": 1.0,
        "cmap_adaptationOnly": 0,
        "cmap_subpixelMapping": False,
        "cmap_clampOutput": False,
        "cmap_affectBackground": False,
        "cam_autoExposure": False,
        "cam_dofOn": False,
        "cam_mbOn": False,
        "giOn": False,
        "globopt_ray_maxIntens_on": False,
        "globopt_light_doDefaultLights": False,
        "useFixedSampler": True,
        "fixedSubdivs": 4,
        "samplerType": 4,
        "adaptiveSampling": False,
        "rtv_denoise": False,
        "sRGBOn": False,
        "imgOpt_exr_compression": 3,
        "imgOpt_exr_autoDataWindow": 0,
        "imgOpt_exr_multiPart": False,
    }
    written, missing = {}, []
    for attr, value in settings.items():
        if set_optional(cmds, vs, attr, value):
            written[attr] = value
        else:
            missing.append(attr)
    cmds.setAttr("defaultRenderGlobals.imageFormat", 40)
    cmds.setAttr("defaultRenderGlobals.imfPluginKey", "exr", type="string")
    set_optional(cmds, "defaultRenderGlobals", "imfkey", "exr")
    return {
        "written": written, "missing_optional": missing,
        "readback": readback(cmds, vs, sorted(written)),
    }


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
        if renderer == "arnold":
            cmds.setAttr(shape + ".intensity", float(case["intensity"]))
            cmds.setKeyframe(shape, attribute="intensity", time=frame, value=float(case["intensity"]))
            cmds.setAttr(shape + ".exposure", float(case.get("exposure", 0.0)))
            cmds.setKeyframe(shape, attribute="exposure", time=frame, value=float(case.get("exposure", 0.0)))
        elif renderer == "redshift":
            cmds.setAttr(shape + ".intensity", float(case["intensity"]))
            cmds.setKeyframe(shape, attribute="intensity", time=frame, value=float(case["intensity"]))
            cmds.setAttr(shape + ".exposure", float(case.get("exposure", 0.0)))
            cmds.setKeyframe(shape, attribute="exposure", time=frame, value=float(case.get("exposure", 0.0)))
        else:
            cmds.setAttr(shape + ".intensityMult", float(case["intensity"]))
            cmds.setKeyframe(shape, attribute="intensityMult", time=frame, value=float(case["intensity"]))
    # Read back every frame after all keys exist.
    for frame, case in enumerate(cases, start=1):
        cmds.currentTime(frame, edit=True)
        expected_scales = case_scales(case)
        rec = {"frame": frame, "case_id": case["id"], "requested": {
            "intensity": case["intensity"], "exposure": case.get("exposure", 0.0),
            "light_scale": case.get("light_scale", expected_scales[0]),
            "scale": list(expected_scales)}}
        expected = float(case["intensity"])
        if renderer == "vray":
            rec["readback"] = {"intensityMult": get_attr(cmds, shape + ".intensityMult")}
            actual = rec["readback"]["intensityMult"]
        elif renderer == "arnold":
            rec["readback"] = {
                "intensity": get_attr(cmds, shape + ".intensity"),
                "exposure": get_attr(cmds, shape + ".exposure"),
                "aiExposure": get_attr(cmds, shape + ".aiExposure"),
                "scale": [get_attr(cmds, transform + "." + a) for a in ("scaleX", "scaleY", "scaleZ")],
            }
            actual = rec["readback"]["intensity"]
            if abs(float(rec["readback"]["exposure"]) - float(case.get("exposure", 0.0))) > 1e-6:
                raise RuntimeError("Arnold exposure keyframe readback mismatch at frame %d" % frame)
            if abs(float(rec["readback"]["aiExposure"]) - float(case.get("exposure", 0.0))) > 1e-6:
                raise RuntimeError("Arnold aiExposure keyframe readback mismatch at frame %d" % frame)
        else:
            rec["readback"] = {
                "intensity": get_attr(cmds, shape + ".intensity"),
                "exposure": get_attr(cmds, shape + ".exposure"),
                "scale": [get_attr(cmds, transform + "." + a) for a in ("scaleX", "scaleY", "scaleZ")],
            }
            actual = rec["readback"]["intensity"]
            if abs(float(rec["readback"]["exposure"]) - float(case.get("exposure", 0.0))) > 1e-6:
                raise RuntimeError("Redshift exposure keyframe readback mismatch at frame %d" % frame)
        if "light_position" in case:
            rec["readback"]["translation"] = [get_attr(cmds, transform + "." + a) for a in ("translateX", "translateY", "translateZ")]
            rec["readback"]["rotation"] = [get_attr(cmds, transform + "." + a) for a in ("rotateX", "rotateY", "rotateZ")]
            want = [float(v) for v in case["light_position"]]
            got = rec["readback"]["translation"]
            if any(abs(float(g) - w) > 1e-5 * max(1.0, abs(w)) for g, w in zip(got, want)):
                raise RuntimeError("light position readback mismatch at frame %d: got=%r want=%r" % (
                    frame, got, want))
        if abs(float(actual) - expected) > 1e-6 * max(1.0, abs(expected)):
            raise RuntimeError("intensity keyframe readback mismatch at frame %d: %r" % (frame, rec["readback"]))
        if renderer in ("arnold", "redshift"):
            sc = rec["readback"]["scale"]
            if any(abs(float(got) - float(want)) > 1e-6 * max(1.0, abs(want))
                   for got, want in zip(sc, expected_scales)):
                raise RuntimeError("scale keyframe readback mismatch at frame %d: got=%r want=%r" % (
                    frame, sc, expected_scales))
        keyframe_records.append(rec)
    cmds.currentTime(1, edit=True)
    return keyframe_records


def main():
    args = parse_args()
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
                             "scene_profile": args.scene_profile}
        report["light"]["configured"] = configure_light(
            cmds, renderer, transform, shape,
            redshift_normalize=(args.redshift_normalize == "true"),
            arnold_normalize=(args.arnold_normalize == "true"),
            redshift_units=args.redshift_units,
            vray_units=args.vray_units)
        if renderer == "arnold":
            report["renderer_settings"] = configure_arnold(cmds, args.width, args.height, len(cases))
        elif renderer == "redshift":
            report["renderer_settings"] = configure_redshift(cmds, args.width, args.height, len(cases))
        else:
            report["renderer_settings"] = configure_vray(cmds, args.width, args.height, len(cases))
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
