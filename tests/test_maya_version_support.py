"""Offline tests for versioned Maya tool resolution, probing and lookdev entry points."""

from __future__ import annotations

import contextlib
import io
import json
import os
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

from light_lab import extract as extract_mod  # noqa: E402
from light_lab import maya_tools as mt  # noqa: E402
import run_dome_experiment as dome_exp  # noqa: E402
import run_experiment as run_exp  # noqa: E402
import run_lookdev_test as lookdev  # noqa: E402


def write_text(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def snapshot_tree(path):
    result = {}
    for current, _dirs, files in os.walk(path):
        for name in sorted(files):
            full = os.path.join(current, name)
            rel = os.path.relpath(full, path).replace("\\", "/")
            with open(full, "rb") as handle:
                result[rel] = handle.read()
    return result


def opt(cmd, flag):
    return cmd[cmd.index(flag) + 1]


class MayaToolResolutionTests(unittest.TestCase):
    def test_default_paths_are_versioned_without_cross_version_fallback(self):
        for version in mt.SUPPORTED_MAYA_VERSIONS:
            with self.subTest(version=version):
                paths = mt.default_tool_paths(version)
                self.assertEqual(
                    paths["mayapy"],
                    r"C:\Program Files\Autodesk\Maya%s\bin\mayapy.exe" % version)
                self.assertEqual(
                    paths["render_exe"],
                    r"C:\Program Files\Autodesk\Maya%s\bin\Render.exe" % version)
                self.assertEqual(
                    paths["oiio"],
                    r"C:\Program Files\Autodesk\Arnold\maya%s\bin\oiiotool.exe" % version)
                self.assertEqual(
                    paths["maya_env"],
                    os.path.join(os.path.expanduser("~"), "Documents", "maya", version, "Maya.env"))
        paths_2027 = mt.default_tool_paths("2027")
        self.assertNotIn("2024", paths_2027["mayapy"])
        self.assertNotIn("2024", paths_2027["oiio"])
        self.assertEqual(mt.DEFAULT_MAYA_VERSION, "2024")

    def test_resolve_toolchain_applies_explicit_overrides(self):
        defaults_2027 = mt.resolve_toolchain("2027")
        self.assertEqual(defaults_2027["maya_version"], "2027")
        self.assertEqual(defaults_2027["mayapy"], mt.default_mayapy_path("2027"))
        self.assertEqual(set(defaults_2027["sources"].values()), {"version-default"})
        self.assertFalse(defaults_2027["explicit_maya_env"])

        overrides = {
            "mayapy": os.path.join("C:\\", "custom", "mayapy.exe"),
            "render_exe": os.path.join("C:\\", "custom", "Render.exe"),
            "maya_env": os.path.join("C:\\", "custom", "Maya.env"),
            "oiio": os.path.join("C:\\", "custom", "oiiotool.exe"),
        }
        toolchain = mt.resolve_toolchain("2027", **overrides)
        for key, value in overrides.items():
            self.assertEqual(toolchain[key], os.path.abspath(os.path.expanduser(value)))
            self.assertEqual(toolchain["sources"][key], "override")
        self.assertTrue(toolchain["explicit_maya_env"])

        for bad_version in ("2023", "2025", "", None):
            with self.assertRaises(ValueError):
                mt.resolve_toolchain(bad_version)
        for key in overrides:
            with self.assertRaises(ValueError):
                mt.resolve_toolchain("2027", **{key: "  "})

    def test_prepare_profile_dir_uses_version_directory_and_copies_only_resolved_env(self):
        with tempfile.TemporaryDirectory(prefix="light-lab-profile-") as root:
            env_2027 = os.path.join(root, "Documents", "maya", "2027", "Maya.env")
            write_text(env_2027, "PROFILE_ENV_2027=1\n")
            app_dir = os.path.join(root, "app_build")
            info = mt.prepare_profile_dir(app_dir, "2027", env_2027)
            self.assertEqual(info["maya_version"], "2027")
            self.assertEqual(info["version_dir"], os.path.join(app_dir, "2027"))
            self.assertTrue(info["maya_env_copied"])
            target = os.path.join(app_dir, "2027", "Maya.env")
            with open(target, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "PROFILE_ENV_2027=1\n")
            self.assertFalse(os.path.exists(os.path.join(app_dir, "2024")))

            missing_dir = os.path.join(root, "app_render")
            missing = mt.prepare_profile_dir(missing_dir, "2027", None)
            self.assertFalse(missing["maya_env_copied"])
            self.assertFalse(os.path.exists(os.path.join(missing_dir, "2027", "Maya.env")))
            self.assertFalse(os.path.exists(os.path.join(missing_dir, "2024")))

    def test_version_matching_helpers(self):
        self.assertEqual(mt.version_year("2027"), "2027")
        self.assertEqual(mt.version_year("2027.1"), "2027")
        self.assertEqual(mt.version_year("2024"), "2024")
        self.assertIsNone(mt.version_year("unknown"))
        self.assertEqual(mt.ensure_maya_version("2027", "2027.1", source="test"), "2027.1")
        with self.assertRaises(mt.MayaToolError) as caught:
            mt.ensure_maya_version("2027", "2024", source="test")
        self.assertIn("Maya version mismatch", str(caught.exception))
        self.assertIn("requested 2027", str(caught.exception))

        report = {"environment": {"maya_version": "2027"}}
        self.assertEqual(
            mt.verify_build_report_version(report, "2027", renderer="arnold"), "2027")
        with self.assertRaises(mt.MayaToolError):
            mt.verify_build_report_version(
                {"environment": {"maya_version": "2024"}}, "2027", renderer="arnold")
        with self.assertRaises(mt.MayaToolError):
            mt.verify_build_report_version({}, "2027", renderer="arnold")


class MayaVersionProbeTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-probe-")
        self.root = self._temp.name
        self.mayapy = os.path.join(self.root, "mayapy.exe")
        with open(self.mayapy, "wb") as handle:
            handle.write(b"offline mayapy placeholder")

    def tearDown(self):
        self._temp.cleanup()

    def test_probe_parses_version_api_and_uses_isolated_temporary_profile(self):
        seen = {}
        user_maya = os.path.normcase(os.path.realpath(
            os.path.join(os.path.expanduser("~"), "Documents", "maya")))

        def fake_run(cmd, **kwargs):
            seen["cmd"] = cmd
            seen["env"] = kwargs["env"]
            seen["cwd"] = kwargs["cwd"]
            probe_dir = kwargs["env"]["MAYA_APP_DIR"]
            self.assertTrue(os.path.isdir(probe_dir))
            self.assertNotEqual(os.path.normcase(os.path.realpath(probe_dir)), user_maya)
            self.assertFalse(os.path.normcase(os.path.realpath(probe_dir)).startswith(user_maya))
            self.assertEqual(kwargs["env"]["TEMP"], probe_dir)
            self.assertEqual(kwargs["env"]["TMP"], probe_dir)
            seen["probe_dir"] = probe_dir
            return mock.Mock(
                returncode=0, stdout="",
                stderr="noise\nLIGHT_LAB_MAYA_VERSION=2027\nLIGHT_LAB_MAYA_API_VERSION=20270300\n")

        with mock.patch.object(mt.subprocess, "run", fake_run):
            info = mt.probe_maya_version(self.mayapy, timeout=30.0)
        self.assertEqual(info["version"], "2027")
        self.assertEqual(info["api_version"], "20270300")
        self.assertEqual(info["mayapy"], self.mayapy)
        self.assertEqual(seen["cmd"][0], self.mayapy)
        self.assertEqual(seen["cmd"][1], "-B")
        self.assertEqual(seen["cmd"][2], "-c")
        self.assertIn("maya.standalone.initialize", seen["cmd"][3])
        self.assertFalse(os.path.exists(seen["probe_dir"]))

    def test_probe_failures_raise_clear_reference_errors(self):
        with mock.patch.object(
                mt.subprocess, "run",
                side_effect=subprocess.TimeoutExpired(cmd=["mayapy"], timeout=30)):
            with self.assertRaises(mt.MayaToolError) as caught:
                mt.probe_maya_version(self.mayapy, timeout=30.0)
        self.assertIn("timed out", str(caught.exception))

        with mock.patch.object(mt.subprocess, "run", side_effect=OSError("cannot start")):
            with self.assertRaises(mt.MayaToolError) as caught:
                mt.probe_maya_version(self.mayapy)
        self.assertIn("failed to start", str(caught.exception))

        with mock.patch.object(
                mt.subprocess, "run",
                return_value=mock.Mock(returncode=1, stdout="", stderr="license failure")):
            with self.assertRaises(mt.MayaToolError) as caught:
                mt.probe_maya_version(self.mayapy)
        self.assertIn("version probe failed", str(caught.exception))

        with mock.patch.object(
                mt.subprocess, "run",
                return_value=mock.Mock(returncode=0, stdout="no marker", stderr="")):
            with self.assertRaises(mt.MayaToolError):
                mt.probe_maya_version(self.mayapy)

        with self.assertRaises(mt.MayaToolError) as caught:
            mt.probe_maya_version(os.path.join(self.root, "missing_mayapy.exe"))
        self.assertIn("mayapy missing", str(caught.exception))

    def test_probe_verified_version_rejects_mismatch_before_run(self):
        toolchain_2027 = mt.resolve_toolchain("2027", mayapy=self.mayapy)
        with mock.patch.object(
                mt, "probe_maya_version",
                return_value={"version": "2024", "api_version": "20240200"}):
            with self.assertRaises(mt.MayaToolError) as caught:
                mt.probe_verified_version(toolchain_2027)
        self.assertIn("Maya version mismatch", str(caught.exception))
        self.assertIn("requested 2027", str(caught.exception))
        self.assertIn("actual '2024'", str(caught.exception))

        with mock.patch.object(
                mt, "probe_maya_version",
                return_value={"version": "2027", "api_version": "20270300"}):
            info = mt.probe_verified_version(toolchain_2027)
        self.assertEqual(info["version"], "2027")


class CliVersionOptionTests(unittest.TestCase):
    def test_runner_parsers_default_to_2024_and_accept_version_and_overrides(self):
        parsers = {
            "area": run_exp.build_parser(),
            "dome": dome_exp.build_parser(),
            "lookdev": lookdev.build_parser(),
            "extract": extract_mod.build_parser(),
        }
        base_args = {
            "area": [],
            "dome": ["--cases", "cases.json", "--out-dir", "out"],
            "lookdev": [],
            "extract": ["--run-dir", "x"],
        }
        for name, parser in parsers.items():
            with self.subTest(name=name):
                defaults = parser.parse_args(base_args[name])
                if name == "extract":
                    self.assertIsNone(defaults.maya_version)
                else:
                    self.assertEqual(defaults.maya_version, "2024")
                    self.assertFalse(defaults.maya_version_explicit)
                self.assertIsNone(getattr(defaults, "oiio", None))
                if name != "extract":
                    for flag in ("mayapy", "render_exe", "maya_env", "oiio"):
                        self.assertIsNone(getattr(defaults, flag))
                    parsed = parser.parse_args(base_args[name] + [
                        "--maya-version", "2027",
                        "--mayapy", "C:\\custom\\mayapy.exe",
                        "--render-exe", "C:\\custom\\Render.exe",
                        "--maya-env", "C:\\custom\\Maya.env",
                        "--oiio", "C:\\custom\\oiiotool.exe",
                    ])
                    self.assertEqual(parsed.maya_version, "2027")
                    self.assertTrue(parsed.maya_version_explicit)
                    self.assertEqual(parsed.mayapy, "C:\\custom\\mayapy.exe")
                    self.assertEqual(parsed.render_exe, "C:\\custom\\Render.exe")
                    self.assertEqual(parsed.maya_env, "C:\\custom\\Maya.env")
                    self.assertEqual(parsed.oiio, "C:\\custom\\oiiotool.exe")
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        parser.parse_args(base_args[name] + ["--maya-version", "2025"])
                self.assertEqual(caught.exception.code, 2)

    def test_extract_cli_forwards_unspecified_version_for_manifest_inheritance(self):
        calls = []

        def fake_extract(run_dir, oiiotool=None, timeout=120, maya_version=None):
            calls.append({"run_dir": run_dir, "oiiotool": oiiotool,
                          "maya_version": maya_version})
            return os.path.join(run_dir, "json", "measurements_raw.json"), {"case_count": 2}

        with mock.patch.object(extract_mod, "extract_run", fake_extract), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract_mod.main(["--run-dir", "run_inherit"]), 0)
            self.assertEqual(extract_mod.main([
                "--run-dir", "run_2027", "--maya-version", "2027"]), 0)
            self.assertEqual(extract_mod.main([
                "--run-dir", "run_override",
                "--oiio", "C:\\custom\\oiiotool.exe"]), 0)
            self.assertEqual(extract_mod.main([
                "--run-dir", "run_legacy",
                "--oiiotool", "C:\\legacy\\oiiotool.exe"]), 0)
        self.assertIsNone(calls[0]["maya_version"])
        self.assertIsNone(calls[0]["oiiotool"])
        self.assertEqual(calls[1]["maya_version"], "2027")
        self.assertIsNone(calls[1]["oiiotool"])
        self.assertIsNone(calls[2]["maya_version"])
        self.assertEqual(calls[2]["oiiotool"], os.path.abspath("C:\\custom\\oiiotool.exe"))
        self.assertIsNone(calls[3]["maya_version"])
        self.assertEqual(calls[3]["oiiotool"], os.path.abspath("C:\\legacy\\oiiotool.exe"))


class ExtractVersionInheritanceTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-extract-version-")
        self.root = self._temp.name
        self.runs_root = os.path.join(self.root, "runs")
        self.tools = {}
        for version in mt.SUPPORTED_MAYA_VERSIONS:
            tool_dir = os.path.join(self.root, "tools", version)
            os.makedirs(tool_dir, exist_ok=True)
            path = os.path.join(tool_dir, "oiiotool.exe")
            with open(path, "wb") as handle:
                handle.write(b"offline oiiotool placeholder")
            self.tools[version] = path
        self.default_calls = []
        self.conversion_calls = []

    def tearDown(self):
        self._temp.cleanup()

    def _default_oiio(self, version=mt.DEFAULT_MAYA_VERSION):
        self.default_calls.append(version)
        return self.tools[version]

    def _make_run(self, name, version="2027", legacy=False, actual_only=False):
        run_dir = os.path.join(self.runs_root, name)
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
            if actual_only:
                manifest["maya_version_actual"] = version
            else:
                manifest["maya_version"] = version
                manifest["maya_version_actual"] = version
        write_json(os.path.join(run_dir, "json", "render_manifest.json"), manifest)
        write_json(os.path.join(run_dir, "cases.json"), [{
            "id": "extract_case", "renderer": "arnold", "role": "smoke",
            "intensity": 100.0, "exposure": 0.0, "light_scale": 1.0,
        }])
        return run_dir

    def _add_output_sentinels(self, run_dir):
        write_json(os.path.join(run_dir, "json", "measurements_raw.json"),
                   {"sentinel": "old measurements"})
        write_text(os.path.join(run_dir, "pfm", "arnold", "extract_case.pfm"), "old pfm\n")

    @contextlib.contextmanager
    def _fake_io(self, convert_error=None):
        self.conversion_calls = []

        def fake_info(oiiotool, exr_path, timeout=60):
            return {"command": [oiiotool, "--info", exr_path], "returncode": 0,
                    "text": "offline"}

        def fake_convert(oiiotool, exr_path, pfm_path, timeout=120):
            if convert_error is not None:
                raise AssertionError(convert_error)
            self.conversion_calls.append(oiiotool)
            return [oiiotool, exr_path, "-o", pfm_path]

        with mock.patch.object(extract_mod, "oiiotool_info", fake_info), \
                mock.patch.object(extract_mod, "oiiotool_convert", fake_convert), \
                mock.patch.object(extract_mod, "native_effective", lambda case: 100.0), \
                mock.patch.object(extract_mod, "read_pfm", lambda *a, **k: (8, 8, [0.5] * 192)), \
                mock.patch.object(extract_mod, "image_stats",
                                  lambda *a, **k: {"full": {"mean_luma": 0.5}}):
            yield

    def test_resolve_extract_version_inherits_manifest_and_legacy_defaults(self):
        legacy = self._make_run("resolve_legacy", legacy=True)
        self.assertEqual(
            extract_mod.resolve_extract_maya_version(legacy), ("2024", None))
        self.assertEqual(
            extract_mod.resolve_extract_maya_version(legacy, requested_version="2027"),
            ("2027", None))

        modern = self._make_run("resolve_2027", version="2027")
        self.assertEqual(
            extract_mod.resolve_extract_maya_version(modern), ("2027", "2027"))
        self.assertEqual(
            extract_mod.resolve_extract_maya_version(modern, requested_version="2027"),
            ("2027", "2027"))
        with self.assertRaises(ValueError) as caught:
            extract_mod.resolve_extract_maya_version(modern, requested_version="2024")
        message = str(caught.exception)
        self.assertIn("Maya version conflict", message)
        self.assertIn("records 2027", message)
        self.assertIn("--maya-version 2024", message)

        actual_only = self._make_run("resolve_actual_only", version="2027", actual_only=True)
        self.assertEqual(
            extract_mod.resolve_extract_maya_version(actual_only), ("2027", "2027"))

        with self.assertRaises(ValueError) as caught:
            extract_mod.resolve_extract_maya_version(
                modern, manifest={"maya_version": "2025"})
        self.assertIn("unsupported Maya version", str(caught.exception))

    def test_extract_run_uses_inherited_version_and_legacy_2024_default(self):
        modern = self._make_run("extract_2027", version="2027")
        legacy = self._make_run("extract_legacy", legacy=True)
        with mock.patch.object(mt, "default_oiio_path", self._default_oiio), self._fake_io():
            out_path, payload_2027 = extract_mod.extract_run(modern)
            self.assertEqual(self.default_calls, ["2027"])
            self.assertEqual(self.conversion_calls, [self.tools["2027"]])
            self.assertEqual(payload_2027["oiiotool"], self.tools["2027"])
            with open(out_path, "r", encoding="utf-8") as handle:
                written = json.load(handle)
            self.assertEqual(written["oiiotool"], self.tools["2027"])

            self.default_calls = []
            self.conversion_calls = []
            _out_path, payload_legacy = extract_mod.extract_run(legacy)
            self.assertEqual(self.default_calls, ["2024"])
            self.assertEqual(self.conversion_calls, [self.tools["2024"]])
            self.assertEqual(payload_legacy["oiiotool"], self.tools["2024"])

    def test_extract_run_conflict_fails_before_writes_and_explicit_oiio_works(self):
        modern = self._make_run("extract_conflict", version="2027")
        self._add_output_sentinels(modern)
        before = snapshot_tree(modern)
        custom = os.path.join(self.root, "custom_oiiotool.exe")
        with open(custom, "wb") as handle:
            handle.write(b"custom tool")
        with mock.patch.object(
                mt, "default_oiio_path",
                side_effect=AssertionError("conflict must fail before tool resolution")), \
                self._fake_io(convert_error="conflict must fail before conversion"):
            with self.assertRaises(ValueError) as caught:
                extract_mod.extract_run(modern, maya_version="2024")
            self.assertIn("Maya version conflict", str(caught.exception))
            with self.assertRaises(ValueError):
                extract_mod.extract_run(modern, oiiotool=custom, maya_version="2024")
        self.assertEqual(snapshot_tree(modern), before)

        with mock.patch.object(
                mt, "default_oiio_path",
                side_effect=AssertionError("explicit --oiio must not resolve default")), \
                self._fake_io():
            _out_path, payload = extract_mod.extract_run(modern, oiiotool=custom)
        self.assertEqual(self.conversion_calls, [custom])
        self.assertEqual(payload["oiiotool"], custom)

    def test_extract_cli_inherits_manifest_version_and_rejects_conflict_before_writes(self):
        modern = self._make_run("cli_2027", version="2027")
        legacy = self._make_run("cli_legacy", legacy=True)
        with mock.patch.object(mt, "default_oiio_path", self._default_oiio), \
                self._fake_io(), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract_mod.main(["--run-dir", modern]), 0)
            self.assertEqual(self.default_calls, ["2027"])
            self.assertEqual(self.conversion_calls, [self.tools["2027"]])
            with open(os.path.join(modern, "json", "measurements_raw.json"),
                      "r", encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["oiiotool"], self.tools["2027"])

            self.default_calls = []
            self.conversion_calls = []
            self.assertEqual(extract_mod.main(["--run-dir", legacy]), 0)
            self.assertEqual(self.default_calls, ["2024"])
            self.assertEqual(self.conversion_calls, [self.tools["2024"]])

        conflict = self._make_run("cli_conflict", version="2027")
        self._add_output_sentinels(conflict)
        before = snapshot_tree(conflict)
        self.default_calls = []
        with mock.patch.object(mt, "default_oiio_path", self._default_oiio), \
                self._fake_io(convert_error="conflict must fail before conversion"), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            status = extract_mod.main([
                "--run-dir", conflict, "--maya-version", "2024"])
        self.assertEqual(status, 1)
        self.assertIn("Maya version conflict", err.getvalue())
        self.assertEqual(self.default_calls, [])
        self.assertEqual(snapshot_tree(conflict), before)

        custom_run = self._make_run("cli_custom", version="2027")
        custom = os.path.join(self.root, "cli_custom_oiio.exe")
        with open(custom, "wb") as handle:
            handle.write(b"custom cli tool")
        with mock.patch.object(
                mt, "default_oiio_path",
                side_effect=AssertionError("explicit --oiio must not resolve default")), \
                self._fake_io(), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract_mod.main([
                "--run-dir", custom_run, "--oiio", custom]), 0)
        self.assertEqual(self.conversion_calls, [custom])
        with open(os.path.join(custom_run, "json", "measurements_raw.json"),
                  "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["oiiotool"], os.path.abspath(custom))


class LookdevVersionTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="light-lab-lookdev-version-")
        self.root = self._temp.name
        self.source_scene = os.path.join(self.root, "source", "lookdev_source.mb")
        os.makedirs(os.path.dirname(self.source_scene), exist_ok=True)
        with open(self.source_scene, "wb") as handle:
            handle.write(b"offline source scene placeholder")

    def tearDown(self):
        self._temp.cleanup()

    def _tool_paths(self, version="2027"):
        tool_dir = os.path.join(self.root, "tools", version)
        os.makedirs(tool_dir, exist_ok=True)
        paths = {
            "mayapy": os.path.join(tool_dir, "mayapy.exe"),
            "render_exe": os.path.join(tool_dir, "Render.exe"),
            "oiio": os.path.join(tool_dir, "oiiotool.exe"),
        }
        for path in paths.values():
            with open(path, "wb") as handle:
                handle.write(b"offline tool placeholder")
        paths["maya_env"] = os.path.join(
            self.root, "Documents", "maya", version, "Maya.env")
        write_text(paths["maya_env"], "LOOKDEV_MAYA_ENV_VERSION=%s\n" % version)
        return paths

    def _patch_tools(self, paths, probed_version=None):
        def default_for(key):
            return lambda version=mt.DEFAULT_MAYA_VERSION: paths[key]

        def fake_probe(mayapy, timeout=120.0):
            version = probed_version or "2027"
            return {"version": version, "api_version": "20270300",
                    "mayapy": mayapy, "returncode": 0}

        return (
            mock.patch.object(mt, "default_mayapy_path", default_for("mayapy")),
            mock.patch.object(mt, "default_render_exe_path", default_for("render_exe")),
            mock.patch.object(mt, "default_maya_env_path", default_for("maya_env")),
            mock.patch.object(mt, "default_oiio_path", default_for("oiio")),
            mock.patch.object(mt, "probe_maya_version", fake_probe),
        )

    def _protected_dir(self, name):
        path = os.path.join(self.root, name)
        os.makedirs(path, exist_ok=True)
        write_text(os.path.join(path, ".light_lab_run"), "maya light-intensity-lab lookdev scene test\n")
        write_text(os.path.join(path, "keep.txt"), "do not delete\n")
        return path

    def test_lookdev_version_mismatch_and_embedded_source_preserve_run_dir(self):
        paths = self._tool_paths("2027")
        protected = self._protected_dir("lookdev_mismatch")
        before = snapshot_tree(protected)
        patches = self._patch_tools(paths, probed_version="2024")
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with self.assertRaises(SystemExit) as caught:
                lookdev.main([
                    "--source-scene", self.source_scene, "--run-dir", protected,
                    "--out-dir", os.path.join(self.root, "out_mismatch"),
                    "--maya-version", "2027", "--overwrite",
                ])
        self.assertIn("Maya version mismatch", str(caught.exception))
        self.assertEqual(snapshot_tree(protected), before)

        embedded = self._protected_dir("lookdev_embedded_source")
        inside_source = os.path.join(embedded, "lookdev_inside.mb")
        with open(inside_source, "wb") as handle:
            handle.write(b"offline embedded source")
        inside_before = snapshot_tree(embedded)
        patches = self._patch_tools(paths, probed_version="2027")
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with self.assertRaises(SystemExit) as caught:
                lookdev.main([
                    "--source-scene", inside_source, "--run-dir", embedded,
                    "--out-dir", os.path.join(self.root, "out_embedded"),
                    "--maya-version", "2027", "--overwrite",
                ])
        self.assertIn("containing input --source-scene", str(caught.exception))
        self.assertEqual(snapshot_tree(embedded), inside_before)

    def test_lookdev_2027_success_uses_versioned_tools_and_records_environment(self):
        paths = self._tool_paths("2027")
        run_dir = self._protected_dir("lookdev_2027")
        out_dir = os.path.join(self.root, "lookdev_data")
        seen = []
        stats = {
            "full": {"mean_luma": 0.5, "mean_rgb": [0.5, 0.5, 0.5],
                     "min_rgb": [0.5, 0.5, 0.5], "max_rgb": [0.5, 0.5, 0.5]},
            "center": {"mean_luma": 0.5},
            "patch_grid": {"mean_luma_cells": [0.5] * 25, "cell_rel_std": 0.0},
        }

        def fake_process(cmd, cwd, env, log_path, timeout):
            os.makedirs(os.path.dirname(os.path.abspath(log_path)), exist_ok=True)
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.write("COMMAND: %r\n" % (cmd,))
            seen.append(list(cmd))
            command_text = " ".join(str(part) for part in cmd)
            if "lookdev_build.py" in command_text:
                out_scene = opt(cmd, "--out-scene")
                report_path = opt(cmd, "--report-out")
                renderer = opt(cmd, "--renderer")
                os.makedirs(os.path.dirname(out_scene), exist_ok=True)
                with open(out_scene, "wb") as handle:
                    handle.write(b"derived scene")
                write_json(report_path, {
                    "status": "ok",
                    "renderer": renderer,
                    "camera": {"shape": "cameraShape1"},
                    "environment": {"maya_version": "2027",
                                    "plugin": {"name": "mtoa_offline"}},
                    "exposure_shift": -2.0,
                    "lights_converted": [],
                    "gray_material": {"material": "lookdev_gray_mat"},
                })
            elif "-im" in cmd:
                prefix = opt(cmd, "-im").replace("\\", "/")
                exr_path = "%s.0001.exr" % prefix
                os.makedirs(os.path.dirname(os.path.abspath(exr_path)), exist_ok=True)
                with open(exr_path, "wb") as handle:
                    handle.write(b"offline exr")
            else:
                pfm_path = opt(cmd, "-o")
                os.makedirs(os.path.dirname(os.path.abspath(pfm_path)), exist_ok=True)
                with open(pfm_path, "wb") as handle:
                    handle.write(b"offline pfm")
            return {"command": cmd, "cwd": cwd, "log_path": log_path,
                    "returncode": 0, "timed_out": False, "spawn_error": None,
                    "elapsed_sec": 0.0}

        patches = self._patch_tools(paths, probed_version="2027")
        with patches[0], patches[1], patches[2], patches[3], patches[4], \
                mock.patch.object(lookdev, "run_process", fake_process), \
                mock.patch.object(lookdev, "wait_renderer_idle", lambda *a, **k: None), \
                mock.patch.object(lookdev, "read_pfm", lambda *a, **k: (8, 8, [0.5] * 192)), \
                mock.patch.object(lookdev, "image_stats", lambda *a, **k: stats), \
                contextlib.redirect_stdout(io.StringIO()):
            status = lookdev.main([
                "--source-scene", self.source_scene, "--run-dir", run_dir,
                "--out-dir", out_dir, "--maya-version", "2027", "--overwrite",
            ])
        self.assertEqual(status, 0)
        manifest_path = os.path.join(run_dir, "json", "manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["status"], "ok")
        self.assertEqual(manifest["maya_version"], "2027")
        self.assertEqual(manifest["maya_version_actual"], "2027")
        self.assertEqual(manifest["maya_api_version_actual"], "20270300")
        for key in ("mayapy", "render_exe", "maya_env", "oiio"):
            self.assertEqual(manifest["tools"][key], paths[key])
            self.assertEqual(manifest["tools"]["sources"][key], "version-default")
        for app_kind in ("build", "render"):
            self.assertEqual(manifest["app_dirs"][app_kind]["maya_version"], "2027")
            env_path = os.path.join(run_dir, "app_" + app_kind, "2027", "Maya.env")
            with open(env_path, "r", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "LOOKDEV_MAYA_ENV_VERSION=2027\n")
            self.assertFalse(os.path.exists(os.path.join(run_dir, "app_" + app_kind, "2024")))
        for renderer in lookdev.RENDERERS:
            self.assertEqual(manifest["renderers"][renderer]["build_maya_version"], "2027")
        build_cmds = [cmd for cmd in seen if "lookdev_build.py" in " ".join(cmd)]
        render_cmds = [cmd for cmd in seen if "-im" in cmd]
        extract_cmds = [cmd for cmd in seen if "-o" in cmd and "-im" not in cmd]
        self.assertEqual(len(build_cmds), 3)
        self.assertEqual(len(render_cmds), 3)
        self.assertEqual(len(extract_cmds), 3)
        self.assertTrue(all(cmd[0] == paths["mayapy"] for cmd in build_cmds))
        self.assertTrue(all(cmd[0] == paths["render_exe"] for cmd in render_cmds))
        self.assertTrue(all(cmd[0] == paths["oiio"] for cmd in extract_cmds))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "lookdev_scene_test.json")))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "lookdev_scene_measurements.csv")))


if __name__ == "__main__":
    unittest.main()
