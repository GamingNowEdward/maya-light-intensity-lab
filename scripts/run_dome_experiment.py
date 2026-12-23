#!/usr/bin/env python
"""Build, render and extract a dome-light calibration or orientation run.

Runs only isolated headless Maya 2024 processes (`mayapy` + `Render.exe`).
The HDRI path is supplied through --hdr and read referenced only; the source
asset is never written or committed. All generated files stay under --out-dir.

Example:
  python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json \
      --hdr <path-to-hdr> --out-dir <dome-illumination-run-dir> --overwrite
  python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json \
      --hdr <path-to-hdr> --out-dir <dome-orientation-run-dir> --overwrite
"""

from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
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

from light_lab import dispatch, extract as ex, registry  # noqa: E402
from light_lab.pfm import image_stats, read_pfm  # noqa: E402

MAYAPY = r"C:\Program Files\Autodesk\Maya2024\bin\mayapy.exe"
RENDER_EXE = r"C:\Program Files\Autodesk\Maya2024\bin\Render.exe"
LOCAL_MAYA_ENV = os.path.join(os.path.expanduser("~"), "Documents", "maya", "2024", "Maya.env")
BUILD_SCRIPT = os.path.join(ROOT, "light_lab", "dome_build.py")


def _dome_experiment_renderers(config=None):
    reg = registry.get_registry(config)
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "dome")
    )


def default_dome_renderers():
    return _dome_experiment_renderers()


RENDERERS = default_dome_renderers()


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(message):
    print("[dome-lab] " + str(message), flush=True)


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


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
        shutil.copyfile(LOCAL_MAYA_ENV, os.path.join(version_dir, "Maya.env"))
        info["maya_env_copied"] = True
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
    return {"command": cmd, "cwd": cwd, "log_path": log_path, "returncode": returncode,
            "timed_out": timed_out, "spawn_error": spawn_error,
            "elapsed_sec": round(elapsed, 3)}


def wait_renderer_idle(max_wait=600.0):
    if os.name != "nt":
        return
    started = time.perf_counter()
    while True:
        active = False
        for name in ("Render.exe", "mayabatch.exe"):
            proc = subprocess.run(["tasklist", "/FI", "IMAGENAME eq %s" % name, "/NH"],
                                  capture_output=True, text=True, timeout=30)
            if name.lower() in (proc.stdout or "").lower():
                active = True
                break
        if not active:
            return
        if time.perf_counter() - started > max_wait:
            raise RuntimeError("timed out waiting for another Render.exe/mayabatch")
        time.sleep(3)


def map_render_files(files, frame_count):
    files = sorted(files)
    mapping = {}
    for path in files:
        base = os.path.basename(path)
        stem = base.rsplit(".", 1)[0]
        digits = "".join(ch for ch in stem if ch.isdigit())
        if digits:
            num = int(digits[-6:] or digits)
            mapping[num] = path
    if len(mapping) == frame_count and set(mapping) == set(range(1, frame_count + 1)):
        return mapping
    if frame_count == 1 and len(files) == 1:
        return {1: files[0]}
    raise RuntimeError("cannot map %d EXR files to frames 1..%d: %r" % (
        len(files), frame_count, [os.path.basename(p) for p in files]))


def case_group(case, scene_kind):
    if scene_kind == "orientation":
        return "orientation"
    return "hdri" if case.get("material") == "hdri" else "constant"


def native_effective(case, map_source="shader"):
    context = {
        "material": case.get("material"),
        "map_source": map_source,
    }
    return registry.effective_intensity(
        case["renderer"], float(case["intensity"]), case.get("exposure", 0.0),
        kind="dome", context=context)


def render_group(renderer, group, cases, run_dir, args, build_env, render_env, manifest, manifest_path):
    scene_kind = "orientation" if group == "orientation" else "illumination"
    tag = "%s_%s" % (renderer, group)
    input_dir = os.path.join(run_dir, "input")
    scenes_dir = os.path.join(run_dir, "scenes")
    renders_dir = os.path.join(run_dir, "renders", renderer, group)
    json_dir = os.path.join(run_dir, "json")
    logs_dir = os.path.join(run_dir, "logs")
    for path in (input_dir, scenes_dir, renders_dir, json_dir, logs_dir):
        os.makedirs(path, exist_ok=True)
    cases_path = os.path.join(input_dir, "cases_%s.json" % tag)
    write_json(cases_path, cases)
    scene_path = os.path.join(scenes_dir, "%s.ma" % tag)
    report_path = os.path.join(json_dir, "build_report_%s.json" % tag)
    build_cmd = dispatch.build_scene_command(
        MAYAPY, BUILD_SCRIPT, renderer, cases_path, scene_path,
        report_path, args.width, args.height,
        extra_args=[
            "--scene-kind", scene_kind,
            "--hdr-color-space", args.hdr_color_space,
            "--redshift-map-source", args.redshift_map_source,
        ] + (["--hdr", args.hdr] if args.hdr else []),
    )
    log("build %s (%d frames)" % (tag, len(cases)))
    build_res = run_process(build_cmd, run_dir, build_env,
                            os.path.join(logs_dir, "build_%s.log" % tag), args.build_timeout)
    manifest["processes"]["build_%s" % tag] = build_res
    write_json(manifest_path, manifest)
    if build_res["returncode"] != 0 or build_res["timed_out"] or build_res["spawn_error"]:
        raise RuntimeError("build failed for %s: rc=%r log=%s\n%s" % (
            tag, build_res["returncode"], build_res["log_path"], tail_file(build_res["log_path"])))
    build_report = read_json(report_path)
    if build_report.get("status") != "ok":
        raise RuntimeError("build report not ok for %s: %r" % (tag, build_report.get("error")))
    cam_shape = build_report["camera"]["shape"]
    frame_count = len(cases)
    wait_renderer_idle()
    plan = dispatch.plan_render(
        RENDER_EXE, renderer, scene_path, cam_shape, renders_dir,
        frame_count, logs_dir, log_tag=tag)
    summary_log = plan["summary_log"]
    if plan["mode"] == "per_frame":
        log("render %s (%d frames, one process per frame)" % (tag, frame_count))
        display_name = registry.renderer_config(renderer).get("display_name", renderer)
        with open(summary_log, "w", encoding="utf-8") as handle:
            handle.write("%s: one Render.exe process per frame.\n" % display_name)
        frame_results = []
        all_hits = []
        started_render = time.perf_counter()
        for frame_rec in plan["frames"]:
            frame_index = frame_rec["frame"]
            frame_prefix = frame_rec["output_prefix"]
            frame_log = frame_rec["log_path"]
            frame_res = run_process(
                frame_rec["command"], run_dir, render_env, frame_log, args.render_timeout)
            frame_text = tail_file(frame_log, 4_000_000)
            frame_hits = sorted(set(m.group(0) for m in re.finditer(
                r"(watermark|failed authorization|could not checkout a license|"
                r"aborting render|license checkout failed|not licensed)",
                frame_text, re.I)))
            frame_res["watermark_license_hits"] = frame_hits
            all_hits.extend(frame_hits)
            frame_results.append(frame_res)
            if (frame_res["returncode"] != 0 or frame_res["timed_out"]
                    or frame_res["spawn_error"] or frame_hits):
                raise RuntimeError("render failed for %s frame %d: %r log=%s\n%s" % (
                    tag, frame_index, frame_res["returncode"], frame_log, tail_file(frame_log)))
            produced = sorted(glob.glob(frame_prefix + "*.exr"))
            if len(produced) != 1:
                raise RuntimeError("expected one EXR for %s frame %d, got %r" % (
                    tag, frame_index, produced))
            target = frame_rec["target"]
            if os.path.exists(target):
                os.remove(target)
            os.replace(produced[0], target)
        render_res = {
            "command": "per-frame Render.exe", "log_path": summary_log,
            "returncode": 0, "timed_out": False, "spawn_error": None,
            "elapsed_sec": round(time.perf_counter() - started_render, 3),
            "watermark_license_hits": sorted(set(all_hits)), "frame_processes": frame_results,
        }
    else:
        log("render %s (%d frames)" % (tag, frame_count))
        render_res = run_process(
            plan["batch"], run_dir, render_env, summary_log, args.render_timeout)
        text = ""
        if os.path.isfile(summary_log):
            with open(summary_log, "r", encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        hits = sorted(set(m.group(0) for m in re.finditer(
            r"(watermark|failed authorization|could not checkout a license|"
            r"aborting render|license checkout failed|not licensed)", text, re.I)))
        render_res["watermark_license_hits"] = hits
        if hits:
            raise RuntimeError("render log reports watermark/license failure: %r" % (hits,))
    manifest["processes"]["render_%s" % tag] = render_res
    write_json(manifest_path, manifest)
    if render_res["returncode"] != 0 or render_res["timed_out"] or render_res["spawn_error"]:
        raise RuntimeError("render failed for %s: rc=%r log=%s\n%s" % (
            tag, render_res["returncode"], render_res["log_path"], tail_file(render_res["log_path"])))
    exr_files = sorted(os.path.join(renders_dir, name) for name in os.listdir(renders_dir)
                       if name.lower().endswith(".exr"))
    frame_map = map_render_files(exr_files, frame_count)
    keyframes = {kf["case_id"]: kf for kf in build_report["keyframes"]}
    records = []
    info = None
    for index, case in enumerate(cases):
        cid = case["id"]
        exr_path = frame_map[index + 1]
        pfm_path = os.path.join(run_dir, "pfm", tag, "%s.pfm" % cid)
        if info is None:
            info = ex.oiiotool_info(ex.DEFAULT_OIIOTOOL, exr_path)
        cmd = ex.oiiotool_convert(ex.DEFAULT_OIIOTOOL, exr_path, pfm_path)
        w, h, rgb = read_pfm(pfm_path)
        if (w, h) != (args.width, args.height):
            raise RuntimeError("resolution mismatch for %s: expected %dx%d got %dx%d" % (
                cid, args.width, args.height, w, h))
        stats = image_stats(w, h, rgb, grid=5)
        context = {"material": case.get("material"), "map_source": args.redshift_map_source}
        exposure_applies = registry.exposure_applies(renderer, kind="dome", context=context)
        effective = registry.effective_intensity(
            renderer, float(case["intensity"]), case.get("exposure", 0.0),
            kind="dome", context=context)
        rec = {
            "case_id": cid,
            "renderer": renderer,
            "group": group,
            "scene_kind": scene_kind,
            "role": case.get("role", scene_kind),
            "material": case.get("material"),
            "normalize": case.get("normalize"),
            "color": case.get("color"),
            "intensity": float(case["intensity"]),
            "exposure": float(case.get("exposure", 0.0)),
            "exposure_applies": exposure_applies,
            "native_effective": effective,
            "yaw_world_degrees": case.get("yaw_world_degrees", case.get("yaw_degrees", 0.0)),
            "requested": case,
            "keyframe_readback": keyframes.get(cid),
            "exr_path": exr_path,
            "exr_relpath": os.path.relpath(exr_path, run_dir).replace("\\", "/"),
            "exr_sha256": sha256_file(exr_path),
            "pfm_path": pfm_path,
            "stats": stats,
        }
        records.append(rec)
    group_meta = {
        "renderer": renderer,
        "group": group,
        "scene_kind": scene_kind,
        "resolution": [args.width, args.height],
        "scene": scene_path,
        "build_report": report_path,
        "frame_count": frame_count,
        "files": {cid: frame_map[i + 1] for i, cid in enumerate(c["id"] for c in cases)},
        "render_log": render_res["log_path"],
        "exr_info_first_frame": info,
        "plugin": build_report.get("environment", {}).get("plugin"),
        "color_management": build_report.get("color_management_after"),
        "texture": build_report.get("texture"),
    }
    return records, group_meta


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--renderers", default=",".join(default_dome_renderers()),
                        help="comma separated registered Dome experiment renderer subset (default: %(default)s)")
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--hdr", default=None)
    parser.add_argument("--hdr-color-space", default="Linear Rec.709 (sRGB)")
    parser.add_argument("--redshift-map-source", choices=("shader", "texture"), default="shader")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--build-timeout", type=float, default=600.0)
    parser.add_argument("--render-timeout", type=float, default=2400.0)
    args = parser.parse_args(argv)

    renderers = [r.strip().lower() for r in args.renderers.split(",") if r.strip()]
    if not renderers:
        parser.error("--renderers must select at least one Dome-capable renderer")
    registered = registry.renderer_ids()
    dome_experiment_capable = default_dome_renderers()
    for renderer in renderers:
        if renderer not in registered:
            parser.error("unknown renderer: %s" % renderer)
        if renderer not in dome_experiment_capable:
            parser.error("renderer does not support Dome experiments: %s" % renderer)
    cases = read_json(os.path.abspath(args.cases))
    if not isinstance(cases, list) or not cases:
        parser.error("cases JSON must be a non-empty list")
    run_dir = os.path.abspath(args.out_dir)
    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and os.listdir(run_dir):
        if not args.overwrite:
            raise SystemExit("run dir already exists (use --overwrite or a new --out-dir): %s" % run_dir)
        if not os.path.isfile(marker):
            raise SystemExit("refusing to overwrite non-run directory without marker: %s" % run_dir)
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya dome calibration run dir\n")
    for required, label in ((MAYAPY, "mayapy"), (RENDER_EXE, "Render.exe"),
                            (ex.DEFAULT_OIIOTOOL, "oiiotool")):
        if not os.path.isfile(required):
            raise SystemExit("%s missing: %s" % (label, required))
    hdr_info = None
    if args.hdr:
        hdr_path = os.path.abspath(args.hdr)
        if not os.path.isfile(hdr_path):
            raise SystemExit("HDRI file missing: %s" % hdr_path)
        hdr_info = {
            "basename": os.path.basename(hdr_path),
            "size_bytes": os.path.getsize(hdr_path),
            "sha256": sha256_file(hdr_path),
        }
        try:
            proc = subprocess.run([ex.DEFAULT_OIIOTOOL, "--info", hdr_path],
                                  capture_output=True, text=True, timeout=60)
            info_text = (proc.stdout or "") + (proc.stderr or "")
            match = re.search(r"(\d+)\s*x\s*(\d+),\s*(\d+)\s*channel,\s*([^\r\n]+)",
                              info_text, re.I)
            if match:
                hdr_info["width"] = int(match.group(1))
                hdr_info["height"] = int(match.group(2))
                hdr_info["channels"] = int(match.group(3))
                hdr_info["format_description"] = match.group(4).strip()
            else:
                hdr_info["info_text"] = info_text[:1000]
        except Exception as exc:
            hdr_info["info_error"] = repr(exc)
    for sub in ("input", "scenes", "renders", "json", "logs", "pfm",
                "app_build", "app_render", "tmp_build", "tmp_render"):
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    app_build = prepare_app_dir(os.path.join(run_dir, "app_build"))
    app_render = prepare_app_dir(os.path.join(run_dir, "app_render"))
    build_env = process_env(os.path.join(run_dir, "app_build"), os.path.join(run_dir, "tmp_build"))
    render_env = process_env(os.path.join(run_dir, "app_render"), os.path.join(run_dir, "tmp_render"))
    manifest = {
        "schema": "maya_light_lab_dome_manifest_v1",
        "cases_path": os.path.abspath(args.cases),
        "run_dir": run_dir,
        "started_utc": now_utc(),
        "resolution": [args.width, args.height],
        "hdr_color_space": args.hdr_color_space,
        "redshift_map_source": args.redshift_map_source,
        "hdr_asset": hdr_info,
        "app_dirs": {"build": app_build, "render": app_render},
        "processes": {},
        "groups": {},
    }
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
    all_records = []
    try:
        for renderer in renderers:
            rc = [c for c in cases if c.get("renderer") == renderer]
            if not rc:
                continue
            groups = {}
            for case in rc:
                groups.setdefault(case_group(case, case.get("scene_kind", "illumination")), []).append(case)
            for group, group_cases in groups.items():
                records, meta = render_group(renderer, group, group_cases, run_dir, args,
                                             build_env, render_env, manifest, manifest_path)
                all_records.extend(records)
                manifest["groups"]["%s_%s" % (renderer, group)] = meta
        write_json(manifest_path, manifest)
        payload = {
            "schema": "maya_light_lab_dome_measurements_raw_v1",
            "cases_path": os.path.abspath(args.cases),
            "run_dir": run_dir,
            "hdr_asset": hdr_info,
            "hdr_color_space": args.hdr_color_space,
            "case_count": len(all_records),
            "measurements": all_records,
        }
        out_path = os.path.join(run_dir, "json", "measurements_raw.json")
        write_json(out_path, payload)
        manifest["finished_utc"] = now_utc()
        manifest["measurement_count"] = len(all_records)
        manifest["status"] = "ok"
        write_json(manifest_path, manifest)
        log("done: %d measurements -> %s" % (len(all_records), out_path))
        return 0
    except Exception:
        manifest["finished_utc"] = now_utc()
        manifest["status"] = "error"
        manifest["error"] = traceback.format_exc()
        write_json(manifest_path, manifest)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
