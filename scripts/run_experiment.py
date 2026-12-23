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

from light_lab import dispatch, registry  # noqa: E402
from light_lab.cases import cases_for_phase, cases_for_renderer  # noqa: E402
from light_lab.extract import DEFAULT_OIIOTOOL, extract_run  # noqa: E402

MAYAPY = r"C:\Program Files\Autodesk\Maya2024\bin\mayapy.exe"
RENDER_EXE = r"C:\Program Files\Autodesk\Maya2024\bin\Render.exe"
LOCAL_MAYA_ENV = os.path.join(os.path.expanduser("~"), "Documents", "maya", "2024", "Maya.env")
BUILD_SCRIPT = os.path.join(ROOT, "light_lab", "maya_build.py")


def _area_experiment_renderers(config=None):
    reg = registry.get_registry(config)
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "area")
    )


def default_area_renderers():
    return _area_experiment_renderers()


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


def prepare_app_dir(app_dir):
    os.makedirs(app_dir, exist_ok=True)
    version_dir = os.path.join(app_dir, "2024")
    os.makedirs(version_dir, exist_ok=True)
    info = {"app_dir": app_dir, "maya_env_copied": False}
    if os.path.isfile(LOCAL_MAYA_ENV):
        target = os.path.join(version_dir, "Maya.env")
        shutil.copyfile(LOCAL_MAYA_ENV, target)
        info["maya_env_copied"] = True
        info["maya_env_target"] = target
    return info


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
    parser = argparse.ArgumentParser(description=__doc__)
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
    parser.add_argument("--scene-profile", choices=("auto", "lab", "real_cm", "geometry"), default="auto",
                        help="auto: real_cm for phase real_size, lab otherwise")
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--renderers", default=",".join(default_area_renderers()),
                        help="comma separated registered Area experiment renderer subset (default: %(default)s)")
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--extract-only", action="store_true")
    parser.add_argument("--build-timeout", type=float, default=600.0)
    parser.add_argument("--render-timeout", type=float, default=2400.0)
    return parser


def resolve_area_renderers(parser, raw_renderers):
    renderers = [r.strip().lower() for r in raw_renderers.split(",") if r.strip()]
    if not renderers:
        parser.error("--renderers must select at least one Area-capable renderer")
    reg = registry.get_registry()
    registered = reg.renderer_ids()
    for renderer in renderers:
        if renderer not in registered:
            parser.error("unknown renderer: %s" % renderer)
        if not reg.supports(renderer, "experiment", "area"):
            parser.error("renderer does not support Area experiments: %s" % renderer)
    return renderers


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    renderers = resolve_area_renderers(parser, args.renderers)
    run_dir = os.path.abspath(args.out_dir or os.path.join(ROOT, "outputs", args.phase))
    if args.extract_only:
        if not os.path.isdir(run_dir):
            parser.error("--extract-only run dir missing: %s" % run_dir)
        try:
            out_path, payload = extract_run(run_dir, oiiotool=DEFAULT_OIIOTOOL)
            print("EXTRACT_OK %d measurements -> %s" % (payload["case_count"], out_path))
            return 0
        except Exception:
            traceback.print_exc()
            return 1

    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and os.listdir(run_dir):
        if not args.overwrite:
            raise SystemExit("run dir already exists (use --out-dir or --overwrite): %s" % run_dir)
        if not os.path.isfile(marker):
            raise SystemExit("refusing to overwrite non-run directory without marker: %s" % run_dir)
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya light-intensity-lab run dir\n")

    for required, label in ((MAYAPY, "mayapy"), (RENDER_EXE, "Render.exe"), (DEFAULT_OIIOTOOL, "oiiotool")):
        if not os.path.isfile(required):
            raise SystemExit("%s missing: %s" % (label, required))

    started_utc = now_utc()
    overall = time.perf_counter()
    if args.phase == "custom":
        if not args.cases_json:
            parser.error("--cases-json is required with --phase custom")
        cases = read_json(os.path.abspath(args.cases_json))
        if not isinstance(cases, list) or not cases:
            parser.error("--cases-json must contain a non-empty case list")
    else:
        if args.cases_json:
            parser.error("--cases-json is only supported with --phase custom")
        cases = cases_for_phase(args.phase)
    write_json(os.path.join(run_dir, "cases.json"), cases)
    subdirs = ("input", "scenes", "renders", "json", "logs", "pfm", "app_build", "app_render",
               "tmp_build", "tmp_render", "tmp_extract")
    for sub in subdirs:
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    for renderer in renderers:
        renderer_cases = cases_for_renderer(cases, renderer)
        write_json(os.path.join(run_dir, "input", "cases_%s.json" % renderer), renderer_cases)
        log("%s: %d cases" % (renderer, len(renderer_cases)))

    app_build = prepare_app_dir(os.path.join(run_dir, "app_build"))
    app_render = prepare_app_dir(os.path.join(run_dir, "app_render"))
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
        "scene_profile": args.scene_profile,
        "app_dirs": {"build": app_build, "render": app_render},
        "processes": {},
        "renderers": {},
    }
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")

    try:
        for renderer in renderers:
            renderer_cases = cases_for_renderer(cases, renderer)
            scene_path = os.path.join(run_dir, "scenes", "%s.ma" % renderer)
            build_report_path = os.path.join(run_dir, "json", "build_report_%s.json" % renderer)
            cases_path = os.path.join(run_dir, "input", "cases_%s.json" % renderer)
            scene_profile = args.scene_profile
            if scene_profile == "auto":
                scene_profile = "real_cm" if args.phase == "real_size" else "lab"
            build_cmd = dispatch.build_scene_command(
                MAYAPY, BUILD_SCRIPT, renderer, cases_path, scene_path,
                build_report_path, args.width, args.height,
                extra_args=[
                    "--redshift-normalize", args.redshift_normalize,
                    "--arnold-normalize", args.arnold_normalize,
                    "--redshift-units", str(args.redshift_units),
                    "--vray-units", str(args.vray_units),
                    "--scene-profile", scene_profile,
                ],
            )
            log("build %s" % renderer)
            build_res = run_process(build_cmd, run_dir, build_env,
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
            cam_shape = build_report["camera"]["shape"]
            frame_count = len(renderer_cases)
            frames_dir = os.path.join(run_dir, "renders", renderer)
            os.makedirs(frames_dir, exist_ok=True)
            wait_renderer_idle()
            plan = dispatch.plan_render(
                RENDER_EXE, renderer, scene_path, cam_shape, frames_dir,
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
                    frame_res = run_process(
                        frame_rec["command"], run_dir, render_env, frame_log,
                        args.render_timeout)
                    frame_res["frame"] = frame_index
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
                    produced = sorted(glob.glob(frame_prefix + "*.exr"))
                    if not produced:
                        produced = sorted(glob.glob(os.path.join(
                            frames_dir, "raw_f%04d*.exr" % frame_index).replace("\\", "/")))
                    if len(produced) != 1:
                        raise RuntimeError("expected one EXR for %s frame %d, got %r" % (
                            renderer, frame_index, produced))
                    target = frame_rec["target"]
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
                render_res = run_process(plan["batch"], run_dir, render_env,
                                         log_path, args.render_timeout)
                manifest["processes"]["render_%s" % renderer] = render_res
                log_text = ""
                if os.path.isfile(log_path):
                    with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                        log_text = handle.read()
                watermark_hits = sorted(set(m.group(0) for m in WATERMARK_RE.finditer(log_text)))
                render_res["watermark_license_hits"] = watermark_hits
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
                "frame_count": frame_count,
                "frames_dir": frames_dir,
                "files": files_by_case,
                "exr_files": exr_files,
                "render_log": log_path,
            }
            write_json(manifest_path, manifest)
            log("rendered %s: %d EXR files" % (renderer, len(exr_files)))

        out_path, payload = extract_run(run_dir, oiiotool=DEFAULT_OIIOTOOL)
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
