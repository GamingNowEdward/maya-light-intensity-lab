#!/usr/bin/env python
"""Build derived RenderMan copies of light_conversion_reference.ma (run under mayapy).

Opens a read-only copy, keeps only the lambert geometry group, applies the
neutral Lambert material used by the historical real-scene validation, replaces
the three Arnold rectangular lights with RenderMan PxrRectLight nodes converted
with the measured normalized-mode factor and size mapping (source xy scale x 2,
z unchanged; areaNormalize=True; exposure = source exposure - log2(C_R/C_A)),
and writes four static condition scenes (A=Key, B=Fill, C=Rim, D=Key+Fill+Rim)
plus a build report.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import maya_util as mu  # noqa: E402
from light_lab import registry  # noqa: E402
from light_lab import renderman_size  # noqa: E402

SOURCE_LIGHTS = ("Key", "Fill", "Rim")
CONDITIONS = (("A", {"Key"}), ("B", {"Fill"}), ("C", {"Rim"}), ("D", {"Key", "Fill", "Rim"}))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-scene", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--report-out", required=True)
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=540)
    return parser.parse_args(argv)


def parse_source_lights(text):
    lights = []
    for role in SOURCE_LIGHTS:
        tname = "LGT_%s" % role
        match = re.search(
            r'createNode transform -n "%s" -p "LIGHTS";(.*?)(?=createNode )' % tname,
            text, re.S)
        if not match:
            raise ValueError("source scene missing light transform %s" % tname)
        block = match.group(1)

        def vector(attr):
            found = re.search(r'setAttr "\.%s" -type "double3" ([^\n;]+) ;' % attr, block)
            if not found:
                raise ValueError("source light %s missing transform .%s" % (role, attr))
            values = [float(v) for v in found.group(1).split()]
            if len(values) != 3:
                raise ValueError("source light %s bad .%s: %r" % (role, attr, values))
            return values

        light_match = re.search(
            r'createNode aiAreaLight -n "%sShape" -p "%s";(.*?)(?=createNode )'
            % (tname, tname), text, re.S)
        if not light_match:
            raise ValueError("source scene missing aiAreaLight %sShape" % tname)
        light_block = light_match.group(1)

        def scalar(attr, default):
            found = re.search(r'setAttr "\.%s" ([-0-9.eE]+);' % attr, light_block)
            return float(found.group(1)) if found else default

        color_match = re.search(
            r'setAttr "\.sc" -type "float3" ([^\n;]+) ;', light_block)
        color = ([float(v) for v in color_match.group(1).split()]
                 if color_match else [1.0, 1.0, 1.0])
        lights.append({
            "role": role,
            "translation": vector("t"),
            "rotation": vector("r"),
            "scale": vector("s"),
            "source_exposure": scalar("ai_exposure", 0.0),
            "source_intensity": scalar("intensity", 1.0),
            "color": color,
            "source_normalize": True,
        })
    return lights


def main(argv=None):
    args = parse_args(argv)
    source = os.path.abspath(args.source_scene)
    out_dir = os.path.abspath(args.out_dir)
    report_path = os.path.abspath(args.report_out)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    report = {
        "schema": "maya_light_lab_renderman_real_scene_build_v1",
        "source_scene": source,
        "out_dir": out_dir,
        "status": "starting",
    }
    try:
        with open(source, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        source_lights = parse_source_lights(text)
        report["source_lights"] = source_lights
        cal_status = registry.calibration_factor("renderman", "normalized")
        factor = float(cal_status["factor"])
        size_mapping = registry.area_size_mapping("renderman")
        if size_mapping is None:
            raise RuntimeError("RenderMan area light is missing its size_mapping")
        report["conversion_status"] = cal_status.get("measurement_status")
        report["conversion_factor_arnold_per_renderman"] = factor
        report["reference_area_to_physical_area_factor"] = (
            size_mapping.get("reference_area_to_physical_area_factor"))
        report["size_mapping"] = size_mapping

        import maya.standalone
        maya = maya.standalone
        maya.initialize(name="python")
        import maya.cmds as cmds
        load_warnings = []
        for plugin in ("mtoa", "redshift4maya", "vrayformaya", "RenderMan_for_Maya.py"):
            try:
                cmds.loadPlugin(plugin, quiet=True)
            except Exception as exc:
                load_warnings.append("%s: %s" % (plugin, exc))
        report["plugin_load_warnings"] = load_warnings
        cmds.file(source, open=True, force=True, executeScriptNodes=False, ignoreVersion=True)
        report["source_maya_version"] = cmds.about(version=True)

        for group in ("|GEO|redshift", "|GEO|arnold"):
            if cmds.objExists(group):
                cmds.delete(group)
        cmds.setAttr("lambert1.color", 0.5, 0.5, 0.5, type="double3")
        cmds.setAttr("lambert1.diffuse", 1.0)
        cmds.setAttr("lambert1.incandescence", 0.0, 0.0, 0.0, type="double3")
        if cmds.objExists("lambert1.ambientColor"):
            cmds.setAttr("lambert1.ambientColor", 0.0, 0.0, 0.0, type="double3")
        if cmds.objExists("lambert1.translucence"):
            cmds.setAttr("lambert1.translucence", 0.0)
        for transform in ("|LIGHTS|LGT_Key", "|LIGHTS|LGT_Fill", "|LIGHTS|LGT_Rim"):
            if cmds.objExists(transform):
                cmds.delete(transform)

        cmds.setAttr("defaultResolution.width", args.width)
        cmds.setAttr("defaultResolution.height", args.height)
        cmds.setAttr("defaultResolution.pixelAspect", 1.0)
        cmds.setAttr("defaultResolution.deviceAspectRatio", float(args.width) / float(args.height))
        for camera in cmds.ls(type="camera", long=True) or []:
            cmds.setAttr(camera + ".renderable", camera == "|CAMERAS|CAM_render|CAM_renderShape")

        cmds.setAttr("defaultRenderGlobals.currentRenderer", "renderman", type="string")
        renderer_cfg = registry.renderer_config("renderman")
        adapter = registry.adapter("renderman")
        report["renderer_settings"] = adapter.configure_renderer(
            cmds, renderer_cfg, args.width, args.height, len(CONDITIONS))

        lights_report = []
        light_nodes = []
        for source_light in source_lights:
            role = source_light["role"]
            transform = cmds.createNode("transform", name="LGT_%s" % role, parent="|LIGHTS")
            shape = cmds.createNode("PxrRectLight", name="LGT_%sShape" % role, parent=transform)
            cmds.xform(transform, worldSpace=True, translation=tuple(source_light["translation"]))
            cmds.xform(transform, worldSpace=True, rotation=tuple(source_light["rotation"]))
            converted = renderman_size.convert_arnold_normalized_light(
                source_light["scale"], source_light["source_intensity"],
                source_light["source_exposure"], factor, size_mapping)
            applied_scale = converted["applied_scale"]
            reference_area = converted["reference_area_cm2"]
            physical_area = converted["physical_area_cm2"]
            exposure_renderman = converted["exposure_renderman"]
            cmds.setAttr(transform + ".scale", *applied_scale, type="double3")
            cmds.setAttr(shape + ".areaNormalize", True)
            cmds.setAttr(shape + ".lightColor", *source_light["color"], type="double3")
            cmds.setAttr(shape + ".intensity", 1.0)
            cmds.setAttr(shape + ".exposure", exposure_renderman)
            cmds.setAttr(shape + ".diffuse", 1.0)
            cmds.setAttr(shape + ".specular", 1.0)
            cmds.setAttr(shape + ".enableShadows", True)
            if not cmds.sets(shape, isMember="defaultLightSet"):
                cmds.sets(shape, edit=True, add="defaultLightSet")
            light_nodes.append((role, shape))
            lights_report.append({
                "role": role,
                "transform": transform,
                "shape": shape,
                "position": cmds.xform(transform, query=True, worldSpace=True, translation=True),
                "rotation": cmds.xform(transform, query=True, worldSpace=True, rotation=True),
                "reference_scale": source_light["scale"],
                "applied_scale": cmds.getAttr(transform + ".scale")[0],
                "reference_area_cm2": reference_area,
                "physical_area_cm2": physical_area,
                "source_exposure": source_light["source_exposure"],
                "source_intensity": source_light["source_intensity"],
                "exposure_renderman": exposure_renderman,
                "areaNormalize": cmds.getAttr(shape + ".areaNormalize"),
                "channel": cmds.getAttr(shape + ".lightColor"),
                "in_default_light_set": cmds.sets(shape, isMember="defaultLightSet"),
            })
        report["lights"] = lights_report
        report["camera"] = {
            "transform": "|CAMERAS|CAM_render",
            "shape": "|CAMERAS|CAM_renderShape",
        }
        report["geometry_groups"] = cmds.ls("|GEO|*", long=True)
        report["lambert"] = {
            "node": "lambert1",
            "color": cmds.getAttr("lambert1.color"),
            "diffuse": cmds.getAttr("lambert1.diffuse"),
            "incandescence": cmds.getAttr("lambert1.incandescence"),
        }
        report["environment"] = {
            "maya_version": cmds.about(version=True),
            "maya_api_version": cmds.about(apiVersion=True),
            "plugin": {
                "name": "RenderMan_for_Maya.py",
                "loaded": bool(cmds.pluginInfo("RenderMan_for_Maya.py", query=True, loaded=True)),
                "version": cmds.pluginInfo("RenderMan_for_Maya.py", query=True, version=True),
                "file": cmds.pluginInfo("RenderMan_for_Maya.py", query=True, path=True),
            },
        }
        cmds.setAttr("defaultRenderGlobals.animation", 0)
        cmds.setAttr("defaultRenderGlobals.startFrame", 1)
        cmds.setAttr("defaultRenderGlobals.endFrame", 1)
        cmds.currentTime(1, edit=True)
        report["scenes"] = {}
        for condition, active in CONDITIONS:
            for role, shape in light_nodes:
                cmds.setAttr(shape + ".intensity", 1.0 if role in active else 0.0)
            scene_path = os.path.join(out_dir, "renderman_%s.ma" % condition)
            cmds.file(rename=scene_path)
            cmds.file(save=True, type="mayaAscii", force=True)
            report["scenes"][condition] = {
                "scene": scene_path,
                "active_lights": sorted(active),
                "scene_bytes": os.path.getsize(scene_path),
            }
        report["status"] = "ok"
        with open(report_path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        print("BUILD_RENDERMAN_REAL_SCENE_OK %s" % out_dir, flush=True)
        return 0
    except Exception:
        report["status"] = "error"
        report["error"] = traceback.format_exc()
        with open(report_path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
