#!/usr/bin/env python
"""Build and render derived RenderMan copies of light_conversion_reference.ma.

This runner creates an ignored run directory, copies the external reference
scene read-only into it, derives four static RenderMan scenes (A=Key, B=Fill,
C=Rim, D=Key+Fill+Rim) using the neutral Lambert group, renders each frame with
isolated Maya 2027/RenderMan processes under the 20-thread CPU limit and writes
EXR/PFM evidence plus a render manifest.  The supplied source scene is never
modified.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import maya_tools as mt  # noqa: E402
from light_lab import registry  # noqa: E402
from light_lab import renderman_support as support  # noqa: E402

BUILD_SCRIPT = os.path.join(ROOT, "scripts", "renderman_real_scene_build.py")
CONDITIONS = ("A", "B", "C", "D")
MAYA_VERSION = "2027"


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(tmp, path)


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def tail_file(path, limit=4000):
    if not os.path.isfile(path):
        return ""
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    return text if len(text) <= limit else text[-limit:]


def path_is_within(path, root):
    path = os.path.normcase(os.path.realpath(os.path.abspath(path)))
    root = os.path.normcase(os.path.realpath(os.path.abspath(root)))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def process_env(app_dir, temp_dir):
    env = dict(os.environ)
    if app_dir:
        env["MAYA_APP_DIR"] = app_dir
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = temp_dir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_logged(cmd, cwd, env, log_path, timeout):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    started = time.perf_counter()
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write("COMMAND: %r\nCWD: %s\nSTARTED_UTC: %s\n\n" % (cmd, cwd, now_utc()))
        log_handle.flush()
        try:
            proc = subprocess.run(cmd, cwd=cwd, env=env, stdout=log_handle,
                                  stderr=subprocess.STDOUT, timeout=timeout)
            returncode = proc.returncode
            timed_out = False
            spawn_error = None
        except subprocess.TimeoutExpired:
            returncode = None
            timed_out = True
            spawn_error = "timeout"
        except Exception as exc:
            returncode = None
            timed_out = False
            spawn_error = repr(exc)
    elapsed = time.perf_counter() - started
    with open(log_path, "a", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write("\nFINISHED_UTC: %s ELAPSED_SEC: %.3f RC: %r TIMED_OUT: %s SPAWN_ERROR: %r\n" % (
            now_utc(), elapsed, returncode, timed_out, spawn_error))
    return {
        "command": cmd, "cwd": cwd, "log_path": log_path, "returncode": returncode,
        "timed_out": timed_out, "spawn_error": spawn_error,
        "elapsed_sec": round(elapsed, 3),
    }


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-scene", required=True,
                        help="read-only light_conversion_reference.ma scene path")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--historical-arnold-renders", default=None,
                        help="optional directory containing historical arnold_A..D.exr for PFM conversion")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=540)
    parser.add_argument("--build-timeout", type=float, default=600.0)
    parser.add_argument("--render-timeout", type=float, default=600.0)
    parser.add_argument("--mayapy", default=None)
    parser.add_argument("--render-exe", default=None)
    parser.add_argument("--maya-env", default=None)
    parser.add_argument("--oiio", default=None)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.width <= 0 or args.height <= 0:
        parser.error("--width and --height must be positive integers")
    for name in ("build_timeout", "render_timeout"):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            parser.error("--%s must be a finite positive number" % name.replace("_", "-"))
    source_scene = os.path.abspath(args.source_scene)
    if not os.path.isfile(source_scene):
        raise SystemExit("source scene missing: %s" % source_scene)
    try:
        toolchain = mt.resolve_toolchain(
            MAYA_VERSION, mayapy=args.mayapy, render_exe=args.render_exe,
            maya_env=args.maya_env, oiio=args.oiio)
    except ValueError as exc:
        parser.error(str(exc))
    missing = mt.missing_tool_paths(
        toolchain, require_maya_env=toolchain["explicit_maya_env"])
    if missing:
        label, path = missing[0]
        raise SystemExit("%s missing: %s" % (label, path))
    if not os.path.isfile(BUILD_SCRIPT):
        raise SystemExit("real-scene builder script missing: %s" % BUILD_SCRIPT)
    try:
        probe_info = mt.probe_verified_version(toolchain)
    except mt.MayaToolError as exc:
        raise SystemExit(str(exc)) from exc
    run_dir = os.path.abspath(args.out_dir)
    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and not os.path.isdir(run_dir):
        raise SystemExit("run dir path is not a directory: %s" % run_dir)
    if os.path.exists(run_dir) and os.listdir(run_dir):
        if not args.overwrite:
            raise SystemExit("run dir already exists (use --overwrite or a new --out-dir): %s" % run_dir)
        if not os.path.isfile(marker):
            raise SystemExit("refusing to overwrite non-run directory without marker: %s" % run_dir)
        if path_is_within(source_scene, run_dir):
            raise SystemExit("refusing to overwrite run dir containing --source-scene")
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya light-intensity-lab RenderMan real-scene run dir\n")
    for sub in ("input", "scenes", "renders", "logs", "json", "pfm_static/rm",
                "pfm_static/arnold", "app_build", "app_render", "tmp_build", "tmp_render"):
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    source_sha = sha256_file(source_scene)
    input_copy = os.path.join(run_dir, "input", "light_conversion_reference_copy.ma")
    shutil.copyfile(source_scene, input_copy)
    app_build = mt.prepare_profile_dir(
        os.path.join(run_dir, "app_build"), MAYA_VERSION, toolchain["maya_env"])
    app_render = mt.prepare_profile_dir(
        os.path.join(run_dir, "app_render"), MAYA_VERSION, toolchain["maya_env"])
    build_env = process_env(os.path.join(run_dir, "app_build"),
                            os.path.join(run_dir, "tmp_build"))
    render_env = process_env(os.path.join(run_dir, "app_render"),
                             os.path.join(run_dir, "tmp_render"))
    renderer_cfg = registry.renderer_config("renderman")
    thread_guard = support.thread_guard_config(renderer_cfg)
    render_env = support.renderer_process_environment(renderer_cfg, render_env)
    manifest = {
        "schema": "maya_light_lab_renderman_real_scene_manifest_v1",
        "run_dir": run_dir,
        "started_utc": now_utc(),
        "source_scene_sha256": source_sha,
        "resolution": [args.width, args.height],
        "historical_arnold_renders": (
            os.path.abspath(args.historical_arnold_renders)
            if args.historical_arnold_renders else None),
        "app_dirs": {"build": app_build, "render": app_render},
        "processes": {},
        "thread_limits": {},
    }
    manifest.update(mt.manifest_environment(toolchain, probe_info))
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
    started = time.perf_counter()
    try:
        report_path = os.path.join(run_dir, "json", "build_report.json")
        build_cmd = [
            toolchain["mayapy"], "-B", BUILD_SCRIPT,
            "--source-scene", input_copy,
            "--out-dir", os.path.join(run_dir, "scenes"),
            "--report-out", report_path,
            "--width", str(args.width),
            "--height", str(args.height),
        ]
        build_res = run_logged(build_cmd, run_dir, build_env,
                               os.path.join(run_dir, "logs", "build.log"), args.build_timeout)
        manifest["processes"]["build"] = build_res
        write_json(manifest_path, manifest)
        if build_res["returncode"] != 0 or build_res["timed_out"] or build_res["spawn_error"]:
            raise RuntimeError("build failed: rc=%r log=%s\n%s" % (
                build_res["returncode"], build_res["log_path"], tail_file(build_res["log_path"])))
        if not os.path.isfile(report_path):
            raise RuntimeError("build report missing: %s" % report_path)
        build_report = read_json(report_path)
        if build_report.get("status") != "ok":
            raise RuntimeError("build report not ok: %r" % build_report.get("error"))
        try:
            mt.verify_build_report_version(build_report, MAYA_VERSION, renderer="renderman_real_scene")
        except mt.MayaToolError as exc:
            raise RuntimeError(str(exc)) from exc
        settings_report = build_report.get("renderer_settings") or {}
        if thread_guard is not None:
            if settings_report.get("thread_limit") != thread_guard["limit"]:
                raise RuntimeError("thread-limit preflight failed for RenderMan real scene")
            hook = settings_report.get("thread_hook_mel")
            pre_readback = settings_report.get("readback_globals_pre") or {}
            if not hook or not any(value == hook for value in pre_readback.values()
                                   if isinstance(value, str)):
                raise RuntimeError("pre-render thread hook readback missing")
            manifest["thread_limits"]["renderman"] = {
                "limit": thread_guard["limit"],
                "thread_hook_mel": hook,
                "pre_render_readback": pre_readback,
                "verified_before_render": True,
            }
        manifest["conversion_factor"] = build_report.get("conversion_factor_arnold_per_renderman")
        manifest["reference_area_to_physical_area_factor"] = build_report.get(
            "reference_area_to_physical_area_factor")
        manifest["size_mapping"] = build_report.get("size_mapping")
        manifest["conversion_status"] = build_report.get("conversion_status")
        manifest["lights"] = build_report.get("lights")
        frame_results = {}
        for condition in CONDITIONS:
            scene_path = os.path.join(run_dir, "scenes", "renderman_%s.ma" % condition)
            target = os.path.join(run_dir, "renders", "rm_%s.exr" % condition).replace("\\", "/")
            log_path = os.path.join(run_dir, "logs", "render_%s.log" % condition)
            command = [
                toolchain["render_exe"], "-r", "renderman", "-cam", "CAM_renderShape",
                "-s", "1", "-e", "1", "-im", target, scene_path.replace("\\", "/"),
            ]
            res = support.run_process_guarded(
                command, run_dir, render_env, log_path, args.render_timeout, thread_guard)
            manifest["processes"]["render_%s" % condition] = res
            write_json(manifest_path, manifest)
            if (res["returncode"] != 0 or res["timed_out"] or res["spawn_error"]
                    or res.get("thread_limit_violation")):
                raise RuntimeError("render failed for condition %s: rc=%r log=%s\n%s" % (
                    condition, res["returncode"], log_path, tail_file(log_path)))
            if not res.get("thread_guard", {}).get("ok"):
                raise RuntimeError("thread-limit verification failed for condition %s: %s" % (
                    condition, res.get("thread_guard", {}).get("reason")))
            if not os.path.isfile(target):
                raise RuntimeError("rendered EXR missing for condition %s: %s" % (condition, target))
            pfm_path = os.path.join(run_dir, "pfm_static", "rm", "rm_%s.pfm" % condition)
            proc = subprocess.run(
                [toolchain["oiio"], target, "-o", pfm_path],
                capture_output=True, text=True, timeout=120)
            if proc.returncode != 0 or not os.path.isfile(pfm_path):
                raise RuntimeError("EXR->PFM failed for condition %s: %s" % (
                    condition, (proc.stderr or proc.stdout)[-500:]))
            hist_dir = args.historical_arnold_renders
            if hist_dir:
                hist_exr = os.path.join(os.path.abspath(hist_dir), "arnold_%s.exr" % condition)
                if os.path.isfile(hist_exr):
                    hist_pfm = os.path.join(run_dir, "pfm_static", "arnold",
                                            "arnold_%s.pfm" % condition)
                    proc = subprocess.run(
                        [toolchain["oiio"], hist_exr, "-o", hist_pfm],
                        capture_output=True, text=True, timeout=120)
                    if proc.returncode != 0 or not os.path.isfile(hist_pfm):
                        raise RuntimeError("historical Arnold EXR->PFM failed for %s" % condition)
            frame_results[condition] = {
                "frame": 1,
                "scene": scene_path,
                "exr_path": target,
                "exr_sha256": sha256_file(target),
                "pfm_path": pfm_path,
                "returncode": res["returncode"],
                "elapsed_sec": res["elapsed_sec"],
                "thread_guard": res.get("thread_guard"),
                "watermark_license_hits": [],
                "log_path": log_path,
            }
            manifest.setdefault("conditions", {})[condition] = frame_results[condition]
        source_sha_after = sha256_file(source_scene)
        manifest["source_scene_sha256_after"] = source_sha_after
        manifest["source_scene_unchanged"] = source_sha_after == source_sha
        if source_sha_after != source_sha:
            raise RuntimeError("source scene changed during run")
        manifest["status"] = "ok"
        manifest["finished_utc"] = now_utc()
        manifest["elapsed_sec"] = round(time.perf_counter() - started, 3)
        write_json(manifest_path, manifest)
        print("RENDERMAN_REAL_SCENE_OK %s conditions=%s" % (run_dir, ",".join(CONDITIONS)))
        return 0
    except Exception:
        manifest["status"] = "error"
        manifest["finished_utc"] = now_utc()
        manifest["elapsed_sec"] = round(time.perf_counter() - started, 3)
        manifest["error"] = traceback.format_exc()
        write_json(manifest_path, manifest)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
