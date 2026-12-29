#!/usr/bin/env python
"""Build, render and extract one experiment phase with isolated headless Maya.

Everything runs without a foreground Maya client:
  1. mayapy -B light_lab/maya_build.py  (builds one keyframed scene per renderer)
  2. Render.exe -r <renderer> -s 1 -e N (headless batch render)
  3. light_lab.extract                  (oiiotool EXR->PFM + patch statistics)

Example (from the repository root):
  python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
  python scripts/run_experiment.py --phase validation  --out-dir <validation-run-dir>  --overwrite

Redshift defaults to its fresh-node setting normalize=False and is rendered
one frame per Render.exe process. The secondary normalized-Redshift calibration:
  python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift \
      --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
"""

from __future__ import annotations

import argparse
import datetime
import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab import dispatch, maya_tools as mt, registry  # noqa: E402
from light_lab import renderman_support  # noqa: E402
from light_lab.cases import (  # noqa: E402
    cases_for_phase, cases_for_renderer, validate_area_cases,
)
from light_lab.extract import extract_run  # noqa: E402

BUILD_SCRIPT = os.path.join(ROOT, "light_lab", "maya_build.py")


def _area_experiment_renderers(config=None):
    reg = registry.get_registry(config)
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "area")
    )


def default_area_renderers(cases=None, config=None):
    """Default (legacy opt-out) Area experiment renderers.

    Renderers declaring ``experiment_opt_in`` (RenderMan) are never selected
    implicitly; they require an explicit ``--renderers`` selection.
    """
    reg = registry.get_registry(config)
    capable = tuple(
        renderer for renderer in _area_experiment_renderers(config)
        if not reg.experiment_opt_in(renderer)
    )
    if cases is None:
        return capable
    present = {
        case.get("renderer") for case in cases if isinstance(case, dict)
    }
    return tuple(renderer for renderer in capable if renderer in present)


RENDERERS = default_area_renderers()
WATERMARK_RE = re.compile(
    r"(watermark|failed authorization|could not checkout a license|aborting render|"
    r"license checkout failed|not licensed)", re.I)


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(message):
    print("[light-lab] " + str(message), flush=True)


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")
    os.replace(tmp, path)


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


class _ExplicitStoreAction(argparse.Action):
    """Store a string option and record that the user supplied it explicitly."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, self.dest + "_explicit", True)


class _AreaArgumentParser(argparse.ArgumentParser):
    """Reflect fixed single-renderer Area phases in the displayed --renderers default."""

    def parse_args(self, args=None, namespace=None):
        parsed = super().parse_args(args, namespace)
        if (not getattr(parsed, "renderers_explicit", False)
                and not getattr(parsed, "extract_only", False)
                and parsed.phase in ("probe_redshift_default",
                                     "calibration_redshift_normalized")):
            parsed.renderers = "redshift"
        return parsed


def prepare_app_dir(app_dir, maya_version=mt.DEFAULT_MAYA_VERSION, maya_env=None):
    if maya_env is None:
        maya_env = mt.default_maya_env_path(maya_version)
    return mt.prepare_profile_dir(app_dir, maya_version, maya_env)


def process_env(app_dir, temp_dir):
    env = dict(os.environ)
    if app_dir:
        env["MAYA_APP_DIR"] = app_dir
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = temp_dir
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_process(cmd, cwd, env, log_path, timeout):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    started = time.perf_counter()
    with open(log_path, "w", encoding="utf-8", errors="replace") as log_handle:
        log_handle.write("COMMAND: %r\nCWD: %s\nSTARTED_UTC: %s\n\n" % (cmd, cwd, now_utc()))
        log_handle.flush()
        try:
            proc = subprocess.run(
                cmd, cwd=cwd, env=env, stdout=log_handle, stderr=subprocess.STDOUT,
                timeout=timeout)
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
        log_handle.write("\n\nFINISHED_UTC: %s ELAPSED_SEC: %.3f RC: %r TIMED_OUT: %s SPAWN_ERROR: %r\n" % (
            now_utc(), elapsed, returncode, timed_out, spawn_error))
    return {
        "command": cmd, "cwd": cwd, "log_path": log_path, "returncode": returncode,
        "timed_out": timed_out, "spawn_error": spawn_error, "elapsed_sec": round(elapsed, 3),
    }


def wait_renderer_idle(max_wait=600.66):
    if os.name != "nt":
        return
    started = time.perf_counter()
    announced = False
    while True:
        active = False
        for name in ("Render.exe", "mayabatch.exe"):
            try:
                proc = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % name, "/NH"],
                                      capture_output=True, text=True, timeout=30)
                if name.lower() in (proc.stdout or "").lower():
                    active = True
                    break
            except Exception:
                return
        if not active:
            if announced:
                log("existing renderer idle, continuing")
            return
        if time.perf_counter() - started > max_wait:
            raise RuntimeError("timed out waiting for other Render.exe/mayabatch to finish")
        if not announced:
            log("waiting for an already running Render.exe/mayabatch to finish")
            announced = True
        time.sleep(3)


def map_render_files(files, frame_count):
    """Map frame numbers 1..N to output EXR paths."""
    files = sorted(files)
    mapping = {}
    for path in files:
        m = re.search(r"(?:^|[._-])(\d+)\.exr$", os.path.basename(path), re.I)
        if m:
            mapping[int(m.group(1))] = path
    if len(mapping) == frame_count and set(mapping) == set(range(1, frame_count + 1)):
        return mapping
    if frame_count == 1 and len(files) == 1:
        return {1: files[0]}
    if len(files) == frame_count:
        return {index + 1: path for index, path in enumerate(files)}
    raise RuntimeError("cannot map %d EXR files to frames 1..%d: %r" % (
        len(files), frame_count, [os.path.basename(p) for p in files]))


def build_parser():
    parser = _AreaArgumentParser(description=__doc__)
    parser.add_argument("--phase", default="pilot",
                        choices=("pilot", "calibration", "validation", "probe_redshift_default",
                                 "calibration_redshift_normalized", "real_size", "custom"))
    parser.add_argument("--cases-json", default=None,
                        help="case list JSON used with --phase custom")
    parser.add_argument("--redshift-normalize", choices=("true", "false"), default="false",
                        help="RedshiftPhysicalLight.normalize for the built scene (default false = fresh node default)")
    parser.add_argument("--arnold-normalize", choices=("true", "false"), default="true",
                        help="Arnold aiAreaLight.normalize for the built scene (default true)")
    parser.add_argument("--redshift-units", type=int, choices=(0, 1, 2, 3, 4), default=0,
                        help="RedshiftPhysicalLight.unitsType for the built scene")
    parser.add_argument("--vray-units", type=int, choices=(0, 1, 2, 3, 4), default=0,
                        help="VRayLightRectShape.units for the built scene")
    parser.add_argument("--renderman-area-normalize", choices=("true", "false"), default="false",
                        help="PxrRectLight.areaNormalize for the built scene (fresh node default is false)")
    parser.add_argument("--scene-profile", choices=("auto", "lab", "real_cm", "geometry"), default="auto",
                        help="auto: real_cm for phase real_size, lab otherwise")
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--renderers", default=",".join(default_area_renderers()),
                        action=_ExplicitStoreAction,
                        help="comma separated registered Area experiment renderer subset "
                             "(default: Area experiment renderers with matching cases; capability default: %(default)s)")
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--build-timeout", type=float, default=600.0)
    parser.add_argument("--render-timeout", type=float, default=2400.0)
    mt.add_tool_arguments(parser)
    parser.set_defaults(renderers_explicit=False)
    return parser


def resolve_area_renderers(parser, raw_renderers, cases=None):
    if raw_renderers is None:
        parser.error("--renderers must select at least one Area-capable renderer")
    renderers = [r.strip().lower() for r in raw_renderers.split(",") if r.strip()]
    if not renderers:
        parser.error("--renderers must select at least one Area-capable renderer")
    seen = set()
    for renderer in renderers:
        if renderer in seen:
            parser.error("duplicate renderer in --renderers: %s" % renderer)
        seen.add(renderer)
    reg = registry.get_registry()
    registered = reg.renderer_ids()
    for renderer in renderers:
        if renderer not in registered:
            parser.error("unknown renderer: %s" % renderer)
        if not reg.supports(renderer, "experiment", "area"):
            parser.error("renderer does not support Area experiments: %s" % renderer)
    if cases is not None:
        present = {
            case.get("renderer") for case in cases if isinstance(case, dict)
        }
        for renderer in renderers:
            if renderer not in present:
                parser.error("renderer has no matching Area cases in this run: %s" % renderer)
    return renderers


def _validate_run_arguments(parser, args):
    if args.width <= 0:
        parser.error("--width must be a positive integer")
    if args.height <= 0:
        parser.error("--height must be a positive integer")
    for name in ("build_timeout", "render_timeout"):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            parser.error("--%s must be a finite positive number" % name.replace("_", "-"))
    if args.out_dir is not None and not args.out_dir.strip():
        parser.error("--out-dir must not be empty")


def _load_area_cases(parser, args, explicit_renderers=False):
    if args.phase == "custom":
        if not args.cases_json:
            parser.error("--cases-json is required with --phase custom")
        cases_path = os.path.abspath(args.cases_json)
        try:
            cases = read_json(cases_path)
        except (OSError, ValueError) as exc:
            parser.error("--cases-json cannot be read: %s (%s)" % (cases_path, exc))
    else:
        if args.cases_json:
            parser.error("--cases-json is only supported with --phase custom")
        renderers = None
        if explicit_renderers:
            renderers = [r.strip().lower() for r in args.renderers.split(",") if r.strip()]
        try:
            cases = cases_for_phase(args.phase, renderers=renderers)
        except (OSError, ValueError) as exc:
            parser.error("cannot load cases for phase %s: %s" % (args.phase, exc))
    try:
        validate_area_cases(cases)
    except ValueError as exc:
        parser.error("invalid cases: %s" % exc)
    return cases


def _resolve_toolchain(parser, args):
    try:
        return mt.resolve_toolchain(
            args.maya_version, mayapy=args.mayapy, render_exe=args.render_exe,
            maya_env=args.maya_env, oiio=args.oiio)
    except ValueError as exc:
        parser.error(str(exc))


def _check_area_tools(toolchain):
    missing = mt.missing_tool_paths(
        toolchain, require_maya_env=toolchain["explicit_maya_env"])
    if missing:
        label, path = missing[0]
        raise SystemExit("%s missing: %s" % (label, path))
    if not os.path.isfile(BUILD_SCRIPT):
        raise SystemExit("area scene build script missing: %s" % BUILD_SCRIPT)


def _probe_area_maya_version(toolchain):
    try:
        return mt.probe_verified_version(toolchain)
    except mt.MayaToolError as exc:
        raise SystemExit(str(exc)) from exc


def validate_run_dir_target(run_dir, overwrite, input_paths=()):
    """Validate overwrite policy and inputs without touching the directory."""
    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and not os.path.isdir(run_dir):
        raise SystemExit("run dir path is not a directory: %s" % run_dir)
    if not (os.path.exists(run_dir) and os.listdir(run_dir)):
        return False
    if not overwrite:
        raise SystemExit("run dir already exists (use --out-dir or --overwrite): %s" % run_dir)
    if not os.path.isfile(marker):
        raise SystemExit("refusing to overwrite non-run directory without marker: %s" % run_dir)
    for label, path in input_paths:
        if path and path_is_within(path, run_dir):
            raise SystemExit(
                "refusing to overwrite run dir containing input %s: %s "
                "(move it outside or choose another --out-dir)" % (label, path))
    return True


def prepare_run_dir(run_dir, overwrite, input_paths=()):
    """Apply overwrite policy and create run dir only after all preflight checks pass."""
    marker = os.path.join(run_dir, ".light_lab_run")
    if validate_run_dir_target(run_dir, overwrite, input_paths=input_paths):
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya light-intensity-lab run dir\n")
    return marker


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    run_dir = os.path.abspath(args.out_dir or os.path.join(ROOT, "outputs", args.phase))
    if args.extract_only:
        # Extraction-only reads an existing run directory in place; never delete or rewrite it.
        try:
            oiio_override = mt.normalize_override(args.oiio, "oiio")
        except ValueError as exc:
            parser.error(str(exc))
        requested_version = (
            args.maya_version if getattr(args, "maya_version_explicit", False) else None)
        resolve_area_renderers(parser, args.renderers)
        if not os.path.isdir(run_dir):
            parser.error("--extract-only run dir missing: %s" % run_dir)
        try:
            out_path, payload = extract_run(
                run_dir, oiiotool=oiio_override, maya_version=requested_version)
            print("EXTRACT_OK %d measurements -> %s" % (payload["case_count"], out_path))
            return 0
        except Exception:
            traceback.print_exc()
            return 1

    _validate_run_arguments(parser, args)
    toolchain = _resolve_toolchain(parser, args)
    explicit_renderers = bool(getattr(args, "renderers_explicit", False))
    if explicit_renderers:
        resolve_area_renderers(parser, args.renderers)
    cases = _load_area_cases(parser, args, explicit_renderers=explicit_renderers)
    if explicit_renderers:
        renderers = resolve_area_renderers(parser, args.renderers, cases=cases)
    else:
        renderers = list(default_area_renderers(cases))
        if not renderers:
            parser.error("no registered Area experiment renderer matches the selected cases")
    for renderer in list(renderers):
        if not registry.supports_maya_version(renderer, toolchain["maya_version"]):
            if explicit_renderers:
                parser.error(
                    "renderer %s requires Maya %s, but target Maya %s was selected" % (
                        renderer, ",".join(registry.maya_versions(renderer) or ()),
                        toolchain["maya_version"]))
            renderers.remove(renderer)
    if not renderers:
        parser.error("no selected Area renderer supports target Maya %s" % toolchain["maya_version"])
    selected_set = set(renderers)
    run_cases = [case for case in cases if case["renderer"] in selected_set]

    input_paths = []
    if args.phase == "custom":
        input_paths.append(("--cases-json", os.path.abspath(args.cases_json)))
    validate_run_dir_target(run_dir, args.overwrite, input_paths=input_paths)
    _check_area_tools(toolchain)
    probe_info = _probe_area_maya_version(toolchain)
    prepare_run_dir(run_dir, args.overwrite, input_paths=input_paths)

    started_utc = now_utc()
    overall = time.perf_counter()
    write_json(os.path.join(run_dir, "cases.json"), run_cases)
    subdirs = ("input", "scenes", "renders", "json", "logs", "pfm", "app_build", "app_render",
               "tmp_build", "tmp_render", "tmp_extract")
    for sub in subdirs:
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    for renderer in renderers:
        renderer_cases = cases_for_renderer(run_cases, renderer)
        write_json(os.path.join(run_dir, "input", "cases_%s.json" % renderer), renderer_cases)
        log("%s: %d cases" % (renderer, len(renderer_cases)))

    app_build = prepare_app_dir(
        os.path.join(run_dir, "app_build"), toolchain["maya_version"], toolchain["maya_env"])
    app_render = prepare_app_dir(
        os.path.join(run_dir, "app_render"), toolchain["maya_version"], toolchain["maya_env"])
    build_env = process_env(os.path.join(run_dir, "app_build"), os.path.join(run_dir, "tmp_build"))
    render_env = process_env(os.path.join(run_dir, "app_render"), os.path.join(run_dir, "tmp_render"))
    manifest = {
        "schema": "maya_light_lab_render_manifest_v1",
        "phase": args.phase,
        "run_dir": run_dir,
        "started_utc": started_utc,
        "resolution": [args.width, args.height],
        "redshift_normalize": args.redshift_normalize == "true",
        "arnold_normalize": args.arnold_normalize == "true",
        "redshift_units": args.redshift_units,
        "vray_units": args.vray_units,
        "renderman_area_normalize": args.renderman_area_normalize == "true",
        "scene_profile": args.scene_profile,
        "app_dirs": {"build": app_build, "render": app_render},
        "processes": {},
        "renderers": {},
        "thread_limits": {},
    }
    manifest.update(mt.manifest_environment(toolchain, probe_info))
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")

    try:
        for renderer in renderers:
            renderer_cases = cases_for_renderer(run_cases, renderer)
            renderer_cfg = registry.renderer_config(renderer)
            thread_guard = renderman_support.thread_guard_config(renderer_cfg)
            env_build_r = renderman_support.renderer_process_environment(renderer_cfg, build_env)
            env_render_r = renderman_support.renderer_process_environment(renderer_cfg, render_env)
            scene_path = os.path.join(run_dir, "scenes", "%s.ma" % renderer)
            build_report_path = os.path.join(run_dir, "json", "build_report_%s.json" % renderer)
            cases_path = os.path.join(run_dir, "input", "cases_%s.json" % renderer)
            scene_profile = args.scene_profile
            if scene_profile == "auto":
                scene_profile = "real_cm" if args.phase == "real_size" else "lab"
            build_cmd = dispatch.build_scene_command(
                toolchain["mayapy"], BUILD_SCRIPT, renderer, cases_path, scene_path,
                build_report_path, args.width, args.height,
                extra_args=[
                    "--redshift-normalize", args.redshift_normalize,
                    "--arnold-normalize", args.arnold_normalize,
                    "--redshift-units", str(args.redshift_units),
                    "--vray-units", str(args.vray_units),
                    "--renderman-area-normalize", args.renderman_area_normalize,
                    "--scene-profile", scene_profile,
                ],
            )
            log("build %s" % renderer)
            build_res = run_process(build_cmd, run_dir, env_build_r,
                                    os.path.join(run_dir, "logs", "build_%s.log" % renderer),
                                    args.build_timeout)
            manifest["processes"]["build_%s" % renderer] = build_res
            write_json(manifest_path, manifest)
            if build_res["returncode"] != 0 or build_res["timed_out"] or build_res["spawn_error"]:
                raise RuntimeError("build failed for %s: rc=%r log=%s\n%s" % (
                    renderer, build_res["returncode"], build_res["log_path"],
                    tail_file(build_res["log_path"])))
            if not os.path.isfile(scene_path) or not os.path.isfile(build_report_path):
                raise RuntimeError("build outputs missing for %s" % renderer)
            build_report = read_json(build_report_path)
            if build_report.get("status") != "ok":
                raise RuntimeError("build report status not ok for %s: %r" % (
                    renderer, build_report.get("error")))
            try:
                build_maya_version = mt.verify_build_report_version(
                    build_report, toolchain["maya_version"], renderer=renderer)
            except mt.MayaToolError as exc:
                raise RuntimeError(str(exc)) from exc
            if thread_guard is not None:
                settings_report = build_report.get("renderer_settings") or {}
                if settings_report.get("thread_limit") != thread_guard["limit"]:
                    raise RuntimeError(
                        "thread-limit preflight failed for %s: build report limit %r != %r" % (
                            renderer, settings_report.get("thread_limit"), thread_guard["limit"]))
                hook_mel = settings_report.get("thread_hook_mel")
                pre_readback = settings_report.get("readback_globals_pre") or {}
                if not hook_mel or not any(
                        value == hook_mel for value in pre_readback.values() if isinstance(value, str)):
                    raise RuntimeError(
                        "thread-limit preflight failed for %s: pre-render hook readback missing" % renderer)
                manifest["thread_limits"][renderer] = {
                    "limit": thread_guard["limit"],
                    "thread_hook_mel": hook_mel,
                    "pre_render_readback": pre_readback,
                    "verified_before_render": True,
                }
                write_json(manifest_path, manifest)
            cam_shape = build_report["camera"]["shape"]
            frame_count = len(renderer_cases)
            frames_dir = os.path.join(run_dir, "renders", renderer)
            os.makedirs(frames_dir, exist_ok=True)
            wait_renderer_idle()
            plan = dispatch.plan_render(
                toolchain["render_exe"], renderer, scene_path, cam_shape, frames_dir,
                frame_count, os.path.join(run_dir, "logs"), log_tag=renderer)
            log_path = plan["summary_log"]
            if plan["mode"] == "per_frame":
                display_name = registry.renderer_config(renderer).get("display_name", renderer)
                log("render %s (%d frames, one process per frame)" % (renderer, frame_count))
                with open(log_path, "w", encoding="utf-8") as summary_handle:
                    summary_handle.write(
                        "%s: one Render.exe process per frame (--s k --e k) for independent frames.\n"
                        % display_name)
                started_render = time.perf_counter()
                frame_results = []
                all_hits = []
                for frame_rec in plan["frames"]:
                    frame_index = frame_rec["frame"]
                    frame_prefix = frame_rec["output_prefix"]
                    frame_log = frame_rec["log_path"]
                    if thread_guard is not None:
                        frame_res = renderman_support.run_process_guarded(
                            frame_rec["command"], run_dir, env_render_r, frame_log,
                            args.render_timeout, thread_guard)
                    else:
                        frame_res = run_process(
                            frame_rec["command"], run_dir, render_env, frame_log,
                            args.render_timeout)
                    frame_res["frame"] = frame_index
                    if thread_guard is not None:
                        evidence = frame_res.get("thread_guard") or \
                            renderman_support.validate_renderer_thread_log(frame_log, thread_guard)
                        frame_res["thread_guard"] = evidence
                    frame_text = tail_file(frame_log, 4_000_000)
                    frame_hits = sorted(set(m.group(0) for m in WATERMARK_RE.finditer(frame_text)))
                    frame_res["watermark_license_hits"] = frame_hits
                    all_hits.extend(frame_hits)
                    frame_results.append(frame_res)
                    with open(log_path, "a", encoding="utf-8") as summary_handle:
                        summary_handle.write("FRAME %d rc=%r elapsed=%.3f log=%s hits=%r\n" % (
                            frame_index, frame_res["returncode"], frame_res["elapsed_sec"],
                            frame_log, frame_hits))
                    if (frame_res["returncode"] != 0 or frame_res["timed_out"]
                            or frame_res["spawn_error"] or frame_hits):
                        summary = {
                            "command": "per-frame Render.exe (-s k -e k); see frame_processes",
                            "cwd": run_dir, "log_path": log_path,
                            "returncode": frame_res["returncode"], "timed_out": frame_res["timed_out"],
                            "spawn_error": frame_res["spawn_error"],
                            "elapsed_sec": round(time.perf_counter() - started_render, 3),
                            "watermark_license_hits": sorted(set(all_hits)),
                            "frame_processes": frame_results,
                        }
                        manifest["processes"]["render_%s" % renderer] = summary
                        write_json(manifest_path, manifest)
                        raise RuntimeError("render failed for %s frame %d: rc=%r hits=%r log=%s\n%s" % (
                            renderer, frame_index, frame_res["returncode"], frame_hits,
                            frame_log, tail_file(frame_log)))
                    if thread_guard is not None and not frame_res["thread_guard"].get("ok"):
                        manifest["processes"]["render_%s" % renderer] = {
                            "command": "per-frame Render.exe (-s k -e k); see frame_processes",
                            "cwd": run_dir, "log_path": log_path,
                            "returncode": frame_res["returncode"],
                            "frame_processes": frame_results,
                        }
                        write_json(manifest_path, manifest)
                        raise RuntimeError(
                            "render thread-limit verification failed for %s frame %d: %s" % (
                                renderer, frame_index, frame_res["thread_guard"].get("reason")))
                    if frame_rec.get("exact_output"):
                        target = frame_rec["target"]
                        produced = [target] if os.path.isfile(target) else []
                    else:
                        produced = sorted(glob.glob(frame_prefix + "*.exr"))
                        if not produced:
                            produced = sorted(glob.glob(os.path.join(
                                frames_dir, "raw_f%04d*.exr" % frame_index).replace("\\", "/")))
                    if len(produced) != 1:
                        raise RuntimeError("expected one EXR for %s frame %d, got %r" % (
                            renderer, frame_index, produced))
                    target = frame_rec["target"]
                    if not frame_rec.get("exact_output"):
                        if os.path.exists(target):
                            os.remove(target)
                        os.replace(produced[0], target)
                watermark_hits = sorted(set(all_hits))
                render_res = {
                    "command": "per-frame Render.exe (-s k -e k); see frame_processes",
                    "cwd": run_dir, "log_path": log_path, "returncode": 0,
                    "timed_out": False, "spawn_error": None,
                    "elapsed_sec": round(time.perf_counter() - started_render, 3),
                    "watermark_license_hits": watermark_hits,
                    "frame_processes": frame_results,
                }
                manifest["processes"]["render_%s" % renderer] = render_res
                log("rendered %s: %d frames" % (renderer, frame_count))
            else:
                log("render %s (%d frames)" % (renderer, frame_count))
                if thread_guard is not None:
                    render_res = renderman_support.run_process_guarded(
                        plan["batch"], run_dir, env_render_r, log_path,
                        args.render_timeout, thread_guard)
                else:
                    render_res = run_process(plan["batch"], run_dir, render_env,
                                             log_path, args.render_timeout)
                manifest["processes"]["render_%s" % renderer] = render_res
                log_text = ""
                if os.path.isfile(log_path):
                    with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                        log_text = handle.read()
                watermark_hits = sorted(set(m.group(0) for m in WATERMARK_RE.finditer(log_text)))
                render_res["watermark_license_hits"] = watermark_hits
                if thread_guard is not None:
                    evidence = render_res.get("thread_guard") or \
                        renderman_support.validate_renderer_thread_log(log_path, thread_guard)
                    render_res["thread_guard"] = evidence
                    if not evidence.get("ok"):
                        write_json(manifest_path, manifest)
                        raise RuntimeError(
                            "render thread-limit verification failed for %s: %s" % (
                                renderer, evidence.get("reason")))
                if watermark_hits:
                    write_json(manifest_path, manifest)
                    raise RuntimeError("render log for %s reports watermark/license failure: %r" % (
                        renderer, watermark_hits))
            if render_res["returncode"] != 0 or render_res["timed_out"] or render_res["spawn_error"]:
                write_json(manifest_path, manifest)
                raise RuntimeError("render failed for %s: rc=%r log=%s\n%s" % (
                    renderer, render_res["returncode"], log_path, tail_file(log_path)))
            exr_files = sorted(
                os.path.join(frames_dir, name) for name in os.listdir(frames_dir)
                if name.lower().endswith(".exr"))
            if not exr_files:
                raise RuntimeError("no EXR output produced for %s in %s" % (renderer, frames_dir))
            frame_map = map_render_files(exr_files, frame_count)
            files_by_case = {
                case["id"]: frame_map[index + 1] for index, case in enumerate(renderer_cases)
            }
            manifest["renderers"][renderer] = {
                "resolution": [args.width, args.height],
                "scene": scene_path,
                "build_report": build_report_path,
                "build_maya_version": build_maya_version,
                "frame_count": frame_count,
                "frames_dir": frames_dir,
                "files": files_by_case,
                "exr_files": exr_files,
                "render_log": log_path,
            }
            write_json(manifest_path, manifest)
            log("rendered %s: %d EXR files" % (renderer, len(exr_files)))

        out_path, payload = extract_run(run_dir, oiiotool=toolchain["oiio"])
        manifest["finished_utc"] = now_utc()
        manifest["elapsed_sec"] = round(time.perf_counter() - overall, 3)
        manifest["measurements_raw"] = out_path
        manifest["measurement_count"] = payload["case_count"]
        manifest["status"] = "ok"
        write_json(manifest_path, manifest)
        log("done in %.1fs -> %s" % (manifest["elapsed_sec"], out_path))
        return 0
    except Exception:
        manifest["finished_utc"] = now_utc()
        manifest["elapsed_sec"] = round(time.perf_counter() - overall, 3)
        manifest["status"] = "error"
        manifest["error"] = traceback.format_exc()
        write_json(manifest_path, manifest)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
