#!/usr/bin/env python
"""Build a derived cross-renderer test scene from the supplied lookDev ARN scene.

Run under mayapy.  The original scene is opened read-only and never saved;
the derived copy is saved under --out-scene.  Changes in the derived copy:
  - light color texture connections are disconnected, area lights become white
  - the sky dome light is removed
  - all mesh materials are replaced by one pure diffuse gray material (0.5)
  - the three area lights keep their exact transforms / 50x50 cm size
  - Arnold source lights: original exposures shifted by -2 stops (to stay below
    the Redshift ~21.1 output cap), intensity=1; Redshift/V-Ray target lights
    are created at the same transforms with parameters converted by the
    area-aware model (area=50*50=2500 cm^2).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import maya_build as mb  # noqa: E402
from light_lab.model import params_for_arnold_equivalent  # noqa: E402

DEFAULT_SOURCE = r"F:\iCloudDrive\Work\lookDev\scenes\lookDev_v01_1_ARN.mb"
EXPOSURE_SHIFT = -2.0
WIDTH, HEIGHT = 500, 400
ALBEDO = 0.5


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--renderer", required=True, choices=("arnold", "redshift", "vray"))
    parser.add_argument("--source-scene", default=DEFAULT_SOURCE)
    parser.add_argument("--out-scene", required=True)
    parser.add_argument("--report-out", required=True)
    return parser.parse_args()


def create_gray_material_and_assign(cmds, renderer):
    if renderer == "arnold":
        mat = cmds.shadingNode("aiStandardSurface", asShader=True, name="lookdev_gray_mat")
        params = {"base": 1.0, "baseColor": (ALBEDO, ALBEDO, ALBEDO), "specular": 0.0,
                  "transmission": 0.0, "subsurface": 0.0, "sheen": 0.0, "coat": 0.0, "emission": 0.0}
        out_attr = "outColor"
    elif renderer == "redshift":
        mat = cmds.shadingNode("RedshiftMaterial", asShader=True, name="lookdev_gray_mat")
        params = {"diffuse_weight": 1.0, "diffuse_color": (ALBEDO, ALBEDO, ALBEDO),
                  "diffuse_roughness": 0.0, "diffuse_direct": 1.0, "diffuse_indirect": 0.0,
                  "refl_weight": 0.0, "refr_weight": 0.0, "transl_weight": 0.0,
                  "sheen_weight": 0.0, "coat_weight": 0.0, "emission_weight": 0.0}
        out_attr = "outColor"
    else:
        mat = cmds.createNode("VRayMtl", name="lookdev_gray_mat")
        params = {"color": (ALBEDO, ALBEDO, ALBEDO), "diffuseColorAmount": 1.0,
                  "reflectionColor": (0.0, 0.0, 0.0), "refractionColor": (0.0, 0.0, 0.0),
                  "opacityMap": (1.0, 1.0, 1.0)}
        out_attr = "outColor"
    for attr, value in params.items():
        mb.set_required(cmds, mat, attr, value)
    if renderer == "vray":
        mb.set_optional(cmds, mat, "illumColor", (0.0, 0.0, 0.0))
        mb.set_optional(cmds, mat, "traceReflections", False)
        mb.set_optional(cmds, mat, "traceRefractions", False)
    sg = cmds.sets(renderable=True, noSurfaceShader=True, empty=True, name="lookdev_gray_sg")
    cmds.connectAttr("%s.%s" % (mat, out_attr), "%s.surfaceShader" % sg, force=True)
    assigned = []
    for shape in cmds.ls(type="mesh", long=True):
        try:
            cmds.sets(shape, edit=True, forceElement=sg)
            assigned.append(shape)
        except Exception:
            parent = (cmds.listRelatives(shape, parent=True, fullPath=True) or [None])[0]
            if parent:
                cmds.sets(parent, edit=True, forceElement=sg)
                assigned.append(parent)
    if not assigned:
        raise RuntimeError("no mesh shapes were assigned to the gray material")
    return {"material": mat, "type": cmds.nodeType(mat), "shading_group": sg,
            "assigned": assigned, "params": params}


def collect_area_lights(cmds):
    lights = []
    for shape in cmds.ls(type="aiAreaLight", long=True):
        transform = (cmds.listRelatives(shape, parent=True, fullPath=True) or [None])[0]
        if not transform:
            raise RuntimeError("area light has no transform: %s" % shape)
        name = transform.split("|")[-1]
        lights.append({
            "name": name, "transform": transform, "shape": shape,
            "translation": list(cmds.xform(transform, query=True, worldSpace=True, translation=True)),
            "rotation": list(cmds.xform(transform, query=True, worldSpace=True, rotation=True)),
            "scale": list(cmds.xform(transform, query=True, worldSpace=True, scale=True)),
            "source_exposure": float(cmds.getAttr(shape + ".exposure")),
            "source_intensity": float(cmds.getAttr(shape + ".intensity")),
            "color_connections": cmds.listConnections(shape + ".color", source=True, destination=False, plugs=True) or [],
        })
    lights.sort(key=lambda item: item["name"])
    if len(lights) != 3:
        raise RuntimeError("expected 3 aiAreaLight lights, found %d: %r" % (
            len(lights), [l["name"] for l in lights]))
    return lights


def convert_lights(cmds, renderer, lights):
    records = []
    for light in lights:
        name = light["name"]
        target_exp = light["source_exposure"] + EXPOSURE_SHIFT
        source_j = 2.0 ** target_exp  # Arnold intensity=1
        area_cm2 = float(light["scale"][0] * light["scale"][1])
        rec = {"name": name, "area_cm2": area_cm2,
               "source_arnold": {"intensity": 1.0, "exposure": target_exp,
                                 "exposure_shift_from_scene": EXPOSURE_SHIFT},
               "source_j_arnold_equiv": source_j}
        if renderer == "arnold":
            shape = light["shape"]
            for plug in light["color_connections"]:
                try:
                    cmds.disconnectAttr(plug, shape + ".color")
                except Exception:
                    pass
            mb.set_required(cmds, shape, "color", (1.0, 1.0, 1.0))
            mb.set_required(cmds, shape, "intensity", 1.0)
            mb.set_required(cmds, shape, "exposure", target_exp)
            mb.set_optional(cmds, shape, "normalize", True)
            mb.set_optional(cmds, shape, "aiSamples", 4)
            mb.set_optional(cmds, shape, "aiUseColorTemperature", False)
            rec["target_requested"] = {"intensity": 1.0, "exposure": target_exp}
            rec["target_readback"] = mb.readback(cmds, shape, ["intensity", "exposure", "normalize", "color", "aiSamples"])
            rec["target_shape"] = shape
            records.append(rec)
            continue
        params = params_for_arnold_equivalent(
            renderer, source_j, mode="exposure", area_cm2=area_cm2)
        # Remove original Arnold light and create the target renderer's native light
        # at the exact same world transform.
        cmds.delete(light["transform"])
        if renderer == "redshift":
            result = cmds.shadingNode("RedshiftPhysicalLight", asLight=True, name=name + "Shape")
            shapes = cmds.listRelatives(result, shapes=True, fullPath=True) or [result]
            shape = shapes[0]
            tr = (cmds.listRelatives(shape, parent=True, fullPath=True) or [result])[0]
            try:
                tr = cmds.rename(tr, name)
            except Exception:
                pass
            cmds.xform(tr, worldSpace=True, translation=light["translation"],
                       rotation=light["rotation"], scale=light["scale"])
            settings = {
                "normalize": False, "unitsType": 0, "areaShape": 0, "areaSamples": 16,
                "areaSpread": 1.0, "areaVisibleInRender": False, "colorMode": 0,
                "temperature": 6500.0, "decayType": 0, "on": True, "visibleInReflections": False,
                "visibleInRefractions": False, "areaBidirectional": False,
                "enableLegacyNonAreaLightIntensity": False,
                "intensity": params["intensity"], "exposure": params["exposure"],
            }
            for attr, value in settings.items():
                mb.set_optional(cmds, shape, attr, value)
            for attr in ("normalize", "intensity", "exposure"):
                mb.set_required(cmds, shape, attr, settings[attr])
            readback = mb.readback(cmds, shape, ["intensity", "exposure", "normalize",
                                                  "lightIntensity", "areaShape", "areaSamples"])
            target_shape = shape
            target_tr = tr
        else:
            tr = cmds.createNode("transform", name=name)
            shape = cmds.createNode("VRayLightRectShape", parent=tr, name=name + "Shape")
            cmds.xform(tr, worldSpace=True, translation=light["translation"],
                       rotation=light["rotation"], scale=light["scale"])
            settings = {
                "units": 0, "shapeType": 0, "colorMode": 0, "uSize": 1.0, "vSize": 1.0,
                "invisible": True, "decayRate": 2.0, "noDecay": False, "useRectTex": False,
                "enabled": True, "shadows": True, "affectDiffuse": True,
                "color": (1.0, 1.0, 1.0), "temperature": 6500.0,
                "intensityMult": params["intensity"],
            }
            for attr, value in settings.items():
                mb.set_optional(cmds, shape, attr, value)
            for attr in ("units", "uSize", "vSize", "intensityMult"):
                mb.set_required(cmds, shape, attr, settings[attr])
            readback = mb.readback(cmds, shape, ["intensityMult", "uSize", "vSize", "units", "color"])
            target_shape = shape
            target_tr = tr
        rec["target_requested"] = params
        rec["target_readback"] = readback
        rec["target_shape"] = target_shape
        rec["target_transform"] = target_tr
        rec["target_world"] = {
            "translation": list(cmds.xform(target_tr, query=True, worldSpace=True, translation=True)),
            "rotation": list(cmds.xform(target_tr, query=True, worldSpace=True, rotation=True)),
            "scale": list(cmds.xform(target_tr, query=True, worldSpace=True, scale=True)),
        }
        records.append(rec)
    return records


def main():
    args = parse_args()
    renderer = args.renderer
    out_scene = os.path.abspath(args.out_scene)
    report_out = os.path.abspath(args.report_out)
    os.makedirs(os.path.dirname(out_scene), exist_ok=True)
    os.makedirs(os.path.dirname(report_out), exist_ok=True)
    report = {"schema": "maya_light_lab_lookdev_build_v1", "renderer": renderer,
              "source_scene": args.source_scene, "out_scene": out_scene,
              "exposure_shift": EXPOSURE_SHIFT, "resolution": [WIDTH, HEIGHT],
              "status": "starting"}
    maya = None
    try:
        import maya.standalone
        maya = maya.standalone
        maya.initialize(name="python")
        import maya.cmds as cmds
        plugin_name = mb.load_renderer_plugin(cmds, renderer)
        report["environment"] = mb.collect_environment(cmds, sys, renderer, plugin_name)
        if not os.path.isfile(args.source_scene):
            raise RuntimeError("source scene missing: %s" % args.source_scene)
        cmds.file(args.source_scene, open=True, force=True, executeScriptNodes=False)
        mb.configure_color_management(cmds)
        # Remember renderable camera before any edits.
        cameras = cmds.ls(type="camera") or []
        renderable = [c for c in cameras if cmds.getAttr(c + ".renderable")]
        if not renderable:
            raise RuntimeError("no renderable camera in source scene")
        cam_shape = renderable[0]
        cam_short = cmds.ls(cam_shape, long=False)[0]
        for c in cameras:
            cmds.setAttr(c + ".renderable", c == cam_shape)
        mb.set_optional(cmds, cam_shape, "depthOfField", False)
        report["camera"] = {"shape": cam_short, "full_shape": cam_shape}
        # Remove dome light and its missing HDR texture chain so only the
        # three area lights contribute and no renderer tries to load the
        # unavailable dome HDR.
        removed_nodes = []
        for name in ("domeLight", "image_domeLight", "layer_fill", "layer_key",
                     "layer_rim", "file_lgt_fill", "file_lgt_key", "file_lgt_rim"):
            for node in (cmds.ls(name, long=True) or []):
                if cmds.objExists(node):
                    try:
                        cmds.delete(node)
                        removed_nodes.append(node)
                    except Exception:
                        pass
        report["removed_dome_and_texture_nodes"] = removed_nodes
        report["remaining_file_nodes"] = list(cmds.ls(type="file") or [])
        report["gray_material"] = create_gray_material_and_assign(cmds, renderer)
        lights = collect_area_lights(cmds)
        report["lights_source"] = lights
        report["lights_converted"] = convert_lights(cmds, renderer, lights)
        # Renderer settings (raw linear EXR, direct light only, no denoise/tonemap).
        report["resolution_readback"] = mb.configure_resolution(cmds, WIDTH, HEIGHT)
        if renderer == "arnold":
            report["renderer_settings"] = mb.configure_arnold(cmds, WIDTH, HEIGHT, 1)
        elif renderer == "redshift":
            report["renderer_settings"] = mb.configure_redshift(cmds, WIDTH, HEIGHT, 1)
        else:
            report["renderer_settings"] = mb.configure_vray(cmds, WIDTH, HEIGHT, 1)
        mb.configure_common_globals(cmds, renderer, 1)
        cmds.currentTime(1, edit=True)
        cmds.file(rename=out_scene)
        # Keep binary format: the supplied scene contains preserved unknown
        # node types, so Maya refuses changing the format to mayaAscii.
        cmds.file(save=True, type="mayaBinary", force=True)
        if not os.path.isfile(out_scene):
            raise RuntimeError("derived scene was not written: %s" % out_scene)
        report["scene_bytes"] = os.path.getsize(out_scene)
        report["status"] = "ok"
        with open(report_out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=True)
            handle.write("\n")
        print("LOOKDEV_BUILD_OK %s %s" % (renderer, out_scene), flush=True)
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
