"""Offline registry, config-driven pipeline and virtual-renderer extension tests."""

from __future__ import annotations

import contextlib
import copy
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
for path in (ROOT, SCRIPTS):
    if path not in sys.path:
        sys.path.insert(0, path)

from light_lab import analysis, cases, dispatch, experiments, maya_build, registry  # noqa: E402
from light_lab import dome_build, model  # noqa: E402


VIRTUAL_ADAPTER = '''"""Temporary virtual-renderer Maya adapter used by offline tests."""
from light_lab import maya_util as mu


def create_light(cmds, renderer_cfg, kind):
    return mu.create_light_node(cmds, renderer_cfg, kind)


def configure_light(cmds, renderer_cfg, kind, transform, shape, options=None, color=None):
    return mu.configure_light_node(
        cmds, renderer_cfg, kind, transform, shape, options=options, color=color)


def create_receiver_material(cmds, renderer_cfg, receiver, albedo=0.5, name="receiver_mat"):
    return mu.create_receiver_material_node(
        cmds, renderer_cfg, receiver, albedo=albedo, name=name)


def wire_dome_hdri(cmds, renderer_cfg, transform, shape, hdr_path, color_space, options=None):
    mu.set_optional_attr_value(cmds, shape, "hdrPath", hdr_path)
    mu.set_optional_attr_value(cmds, shape, "hdrColorSpace", color_space)
    return "domeHdrFile", "domePlace"


def configure_renderer(cmds, renderer_cfg, width, height, frame_count):
    return {
        "kind": renderer_cfg["renderer_settings"]["kind"],
        "width": width,
        "height": height,
        "frame_count": frame_count,
        "options_node": renderer_cfg["renderer_settings"].get("options_node"),
    }
'''


class FakeCmds:
    """Small stateful Maya command fake sufficient for offline builder tests."""

    def __init__(self):
        self.nodes = {}
        self.current_time = 1
        self.connections = []

    def _register(self, name, node_type, parent=None):
        base = name
        index = 2
        while name in self.nodes:
            name = "%s%d" % (base, index)
            index += 1
        self.nodes[name] = {
            "type": node_type,
            "parent": parent,
            "children": [],
            "attrs": {},
            "keyframes": {},
        }
        if parent and parent in self.nodes:
            self.nodes[parent]["children"].append(name)
        return name

    def createNode(self, node_type, name=None, parent=None, shared=False):
        return self._register(name or node_type, node_type, parent)

    def shadingNode(self, node_type, asLight=False, asShader=False, name=None):
        return self._register(name or node_type, node_type, None)

    def rename(self, node, new_name):
        if node not in self.nodes:
            return new_name
        data = self.nodes.pop(node)
        actual = new_name
        index = 2
        while actual in self.nodes:
            actual = "%s%d" % (new_name, index)
            index += 1
        self.nodes[actual] = data
        parent = data.get("parent")
        if parent and parent in self.nodes:
            children = self.nodes[parent]["children"]
            if node in children:
                children[children.index(node)] = actual
        return actual

    def nodeType(self, node):
        return self.nodes[node]["type"] if node in self.nodes else ""

    def listRelatives(self, node, shapes=False, parent=False, fullPath=False):
        if node not in self.nodes:
            return None
        if parent:
            p = self.nodes[node].get("parent")
            return [p] if p else None
        if shapes:
            children = list(self.nodes[node]["children"])
            if children:
                return children
            node_type = self.nodes[node]["type"]
            if "Light" in node_type or "Shape" in node_type:
                return [node]
            return None
        children = self.nodes[node]["children"]
        return children or None

    def ls(self, type=None, long=True):
        if type:
            return [name for name, node in self.nodes.items() if node["type"] == type]
        return list(self.nodes.keys())

    def objExists(self, item):
        if item in self.nodes:
            return True
        if "." in item:
            node, _attr = item.rsplit(".", 1)
            node = node.split("[")[0]
            return node in self.nodes
        return False

    def getAttr(self, plug):
        if plug.endswith(".rotate"):
            return [0.0, 0.0, 0.0]
        node, attr = plug.rsplit(".", 1)
        node_data = self.nodes[node]
        keyframes = node_data["keyframes"].get(attr)
        if keyframes:
            if self.current_time in keyframes:
                return keyframes[self.current_time]
            last_time = sorted(keyframes)[-1]
            return keyframes[last_time]
        if attr in node_data["attrs"]:
            return node_data["attrs"][attr]
        return 0.0

    def setAttr(self, plug, *values, type=None):
        node, attr = plug.rsplit(".", 1)
        if node not in self.nodes:
            node = self._register(node, "transform", None)
        if len(values) == 1:
            self.nodes[node]["attrs"][attr] = values[0]
        else:
            self.nodes[node]["attrs"][attr] = list(values)

    def setKeyframe(self, node, attribute=None, time=None, value=None, edit=False):
        if node not in self.nodes:
            node = self._register(node, "transform", None)
        self.nodes[node]["keyframes"].setdefault(attribute, {})[time] = value
        self.nodes[node]["attrs"][attribute] = value

    def currentTime(self, time=None, edit=False):
        if time is not None:
            self.current_time = time
        return self.current_time

    def xform(self, node, worldSpace=False, translation=None, rotation=None,
              scale=None, query=False):
        if query:
            if translation:
                return list(self.nodes[node]["attrs"].get("translation", [0.0, 1.0, 2.0]))
            if rotation:
                value = self.nodes[node]["attrs"].get("rotation", [0.0, 0.0, 0.0])
                return list(value) if isinstance(value, (list, tuple)) else [0.0, 0.0, 0.0]
            if scale:
                return list(self.nodes[node]["attrs"].get("scale", [1.0, 1.0, 1.0]))
        if translation is not None:
            self.nodes[node]["attrs"]["translation"] = list(translation)
        if rotation is not None:
            self.nodes[node]["attrs"]["rotation"] = rotation
        if scale is not None:
            self.nodes[node]["attrs"]["scale"] = list(scale) if isinstance(scale, (list, tuple)) else scale
        return None

    def spaceLocator(self):
        return [self._register("locator1", "transform", None)]

    def aimConstraint(self, *args, **kwargs):
        return ["aimConstraint1"]

    def delete(self, node):
        if node in self.nodes:
            data = self.nodes.pop(node)
            parent = data.get("parent")
            if parent and parent in self.nodes:
                children = self.nodes[parent]["children"]
                if node in children:
                    children.remove(node)
            for child in data.get("children", []):
                self.nodes.pop(child, None)

    def polyPlane(self, name="receiver", width=4.0, height=4.0, axis=(0, 0, 1),
                  sx=1, sy=1, ch=False):
        transform = self._register(name, "transform", None)
        self._register(name + "Shape", "mesh", transform)
        self.nodes[transform]["attrs"]["polyPlane"] = {
            "width": width, "height": height, "axis": axis, "sx": sx, "sy": sy,
        }
        return [transform]

    def camera(self, name="camera"):
        transform = self._register("camTransform", "transform", None)
        shape = self._register("camShape", "camera", transform)
        return transform, shape

    def sets(self, *args, **kwargs):
        if kwargs.get("edit"):
            return None
        name = kwargs.get("name") or "shadingEngine1"
        return self._register(name, "shadingEngine", None)

    def connectAttr(self, source, destination, force=False):
        self.connections.append((source, destination))

    def disconnectAttr(self, source, destination):
        self.connections.append(("disconnect", source, destination))

    def listConnections(self, plug, source=True, destination=False, plugs=True, connections=False):
        if connections:
            return []
        return []

    def listAttr(self, node):
        if node not in self.nodes:
            return []
        return list(self.nodes[node]["attrs"].keys())

    def attributeQuery(self, attr, node=None, listEnum=False, niceName=False):
        if listEnum:
            return []
        if niceName:
            return attr
        return None


def _write_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)


def _virtual_manifest():
    return {
        "schema": "maya_light_lab_renderers_v1",
        "renderers": {
            "virtual_area": "renderers/virtual_area.json",
            "virtual_dome": "renderers/virtual_dome.json",
        },
        "tokens": {
            "virtual_area": {"renderer": "virtual_area", "mode": "default"},
        },
        "scene_profiles": {
            "lab": {
                "receiver_size": 4.0,
                "camera_position": [0.0, 0.0, 6.0],
                "orthographic_width": 1.6,
                "light_position": [-2.0, 2.0, 3.0],
                "near_clip": 0.1,
                "far_clip": 100.0,
            }
        },
        "area_experiment": {
            "real_size_shapes": [
                {"label": "sq2", "width_cm": 2.0, "height_cm": 2.0},
            ],
        },
        "dome_experiment": {
            "default_hdr_color_space": "Linear Rec.709 (sRGB)",
            "materials": [
                {"name": "white", "color": [1.0, 1.0, 1.0]},
                {"name": "color", "color": [0.8, 0.35, 0.15]},
            ],
            "orientation_yaws": [0.0, 30.0],
            "orientation_camera": {
                "focal_length": 8.0,
                "position": [0.0, 0.0, 0.0],
                "rotation": [0.0, 0.0, 0.0],
                "near_clip": 0.1,
                "far_clip": 100000.0,
            },
        },
    }


def _virtual_area_config():
    return {
        "schema": "maya_light_lab_renderer_v1",
        "id": "virtual_area",
        "display_name": "Virtual Area",
        "adapter": "virtual_adapter",
        "plugin": {
            "name": "virtual_plugin",
            "render_command": "virtualrender",
            "render_one_frame_per_process": True,
        },
        "capabilities": {
            "lights": ["area"],
            "experiment": ["area"],
            "analysis": ["area"],
            "conversion": ["area"],
        },
        "calibration": {
            "format": "scales_v1",
            "file": "data/calibration_virtual.json",
        },
        "default_mode": "default",
        "modes": {
            "default": {
                "options": {"normalize": True},
                "area_behavior": {"type": "scaled", "area_power": 1, "area_sensitive": True},
                "capabilities": {"experiment": True, "conversion": True},
                "calibration_key": "default",
            },
            "normalized": {
                "options": {"normalize": False},
                "area_behavior": {"type": "normalized", "area_power": 0, "area_sensitive": False},
                "capabilities": {"experiment": True, "conversion": False},
            },
        },
        "lights": {
            "area": {
                "node_type": "VirtualAreaLight",
                "creation": "transform_node",
                "transform_name": "areaLight",
                "shape_name": "areaLightShape",
                "attributes": {
                    "intensity": "gainAttr",
                    "exposure": "expAttr",
                    "normalize": "normalize",
                    "color": "color",
                },
                "intensity_model": {
                    "type": "intensity_exposure",
                    "intensity_attr": "gainAttr",
                    "exposure_attr": "expAttr",
                    "exposure_base": 2.0,
                    "supports_split": True,
                },
                "configure": {
                    "static": {
                        "color": [1.0, 1.0, 1.0],
                        "gainAttr": 1.0,
                        "expAttr": 0.0,
                    },
                    "option_attrs": {"normalize": ["normalize"]},
                    "required_static": {},
                    "required_option_attrs": ["normalize"],
                    "readback_attrs": ["normalize", "gainAttr", "expAttr", "color"],
                },
                "fresh_readback_attrs": ["gainAttr", "expAttr", "normalize", "color"],
                "enum_attrs": [],
                "alias_attrs": [],
                "keyframe_readback_scale": True,
            },
        },
        "receiver_material": {
            "creation": "create_node",
            "node_type": "VirtualShader",
            "out_attr": "outColor",
            "params": {"color": ["albedo", "albedo", "albedo"]},
            "optional_params": {},
        },
        "renderer_settings": {
            "kind": "virtual_area",
            "options_node": "virtualAreaOptions",
        },
        "experiment": {
            "area": {
                "pilot": {
                    "id_pattern": "vpilot_{renderer}_{index:02d}",
                    "points": [{"intensity": 2.0, "exposure": 0.0}],
                },
                "calibration": {
                    "id_pattern": "vcal_{renderer}_i{intensity:03.0f}_e{exposure:+03.0f}",
                    "points": [
                        {"intensity": 4.0, "exposure": 0.0},
                        {"intensity": 4.0, "exposure": 1.0},
                    ],
                },
                "size_probes": {
                    "id_pattern": "vsize_{renderer}_s{light_scale:.2f}",
                    "points": [
                        {"intensity": 4.0, "exposure": 0.0, "light_scale": 0.5},
                    ],
                },
                "real_size": {
                    "params": {"intensity": 3.0, "exposure": 1.0},
                },
            },
        },
    }


def _virtual_dome_config():
    return {
        "schema": "maya_light_lab_renderer_v1",
        "id": "virtual_dome",
        "display_name": "Virtual Dome",
        "adapter": "virtual_adapter",
        "plugin": {
            "name": "virtual_dome_plugin",
            "render_command": "virtualdome",
            "render_one_frame_per_process": False,
        },
        "capabilities": {
            "lights": ["dome"],
            "experiment": ["dome"],
            "analysis": ["dome"],
            "conversion": [],
        },
        "default_mode": "default",
        "modes": {
            "default": {
                "options": {},
                "area_behavior": {"type": "unknown", "area_power": None, "area_sensitive": None},
                "capabilities": {"experiment": True, "conversion": False},
            },
        },
        "lights": {
            "dome": {
                "node_type": "VirtualDomeLight",
                "creation": "transform_node",
                "transform_name": "domeLight",
                "shape_name": "domeShape",
                "attributes": {
                    "color": "color",
                    "intensity": "power",
                    "exposure": "ev",
                    "normalize": "normalize",
                },
                "color_channels": ["colorR", "colorG", "colorB"],
                "intensity_model": {
                    "type": "intensity_exposure",
                    "intensity_attr": "power",
                    "exposure_attr": "ev",
                    "exposure_base": 2.0,
                    "supports_split": False,
                },
                "configure": {
                    "static": {
                        "color": [1.0, 1.0, 1.0],
                        "normalize": True,
                    },
                    "required_static": {},
                    "readback_attrs": [],
                },
                "yaw_baseline_degrees": 45.0,
                "readback_attrs": ["power", "ev", "normalize", "color"],
                "orientation_readback_attrs": ["power", "ev"],
                "connection_attrs": ["color"],
            },
        },
        "receiver_material": {
            "creation": "create_node",
            "node_type": "VirtualDomeShader",
            "out_attr": "outColor",
            "params": {"color": ["albedo", "albedo", "albedo"]},
            "optional_params": {},
        },
        "renderer_settings": {
            "kind": "virtual_dome",
            "options_node": "virtualDomeOptions",
        },
        "experiment": {
            "dome": {
                "id_pattern": "vdome_{material}_{renderer}_{label}_i{intensity:g}_e{exposure:g}",
                "orientation_id_pattern": "vdori_{renderer}_yaw{yaw:g}",
                "modes": [{"normalize": True, "label": "on"}],
                "points": [{"intensity": 1.0, "exposure": 1.0}],
            },
        },
    }


class RegistryCompatibilityTests(unittest.TestCase):
    def test_default_registry_matches_legacy_interfaces(self):
        self.assertEqual(registry.renderer_ids()[:3], ("arnold", "redshift", "vray"))
        self.assertEqual(registry.renderer_ids()[3:], ("renderman",))
        self.assertEqual(registry.token_names()[:4],
                         ("arnold", "redshift", "vray", "redshift_normalized"))
        self.assertEqual(registry.token_names()[4:], ("renderman", "renderman_normalized"))
        self.assertEqual(model.RENDERERS, registry.renderer_ids())
        self.assertEqual(model.RENDERER_TOKENS, registry.token_names())
        self.assertEqual(model.TWO_PARAM_TOKENS,
                         ("arnold", "redshift", "redshift_normalized",
                          "renderman", "renderman_normalized"))
        for renderer in ("arnold", "redshift", "vray"):
            self.assertTrue(registry.supports_light(renderer, "area"))
            self.assertTrue(registry.supports_light(renderer, "dome"))
            self.assertEqual(registry.render_command(renderer), renderer)
        self.assertEqual(registry.area_behavior("arnold", "normalized")["area_power"], 0)
        self.assertEqual(registry.area_behavior("arnold", "unnormalized")["area_power"], 1)
        self.assertEqual(registry.area_behavior("vray", "units_2")["area_power"], 1)
        status = registry.calibration_status("redshift")
        self.assertTrue(status["calibrated"])
        self.assertEqual(status["factor"], 4.000374316520818)
        self.assertEqual(status["area_power"], 1)
        variant = registry.calibration_status("redshift_normalized")
        self.assertTrue(variant["calibrated"])
        self.assertEqual(variant["factor"], 1.000093578058513)
        self.assertEqual(variant["area_power"], 0)

    def test_generic_case_generators_reproduce_checked_in_cases(self):
        legacy = ("arnold", "redshift", "vray")
        with open(os.path.join(ROOT, "data", "calibration_cases.json"), encoding="utf-8") as handle:
            expected_cal = json.load(handle)
        legacy_cal = cases.calibration_cases(renderers=legacy)
        self.assertEqual(expected_cal[:len(legacy_cal)], legacy_cal)
        self.assertEqual(expected_cal[len(legacy_cal):],
                         cases.calibration_cases(renderers=("renderman",)))
        self.assertEqual(cases.calibration_cases(), legacy_cal)
        with open(os.path.join(ROOT, "data", "dome_illumination_cases.json"), encoding="utf-8") as handle:
            expected_illum = json.load(handle)
        legacy_illum = experiments.dome_illumination_cases(renderers=legacy)
        self.assertEqual(expected_illum[:len(legacy_illum)], legacy_illum)
        with open(os.path.join(ROOT, "data", "dome_orientation_cases.json"), encoding="utf-8") as handle:
            expected_orientation = json.load(handle)
        legacy_orientation = experiments.dome_orientation_cases(renderers=legacy)
        self.assertEqual(expected_orientation[:len(legacy_orientation)], legacy_orientation)
        # RenderMan is opt-in for default selection but remains explicit-selectable.
        self.assertEqual(legacy_illum, experiments.dome_illumination_cases())
        self.assertEqual(legacy_orientation, experiments.dome_orientation_cases())
        self.assertEqual(expected_illum[len(legacy_illum):],
                         experiments.dome_illumination_cases(renderers=("renderman",)))
        self.assertEqual(expected_orientation[len(legacy_orientation):],
                         experiments.dome_orientation_cases(renderers=("renderman",)))
        self.assertEqual(len(cases.calibration_redshift_normalized_cases()), 11)
        self.assertEqual(len(cases.real_size_cases(renderers=legacy)), 24)
        self.assertEqual(len(cases.real_size_cases(renderers=("renderman",))), 8)
        self.assertEqual(len(cases.real_size_cases()), 24)
        self.assertEqual(len(cases.calibration_cases(renderers=("renderman",))), 11)

    def test_render_dispatch_plans_follow_plugin_config(self):
        redshift_plan = dispatch.plan_render(
            "Render.exe", "redshift", "scene.ma", "camShape",
            "renders/redshift", 2, "logs")
        self.assertEqual(redshift_plan["mode"], "per_frame")
        self.assertEqual(redshift_plan["render_command"], "redshift")
        self.assertEqual(len(redshift_plan["frames"]), 2)
        self.assertEqual(redshift_plan["frames"][0]["command"][2], "redshift")
        self.assertIn("-s", redshift_plan["frames"][1]["command"])
        arnold_plan = dispatch.plan_render(
            "Render.exe", "arnold", "scene.ma", "camShape",
            "renders/arnold", 2, "logs")
        self.assertEqual(arnold_plan["mode"], "batch")
        self.assertEqual(arnold_plan["render_command"], "arnold")
        self.assertEqual(arnold_plan["frames"], [])

    def test_build_scene_command_is_renderer_generic(self):
        command = dispatch.build_scene_command(
            "mayapy", "build.py", "vray", "cases.json", "scene.ma", "report.json",
            128, 64, extra_args=["--scene-profile", "lab"])
        self.assertEqual(command[:4], ["mayapy", "-B", "build.py", "--renderer"])
        self.assertIn("vray", command)
        self.assertEqual(command[-2:], ["--scene-profile", "lab"])


class VirtualRendererFixture(unittest.TestCase):
    def setUp(self):
        self._old_env = os.environ.get(registry.ENV_VAR)
        self._old_path = list(sys.path)
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-virtual-")
        self.root = self._temp.name
        config_dir = os.path.join(self.root, "config")
        _write_json(os.path.join(config_dir, "renderers.json"), _virtual_manifest())
        _write_json(os.path.join(config_dir, "renderers", "virtual_area.json"), _virtual_area_config())
        _write_json(os.path.join(config_dir, "renderers", "virtual_dome.json"), _virtual_dome_config())
        with open(os.path.join(self.root, "virtual_adapter.py"), "w", encoding="utf-8") as handle:
            handle.write(VIRTUAL_ADAPTER)
        sys.path.insert(0, self.root)
        os.environ[registry.ENV_VAR] = os.path.join(config_dir, "renderers.json")
        registry.clear_cache()
        sys.modules.pop("virtual_adapter", None)

    def tearDown(self):
        registry.clear_cache()
        sys.modules.pop("virtual_adapter", None)
        sys.path[:] = self._old_path
        if self._old_env is None:
            os.environ.pop(registry.ENV_VAR, None)
        else:
            os.environ[registry.ENV_VAR] = self._old_env
        self._temp.cleanup()


class VirtualRendererExtensionTests(VirtualRendererFixture):
    def test_registry_queries_separate_renderers_lights_and_modes(self):
        self.assertEqual(registry.renderer_ids(), ("virtual_area", "virtual_dome"))
        self.assertEqual(registry.renderer_ids(kind="area"), ("virtual_area",))
        self.assertEqual(registry.renderer_ids(kind="dome"), ("virtual_dome",))
        self.assertEqual(registry.token_names(), ("virtual_area",))
        self.assertEqual(registry.mode_names("virtual_area"), ("default", "normalized"))
        self.assertTrue(registry.supports_light("virtual_area", "area"))
        self.assertFalse(registry.supports_light("virtual_area", "dome"))
        self.assertTrue(registry.supports_light("virtual_dome", "dome"))
        self.assertFalse(registry.supports_light("virtual_dome", "area"))
        self.assertTrue(registry.supports("virtual_area", "experiment", "area"))
        self.assertFalse(registry.supports("virtual_dome", "conversion", "area"))
        self.assertEqual(registry.plugin_name("virtual_area"), "virtual_plugin")
        self.assertEqual(registry.render_command("virtual_area"), "virtualrender")
        self.assertTrue(registry.render_one_frame_per_process("virtual_area"))
        self.assertFalse(registry.render_one_frame_per_process("virtual_dome"))
        self.assertEqual(registry.yaw_baseline("virtual_dome"), 45.0)
        self.assertEqual(registry.scene_profile("lab")["receiver_size"], 4.0)
        adapter = registry.adapter("virtual_area")
        self.assertTrue(callable(adapter.create_light))

    def test_config_driven_area_and_dome_case_generation(self):
        pilot = experiments.area_pilot_cases()
        self.assertEqual([case["id"] for case in pilot], ["vpilot_virtual_area_01"])
        self.assertEqual(pilot[0]["intensity"], 2.0)
        calibration = experiments.area_calibration_cases()
        self.assertEqual(
            [case["id"] for case in calibration],
            [
                "vcal_virtual_area_i004_e+00",
                "vcal_virtual_area_i004_e+01",
                "vsize_virtual_area_s0.50",
            ],
        )
        self.assertEqual(calibration[2]["role"], "size_probe")
        self.assertEqual(calibration[2]["light_scale"], 0.5)
        real = experiments.area_real_size_cases()
        self.assertEqual(len(real), 1)
        self.assertEqual(real[0]["id"], "real_virtual_area_sq2")
        self.assertEqual(real[0]["intensity"], 3.0)
        self.assertEqual(real[0]["exposure"], 1.0)
        self.assertEqual(real[0]["light_area_cm2"], 4.0)
        # The area-only renderer is rejected by dome generation.
        with self.assertRaises(ValueError):
            experiments.dome_illumination_cases(["virtual_area"])
        with self.assertRaises(ValueError):
            experiments.dome_orientation_cases(["virtual_area"])
        illum = experiments.dome_illumination_cases()
        self.assertEqual(len(illum), 2)
        self.assertEqual(
            [case["id"] for case in illum],
            [
                "vdome_white_virtual_dome_on_i1_e1",
                "vdome_color_virtual_dome_on_i1_e1",
            ],
        )
        self.assertTrue(illum[0]["normalize"])
        orientation = experiments.dome_orientation_cases()
        self.assertEqual(
            [case["id"] for case in orientation],
            ["vdori_virtual_dome_yaw0", "vdori_virtual_dome_yaw30"],
        )
        # Generic run phase helpers and the dome case script accept the virtual renderer.
        self.assertEqual(
            [case["renderer"] for case in cases.cases_for_phase("pilot")], ["virtual_area"])
        import generate_dome_cases
        out_dir = os.path.join(self.root, "cases_out")
        with contextlib.redirect_stdout(io.StringIO()):
            status = generate_dome_cases.main(["--out-dir", out_dir, "--renderers", "virtual_dome"])
        self.assertEqual(status, 0)
        with open(os.path.join(out_dir, "dome_illumination_cases.json"), encoding="utf-8") as handle:
            written = json.load(handle)
        self.assertEqual(written, illum)

    def test_uncalibrated_renderer_can_experiment_but_not_convert(self):
        self.assertEqual(model.native_effective("virtual_area", 2.0, 1.0), 4.0)
        self.assertEqual(model.split_effective("virtual_area", 8.0, mode="exposure"),
                         {"intensity": 1.0, "exposure": 3.0})
        status = registry.calibration_status("virtual_area")
        self.assertFalse(status["calibrated"])
        self.assertIn("not found", status["reason"])
        with self.assertRaises(ValueError) as caught:
            model.to_arnold_equivalent("virtual_area", 1.0, 0.0, area_cm2=1.0)
        self.assertIn("not calibrated", str(caught.exception))
        with self.assertRaises(ValueError):
            model.convert("virtual_area", 1.0, 0.0, "virtual_area", area_cm2=1.0)
        from light_lab import __main__ as cli
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["renderers", "--json"]), 0)
        with self.assertRaises(ValueError):
            cli.main(["effective", "--renderer", "virtual_area", "--intensity", "1"])
        # Adding measured data (not config) enables conversion without code changes.
        _write_json(os.path.join(self.root, "data", "calibration_virtual.json"), {
            "schema": "maya_light_lab_calibration_scales_v1",
            "scales": {"default": {"arnold_per_effective": 3.5}},
        })
        status = registry.calibration_status("virtual_area")
        self.assertTrue(status["calibrated"])
        self.assertEqual(status["factor"], 3.5)
        self.assertEqual(status["area_power"], 1)
        self.assertAlmostEqual(model.arnold_scale_for("virtual_area", area_cm2=4.0), 14.0)
        self.assertAlmostEqual(
            model.to_arnold_equivalent("virtual_area", 2.0, 1.0, area_cm2=4.0), 56.0)
        params = model.params_for_arnold_equivalent(
            "virtual_area", 56.0, mode="intensity", area_cm2=4.0)
        self.assertAlmostEqual(params["intensity"], 4.0)
        self.assertEqual(params["exposure"], 0.0)
        converted = model.convert(
            "virtual_area", 2.0, 1.0, "virtual_area", mode="fixed_exposure",
            fixed=2.0, area_cm2=4.0)
        self.assertAlmostEqual(converted["exposure"], 2.0)
        self.assertAlmostEqual(converted["intensity"], 1.0)
        # The non-convertible mode stays refused even with data present.
        normalized = registry.calibration_status("virtual_area", "normalized")
        self.assertFalse(normalized["calibrated"])
        self.assertIn("conversion capability", normalized["reason"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["effective", "--renderer", "virtual_area",
                                       "--intensity", "2", "--exposure", "1",
                                       "--area-cm2", "4", "--json"]), 0)
        for script_name, expected in (
            ("run_experiment.py", ("virtual_area",)),
            ("run_dome_experiment.py", ("virtual_dome",)),
        ):
            spec = importlib.util.spec_from_file_location(
                "virtual_" + script_name.replace(".py", ""),
                os.path.join(SCRIPTS, script_name))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertEqual(module.RENDERERS, expected)

    def _load_script(self, script_name):
        spec = importlib.util.spec_from_file_location(
            "virtual_cli_%s_%d" % (script_name.replace(".py", ""), id(self)),
            os.path.join(SCRIPTS, script_name))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _protected_run_dir(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, ".light_lab_run"), "w", encoding="utf-8") as handle:
            handle.write("maya light-intensity-lab run dir\n")
        sentinel = os.path.join(path, "keep.txt")
        with open(sentinel, "w", encoding="utf-8") as handle:
            handle.write("do not delete\n")
        return path, sentinel

    def test_cli_area_renderer_defaults_and_explicit_rejection(self):
        run_exp = self._load_script("run_experiment.py")
        self.assertEqual(run_exp.RENDERERS, ("virtual_area",))
        self.assertEqual(run_exp.default_area_renderers(), ("virtual_area",))
        parser = run_exp.build_parser()
        default_args = parser.parse_args(["--phase", "pilot"])
        self.assertEqual(default_args.renderers, "virtual_area")
        self.assertEqual(
            run_exp.resolve_area_renderers(parser, default_args.renderers),
            ["virtual_area"])
        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as caught:
                run_exp.resolve_area_renderers(parser, "virtual_dome")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("does not support Area experiments", err.getvalue())
        # Explicit unsupported renderer is rejected before overwrite handling.
        protected, sentinel = self._protected_run_dir("protected_area_cli")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as caught:
                run_exp.main([
                    "--phase", "pilot", "--renderers", "virtual_dome",
                    "--out-dir", protected, "--overwrite",
                ])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("does not support Area experiments", err.getvalue())
        self.assertTrue(os.path.isfile(sentinel))
        self.assertTrue(os.path.isfile(os.path.join(protected, ".light_lab_run")))
        # The real script CLI rejects the same unsupported explicit renderer offline.
        protected_sub, sentinel_sub = self._protected_run_dir("protected_area_subprocess")
        completed = subprocess.run(
            [
                sys.executable, os.path.join(SCRIPTS, "run_experiment.py"),
                "--phase", "pilot", "--renderers", "virtual_dome",
                "--out-dir", protected_sub, "--overwrite",
            ],
            cwd=ROOT, env=os.environ.copy(), capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("does not support Area experiments", completed.stderr)
        self.assertTrue(os.path.isfile(sentinel_sub))
        self.assertTrue(os.path.isfile(os.path.join(protected_sub, ".light_lab_run")))
        # Explicitly allowed Area renderer passes validation and reaches the tool check.
        allowed_dir = os.path.join(self.root, "allowed_area_cli")
        with self.assertRaises(SystemExit) as caught:
            run_exp.main([
                "--phase", "pilot", "--renderers", "virtual_area",
                "--out-dir", allowed_dir, "--overwrite",
                "--mayapy", os.path.join(self.root, "missing_mayapy"),
            ])
        self.assertIn("mayapy missing", str(caught.exception))
        # Area scene builder and explicit capability checks use the same filter.
        base_args = ["--cases", "cases.json", "--scene-out", "scene.ma",
                     "--report-out", "report.json"]
        parsed = maya_build.parse_args(["--renderer", "virtual_area"] + base_args)
        self.assertEqual(parsed.renderer, "virtual_area")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as caught:
                maya_build.parse_args(["--renderer", "virtual_dome"] + base_args)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("invalid choice", err.getvalue())
        with self.assertRaises(ValueError):
            experiments.area_calibration_cases(["virtual_dome"])
        # Symmetric Dome entries reject the area-only renderer before any output.
        dome_exp = self._load_script("run_dome_experiment.py")
        self.assertEqual(dome_exp.RENDERERS, ("virtual_dome",))
        self.assertEqual(dome_exp.default_dome_renderers(), ("virtual_dome",))
        protected_dome, sentinel_dome = self._protected_run_dir("protected_dome_cli")
        completed = subprocess.run(
            [
                sys.executable, os.path.join(SCRIPTS, "run_dome_experiment.py"),
                "--cases", os.path.join(self.root, "unused.json"),
                "--renderers", "virtual_area",
                "--out-dir", protected_dome, "--overwrite",
            ],
            cwd=ROOT, env=os.environ.copy(), capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("does not support Dome experiments", completed.stderr)
        self.assertTrue(os.path.isfile(sentinel_dome))
        dome_parsed = dome_build.parse_args([
            "--renderer", "virtual_dome", "--cases", "cases.json",
            "--scene-kind", "illumination", "--scene-out", "scene.ma",
            "--report-out", "report.json",
        ])
        self.assertEqual(dome_parsed.renderer, "virtual_dome")
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                dome_build.parse_args([
                    "--renderer", "virtual_area", "--cases", "cases.json",
                    "--scene-kind", "illumination", "--scene-out", "scene.ma",
                    "--report-out", "report.json",
                ])
        bad_cases_dir = os.path.join(self.root, "bad_dome_cases")
        generate_dome = self._load_script("generate_dome_cases.py")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as caught:
                generate_dome.main([
                    "--out-dir", bad_cases_dir, "--renderers", "virtual_area"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("does not support Dome experiments", err.getvalue())
        self.assertFalse(os.path.exists(bad_cases_dir))

    def test_generic_analysis_works_for_virtual_renderer(self):
        records = []
        for intensity, exposure in ((1.0, 0.0), (2.0, 0.0), (4.0, 1.0), (1.0, 1.0)):
            effective = intensity * (2.0 ** exposure)
            records.append({
                "renderer": "virtual_area", "role": "calibration",
                "intensity": intensity, "exposure": exposure, "light_scale": 1.0,
                "stats": {"full": {"mean_luma": 0.25 * effective}},
            })
        self.assertTrue(analysis.is_two_param("virtual_area"))
        self.assertEqual(analysis.native_effective(records[2]), 8.0)
        origin = analysis.fit_through_origin(records)
        self.assertAlmostEqual(origin["g"], 0.25, places=12)
        free = analysis.fit_free_law(records)
        self.assertAlmostEqual(free["intensity_exponent"], 1.0, places=12)
        self.assertAlmostEqual(free["exposure_coefficient"], 0.6931471805599453, places=12)
        report = analysis.calibration_report(records, renderers=["virtual_area"])
        self.assertIn("virtual_area", report["per_renderer"])
        self.assertAlmostEqual(report["constants"]["g_virtual_area"], 0.25, places=12)

    def test_scene_building_uses_virtual_config_and_adapter(self):
        fake = FakeCmds()
        transform, shape, fresh = maya_build.create_light(fake, "virtual_area", profile="lab")
        self.assertEqual(transform, "areaLight")
        self.assertEqual(shape, "areaLightShape")
        self.assertEqual(fresh["node_type"], "VirtualAreaLight")
        self.assertEqual(fresh["position"], (-2.0, 2.0, 3.0))
        report = maya_build.configure_light(fake, "virtual_area", transform, shape)
        self.assertTrue(report["readback"]["normalize"])
        self.assertEqual(fake.nodes[shape]["type"], "VirtualAreaLight")
        cases_list = [
            {"id": "v1", "renderer": "virtual_area", "intensity": 2.0,
             "exposure": 1.0, "light_scale": 0.5},
            {"id": "v2", "renderer": "virtual_area", "intensity": 4.0,
             "exposure": 0.0, "light_scale": 2.0},
        ]
        records = maya_build.animate_cases(fake, "virtual_area", cases_list, transform, shape)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["readback"]["gainAttr"], 2.0)
        self.assertEqual(records[0]["readback"]["expAttr"], 1.0)
        self.assertEqual(records[0]["readback"]["scale"], [0.5, 0.5, 0.5])
        self.assertEqual(records[1]["readback"]["gainAttr"], 4.0)
        receiver = maya_build.create_receiver(fake, "virtual_area", profile="lab")
        self.assertEqual(receiver["material_type"], "VirtualShader")
        self.assertEqual(receiver["plane_size_cm"], 4.0)
        self.assertEqual(receiver["albedo"], 0.5)
        camera = maya_build.create_camera(fake, 64, 64, profile="lab")
        self.assertEqual(camera["orthographicWidth"], 1.6)
        self.assertEqual(camera["translation"], (0.0, 0.0, 6.0))
        # Dome-only virtual renderer exercises the dome builder helpers.
        dome_transform, dome_shape = dome_build.create_dome(fake, "virtual_dome")
        dome_case = {"id": "d1", "renderer": "virtual_dome", "intensity": 1.0,
                     "exposure": 1.0, "normalize": True, "color": [1.0, 1.0, 1.0]}
        dome_build._light_keys(fake, "virtual_dome", dome_shape, dome_case, 1)
        dome_readback = dome_build._check_light_readback(fake, "virtual_dome", dome_shape, dome_case, 1)
        self.assertEqual(dome_readback["readback"]["power"], 1.0)
        self.assertEqual(dome_readback["readback"]["ev"], 1.0)
        dome_build._color_keys(fake, dome_shape, [0.8, 0.35, 0.15], 1)
        self.assertEqual(fake.nodes[dome_shape]["keyframes"]["colorR"][1], 0.8)
        self.assertEqual(
            dome_build._read_intensity(fake, "virtual_dome", dome_shape),
            {"power": 1.0, "ev": 1.0})
        file_node, place = dome_build.wire_hdri(
            fake, "virtual_dome", dome_transform, dome_shape, "studio.hdr",
            "Linear Rec.709 (sRGB)")
        self.assertEqual((file_node, place), ("domeHdrFile", "domePlace"))
        orientation_camera = dome_build.create_orientation_camera(fake, 32, 32)
        self.assertEqual(orientation_camera["focalLength"], 8.0)
        # Render dispatch follows each virtual renderer's plugin config.
        per_frame = dispatch.plan_render(
            "Render.exe", "virtual_area", "scene.ma", "camShape", "renders", 2, "logs")
        self.assertEqual(per_frame["mode"], "per_frame")
        self.assertEqual(per_frame["render_command"], "virtualrender")
        self.assertEqual(len(per_frame["frames"]), 2)
        batch = dispatch.plan_render(
            "Render.exe", "virtual_dome", "scene.ma", "camShape", "renders", 2, "logs")
        self.assertEqual(batch["mode"], "batch")
        self.assertEqual(batch["render_command"], "virtualdome")
        self.assertEqual(batch["batch"][2], "virtualdome")


class RegistryConfigValidationTests(VirtualRendererFixture):
    def _manifest_path(self):
        return os.path.join(self.root, "config", "renderers.json")

    def _area_config_path(self):
        return os.path.join(self.root, "config", "renderers", "virtual_area.json")

    def test_renderer_ids_must_be_lowercase_safe_identifiers(self):
        for bad_id in ("Virtual_Area", "bad/name", "bad\\name", "bad name",
                       "../bad", "bad;name", "bad.name", "bad:id", ""):
            with self.subTest(bad_id=bad_id):
                manifest = _virtual_manifest()
                entries = manifest["renderers"]
                manifest["renderers"] = {
                    (bad_id if key == "virtual_area" else key): value
                    for key, value in entries.items()
                }
                _write_json(self._manifest_path(), manifest)
                registry.clear_cache()
                with self.assertRaises(ValueError) as caught:
                    registry.get_registry()
                message = str(caught.exception).lower()
                self.assertTrue("identifier" in message or "renderer" in message)
        # Config ids are checked against the canonical manifest key and format.
        for config_id in ("Virtual_Area", "other_id"):
            with self.subTest(config_id=config_id):
                _write_json(self._manifest_path(), _virtual_manifest())
                config = _virtual_area_config()
                config["id"] = config_id
                _write_json(self._area_config_path(), config)
                registry.clear_cache()
                with self.assertRaises(ValueError):
                    registry.get_registry()

    def test_capability_lists_must_match_supported_light_kinds(self):
        mutations = {}
        config = _virtual_area_config()
        config["capabilities"]["experiment"] = ["area", "dome"]
        mutations["unsupported experiment kind"] = config

        config = _virtual_area_config()
        config["lights"]["dome"] = copy.deepcopy(
            _virtual_dome_config()["lights"]["dome"])
        mutations["light config not declared"] = config

        config = _virtual_area_config()
        config["capabilities"]["lights"] = ["area", "dome"]
        mutations["declared light without config"] = config

        config = _virtual_area_config()
        config["capabilities"]["lights"] = ["area", "area"]
        mutations["duplicate supported kind"] = config

        config = _virtual_area_config()
        config["capabilities"]["analysis"] = ["dome"]
        mutations["unsupported analysis kind"] = config

        config = _virtual_area_config()
        config["capabilities"]["conversion"] = ["area", "area"]
        mutations["duplicate capability kind"] = config

        config = _virtual_area_config()
        config["capabilities"]["conversion"] = "area"
        mutations["non-list capability"] = config

        config = _virtual_area_config()
        config["lights"]["spot"] = {}
        mutations["unknown light config kind"] = config

        for label, mutated in mutations.items():
            with self.subTest(label=label):
                _write_json(self._manifest_path(), _virtual_manifest())
                _write_json(self._area_config_path(), mutated)
                registry.clear_cache()
                with self.assertRaises(ValueError):
                    registry.get_registry()


if __name__ == "__main__":
    unittest.main()
