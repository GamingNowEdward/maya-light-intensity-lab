"""Offline tests for RenderMan registry, config, merged calibrated data and safety."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import math
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import (  # noqa: E402
    analysis, cases, dispatch, experiments, model, registry,
    renderman_size as rsize,
)
from light_lab import curated_store  # noqa: E402
from light_lab import renderman_runtime as rt  # noqa: E402
from light_lab import renderman_support as support  # noqa: E402
from light_lab.adapters import renderman as rm_adapter  # noqa: E402


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


MERGED_DATA_FILES = (
    "mapping.json", "calibration_fit.json", "validation.json",
    "area_geometry.json", "area_modes.json", "dome_calibration.json",
    "real_size_validation.json", "real_scene_validation.json",
    "provenance.json", "validation_cases.json",
    "dome_illumination_cases.json", "dome_orientation_cases.json",
)
OLD_PARALLEL_FILES = (
    "calibration_renderman.json", "renderman_calibration.json",
    "renderman_validation.json", "renderman_validation_cases.json",
    "renderman_real_size_validation.json", "renderman_real_size_default_cases.json",
    "renderman_real_size_normalized_cases.json", "renderman_geometry.json",
    "renderman_geometry_default_cases.json", "renderman_geometry_normalized_cases.json",
    "renderman_dome.json", "renderman_dome_illumination_cases.json",
    "renderman_dome_orientation_cases.json", "renderman_real_scene_validation.json",
    "renderman_provenance.json",
)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class RenderManRegistryTests(unittest.TestCase):
    def test_registration_modes_and_calibration(self):
        self.assertIn("renderman", registry.renderer_ids())
        self.assertTrue(registry.experiment_opt_in("renderman"))
        self.assertFalse(registry.experiment_opt_in("arnold"))
        self.assertTrue(registry.supports_light("renderman", "area"))
        self.assertTrue(registry.supports_light("renderman", "dome"))
        self.assertTrue(registry.supports("renderman", "experiment", "area"))
        self.assertTrue(registry.supports("renderman", "experiment", "dome"))
        self.assertTrue(registry.supports("renderman", "conversion", "area"))
        self.assertEqual(registry.plugin_name("renderman"), "RenderMan_for_Maya.py")
        self.assertEqual(registry.render_command("renderman"), "renderman")
        self.assertTrue(registry.render_one_frame_per_process("renderman"))
        self.assertTrue(registry.plugin("renderman").get("exact_image_file"))
        self.assertEqual(registry.default_mode("renderman"), "default")
        self.assertEqual(registry.mode_options("renderman", "default")["area_normalize"], False)
        self.assertEqual(registry.mode_options("renderman", "normalized")["area_normalize"], True)
        self.assertEqual(registry.area_behavior("renderman", "default")["area_power"], 1)
        self.assertEqual(registry.area_behavior("renderman", "normalized")["area_power"], 0)
        self.assertEqual(registry.mode_config("renderman", "default")["calibration_status"],
                         "measured_validated")
        self.assertEqual(registry.mode_config("renderman", "normalized")["calibration_status"],
                         "measured_validated")
        cfg = registry.renderer_config("renderman")
        self.assertEqual(cfg["lights"]["area"]["node_type"], "PxrRectLight")
        self.assertEqual(cfg["lights"]["dome"]["node_type"], "PxrDomeLight")
        self.assertEqual(cfg["receiver_material"]["node_type"], "PxrDiffuse")
        self.assertEqual(cfg["renderer_settings"]["thread_limit"], 20)
        self.assertEqual(cfg["calibration"]["format"], "mapping_v2")
        self.assertEqual(cfg["calibration"]["file"], "data/mapping.json")
        mapping_cfg = registry.area_size_mapping("renderman")
        self.assertEqual(mapping_cfg["scale_multiplier"], {"x": 2.0, "y": 2.0, "z": 1.0})
        self.assertEqual(mapping_cfg["reference_area_to_physical_area_factor"], 4.0)
        self.assertIsNone(registry.area_size_mapping("arnold"))
        self.assertEqual(registry.yaw_baseline("renderman"), -90.0)
        self.assertEqual(registry.resolve_token("renderman"), ("renderman", "default"))
        self.assertEqual(registry.resolve_token("renderman_normalized"), ("renderman", "normalized"))
        self.assertEqual(registry.maya_versions("renderman"), ("2027",))
        self.assertTrue(registry.supports_maya_version("renderman", "2027"))
        self.assertFalse(registry.supports_maya_version("renderman", "2024"))
        self.assertIsNone(registry.maya_versions("arnold"))
        self.assertTrue(registry.supports_maya_version("arnold", "2024"))

    def test_merged_calibration_data_and_conversion_cli(self):
        mapping = read_json(os.path.join(ROOT, "data", "mapping.json"))
        cal_fit = read_json(os.path.join(ROOT, "data", "calibration_fit.json"))
        ns = mapping["renderers"]["renderman"]
        scales = ns["scales"]
        ratio = cal_fit["per_renderer"]["renderman"]["summary"][
            "arnold_per_renderman_normalized_size_aligned"]
        legacy_k = cal_fit["per_renderer"]["renderman"]["summary"][
            "legacy_arnold_per_renderman_same_scale"]
        self.assertAlmostEqual(ratio, 1.0000717286852994, places=13)
        self.assertAlmostEqual(legacy_k, 1.0358568736784475, places=13)
        self.assertNotAlmostEqual(scales["default"]["arnold_per_effective"],
                                  scales["normalized"]["arnold_per_effective"], places=4)
        self.assertAlmostEqual(scales["normalized"]["arnold_per_effective"], ratio, places=14)
        self.assertAlmostEqual(scales["default"]["arnold_per_effective"], ratio * 4.0, places=14)
        self.assertEqual(scales["default"]["area_power"], 1)
        self.assertEqual(scales["normalized"]["area_power"], 0)
        self.assertEqual(scales["default"]["measurement_status"], "measured_validated")
        self.assertIs(scales["default"]["directly_validated"], True)
        self.assertEqual(scales["default"]["previous_status"], "derived_unverified")
        self.assertIn("validated_by_size_aligned_default", scales["default"]["validation_status"])
        self.assertEqual(scales["normalized"]["measurement_status"], "measured_validated")
        self.assertIs(scales["normalized"]["directly_validated"], True)
        self.assertAlmostEqual(scales["default"]["legacy_factor"], legacy_k, places=14)
        self.assertAlmostEqual(scales["normalized"]["legacy_factor"], legacy_k, places=14)
        self.assertEqual(ns["size_mapping"]["scale_multiplier"], {"x": 2.0, "y": 2.0, "z": 1.0})
        status_default = registry.calibration_status("renderman")
        status_normalized = registry.calibration_status("renderman_normalized")
        self.assertTrue(status_default["calibrated"])
        self.assertTrue(status_normalized["calibrated"])
        self.assertAlmostEqual(status_default["factor"], ratio * 4.0, places=13)
        self.assertAlmostEqual(status_normalized["factor"], ratio, places=14)
        self.assertEqual(status_default["measurement_status"], "measured_validated")
        self.assertIs(status_default["directly_validated"], True)
        self.assertEqual(status_normalized["measurement_status"], "measured_validated")
        self.assertIs(status_normalized["directly_validated"], True)
        self.assertEqual(status_default["area_power"], 1)
        self.assertEqual(status_normalized["area_power"], 0)
        self.assertAlmostEqual(model.to_arnold_equivalent("renderman", 1.0, 0.0),
                               ratio * 4.0, places=13)
        self.assertAlmostEqual(model.to_arnold_equivalent("renderman", 1.0, 0.0, area_cm2=25.0),
                               ratio * 4.0 * 25.0, places=12)
        self.assertAlmostEqual(model.to_arnold_equivalent(
            "renderman", 1.0, 0.0, physical_area_cm2=100.0), ratio * 100.0, places=12)
        self.assertAlmostEqual(model.to_arnold_equivalent(
            "renderman_normalized", 1.0, 0.0, area_cm2=25.0), ratio, places=13)
        self.assertAlmostEqual(model.to_arnold_equivalent("arnold", 1.0, 0.0), 1.0, places=14)
        with self.assertRaises(ValueError):
            model.arnold_scale_for("renderman", area_cm2=25.0, physical_area_cm2=100.0)
        from light_lab import __main__ as cli
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main([
                "convert", "--from", "arnold", "--intensity", "1", "--exposure", "0",
                "--to", "renderman_normalized", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertAlmostEqual(payload["exposure"], -math.log2(ratio), places=12)
        self.assertEqual(payload["physical_area_cm2"], 4.0)
        self.assertEqual(payload["size_mapping"]["scale_multiplier"]["x"], 2.0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main([
                "convert", "--from", "arnold", "--intensity", "1", "--exposure", "0",
                "--to", "renderman", "--reference-area-cm2", "25", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertAlmostEqual(payload["exposure"], -math.log2(ratio * 4.0 * 25.0), places=12)
        self.assertEqual(payload["reference_area_cm2"], 25.0)
        self.assertEqual(payload["physical_area_cm2"], 100.0)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main([
                "convert", "--from", "arnold", "--intensity", "1", "--exposure", "0",
                "--to", "renderman", "--physical-area-cm2", "100", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertAlmostEqual(payload["exposure"], -math.log2(ratio * 100.0), places=12)
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stderr(io.StringIO()):
                cli.main([
                    "convert", "--from", "arnold", "--intensity", "1", "--exposure", "0",
                    "--to", "renderman", "--area-cm2", "25", "--physical-area-cm2", "100"])
        self.assertEqual(cm.exception.code, 2)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["renderers", "--json"]), 0)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["renderers"]["renderman"]["modes"]["default"]["calibrated"])
        self.assertEqual(
            payload["renderers"]["renderman"]["modes"]["default"]["measurement_status"],
            "measured_validated")
        self.assertEqual(
            payload["renderers"]["renderman"]["modes"]["normalized"]["measurement_status"],
            "measured_validated")
        self.assertTrue(payload["tokens"]["renderman"]["calibrated"])
        self.assertTrue(payload["tokens"]["renderman_normalized"]["calibrated"])

    def test_size_mapping_helper_and_builder_conversion(self):
        mapping_cfg = registry.area_size_mapping("renderman")
        self.assertEqual(
            rsize.apply_size_mapping([3.6, 3.6, 1.0], mapping_cfg),
            [7.2, 7.2, 1.0])
        ratio = registry.calibration_factor("renderman_normalized")["factor"]
        converted = rsize.convert_arnold_normalized_light(
            [4.2, 4.2, 1.0], 1.0, 5.349999904632568, ratio, mapping_cfg)
        self.assertEqual(converted["applied_scale"], [8.4, 8.4, 1.0])
        self.assertAlmostEqual(converted["reference_area_cm2"], 17.64, places=9)
        self.assertAlmostEqual(converted["physical_area_cm2"], 70.56, places=9)
        self.assertAlmostEqual(
            converted["exposure_renderman"],
            5.349999904632568 - math.log2(ratio), places=12)
        cal = read_json(os.path.join(ROOT, "data", "calibration_fit.json"))[
            "per_renderer"]["renderman"]
        # Derive the normalized constant from lab g values and numeric kernels.
        derived = rsize.derive_lab_normalized_ratio(
            cal["summary"]["g_renderman_1x1_normalized"],
            cal["historical_arnold_reference"]["g_arnold"], n_view=24, n_light=32)
        self.assertAlmostEqual(derived["C_R_over_C_A"], ratio, places=13)
        self.assertAlmostEqual(derived["decomposition_residual_pct"], 0.0, places=10)
        self.assertLess(abs(derived["decomposition_residual_pct"]), 1e-10)

    def test_conversion_round_trips_and_cli(self):
        tokens = list(registry.token_names())
        ratio = registry.calibration_factor("renderman_normalized")["factor"]
        sources = {
            "arnold": (2.0, 3.0),
            "redshift": (100.0, 1.0),
            "redshift_normalized": (100.0, 1.0),
            "vray": (30.0, 0.0),
            "renderman": (1.0, 3.0),
            "renderman_normalized": (1.0, 3.0),
        }
        for src, (intensity, exposure) in sources.items():
            s_ref = model.to_arnold_equivalent(src, intensity, exposure, area_cm2=25.0)
            for dst in tokens:
                canonical = model.convert(src, intensity, exposure, dst, mode="exposure",
                                          area_cm2=25.0)
                target_s = model.to_arnold_equivalent(
                    dst, canonical["intensity"], canonical["exposure"], area_cm2=25.0)
                self.assertAlmostEqual(target_s, s_ref, delta=1e-8 * max(1.0, s_ref))
        # Reference/physical area forms must produce identical target parameters.
        a = model.convert("arnold", 1.0, 0.0, "renderman", area_cm2=25.0)
        b = model.convert("arnold", 1.0, 0.0, "renderman", physical_area_cm2=100.0)
        self.assertAlmostEqual(a["exposure"], b["exposure"], places=12)
        # Legacy CLI behavior remains unchanged.
        legacy = model.convert("arnold", 1.0, 0.0, "renderman_normalized", area_cm2=25.0)
        self.assertAlmostEqual(legacy["exposure"], -math.log2(ratio), places=12)

    def test_case_generation_for_renderman_and_opt_in_defaults(self):
        legacy = ("arnold", "redshift", "vray")
        cal = experiments.area_calibration_cases(["renderman"])
        self.assertEqual(len(cal), 11)
        self.assertEqual(len([c for c in cal if c["role"] == "calibration"]), 9)
        self.assertEqual([c["light_scale"] for c in cal if c["role"] == "size_probe"], [0.5, 2.0])
        self.assertEqual(len(experiments.area_calibration_cases()), 32)
        self.assertEqual(len(experiments.area_calibration_cases(legacy)), 32)
        real = experiments.area_real_size_cases(["renderman"])
        self.assertEqual(len(real), 8)
        self.assertTrue(all(c["renderer"] == "renderman" for c in real))
        self.assertEqual(len(experiments.area_real_size_cases()), 24)
        self.assertEqual(len(cases.real_size_cases()), 24)
        self.assertEqual(len(cases.real_size_cases(renderers=("renderman",))), 8)
        illum = experiments.dome_illumination_cases(["renderman"])
        self.assertEqual(len(illum), 12)
        self.assertTrue(all(c["renderer"] == "renderman" and c["yaw_world_degrees"] == 0.0
                            for c in illum))
        ori = experiments.dome_orientation_cases(["renderman"])
        self.assertEqual([c["id"] for c in ori], ["ori_renderman_yaw0", "ori_renderman_yaw30"])
        self.assertEqual(len(experiments.dome_illumination_cases()), 60)
        self.assertEqual(len(experiments.dome_orientation_cases()), 6)
        with open(os.path.join(ROOT, "data", "calibration_cases.json"),
                  encoding="utf-8") as handle:
            merged_cal = json.load(handle)
        self.assertEqual(len(merged_cal), 43)
        self.assertEqual(merged_cal[:32], experiments.area_calibration_cases(legacy))
        self.assertEqual(merged_cal[32:], cal)
        with open(os.path.join(ROOT, "data", "dome_illumination_cases.json"),
                  encoding="utf-8") as handle:
            merged_illum = json.load(handle)
        self.assertEqual(len(merged_illum), 72)
        self.assertEqual(merged_illum[:60], experiments.dome_illumination_cases(legacy))
        self.assertEqual(merged_illum[60:], illum)
        with open(os.path.join(ROOT, "data", "dome_orientation_cases.json"),
                  encoding="utf-8") as handle:
            merged_ori = json.load(handle)
        self.assertEqual(len(merged_ori), 8)
        self.assertEqual(merged_ori[:6], experiments.dome_orientation_cases(legacy))
        self.assertEqual(merged_ori[6:], ori)
        validation_file = read_json(os.path.join(ROOT, "data", "validation_cases.json"))
        self.assertEqual(len(validation_file), 32)
        self.assertEqual(len(cases.validation_cases()), 32)
        self.assertEqual(len(cases.cases_for_phase("validation", renderers=("renderman",))), 12)
        self.assertEqual(
            [c["id"] for c in cases.cases_for_phase("validation")][:20][:1],
            [c["id"] for c in validation_file][:1])
        # Old default experiment commands never select opt-in RenderMan.
        self.assertEqual(experiments._selected_renderers(None, "area"), list(legacy))
        self.assertEqual(experiments._selected_renderers(None, "dome"), list(legacy))
        self.assertEqual(experiments._selected_renderers(["renderman"], "area"), ["renderman"])

    def test_merged_public_files_and_removed_parallel_copies(self):
        for name in MERGED_DATA_FILES:
            self.assertTrue(os.path.isfile(os.path.join(ROOT, "data", name)), name)
        for name in OLD_PARALLEL_FILES:
            self.assertFalse(os.path.exists(os.path.join(ROOT, "data", name)),
                             "redundant parallel data file still present: %s" % name)
        mapping = read_json(os.path.join(ROOT, "data", "mapping.json"))
        self.assertIn("renderman", mapping["renderers"])
        self.assertEqual(set(mapping["constants"]),
                         {"g_arnold", "g_redshift", "g_vray", "arnold_per_redshift",
                          "arnold_per_vray", "redshift_per_vray", "redshift_per_arnold",
                          "vray_per_arnold", "vray_per_redshift"})
        self.assertAlmostEqual(mapping["constants"]["g_arnold"], 0.0036123058129980483,
                               places=16)
        self.assertAlmostEqual(mapping["constants"]["arnold_per_redshift"],
                               4.000374316520818, places=13)
        cal_fit = read_json(os.path.join(ROOT, "data", "calibration_fit.json"))
        self.assertEqual(list(cal_fit["per_renderer"].keys()),
                         ["arnold", "redshift", "vray", "renderman"])
        self.assertAlmostEqual(cal_fit["per_renderer"]["arnold"]["through_origin"]["g"],
                               0.0036123058129980483, places=16)
        validation = read_json(os.path.join(ROOT, "data", "validation.json"))
        self.assertEqual(validation["case_count"], 20)
        self.assertIn("renderman", validation["renderers"])
        self.assertEqual(validation["renderers"]["renderman"]["case_count"], 12)
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "area_modes.json"))["renderers"])
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "area_geometry.json"))["renderers"])
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "dome_calibration.json"))["renderers"])
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "real_size_validation.json"))["renderers"])
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "real_scene_validation.json"))["renderers"])
        self.assertIn("renderman", read_json(
            os.path.join(ROOT, "data", "provenance.json"))["renderers"])
        with open(os.path.join(ROOT, "data", "calibration_cases.json"),
                  encoding="utf-8") as handle:
            calibration_cases = json.load(handle)
        self.assertEqual(len(calibration_cases), 43)
        self.assertEqual(
            sum(1 for case in calibration_cases if case.get("renderer") == "renderman"), 11)


class RenderManSafetyTests(unittest.TestCase):
    def test_explicit_renderman_is_rejected_for_maya_2024(self):
        import subprocess
        with tempfile.TemporaryDirectory(prefix="light-lab-renderman-version-") as temp:
            completed = subprocess.run(
                [sys.executable, os.path.join(ROOT, "scripts", "run_experiment.py"),
                 "--phase", "calibration", "--renderers", "renderman", "--maya-version", "2024",
                 "--out-dir", os.path.join(temp, "run"), "--overwrite"],
                cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 2)
        self.assertIn("requires Maya 2027", completed.stderr)

    def test_exact_image_dispatch_for_per_frame_renderer(self):
        plan = dispatch.plan_render(
            "Render.exe", "renderman", "scene.ma", "camShape",
            "C:/run/renders/renderman", 2, "C:/run/logs")
        self.assertEqual(plan["mode"], "per_frame")
        self.assertTrue(plan["exact_output"])
        self.assertEqual(len(plan["frames"]), 2)
        self.assertEqual(plan["frames"][0]["command"][2], "renderman")
        self.assertTrue(plan["frames"][0]["command"][
            plan["frames"][0]["command"].index("-im") + 1].endswith("raw.0001.exr"))
        self.assertEqual(plan["frames"][1]["target"], "C:/run/renders/renderman/raw.0002.exr")
        arnold = dispatch.plan_render(
            "Render.exe", "arnold", "scene.ma", "camShape", "renders/arnold", 2, "logs")
        self.assertEqual(arnold["mode"], "batch")
        self.assertFalse(arnold["exact_output"])

    def test_thread_guard_config_and_log_parsing(self):
        cfg = registry.renderer_config("renderman")
        guard = support.thread_guard_config(cfg)
        self.assertEqual(guard["limit"], 20)
        good = "Rendering with RIS at 256x256 pixels, 64 maxsamples, 20 render threads.\n"
        evidence = support.parse_thread_log_text(good, guard)
        self.assertTrue(evidence["ok"])
        self.assertEqual(evidence["observed"], [20])
        bad = "Rendering with RIS at 256x256 pixels, 64 maxsamples, 24 render threads.\n"
        evidence = support.parse_thread_log_text(bad, guard)
        self.assertFalse(evidence["ok"])
        self.assertEqual(evidence["observed"], [24])
        missing = support.parse_thread_log_text("no renderer output\n", guard)
        self.assertFalse(missing["ok"])
        self.assertIn("no render-thread line", missing["reason"])
        with self.assertRaises(ValueError):
            support.thread_guard_config({"renderer_settings": {"thread_limit": 21,
                                                               "thread_count_log_regex": "x"}})
        with self.assertRaises(ValueError):
            support.thread_guard_config({"renderer_settings": {"thread_limit": 0}})
        self.assertIsNone(support.thread_guard_config({"renderer_settings": {}}))

    def test_runtime_thread_limit_wrapper_in_isolated_fake_plugin(self):
        calls = []
        rfm2 = types.ModuleType("rfm2")
        render_mod = types.ModuleType("rfm2.render")
        render_mod.rman_cmd = lambda value: calls.append(value)
        rfm2.render = render_mod
        with mock.patch.dict(sys.modules, {"rfm2": rfm2, "rfm2.render": render_mod}):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(rt.install_thread_limit(20), 20)
                self.assertIn("LIGHT_LAB_RMAN_THREAD_LIMIT_INSTALLED=20", out.getvalue())
                render_mod.rman_cmd("render -blocking 1 -variant ris")
                self.assertEqual(calls[-1], "render -blocking 1 -variant ris -numThreads 20")
                render_mod.rman_cmd("ctxOpen -variant ris")
                self.assertEqual(calls[-1], "ctxOpen -variant ris")
                render_mod.rman_cmd("render -blocking 1 -numThreads 4")
                self.assertEqual(calls[-1], "render -blocking 1 -numThreads 4")
                rt.install_thread_limit(20)
                render_mod.rman_cmd("render -blocking 1")
                self.assertEqual(calls[-1], "render -blocking 1 -numThreads 20")
                self.assertEqual(calls.count("render -blocking 1 -numThreads 20"), 1)
        self.assertIn("rt.install_thread_limit(20)", rm_adapter.thread_hook_mel(20))
        for name in ("create_light", "configure_light", "create_receiver_material",
                     "wire_dome_hdri", "configure_renderer"):
            self.assertTrue(callable(getattr(rm_adapter, name)))

    def test_renderer_description_path_and_process_env(self):
        cfg = registry.renderer_config("renderman")
        with mock.patch.dict(os.environ, {"RMANTREE": ""}):
            path = support.find_renderer_description_path(cfg)
        if path:
            self.assertTrue(os.path.isfile(os.path.join(path, "rendermanRenderer.xml")))
            env = support.renderer_process_environment(cfg, {"MAYA_RENDER_DESC_PATH": ""})
            self.assertIn(os.path.basename(path), env["MAYA_RENDER_DESC_PATH"])

    def test_curated_store_preserves_other_renderers_on_regeneration(self):
        with tempfile.TemporaryDirectory(prefix="light-lab-rm-store-") as temp:
            path = os.path.join(temp, "shared.json")
            curated_store.write_json(path, {
                "schema": "legacy",
                "constants": {"g_arnold": 0.003612305813},
                "renderers": {"renderman": {"scales": {"normalized": 1.0000717}}},
            })
            curated_store.merge_namespace(path, "renderers", "other", {"x": 1})
            doc = read_json(path)
            self.assertEqual(doc["constants"], {"g_arnold": 0.003612305813})
            self.assertEqual(doc["renderers"]["renderman"]["scales"]["normalized"], 1.0000717)
            self.assertEqual(doc["renderers"]["other"], {"x": 1})
            case_path = os.path.join(temp, "cases.json")
            curated_store.write_json(case_path, [
                {"id": "old_arnold", "renderer": "arnold"},
                {"id": "old_renderman", "renderer": "renderman"},
            ])
            merged = curated_store.merge_case_list(
                case_path, [{"id": "new_arnold", "renderer": "arnold"}],
                managed_renderers=("arnold", "redshift", "vray"))
            self.assertEqual([c["id"] for c in merged],
                             ["old_renderman", "new_arnold"])

    def test_old_default_runner_selection_excludes_renderman(self):
        import importlib.util
        def load_script(name):
            path = os.path.join(ROOT, "scripts", name)
            spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
        run_exp = load_script("run_experiment.py")
        run_dome = load_script("run_dome_experiment.py")
        self.assertEqual(run_exp.default_area_renderers(), ("arnold", "redshift", "vray"))
        self.assertEqual(run_dome.default_dome_renderers(), ("arnold", "redshift", "vray"))
        merged_illum = read_json(os.path.join(ROOT, "data", "dome_illumination_cases.json"))
        self.assertEqual(run_exp.default_area_renderers([
            {"renderer": "renderman"}, {"renderer": "arnold"}]), ("arnold",))
        self.assertEqual(run_dome.default_dome_renderers(merged_illum),
                         ("arnold", "redshift", "vray"))


class RenderManCuratedDataTests(unittest.TestCase):
    def test_supplement_case_generator_matches_shared_cases(self):
        import importlib.util
        path = os.path.join(ROOT, "scripts", "renderman_supplement_cases.py")
        spec = importlib.util.spec_from_file_location("renderman_supplement_cases", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(prefix="light-lab-rm-cases-") as temp:
            self.assertEqual(module.main(["--out-dir", temp]), 0)
            rs_ns = read_json(os.path.join(ROOT, "data", "real_size_validation.json"))[
                "renderers"]["renderman"]["cases"]
            geom_ns = read_json(os.path.join(ROOT, "data", "area_geometry.json"))[
                "renderers"]["renderman"]["cases"]
            checks = {
                "real_size_size_aligned_default.json": rs_ns["size_aligned_default"],
                "real_size_size_aligned_normalized_formal.json":
                    rs_ns["size_aligned_normalized_formal"],
                "geometry_size_aligned_default.json": geom_ns["size_aligned_default"],
                "geometry_size_aligned_normalized_formal.json":
                    geom_ns["size_aligned_normalized_formal"],
            }
            for name, expected in checks.items():
                generated = read_json(os.path.join(temp, name))
                self.assertEqual(generated, expected)
                self.assertEqual(len(generated), 8)
                for case in generated:
                    self.assertEqual(case["scale_z"], 1.0)
                    self.assertAlmostEqual(case["scale_x"],
                                           2.0 * case["reference_width_cm"], places=9)
                    self.assertAlmostEqual(case["scale_y"],
                                           2.0 * case["reference_height_cm"], places=9)
                    self.assertAlmostEqual(case["physical_area_cm2"],
                                           4.0 * case["reference_area_cm2"], places=9)
                    token = "renderman" if case["mode"] == "default" else "renderman_normalized"
                    back = model.to_arnold_equivalent(
                        token, case["intensity"], case["exposure"],
                        area_cm2=case["reference_area_cm2"])
                    source = case["source_arnold_intensity"] * (
                        2.0 ** case["source_arnold_exposure"])
                    self.assertAlmostEqual(back / source, 1.0, places=11)
            default_rs = read_json(
                os.path.join(temp, "real_size_size_aligned_default.json"))
            self.assertGreater(default_rs[0]["exposure"], default_rs[1]["exposure"])
            normalized_rs = read_json(
                os.path.join(temp, "real_size_size_aligned_normalized_formal.json"))
            self.assertAlmostEqual(
                normalized_rs[0]["exposure"], normalized_rs[-1]["exposure"], places=12)

    def test_calibration_validation_and_geometry_data(self):
        cal = read_json(os.path.join(ROOT, "data", "calibration_fit.json"))[
            "per_renderer"]["renderman"]
        mapping_ns = read_json(os.path.join(ROOT, "data", "mapping.json"))[
            "renderers"]["renderman"]
        ratio = cal["summary"]["arnold_per_renderman_normalized_size_aligned"]
        legacy_k = cal["summary"]["legacy_arnold_per_renderman_same_scale"]
        self.assertAlmostEqual(
            cal["summary"]["g_renderman_1x1_default"] /
            cal["historical_arnold_reference"]["g_arnold"], legacy_k, places=14)
        self.assertAlmostEqual(
            cal["size_alignment"]["derivation"]["C_R_over_C_A"], ratio, places=13)
        self.assertLess(abs(cal["size_alignment"]["derivation"]["decomposition_residual_pct"]), 1e-10)
        self.assertLess(cal["summary"]["fit_max_abs_rel_error_default"], 1e-5)
        self.assertLess(cal["summary"]["fit_max_abs_rel_error_normalized"], 1e-5)
        self.assertAlmostEqual(cal["summary"]["default_vs_normalized_g_relative"], 0.0, places=12)
        self.assertEqual(cal["modes"]["default"]["measurement_status"], "measured_validated")
        self.assertTrue(cal["modes"]["default"]["directly_validated"])
        self.assertEqual(cal["size_alignment"]["status"],
                         "normalized_measured_validated; default_measured_validated")
        self.assertEqual(cal["size_alignment"]["previous_status"],
                         "normalized_measured_validated; default_derived_unverified")
        self.assertEqual(cal["modes"]["normalized"]["measurement_status"], "measured_validated")
        self.assertTrue(cal["modes"]["normalized"]["directly_validated"])
        self.assertAlmostEqual(cal["historical_published_summary"]["arnold_per_renderman_default"],
                               legacy_k, places=14)
        self.assertAlmostEqual(mapping_ns["scales"]["normalized"]["arnold_per_effective"],
                               ratio, places=13)
        self.assertAlmostEqual(mapping_ns["scales"]["default"]["arnold_per_effective"],
                               ratio * 4.0, places=13)
        probes = cal["size_alignment"]["lab_scale_probes"]
        self.assertGreater(probes["0.5"]["normalized_predicted_ratio_to_unit"], 1.0)
        self.assertGreater(probes["2.0"]["default_predicted_ratio_to_unit"], 3.0)
        self.assertLess(abs(probes["0.5"]["normalized_residual_pct"]), 0.01)
        self.assertLess(abs(probes["2.0"]["arnold_residual_pct"]), 0.02)

        val = read_json(os.path.join(ROOT, "data", "validation.json"))[
            "renderers"]["renderman"]
        self.assertEqual(val["case_count"], 12)
        self.assertLess(val["max_abs_rel_error_pct"], 0.01)
        self.assertEqual(set(val["groups"]), {"v012", "v048", "v192", "v768"})
        self.assertEqual(val["scope_status"],
                         "historical_same_transform_scale_1x1_lab_validation")
        self.assertAlmostEqual(val["constants_used"]["historical_reference_scale_k"],
                               legacy_k, places=14)

        geom = read_json(os.path.join(ROOT, "data", "area_geometry.json"))[
            "renderers"]["renderman"]
        self.assertLess(geom["summary"]["default_vs_normalized_max_abs_relative_mean_difference"], 1e-6)
        self.assertGreater(geom["summary"]["axis_max_abs_ratio_change_pct"]["area"], 0.0)
        self.assertEqual(len(geom["size_correction"]["conditions"]), 8)
        self.assertLess(geom["summary"]["numeric_size_correction_max_abs_residual_pct"], 0.01)
        self.assertEqual(geom["size_correction"]["summary"]["predicted_ratio_after_size_mapping_to_arnold"],
                         1.0)
        self.assertEqual(len(geom["cases"]["default"]), 8)
        self.assertEqual(len(geom["cases"]["normalized"]), 8)
        self.assertEqual(len(geom["cases"]["size_aligned_normalized_formal"]), 8)
        self.assertEqual(len(geom["cases"]["size_aligned_default"]), 8)
        sweep = geom["size_aligned_correction_sweep"]
        self.assertEqual(sweep["status"], "measured_validated_both_modes")
        self.assertEqual(geom["size_correction"]["status"],
                         "measured_validated_both_modes_plus_numeric_derivation")
        for kind in ("normalized", "default"):
            self.assertLess(sweep["modes"][kind]["summary"]["max_abs_relative_error_pct"], 0.007)
            self.assertLess(sweep["modes"][kind]["summary"][
                "max_abs_measured_minus_numeric_model_residual_pct"], 0.001)
            self.assertEqual(len(sweep["modes"][kind]["conditions"]), 8)
        self.assertLess(sweep["mode_comparison"]["max_abs_relative_difference_pct"], 0.0001)
        self.assertEqual(sweep["supplementary_audit"]["render_count"], 16)
        self.assertTrue(sweep["supplementary_audit"]["all_logs_20_render_threads"])
        self.assertTrue(sweep["supplementary_audit"]["all_preflight_verified"])
        self.assertEqual(sweep["supplementary_audit"]["runs"][0]["scale_readback_z_values"], [1.0])
        self.assertTrue(all(run["all_cases_xy_2x_z_1_and_physical_4x_reference"]
                            for run in sweep["supplementary_audit"]["runs"]))

    def test_real_size_size_alignment_and_historical_comparison(self):
        real = read_json(os.path.join(ROOT, "data", "real_size_validation.json"))
        legacy = real["shapes"][0]
        self.assertEqual(legacy["renderers"]["arnold"]["measured_mean_luma"],
                         0.021480797719888756)
        ns = real["renderers"]["renderman"]
        self.assertEqual(ns["schema"], "maya_light_lab_renderman_real_size_validation_v2")
        self.assertEqual(ns["summary"]["shape_count"], 8)
        self.assertEqual(ns["summary"]["reference_area_range_cm2"], [6.25, 400.0])
        self.assertEqual(ns["summary"]["physical_area_range_cm2"], [25.0, 1600.0])
        self.assertAlmostEqual(
            ns["summary"]["before_legacy_same_scale"]["max_abs_relative_error_pct_normalized"],
            24.986336291274803, places=9)
        self.assertAlmostEqual(
            ns["summary"]["after_controlled_scale2x_source_exposure"]["max_abs_relative_error_pct"],
            0.02606215970407666, places=8)
        self.assertLess(
            ns["summary"]["after_controlled_scale2x_source_exposure"]["max_abs_relative_error_pct"],
            0.03)
        self.assertLess(
            ns["summary"]["after_formal_constant_prediction"]["max_abs_relative_error_pct"],
            0.04)
        self.assertGreater(
            ns["summary"]["after_controlled_scale2x_source_exposure"]["spatial_pearson_range"][0],
            0.9996)
        self.assertLess(ns["summary"]["factorization"]["max_abs_multiplicative_residual"], 1e-8)
        self.assertEqual(ns["summary"]["mode_status"]["normalized_size_aligned"], "measured_validated")
        self.assertEqual(ns["summary"]["mode_status"]["default_size_aligned"], "measured_validated")
        self.assertAlmostEqual(
            ns["summary"]["after_formal_normalized_measured"]["max_abs_relative_error_pct"],
            0.033236051494445196, places=8)
        self.assertAlmostEqual(
            ns["summary"]["after_default_size_aligned_measured"]["max_abs_relative_error_pct"],
            0.033236051494445196, places=8)
        self.assertEqual(ns["summary"]["default_vs_normalized_measured_max_abs_relative_difference_pct"],
                         0.0)
        self.assertAlmostEqual(
            ns["summary"]["after_formal_normalized_measured"]["relative_error_pct_by_shape"]["sq20"],
            -0.033236051494445196, places=8)
        for shape in ns["shapes"]:
            self.assertAlmostEqual(shape["physical_area_cm2"],
                                   4.0 * shape["reference_area_cm2"], places=9)
            self.assertEqual(shape["controls"]["only_size_scale2x_formal_exposure"]["light_width_cm"]
                             if "light_width_cm" in shape["controls"]["only_size_scale2x_formal_exposure"]
                             else None,
                             shape["physical_width_cm"])
            self.assertIn("numeric_model_residual_pct", shape["numeric_geometry"])
        self.assertEqual(len(ns["cases"]["default"]), 8)
        self.assertEqual(len(ns["cases"]["normalized"]), 8)
        self.assertEqual(len(ns["cases"]["size_aligned_normalized_formal"]), 8)
        self.assertEqual(len(ns["cases"]["size_aligned_default"]), 8)
        for shape in ns["shapes"]:
            self.assertIn("normalized_formal_exposure_measured", shape)
            self.assertIn("default_size_aligned_measured", shape)
            self.assertGreater(
                shape["normalized_formal_exposure_measured"]["spatial_vs_arnold"]["pearson"], 0.9996)
            self.assertGreater(
                shape["default_size_aligned_measured"]["spatial_vs_arnold"]["pearson"], 0.9996)
        sup = ns["supplementary_audit"]
        self.assertEqual(sup["render_count"], 16)
        self.assertTrue(sup["all_logs_20_render_threads"])
        self.assertTrue(sup["all_preflight_verified"])
        self.assertTrue(sup["all_scales_xy_2x_z_1_physical_4x_reference"])
        self.assertTrue(sup["all_exposures_match_requested"])
        self.assertEqual({run["label"]: run["area_normalize_readback"] for run in sup["runs"]},
                         {"normalized_formal_real_size": True,
                          "default_size_aligned_real_size": False})
        self.assertTrue(all(run["scale_readback_z_values"] == [1.0] for run in sup["runs"]))
        self.assertTrue(all(run["double_compensation_single_mapping_check"] for run in sup["runs"]))
        self.assertEqual(len(ns["derived_size_aligned_cases"]), 8)
        self.assertEqual(ns["derived_size_aligned_cases"][0]["status"], "derived_not_rendered")
        self.assertAlmostEqual(ns["derived_size_aligned_cases"][0]["scale_x"], 5.0)
        self.assertAlmostEqual(ns["derived_size_aligned_cases"][0]["scale_z"], 1.0)
        self.assertEqual(ns["offline_audit"]["research_render_count"], 24)
        self.assertTrue(ns["offline_audit"]["all_logs_20_render_threads"])
        self.assertAlmostEqual(
            ns["historical_before_size_correction"]["summary"]["modes"]["normalized"][
                "max_abs_relative_error_pct"], 24.98633629129612, places=8)
        self.assertEqual(len(ns["historical_before_size_correction"]["shapes"]), 8)

    def test_dome_and_real_scene_data(self):
        dome_doc = read_json(os.path.join(ROOT, "data", "dome_calibration.json"))
        self.assertIn("illumination", dome_doc)
        dome = dome_doc["renderers"]["renderman"]
        self.assertLess(dome["illumination"]["summary"]["max_abs_deviation_from_arnold_pct"], 0.5)
        self.assertEqual(dome["orientation"]["yaw_baseline_degrees"], -90.0)
        against = dome["orientation"]["against_vray_historical_reference"]
        self.assertIsNotNone(against)
        for key in ("yaw_0", "yaw_30"):
            self.assertGreater(against[key]["luma_pearson"], 0.99)
        self.assertLess(dome["orientation"]["rotation_change_last_vs_first"]["luma_pearson"], 0.2)
        rs_doc = read_json(os.path.join(ROOT, "data", "real_scene_validation.json"))
        hist = rs_doc
        rs = rs_doc["renderers"]["renderman"]
        self.assertEqual(rs["source_scene"]["scene_sha256"],
                         hist["scene_and_lights"]["scene_sha256"])
        self.assertEqual({row["condition"] for row in rs["conditions"]}, set("ABCD"))
        self.assertEqual(rs["schema"], "maya_light_lab_renderman_real_scene_validation_v2")
        self.assertAlmostEqual(
            rs["summary"]["before_formal_published"][
                "max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            44.25027323396699, places=9)
        self.assertAlmostEqual(
            rs["summary"]["after_controlled_scale2x_source_exposure"][
                "max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            0.019008063195058433, places=8)
        self.assertLess(rs["summary"]["after_controlled_scale2x_source_exposure"][
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct"], 0.025)
        self.assertLess(rs["summary"]["after_formal_constant_prediction"][
            "max_abs_relative_meanY_difference_vs_historical_arnold_pct"], 0.035)
        for values in rs["summary"]["after_controlled_scale2x_source_exposure"][
                "spatial_pearson"].values():
            self.assertGreater(values, 0.9997)
        self.assertIsNotNone(rs["additivity"])
        self.assertLess(rs["additivity"]["before_formal_published"]["mean_abs_diff"], 0.01)
        self.assertLess(rs["additivity"]["joint_scale2x_source_exposure"]["mean_abs_diff"], 0.02)
        factor = rs["conversion"]["constant_used"]
        self.assertAlmostEqual(factor, 1.0000717286852994, places=13)
        self.assertEqual(rs["conversion"]["scale_multiplier"], {"x": 2.0, "y": 2.0, "z": 1.0})
        lights = {item["role"]: item for item in rs["conversion"]["lights"]}
        self.assertEqual(lights["Key"]["applied_scale"], [7.2, 7.2, 1.0])
        self.assertEqual(lights["Fill"]["applied_scale"], [8.4, 8.4, 1.0])
        self.assertEqual(lights["Rim"]["applied_scale"], [3.6, 3.6, 1.0])
        self.assertAlmostEqual(lights["Key"]["reference_area_cm2"], 12.96, places=9)
        self.assertAlmostEqual(lights["Key"]["physical_area_cm2"], 51.84, places=9)
        self.assertAlmostEqual(lights["Fill"]["exposure_renderman"],
                               5.349999904632568 - math.log2(factor), places=9)
        self.assertIn("historical_before_size_correction", rs)
        self.assertAlmostEqual(
            rs["historical_before_size_correction"]["conversion"]["constant_used"],
            1.0358568736784475, places=13)
        self.assertEqual(rs["offline_audit"]["research_render_count"], 16)
        self.assertTrue(rs["offline_audit"]["all_logs_20_render_threads"])
        self.assertEqual(rs["offline_audit"]["supplementary_formal_render_count"], 4)
        self.assertEqual(rs["offline_audit"]["total_render_evidence_count"], 20)
        self.assertTrue(all(info["all_logs_20_render_threads"]
                            for label, info in rs["run_artifacts"].items()
                            if label != "before_formal_published"))
        formal = rs["summary"]["after_formal_exposure_measured"]
        self.assertAlmostEqual(
            formal["max_abs_relative_meanY_difference_vs_historical_arnold_pct"],
            0.026183931454260012, places=8)
        self.assertAlmostEqual(formal["relative_meanY_difference_vs_historical_arnold_pct"]["B"],
                               -0.020215691203140373, places=8)
        self.assertAlmostEqual(formal["relative_meanY_difference_vs_historical_arnold_pct"]["D"],
                               -0.023894291483028685, places=8)
        self.assertTrue(all(v > 0.9997 for v in formal["spatial_pearson"].values()))
        self.assertIn("formal_exposure_measured", rs["conditions"][0])
        self.assertIn("formal_exposure_scale2x_z_unchanged", rs["additivity"])
        self.assertIn("formal_exposure_scale2x_z_unchanged", rs["run_artifacts"])
        audit = rs["supplementary_audit"]
        self.assertEqual(audit["conversion_status"], "measured_validated")
        self.assertTrue(audit["conversion_factor_matches"])
        self.assertEqual(audit["render_count"], 4)
        self.assertTrue(audit["all_logs_20_render_threads"])
        self.assertTrue(audit["thread_guard_all_conditions_ok"])
        self.assertTrue(audit["thread_preflight_verified"])
        self.assertTrue(audit["source_scene_unchanged"])
        self.assertTrue(audit["source_scene_matches_historical"])
        self.assertTrue(audit["all_lights_xy_2x_z_1"])
        self.assertTrue(audit["all_area_normalize_true"])
        self.assertTrue(audit["all_exposures_formal_formula"])
        self.assertTrue(audit["single_mapping_no_double_compensation"])
        self.assertEqual(audit["scale_readback_z_values"], [1.0])
        self.assertEqual(audit["manifest_thread_limits"]["renderman_limit"], 20)
        self.assertTrue(audit["manifest_thread_limits"]["verified_before_render"])

    def test_provenance_and_formal_data_hygiene(self):
        provenance_path = os.path.join(ROOT, "data", "provenance.json")
        provenance_doc = read_json(provenance_path)
        self.assertIn("runs", provenance_doc)
        provenance = provenance_doc["renderers"]["renderman"]
        self.assertEqual(provenance["schema"], "maya_light_lab_renderman_provenance_v1")
        self.assertEqual(provenance["runtime"]["maya_version"], "2027")
        self.assertEqual(provenance["runtime"]["settings"]["thread_limit"], 20)
        self.assertEqual(provenance["standalone_renderman_data_files"], [])
        self.assertIn("measured_directly", provenance["validation_scope"])
        self.assertIn("derived_or_not_directly_measured", provenance["validation_scope"])
        self.assertTrue(any("default areaNormalize=False multi-area measured" in item
                            for item in provenance["validation_scope"]["measured_directly"]))
        self.assertTrue(any("C_R/C_A numeric Lambert kernel ratio derivation" in item
                            for item in provenance["validation_scope"][
                                "derived_or_not_directly_measured"]))
        supp = provenance["supplementary_renders"]
        self.assertEqual(supp["render_count"], 36)
        self.assertEqual(supp["render_breakdown"], {
            "real_size_normalized_formal": 8,
            "real_size_default_size_aligned": 8,
            "geometry_normalized_formal": 8,
            "geometry_default_size_aligned": 8,
            "real_scene_formal": 4,
        })
        self.assertTrue(supp["all_thread_preflight_verified"])
        self.assertTrue(supp["all_logs_20_render_threads"])
        self.assertTrue(supp["all_scales_xy_2x_z_1_physical_4x_reference"])
        self.assertTrue(supp["all_exposures_match_requested_or_formal_formula"])
        self.assertTrue(supp["single_mapping_no_double_compensation"])
        self.assertTrue(supp["all_source_scenes_unchanged"])
        forbidden = ("C:\\", "Users\\", "AppData\\")
        for name in ("mapping.json", "calibration_fit.json", "validation.json",
                     "area_geometry.json", "area_modes.json", "dome_calibration.json",
                     "real_size_validation.json", "real_scene_validation.json",
                     "provenance.json"):
            doc = read_json(os.path.join(ROOT, "data", name))
            if name == "calibration_fit.json":
                payload = doc["per_renderer"]["renderman"]
            else:
                payload = doc["renderers"]["renderman"]
            for text in _strings(payload):
                for bad in forbidden:
                    self.assertNotIn(bad, text, "%s contains forbidden path fragment %r" % (
                        name, bad))
        # No new render was started and no RenderMan-specific data JSON remains.
        self.assertFalse(os.path.isdir(os.path.join(ROOT, "data", "renderman")))


if __name__ == "__main__":
    unittest.main()
