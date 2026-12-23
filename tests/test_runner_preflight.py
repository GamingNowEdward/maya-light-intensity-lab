"""Offline preflight, overwrite-safety and renderer-default tests for experiment runners."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
for path in (ROOT, SCRIPTS):
    if path not in sys.path:
        sys.path.insert(0, path)

from light_lab import cases as lab_cases  # noqa: E402
from light_lab import extract as extract_mod  # noqa: E402
from light_lab import maya_tools as mt  # noqa: E402
import run_dome_experiment as dome_exp  # noqa: E402
import run_experiment as run_exp  # noqa: E402


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def snapshot_tree(path):
    result = {}
    for current, _dirs, files in os.walk(path):
        for name in sorted(files):
            full = os.path.join(current, name)
            rel = os.path.relpath(full, path).replace("\\", "/")
            with open(full, "rb") as handle:
                result[rel] = handle.read()
    return result


def area_case(renderer="redshift", case_id="safe_area_case", **extra):
    case = {
        "id": case_id,
        "renderer": renderer,
        "role": "pilot",
        "intensity": 1.0,
        "exposure": 0.0,
        "light_scale": 1.0,
    }
    case.update(extra)
    return case


def dome_case(renderer="redshift", case_id="safe_dome_case", **extra):
    case = {
        "id": case_id,
        "renderer": renderer,
        "role": "dome_calibration",
        "scene_kind": "illumination",
        "material": "white",
        "color": [1.0, 1.0, 1.0],
        "intensity": 1.0,
        "exposure": 0.0,
        "yaw_world_degrees": 0.0,
        "normalize": True,
    }
    case.update(extra)
    return case


def opt(cmd, flag):
    return cmd[cmd.index(flag) + 1]


def maya_version_from_cmd(cmd):
    for part in str(cmd[0]).replace("\\", "/").split("/"):
        if part in mt.SUPPORTED_MAYA_VERSIONS:
            return part
    return mt.DEFAULT_MAYA_VERSION


def fake_run_process(cmd, cwd, env, log_path, timeout):
    os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
    with open(log_path, "w", encoding="utf-8", errors="replace") as handle:
        handle.write("COMMAND: %r\n" % (cmd,))
    command_text = " ".join(str(part) for part in cmd)
    if "maya_build.py" in command_text or "dome_build.py" in command_text:
        cases_path = opt(cmd, "--cases")
        scene_path = opt(cmd, "--scene-out")
        report_path = opt(cmd, "--report-out")
        with open(cases_path, "r", encoding="utf-8") as handle:
            selected = json.load(handle)
        os.makedirs(os.path.dirname(scene_path), exist_ok=True)
        with open(scene_path, "w", encoding="utf-8") as handle:
            handle.write("offline fake scene\n")
        report = {
            "status": "ok",
            "camera": {"shape": "camShape"},
            "keyframes": [
                {"case_id": case["id"], "frame": index, "requested": {}, "readback": {}}
                for index, case in enumerate(selected, 1)
            ],
            "environment": {"plugin": {"name": "offline_fake"}, "maya_version": maya_version_from_cmd(cmd)},
            "color_management_after": {},
            "texture": None,
        }
        write_json(report_path, report)
    else:
        start = int(opt(cmd, "-s"))
        end = int(opt(cmd, "-e"))
        prefix = opt(cmd, "-im")
        for frame in range(start, end + 1):
            path = "%s.%04d.exr" % (prefix, frame)
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(b"offline fake exr")
    return {
        "command": cmd,
        "cwd": cwd,
        "log_path": log_path,
        "returncode": 0,
        "timed_out": False,
        "spawn_error": None,
        "elapsed_sec": 0.0,
    }


def fake_area_extract(run_dir, oiiotool=None, maya_version=None):
    with open(os.path.join(run_dir, "cases.json"), "r", encoding="utf-8") as handle:
        selected = json.load(handle)
    out_path = os.path.join(run_dir, "json", "measurements_raw.json")
    payload = {
        "schema": "maya_light_lab_measurements_raw_v1",
        "case_count": len(selected),
        "measurements": [],
    }
    write_json(out_path, payload)
    return out_path, payload


TOOL_ATTR_KEYS = {"MAYAPY": "mayapy", "RENDER_EXE": "render_exe", "DEFAULT_OIIOTOOL": "oiio"}


@contextlib.contextmanager
def fake_maya_tools(root, missing=(), probed_version=None, missing_versions=None):
    missing_keys = {TOOL_ATTR_KEYS.get(name, name) for name in missing}
    affected_versions = set(missing_versions or mt.SUPPORTED_MAYA_VERSIONS)
    base = os.path.join(root, "fake_maya_tools")
    paths_by_version = {}
    for version in mt.SUPPORTED_MAYA_VERSIONS:
        version_dir = os.path.join(base, version)
        os.makedirs(version_dir, exist_ok=True)
        paths = {
            "mayapy": os.path.join(version_dir, "mayapy.exe"),
            "render_exe": os.path.join(version_dir, "Render.exe"),
            "oiio": os.path.join(version_dir, "oiiotool.exe"),
        }
        for key, path in paths.items():
            if key in missing_keys and version in affected_versions:
                if os.path.exists(path):
                    os.remove(path)
            else:
                with open(path, "wb") as handle:
                    handle.write(b"offline tool placeholder")
        env_dir = os.path.join(base, "Documents", "maya", version)
        os.makedirs(env_dir, exist_ok=True)
        env_path = os.path.join(env_dir, "Maya.env")
        write_text(env_path, "FAKE_MAYA_ENV_VERSION=%s\n" % version)
        paths["maya_env"] = env_path
        paths_by_version[version] = paths

    def fake_probe(mayapy, timeout=120.0):
        version = None
        if probed_version is not None:
            version = probed_version
        else:
            for candidate, info in paths_by_version.items():
                if (os.path.normcase(os.path.realpath(mayapy))
                        == os.path.normcase(os.path.realpath(info["mayapy"]))):
                    version = candidate
                    break
        if version is None:
            version = mt.DEFAULT_MAYA_VERSION
        api_version = "20270300" if version == "2027" else "20240200"
        return {"version": version, "api_version": api_version,
                "mayapy": mayapy, "returncode": 0}

    def default_for(key):
        return lambda version=mt.DEFAULT_MAYA_VERSION: paths_by_version[
            mt.validate_maya_version(version)][key]

    with mock.patch.object(mt, "default_mayapy_path", default_for("mayapy")), \
            mock.patch.object(mt, "default_render_exe_path", default_for("render_exe")), \
            mock.patch.object(mt, "default_maya_env_path", default_for("maya_env")), \
            mock.patch.object(mt, "default_oiio_path", default_for("oiio")), \
            mock.patch.object(mt, "probe_maya_version", fake_probe):
        yield paths_by_version


@contextlib.contextmanager
def fake_area_tools(root, missing=(), probed_version=None, missing_versions=None):
    with fake_maya_tools(
            root, missing=missing, probed_version=probed_version,
            missing_versions=missing_versions) as paths:
        yield paths


@contextlib.contextmanager
def fake_dome_tools(root, missing=(), probed_version=None, missing_versions=None):
    with fake_maya_tools(
            root, missing=missing, probed_version=probed_version,
            missing_versions=missing_versions) as paths:
        yield paths


@contextlib.contextmanager
def fake_dome_execution(extract_result=None):
    with mock.patch.object(dome_exp, "run_process", fake_run_process), \
            mock.patch.object(dome_exp, "wait_renderer_idle", lambda *a, **k: None), \
            mock.patch.object(dome_exp.ex, "oiiotool_info",
                              lambda *a, **k: {"returncode": 0, "text": "offline"}):
        if extract_result is None:
            yield
        else:
            with mock.patch.object(dome_exp.ex, "oiiotool_convert", lambda *a, **k: []), \
                    mock.patch.object(dome_exp, "read_pfm", lambda *a, **k: (8, 8, [0.5] * 192)), \
                    mock.patch.object(dome_exp, "image_stats",
                                      lambda *a, **k: {"full": {"mean_luma": 0.5}}), \
                    mock.patch.object(dome_exp, "sha256_file", lambda *a, **k: "0" * 64):
                yield


class RendererDefaultSelectionTests(unittest.TestCase):
    def test_area_defaults_follow_phase_cases_and_capabilities(self):
        parser = run_exp.build_parser()
        self.assertEqual(
            parser.parse_args(["--phase", "probe_redshift_default"]).renderers, "redshift")
        self.assertEqual(
            parser.parse_args(["--phase", "calibration_redshift_normalized"]).renderers,
            "redshift")
        self.assertEqual(
            parser.parse_args(["--phase", "probe_redshift_default",
                               "--renderers", "arnold"]).renderers,
            "arnold")
        self.assertEqual(
            run_exp.default_area_renderers(lab_cases.cases_for_phase("probe_redshift_default")),
            ("redshift",))
        self.assertEqual(
            run_exp.default_area_renderers(
                lab_cases.cases_for_phase("calibration_redshift_normalized")),
            ("redshift",))
        self.assertEqual(
            run_exp.default_area_renderers(lab_cases.cases_for_phase("pilot")),
            ("arnold", "redshift", "vray"))
        subset = [area_case("vray", "v"), area_case("redshift", "r")]
        self.assertEqual(run_exp.default_area_renderers(subset), ("redshift", "vray"))
        ineligible = subset + [dome_case("virtual_dome", "d")]
        self.assertEqual(run_exp.default_area_renderers(ineligible), ("redshift", "vray"))

    def test_dome_defaults_follow_cases_and_capabilities(self):
        with open(os.path.join(ROOT, "data", "dome_illumination_cases.json"),
                  "r", encoding="utf-8") as handle:
            all_cases = json.load(handle)
        self.assertEqual(
            dome_exp.default_dome_renderers(all_cases), ("arnold", "redshift", "vray"))
        only_redshift = [case for case in all_cases if case["renderer"] == "redshift"]
        self.assertEqual(dome_exp.default_dome_renderers(only_redshift), ("redshift",))
        ineligible = only_redshift + [area_case("virtual_area", "a")]
        self.assertEqual(dome_exp.default_dome_renderers(ineligible), ("redshift",))


class AreaRunnerSafetyTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-area-safety-")
        self.root = self._temp.name

    def tearDown(self):
        self._temp.cleanup()

    def _protected_dir(self, name, marker_text="old area marker\n", with_marker=True):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        if with_marker:
            write_text(os.path.join(path, ".light_lab_run"), marker_text)
        write_text(os.path.join(path, "keep.txt"), "do not delete\n")
        return path

    def _cases_file(self, name, payload=None, raw=None):
        path = os.path.join(self.root, name)
        if raw is not None:
            write_text(path, raw)
        else:
            write_json(path, payload)
        return path

    def test_missing_tools_and_build_script_preserve_marked_run_dir(self):
        protected = self._protected_dir("area_missing_tools")
        before = snapshot_tree(protected)
        for attr, label in (("MAYAPY", "mayapy"), ("RENDER_EXE", "Render.exe"),
                            ("DEFAULT_OIIOTOOL", "oiiotool")):
            with self.subTest(attr=attr):
                with fake_area_tools(self.root, missing=(attr,)):
                    with self.assertRaises(SystemExit) as caught:
                        run_exp.main(["--phase", "pilot", "--out-dir", protected, "--overwrite"])
                self.assertIn("%s missing" % label, str(caught.exception))
                self.assertEqual(snapshot_tree(protected), before)
        with fake_area_tools(self.root), \
                mock.patch.object(run_exp, "BUILD_SCRIPT",
                                  os.path.join(self.root, "missing_build.py")):
            with self.assertRaises(SystemExit) as caught:
                run_exp.main(["--phase", "pilot", "--out-dir", protected, "--overwrite"])
        self.assertIn("build script missing", str(caught.exception))
        self.assertEqual(snapshot_tree(protected), before)

    def test_invalid_or_missing_custom_cases_preserve_marked_run_dir(self):
        protected = self._protected_dir("area_bad_cases")
        before = snapshot_tree(protected)
        invalid_files = [
            self._cases_file("area_malformed.json", raw="{not json"),
            self._cases_file("area_empty.json", payload=[]),
            self._cases_file("area_bad_intensity.json",
                             payload=[area_case(intensity="not numeric")]),
            self._cases_file("area_unknown_renderer.json",
                             payload=[area_case(renderer="unknown")]),
            self._cases_file("area_duplicate_ids.json",
                             payload=[area_case("redshift", "dup"),
                                      area_case("redshift", "dup")]),
        ]
        with fake_area_tools(self.root):
            for cases_path in invalid_files:
                with self.subTest(cases_path=os.path.basename(cases_path)):
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit) as caught:
                            run_exp.main([
                                "--phase", "custom", "--cases-json", cases_path,
                                "--out-dir", protected, "--overwrite",
                            ])
                    self.assertEqual(caught.exception.code, 2)
                    self.assertTrue(err.getvalue().strip())
                    self.assertEqual(snapshot_tree(protected), before)
            missing = os.path.join(self.root, "does_not_exist.json")
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    run_exp.main([
                        "--phase", "custom", "--cases-json", missing,
                        "--out-dir", protected, "--overwrite",
                    ])
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(snapshot_tree(protected), before)

    def test_explicit_renderer_without_matching_cases_preserves_marked_run_dir(self):
        protected = self._protected_dir("area_no_case_match")
        before = snapshot_tree(protected)
        with fake_area_tools(self.root):
            for phase in ("probe_redshift_default", "calibration_redshift_normalized"):
                with self.subTest(phase=phase):
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit) as caught:
                            run_exp.main([
                                "--phase", phase, "--renderers", "arnold",
                                "--out-dir", protected, "--overwrite",
                            ])
                    self.assertEqual(caught.exception.code, 2)
                    self.assertIn("no matching Area cases", err.getvalue())
                    self.assertEqual(snapshot_tree(protected), before)

    def test_non_run_directory_and_embedded_input_are_preserved(self):
        non_run = self._protected_dir("area_non_run", with_marker=False)
        non_run_before = snapshot_tree(non_run)
        protected = self._protected_dir("area_input_inside")
        inside_cases = os.path.join(protected, "input_cases.json")
        write_json(inside_cases, [area_case()])
        inside_before = snapshot_tree(protected)
        with fake_area_tools(self.root):
            with self.assertRaises(SystemExit) as caught:
                run_exp.main(["--phase", "pilot", "--out-dir", non_run, "--overwrite"])
            self.assertIn("refusing to overwrite non-run directory without marker",
                          str(caught.exception))
            self.assertEqual(snapshot_tree(non_run), non_run_before)
            with self.assertRaises(SystemExit) as caught:
                run_exp.main([
                    "--phase", "custom", "--cases-json", inside_cases,
                    "--out-dir", protected, "--overwrite",
                ])
            self.assertIn("containing input", str(caught.exception))
            self.assertEqual(snapshot_tree(protected), inside_before)

    def test_extract_only_preserves_marked_run_dir_without_render_preflight(self):
        protected = self._protected_dir("area_extract_only")
        before = snapshot_tree(protected)
        calls = []

        def extract(run_dir, oiiotool=None, maya_version=None):
            calls.append((run_dir, oiiotool))
            return os.path.join(run_dir, "json", "measurements_raw.json"), {"case_count": 3}

        with fake_area_tools(self.root, missing=("MAYAPY", "RENDER_EXE", "DEFAULT_OIIOTOOL")), \
                mock.patch.object(run_exp, "extract_run", extract), \
                mock.patch.object(run_exp, "cases_for_phase",
                                  side_effect=AssertionError("cases must not be loaded")):
            with contextlib.redirect_stdout(io.StringIO()):
                status = run_exp.main([
                    "--phase", "probe_redshift_default", "--extract-only",
                    "--out-dir", protected, "--overwrite",
                ])
        self.assertEqual(status, 0)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], os.path.abspath(protected))
        self.assertEqual(snapshot_tree(protected), before)

    def test_successful_phase_run_overwrites_marked_run_and_defaults_to_redshift(self):
        protected = self._protected_dir("area_success")
        with fake_area_tools(self.root), \
                mock.patch.object(run_exp, "run_process", fake_run_process), \
                mock.patch.object(run_exp, "wait_renderer_idle", lambda *a, **k: None), \
                mock.patch.object(run_exp, "extract_run", fake_area_extract):
            with contextlib.redirect_stdout(io.StringIO()):
                status = run_exp.main([
                    "--phase", "probe_redshift_default",
                    "--out-dir", protected, "--overwrite",
                    "--width", "8", "--height", "8",
                ])
        self.assertEqual(status, 0)
        self.assertFalse(os.path.exists(os.path.join(protected, "keep.txt")))
        self.assertTrue(os.path.isfile(os.path.join(protected, ".light_lab_run")))
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["maya_version"], "2024")
        self.assertEqual(manifest["maya_version_actual"], "2024")
        self.assertEqual(manifest["tools"]["sources"], {
            "mayapy": "version-default", "render_exe": "version-default",
            "maya_env": "version-default", "oiio": "version-default"})
        self.assertTrue(os.path.isfile(os.path.join(protected, "app_build", "2024", "Maya.env")))
        self.assertEqual(list(manifest["renderers"]), ["redshift"])
        self.assertEqual(manifest["measurement_count"], 8)
        with open(os.path.join(protected, "cases.json"), "r", encoding="utf-8") as handle:
            written = json.load(handle)
        self.assertEqual(len(written), 8)
        self.assertEqual({case["renderer"] for case in written}, {"redshift"})
        self.assertTrue(os.path.isfile(
            os.path.join(protected, "input", "cases_redshift.json")))
        self.assertFalse(os.path.exists(
            os.path.join(protected, "input", "cases_arnold.json")))


class DomeRunnerSafetyTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-dome-safety-")
        self.root = self._temp.name

    def tearDown(self):
        self._temp.cleanup()

    def _protected_dir(self, name, marker_text="old dome marker\n", with_marker=True):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        if with_marker:
            write_text(os.path.join(path, ".light_lab_run"), marker_text)
        write_text(os.path.join(path, "keep.txt"), "do not delete\n")
        return path

    def _write(self, name, payload=None, raw=None):
        path = os.path.join(self.root, name)
        if raw is not None:
            write_text(path, raw)
        else:
            write_json(path, payload)
        return path

    def test_missing_tools_and_build_script_preserve_marked_run_dir(self):
        cases_path = self._write("valid_dome_cases.json", [dome_case()])
        protected = self._protected_dir("dome_missing_tools")
        before = snapshot_tree(protected)
        for attr, label in (("MAYAPY", "mayapy"), ("RENDER_EXE", "Render.exe"),
                            ("DEFAULT_OIIOTOOL", "oiiotool")):
            with self.subTest(attr=attr):
                with fake_dome_tools(self.root, missing=(attr,)):
                    with self.assertRaises(SystemExit) as caught:
                        dome_exp.main([
                            "--cases", cases_path, "--out-dir", protected, "--overwrite",
                        ])
                self.assertIn("%s missing" % label, str(caught.exception))
                self.assertEqual(snapshot_tree(protected), before)
        with fake_dome_tools(self.root), \
                mock.patch.object(dome_exp, "BUILD_SCRIPT",
                                  os.path.join(self.root, "missing_dome_build.py")):
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", cases_path, "--out-dir", protected, "--overwrite",
                ])
        self.assertIn("build script missing", str(caught.exception))
        self.assertEqual(snapshot_tree(protected), before)

    def test_invalid_cases_missing_hdr_and_no_matching_renderer_preserve_run_dir(self):
        protected = self._protected_dir("dome_bad_preflight")
        before = snapshot_tree(protected)
        invalid_files = [
            self._write("dome_malformed.json", raw="{not json"),
            self._write("dome_empty.json", payload=[]),
            self._write("dome_bad_material.json", [dome_case(material="bogus")]),
            self._write("dome_unknown_renderer.json", [dome_case(renderer="unknown")]),
            self._write("dome_orientation_bad.json",
                        [dome_case(scene_kind="orientation", material="white")]),
        ]
        hdri_cases = self._write(
            "dome_hdri_cases.json",
            [dome_case(material="hdri", color=[1.0, 1.0, 1.0])])
        valid_cases = self._write("dome_valid_redshift.json", [dome_case()])
        with fake_dome_tools(self.root):
            for cases_path in invalid_files:
                with self.subTest(cases_path=os.path.basename(cases_path)):
                    with contextlib.redirect_stderr(io.StringIO()) as err:
                        with self.assertRaises(SystemExit) as caught:
                            dome_exp.main([
                                "--cases", cases_path, "--out-dir", protected, "--overwrite",
                            ])
                    self.assertEqual(caught.exception.code, 2)
                    self.assertTrue(err.getvalue().strip())
                    self.assertEqual(snapshot_tree(protected), before)
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", hdri_cases, "--out-dir", protected, "--overwrite",
                ])
            self.assertIn("HDRI cases require --hdr", str(caught.exception))
            self.assertEqual(snapshot_tree(protected), before)
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", hdri_cases, "--hdr", os.path.join(self.root, "missing.hdr"),
                    "--out-dir", protected, "--overwrite",
                ])
            self.assertIn("HDRI file missing", str(caught.exception))
            self.assertEqual(snapshot_tree(protected), before)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                with self.assertRaises(SystemExit) as caught:
                    dome_exp.main([
                        "--cases", valid_cases, "--renderers", "arnold",
                        "--out-dir", protected, "--overwrite",
                    ])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("no matching Dome cases", err.getvalue())
            self.assertEqual(snapshot_tree(protected), before)

    def test_non_run_directory_and_embedded_inputs_are_preserved(self):
        non_run = self._protected_dir("dome_non_run", with_marker=False)
        non_run_before = snapshot_tree(non_run)
        protected = self._protected_dir("dome_input_inside")
        inside_cases = os.path.join(protected, "input_cases.json")
        write_json(inside_cases, [dome_case()])
        inside_before = snapshot_tree(protected)
        with fake_dome_tools(self.root):
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", inside_cases, "--out-dir", non_run, "--overwrite",
                ])
            # The input is outside non_run, so marker protection is reached.
            self.assertIn("refusing to overwrite non-run directory without marker",
                          str(caught.exception))
            self.assertEqual(snapshot_tree(non_run), non_run_before)
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", inside_cases, "--out-dir", protected, "--overwrite",
                ])
            self.assertIn("containing input", str(caught.exception))
            self.assertEqual(snapshot_tree(protected), inside_before)

        hdr_protected = self._protected_dir("dome_hdr_inside")
        hdr_inside = os.path.join(hdr_protected, "studio.hdr")
        write_text(hdr_inside, "offline placeholder hdr\n")
        hdr_cases = self._write("dome_hdri_external_cases.json",
                                [dome_case(material="hdri")])
        hdr_before = snapshot_tree(hdr_protected)
        with fake_dome_tools(self.root):
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", hdr_cases, "--hdr", hdr_inside,
                    "--out-dir", hdr_protected, "--overwrite",
                ])
        self.assertIn("containing input", str(caught.exception))
        self.assertEqual(snapshot_tree(hdr_protected), hdr_before)

    def test_hdr_inspection_failures_preserve_marked_run_dir(self):
        protected = self._protected_dir("dome_hdr_inspection_failure")
        before = snapshot_tree(protected)
        hdr_path = self._write("inspection_failure.hdr", raw="offline placeholder hdr\n")
        hdri_cases = self._write(
            "dome_hdr_inspection_cases.json", [dome_case(material="hdri")])
        failures = (
            ("nonzero", mock.Mock(returncode=1, stdout="", stderr="corrupt HDR data"), None),
            ("timeout", None, subprocess.TimeoutExpired(cmd=["oiiotool"], timeout=60)),
            ("exec_error", None, OSError("offline oiiotool execution failure")),
        )
        with fake_dome_tools(self.root):
            for label, result, error in failures:
                with self.subTest(label=label):
                    if error is not None:
                        fake_proc = mock.Mock(side_effect=error)
                    else:
                        fake_proc = mock.Mock(return_value=result)
                    with mock.patch.object(dome_exp.subprocess, "run", fake_proc):
                        with self.assertRaises(SystemExit) as caught:
                            dome_exp.main([
                                "--cases", hdri_cases, "--hdr", hdr_path,
                                "--out-dir", protected, "--overwrite",
                            ])
                    self.assertIn("HDRI inspection failed", str(caught.exception))
                    self.assertEqual(snapshot_tree(protected), before)

    def test_valid_hdr_inspection_allows_successful_marked_run_overwrite(self):
        valid_cases = self._write(
            "dome_hdr_success_cases.json",
            [dome_case(case_id="safe_hdri_case", material="hdri")])
        hdr_path = self._write("valid_studio.hdr", raw="offline placeholder hdr\n")
        protected = self._protected_dir("dome_hdr_success")
        fake_info = mock.Mock(returncode=0, stdout="512x256, 3 channel, float32\n", stderr="")
        with fake_dome_tools(self.root), fake_dome_execution(extract_result=True), \
                mock.patch.object(dome_exp.subprocess, "run", return_value=fake_info):
            with contextlib.redirect_stdout(io.StringIO()):
                status = dome_exp.main([
                    "--cases", valid_cases, "--hdr", hdr_path,
                    "--out-dir", protected, "--overwrite",
                    "--width", "8", "--height", "8",
                ])
        self.assertEqual(status, 0)
        self.assertFalse(os.path.exists(os.path.join(protected, "keep.txt")))
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["measurement_count"], 1)
        self.assertEqual(manifest["hdr_asset"]["basename"], "valid_studio.hdr")
        self.assertEqual(manifest["hdr_asset"]["width"], 512)
        self.assertEqual(manifest["hdr_asset"]["height"], 256)
        self.assertEqual(manifest["hdr_asset"]["channels"], 3)
        self.assertEqual(manifest["hdr_asset"]["format_description"], "float32")
        self.assertEqual(list(manifest["groups"]), ["redshift_hdri"])

    def test_successful_run_overwrites_marked_run_and_defaults_to_case_renderers(self):
        valid_cases = self._write("dome_success_cases.json", [dome_case()])
        protected = self._protected_dir("dome_success")
        with fake_dome_tools(self.root), fake_dome_execution(extract_result=True):
            with contextlib.redirect_stdout(io.StringIO()):
                status = dome_exp.main([
                    "--cases", valid_cases, "--out-dir", protected, "--overwrite",
                    "--width", "8", "--height", "8",
                ])
        self.assertEqual(status, 0)
        self.assertFalse(os.path.exists(os.path.join(protected, "keep.txt")))
        with open(os.path.join(protected, ".light_lab_run"), "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "maya dome calibration run dir\n")
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["maya_version"], "2024")
        self.assertEqual(manifest["maya_version_actual"], "2024")
        self.assertTrue(os.path.isfile(os.path.join(protected, "app_render", "2024", "Maya.env")))
        self.assertEqual(manifest["measurement_count"], 1)
        self.assertEqual(list(manifest["groups"]), ["redshift_constant"])
        with open(os.path.join(protected, "json", "measurements_raw.json"),
                  "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(payload["case_count"], 1)
        self.assertEqual([record["renderer"] for record in payload["measurements"]],
                         ["redshift"])


class MayaVersionRunnerTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-version-safety-")
        self.root = self._temp.name

    def tearDown(self):
        self._temp.cleanup()

    def _protected_dir(self, name, marker_text="old version marker\n"):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        write_text(os.path.join(path, ".light_lab_run"), marker_text)
        write_text(os.path.join(path, "keep.txt"), "do not delete\n")
        return path

    def _write_cases(self, name, payload):
        path = os.path.join(self.root, name)
        write_json(path, payload)
        return path

    def test_area_2027_uses_version_paths_records_versions_and_copies_env(self):
        cases_path = self._write_cases("area_2027.json", [area_case("arnold", "area_2027_case")])
        protected = self._protected_dir("area_2027")
        calls = []

        def extract(run_dir, oiiotool=None, maya_version=None):
            calls.append(oiiotool)
            return fake_area_extract(run_dir, oiiotool=oiiotool)

        with fake_area_tools(self.root) as tool_paths, \
                mock.patch.object(run_exp, "run_process", fake_run_process), \
                mock.patch.object(run_exp, "wait_renderer_idle", lambda *a, **k: None), \
                mock.patch.object(run_exp, "extract_run", extract), \
                contextlib.redirect_stdout(io.StringIO()):
            status = run_exp.main([
                "--phase", "custom", "--cases-json", cases_path,
                "--renderers", "arnold", "--maya-version", "2027",
                "--out-dir", protected, "--overwrite", "--width", "8", "--height", "8",
            ])
        self.assertEqual(status, 0)
        expected = tool_paths["2027"]
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["maya_version"], "2027")
        self.assertEqual(manifest["maya_version_actual"], "2027")
        self.assertEqual(manifest["maya_api_version_actual"], "20270300")
        for key in ("mayapy", "render_exe", "maya_env", "oiio"):
            self.assertEqual(manifest["tools"][key], expected[key])
            self.assertEqual(manifest["tools"]["sources"][key], "version-default")
        for app_kind in ("build", "render"):
            info = manifest["app_dirs"][app_kind]
            self.assertEqual(info["maya_version"], "2027")
            self.assertEqual(info["version_dir"], os.path.join(protected, "app_" + app_kind, "2027"))
            self.assertTrue(info["maya_env_copied"])
            env_path = os.path.join(protected, "app_" + app_kind, "2027", "Maya.env")
            with open(env_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "FAKE_MAYA_ENV_VERSION=2027\n")
            self.assertFalse(os.path.exists(os.path.join(protected, "app_" + app_kind, "2024")))
        self.assertEqual(manifest["processes"]["build_arnold"]["command"][0], expected["mayapy"])
        self.assertEqual(manifest["processes"]["render_arnold"]["command"][0], expected["render_exe"])
        self.assertEqual(manifest["renderers"]["arnold"]["build_maya_version"], "2027")
        self.assertEqual(calls, [expected["oiio"]])

    def test_dome_2027_uses_version_paths_records_versions_and_copies_env(self):
        cases_path = self._write_cases("dome_2027.json", [dome_case("redshift", "dome_2027_case")])
        protected = self._protected_dir("dome_2027")
        seen = {}

        def fake_info(oiiotool, exr_path, timeout=60):
            seen["info"] = oiiotool
            return {"returncode": 0, "text": "offline"}

        def fake_convert(oiiotool, exr_path, pfm_path, timeout=120):
            seen["convert"] = oiiotool
            return []

        with fake_dome_tools(self.root) as tool_paths, \
                fake_dome_execution(), \
                mock.patch.object(dome_exp.ex, "oiiotool_info", fake_info), \
                mock.patch.object(dome_exp.ex, "oiiotool_convert", fake_convert), \
                mock.patch.object(dome_exp, "read_pfm", lambda *a, **k: (8, 8, [0.5] * 192)), \
                mock.patch.object(dome_exp, "image_stats",
                                  lambda *a, **k: {"full": {"mean_luma": 0.5}}), \
                mock.patch.object(dome_exp, "sha256_file", lambda *a, **k: "0" * 64), \
                contextlib.redirect_stdout(io.StringIO()):
            status = dome_exp.main([
                "--cases", cases_path, "--out-dir", protected, "--overwrite",
                "--width", "8", "--height", "8", "--maya-version", "2027",
            ])
        self.assertEqual(status, 0)
        expected = tool_paths["2027"]
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["maya_version"], "2027")
        self.assertEqual(manifest["maya_version_actual"], "2027")
        for key in ("mayapy", "render_exe", "maya_env", "oiio"):
            self.assertEqual(manifest["tools"][key], expected[key])
            self.assertEqual(manifest["tools"]["sources"][key], "version-default")
        for app_kind in ("build", "render"):
            self.assertEqual(manifest["app_dirs"][app_kind]["maya_version"], "2027")
            env_path = os.path.join(protected, "app_" + app_kind, "2027", "Maya.env")
            with open(env_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "FAKE_MAYA_ENV_VERSION=2027\n")
        self.assertEqual(
            manifest["processes"]["build_redshift_constant"]["command"][0], expected["mayapy"])
        frame_proc = manifest["processes"]["render_redshift_constant"]["frame_processes"][0]
        self.assertEqual(frame_proc["command"][0], expected["render_exe"])
        self.assertEqual(manifest["groups"]["redshift_constant"]["build_maya_version"], "2027")
        self.assertEqual(seen, {"info": expected["oiio"], "convert": expected["oiio"]})

    def test_version_mismatch_preserves_area_and_dome_run_dirs(self):
        area_cases = self._write_cases("area_mismatch.json", [area_case("arnold")])
        area_protected = self._protected_dir("area_mismatch")
        area_before = snapshot_tree(area_protected)
        with fake_area_tools(self.root, probed_version="2024"):
            with self.assertRaises(SystemExit) as caught:
                run_exp.main([
                    "--phase", "custom", "--cases-json", area_cases,
                    "--renderers", "arnold", "--maya-version", "2027",
                    "--out-dir", area_protected, "--overwrite",
                ])
        self.assertIn("Maya version mismatch", str(caught.exception))
        self.assertIn("requested 2027", str(caught.exception))
        self.assertIn("2024", str(caught.exception))
        self.assertEqual(snapshot_tree(area_protected), area_before)

        dome_cases = self._write_cases("dome_mismatch.json", [dome_case()])
        dome_protected = self._protected_dir("dome_mismatch")
        dome_before = snapshot_tree(dome_protected)
        with fake_dome_tools(self.root, probed_version="2024"):
            with self.assertRaises(SystemExit) as caught:
                dome_exp.main([
                    "--cases", dome_cases, "--out-dir", dome_protected,
                    "--overwrite", "--maya-version", "2027",
                ])
        self.assertIn("Maya version mismatch", str(caught.exception))
        self.assertIn("requested 2027", str(caught.exception))
        self.assertEqual(snapshot_tree(dome_protected), dome_before)

    def test_explicit_overrides_are_used_and_explicit_missing_env_fails_safely(self):
        custom = os.path.join(self.root, "custom_tools", "2027")
        os.makedirs(custom, exist_ok=True)
        custom_mayapy = os.path.join(custom, "custom_mayapy.exe")
        custom_render = os.path.join(custom, "CustomRender.exe")
        custom_oiio = os.path.join(custom, "custom_oiiotool.exe")
        custom_env = os.path.join(custom, "CustomMaya.env")
        for path in (custom_mayapy, custom_render, custom_oiio):
            with open(path, "wb") as handle:
                handle.write(b"custom offline tool")
        write_text(custom_env, "CUSTOM_MAYA_ENV=2027\n")
        cases_path = self._write_cases("area_overrides.json", [area_case("arnold", "override_case")])
        protected = self._protected_dir("area_overrides")
        calls = []

        def extract(run_dir, oiiotool=None, maya_version=None):
            calls.append(oiiotool)
            return fake_area_extract(run_dir, oiiotool=oiiotool)

        with fake_area_tools(self.root, probed_version="2027"), \
                mock.patch.object(run_exp, "run_process", fake_run_process), \
                mock.patch.object(run_exp, "wait_renderer_idle", lambda *a, **k: None), \
                mock.patch.object(run_exp, "extract_run", extract), \
                contextlib.redirect_stdout(io.StringIO()):
            status = run_exp.main([
                "--phase", "custom", "--cases-json", cases_path,
                "--renderers", "arnold", "--maya-version", "2027",
                "--mayapy", custom_mayapy, "--render-exe", custom_render,
                "--maya-env", custom_env, "--oiio", custom_oiio,
                "--out-dir", protected, "--overwrite", "--width", "8", "--height", "8",
            ])
        self.assertEqual(status, 0)
        with open(os.path.join(protected, "json", "render_manifest.json"),
                  "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        expected = {
            "mayapy": os.path.abspath(custom_mayapy),
            "render_exe": os.path.abspath(custom_render),
            "maya_env": os.path.abspath(custom_env),
            "oiio": os.path.abspath(custom_oiio),
        }
        for key, value in expected.items():
            self.assertEqual(manifest["tools"][key], value)
            self.assertEqual(manifest["tools"]["sources"][key], "override")
        self.assertEqual(manifest["processes"]["build_arnold"]["command"][0], expected["mayapy"])
        self.assertEqual(manifest["processes"]["render_arnold"]["command"][0], expected["render_exe"])
        self.assertEqual(calls, [expected["oiio"]])
        self.assertEqual(manifest["app_dirs"]["build"]["maya_version"], "2027")
        env_path = os.path.join(protected, "app_build", "2027", "Maya.env")
        with open(env_path, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "CUSTOM_MAYA_ENV=2027\n")

        missing_protected = self._protected_dir("area_missing_explicit_env")
        missing_before = snapshot_tree(missing_protected)
        with fake_area_tools(self.root):
            with self.assertRaises(SystemExit) as caught:
                run_exp.main([
                    "--phase", "custom", "--cases-json", cases_path,
                    "--renderers", "arnold", "--maya-version", "2027",
                    "--maya-env", os.path.join(self.root, "missing.env"),
                    "--out-dir", missing_protected, "--overwrite",
                ])
        self.assertIn("Maya.env missing", str(caught.exception))
        self.assertEqual(snapshot_tree(missing_protected), missing_before)

    def test_missing_2027_tool_does_not_fall_back_to_2024(self):
        cases_path = self._write_cases("area_no_fallback.json", [area_case("arnold")])
        protected = self._protected_dir("area_no_fallback")
        before = snapshot_tree(protected)
        with fake_area_tools(
                self.root, missing=("DEFAULT_OIIOTOOL",),
                missing_versions=("2027",)) as tool_paths:
            self.assertTrue(os.path.isfile(tool_paths["2024"]["oiio"]))
            self.assertFalse(os.path.isfile(tool_paths["2027"]["oiio"]))
            with self.assertRaises(SystemExit) as caught:
                run_exp.main([
                    "--phase", "custom", "--cases-json", cases_path,
                    "--renderers", "arnold", "--maya-version", "2027",
                    "--out-dir", protected, "--overwrite",
                ])
        self.assertIn("oiiotool missing: %s" % tool_paths["2027"]["oiio"],
                      str(caught.exception))
        self.assertEqual(snapshot_tree(protected), before)

    def test_extract_only_forwards_version_state_without_maya_probe(self):
        protected = self._protected_dir("area_extract_2027")
        before = snapshot_tree(protected)
        calls = []
        custom_oiio = os.path.join(self.root, "custom_extract_oiio.exe")
        with open(custom_oiio, "wb") as handle:
            handle.write(b"offline custom oiio")

        def extract(run_dir, oiiotool=None, maya_version=None):
            calls.append((run_dir, oiiotool, maya_version))
            return os.path.join(run_dir, "json", "measurements_raw.json"), {"case_count": 1}

        with fake_area_tools(self.root, missing=("MAYAPY", "RENDER_EXE")), \
                mock.patch.object(mt, "probe_maya_version",
                                  side_effect=AssertionError("extract-only must not probe Maya")), \
                mock.patch.object(run_exp, "extract_run", extract), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--maya-version", "2027", "--out-dir", protected, "--overwrite",
            ]), 0)
            self.assertEqual(run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--out-dir", protected, "--overwrite",
            ]), 0)
            self.assertEqual(run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--oiio", custom_oiio, "--out-dir", protected, "--overwrite",
            ]), 0)
        self.assertEqual(calls, [
            (os.path.abspath(protected), None, "2027"),
            (os.path.abspath(protected), None, None),
            (os.path.abspath(protected), os.path.abspath(custom_oiio), None),
        ])
        self.assertEqual(snapshot_tree(protected), before)

    def _make_extract_run_dir(self, name, version=None, legacy=False):
        run_dir = os.path.join(self.root, name)
        os.makedirs(os.path.join(run_dir, "renders", "arnold"), exist_ok=True)
        os.makedirs(os.path.join(run_dir, "json"), exist_ok=True)
        exr_path = os.path.join(run_dir, "renders", "arnold", "raw.0001.exr")
        with open(exr_path, "wb") as handle:
            handle.write(b"offline exr placeholder")
        build_report_path = os.path.join(run_dir, "json", "build_report_arnold.json")
        write_json(build_report_path, {
            "status": "ok",
            "environment": {"plugin": {"name": "offline_fake"}, "renderer_settings": {}},
            "keyframes": [{
                "case_id": "extract_case", "frame": 1,
                "requested": {"intensity": 100.0, "exposure": 0.0},
                "readback": {"intensity": 100.0},
            }],
        })
        manifest = {
            "schema": "maya_light_lab_render_manifest_v1",
            "phase": "custom",
            "renderers": {
                "arnold": {
                    "resolution": [8, 8],
                    "scene": os.path.join(run_dir, "scenes", "arnold.ma"),
                    "build_report": build_report_path,
                    "frame_count": 1,
                    "files": {"extract_case": exr_path},
                    "exr_files": [exr_path],
                    "render_log": os.path.join(run_dir, "logs", "render_arnold.log"),
                },
            },
        }
        if not legacy:
            manifest["maya_version"] = version or "2024"
            manifest["maya_version_actual"] = version or "2024"
        write_json(os.path.join(run_dir, "json", "render_manifest.json"), manifest)
        write_json(os.path.join(run_dir, "cases.json"), [{
            "id": "extract_case", "renderer": "arnold", "role": "smoke",
            "intensity": 100.0, "exposure": 0.0, "light_scale": 1.0,
        }])
        return run_dir

    def test_extract_only_real_extract_inherits_manifest_version_and_protects_outputs(self):
        run_2027 = self._make_extract_run_dir("extract_real_2027", version="2027")
        run_legacy = self._make_extract_run_dir("extract_real_legacy", legacy=True)
        conversions = []

        def fake_info(oiiotool, exr_path, timeout=60):
            return {"command": [oiiotool, "--info", exr_path], "returncode": 0,
                    "text": "offline"}

        def fake_convert(oiiotool, exr_path, pfm_path, timeout=120):
            conversions.append(oiiotool)
            return [oiiotool, exr_path, "-o", pfm_path]

        fake_patches = (
            mock.patch.object(extract_mod, "oiiotool_info", fake_info),
            mock.patch.object(extract_mod, "oiiotool_convert", fake_convert),
            mock.patch.object(extract_mod, "native_effective", lambda case: 100.0),
            mock.patch.object(extract_mod, "read_pfm", lambda *a, **k: (8, 8, [0.5] * 192)),
            mock.patch.object(extract_mod, "image_stats",
                              lambda *a, **k: {"full": {"mean_luma": 0.5}}),
            mock.patch.object(mt, "probe_maya_version",
                              side_effect=AssertionError("extract-only must not probe Maya")),
        )
        with fake_area_tools(self.root, missing=("MAYAPY", "RENDER_EXE")) as tool_paths, \
                contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            for patcher in fake_patches:
                stack.enter_context(patcher)
            self.assertEqual(run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--out-dir", run_2027,
            ]), 0)
            self.assertEqual(conversions, [tool_paths["2027"]["oiio"]])
            with open(os.path.join(run_2027, "json", "measurements_raw.json"),
                      "r", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["oiiotool"], tool_paths["2027"]["oiio"])

            conversions.clear()
            self.assertEqual(run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--out-dir", run_legacy,
            ]), 0)
            self.assertEqual(conversions, [tool_paths["2024"]["oiio"]])

            custom_oiio = os.path.join(self.root, "custom_extract_tool.exe")
            with open(custom_oiio, "wb") as handle:
                handle.write(b"custom offline tool")
            custom_run = self._make_extract_run_dir("extract_real_custom", version="2027")
            conversions.clear()
            with mock.patch.object(
                    mt, "default_oiio_path",
                    side_effect=AssertionError("explicit --oiio must not resolve default")):
                self.assertEqual(run_exp.main([
                    "--phase", "probe_redshift_default", "--extract-only",
                    "--oiio", custom_oiio, "--out-dir", custom_run,
                ]), 0)
            self.assertEqual(conversions, [os.path.abspath(custom_oiio)])
            with open(os.path.join(custom_run, "json", "measurements_raw.json"),
                      "r", encoding="utf-8") as handle:
                self.assertEqual(
                    json.load(handle)["oiiotool"], os.path.abspath(custom_oiio))

        conflict_run = self._make_extract_run_dir("extract_real_conflict", version="2027")
        write_json(os.path.join(conflict_run, "json", "measurements_raw.json"),
                   {"sentinel": "old measurements"})
        write_text(os.path.join(conflict_run, "pfm", "arnold", "extract_case.pfm"),
                   "old pfm\n")
        conflict_before = snapshot_tree(conflict_run)
        with fake_area_tools(self.root), \
                mock.patch.object(extract_mod, "oiiotool_convert",
                                  side_effect=AssertionError("conflict must fail before conversion")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            status = run_exp.main([
                "--phase", "probe_redshift_default", "--extract-only",
                "--maya-version", "2024", "--out-dir", conflict_run,
            ])
        self.assertEqual(status, 1)
        self.assertIn("Maya version conflict", err.getvalue())
        self.assertEqual(snapshot_tree(conflict_run), conflict_before)


if __name__ == "__main__":
    unittest.main()
