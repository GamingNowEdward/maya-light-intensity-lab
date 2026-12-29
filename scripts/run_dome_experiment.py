#!/usr/bin/env python
"""Build, render and extract a dome-light calibration or orientation run.

Runs only isolated headless Maya processes (`mayapy` + `Render.exe`), targeting
Maya 2024 by default or Maya 2027 through --maya-version. The HDRI path is supplied through --hdr and read referenced only; the source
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

from light_lab import dispatch, extract as ex, maya_tools as mt, registry  # noqa: E402
from light_lab import renderman_support  # noqa: E402
from light_lab.cases import validate_dome_cases  # noqa: E402
from light_lab.pfm import image_stats, read_pfm  # noqa: E402

BUILD_SCRIPT = os.path.join(ROOT, "light_lab", "dome_build.py")


def _dome_experiment_renderers(config=None):
    reg = registry.get_registry(config)
    return tuple(
        renderer for renderer in reg.renderer_ids()
        if reg.supports(renderer, "experiment", "dome")
    )


def default_dome_renderers(cases=None, config=None):
    """Default (legacy opt-out) Dome experiment renderers.

    Renderers declaring ``experiment_opt_in`` (RenderMan) require an explicit
    ``--renderers`` selection and are never selected implicitly by old commands.
    """
    reg = registry.get_registry(config)
    capable = tuple(
        renderer for renderer in _dome_experiment_renderers(config)
        if not reg.experiment_opt_in(renderer)
    )
    if cases is None:
        return capable
    present = {
        case.get("renderer") for case in cases if isinstance(case, dict)
    }
    return tuple(renderer for renderer in capable if renderer in present)


RENDERERS = default_dome_renderers()


class _ExplicitStoreAction(argparse.Action):
    """Store a string option and record that the user supplied it explicitly."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, self.dest + "_explicit", True)


def path_is_within(path, root):
    path = os.path.normcase(os.path.realpath(os.path.abspath(path)))
    root = os.path.normcase(os.path.realpath(os.path.abspath(root)))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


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


def _validate_run_arguments(parser, args):
    if args.width <= 0:
        parser.error("--width must be a positive integer")
    if args.height <= 0:
        parser.error("--height must be a positive integer")
    for name in ("build_timeout", "render_timeout"):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            parser.error("--%s must be a finite positive number" % name.replace("_", "-"))
    if not args.out_dir.strip():
        parser.error("--out-dir must not be empty")


def resolve_dome_renderers(parser, raw_renderers, cases=None):
    if raw_renderers is None:
        parser.error("--renderers must select at least one Dome-capable renderer")
    renderers = [r.strip().lower() for r in raw_renderers.split(",") if r.strip()]
    if not renderers:
        parser.error("--renderers must select at least one Dome-capable renderer")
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
        if not reg.supports(renderer, "experiment", "dome"):
            parser.error("renderer does not support Dome experiments: %s" % renderer)
    if cases is not None:
        present = {
            case.get("renderer") for case in cases if isinstance(case, dict)
        }
        for renderer in renderers:
            if renderer not in present:
                parser.error("renderer has no matching Dome cases in this run: %s" % renderer)
    return renderers


def _load_dome_cases(parser, args):
    cases_path = os.path.abspath(args.cases)
    try:
        cases = read_json(cases_path)
    except (OSError, ValueError) as exc:
        parser.error("cases JSON cannot be read: %s (%s)" % (cases_path, exc))
    try:
        validate_dome_cases(cases)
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


def _check_dome_tools(toolchain):
    missing = mt.missing_tool_paths(
        toolchain, require_maya_env=toolchain["explicit_maya_env"])
    if missing:
        label, path = missing[0]
        raise SystemExit("%s missing: %s" % (label, path))
    if not os.path.isfile(BUILD_SCRIPT):
        raise SystemExit("dome scene build script missing: %s" % BUILD_SCRIPT)


def _probe_dome_maya_version(toolchain):
    try:
        return mt.probe_verified_version(toolchain)
    except mt.MayaToolError as exc:
        raise SystemExit(str(exc)) from exc


def _inspect_hdr(hdr_path, oiiotool):
    try:
        hdr_info = {
            "basename": os.path.basename(hdr_path),
            "size_bytes": os.path.getsize(hdr_path),
            "sha256": sha256_file(hdr_path),
        }
    except OSError as exc:
        raise SystemExit("HDRI file unreadable: %s (%s)" % (hdr_path, exc)) from exc
    try:
        proc = subprocess.run([oiiotool, "--info", hdr_path],
                              capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(
            "HDRI inspection failed for %s: timed out (%s)" % (hdr_path, exc)) from exc
    except Exception as exc:
        raise SystemExit(
            "HDRI inspection failed for %s: %s" % (hdr_path, exc)) from exc
    info_text = (proc.stdout or "") + (proc.stderr or "")
    returncode = getattr(proc, "returncode", None)
    if returncode != 0:
        details = info_text.strip()
        if len(details) > 500:
            details = details[-500:]
        raise SystemExit(
            "HDRI inspection failed for %s: oiiotool --info returned %r%s"
            % (hdr_path, returncode, ": " + details if details else ""))
    try:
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
        raise SystemExit(
            "HDRI inspection failed for %s: %s" % (hdr_path, exc)) from exc
    return hdr_info


def validate_dome_run_dir_target(run_dir, overwrite, input_paths=()):
    """Validate overwrite policy and inputs without touching the directory."""
    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and not os.path.isdir(run_dir):
        raise SystemExit("run dir path is not a directory: %s" % run_dir)
    if not (os.path.exists(run_dir) and os.listdir(run_dir)):
        return False
    if not overwrite:
        raise SystemExit("run dir already exists (use --overwrite or a new --out-dir): %s" % run_dir)
    if not os.path.isfile(marker):
        raise SystemExit("refusing to overwrite non-run directory without marker: %s" % run_dir)
    for label, path in input_paths:
        if path and path_is_within(path, run_dir):
            raise SystemExit(
                "refusing to overwrite run dir containing input %s: %s "
                "(move it outside or choose another --out-dir)" % (label, path))
    return True


def prepare_dome_run_dir(run_dir, overwrite, input_paths=()):
    """Apply overwrite policy and create run dir only after all preflight checks pass."""
    marker = os.path.join(run_dir, ".light_lab_run")
    if validate_dome_run_dir_target(run_dir, overwrite, input_paths=input_paths):
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya dome calibration run dir\n")
    return marker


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


def render_group(renderer, group, cases, run_dir, args, build_env, render_env,
                 manifest, manifest_path, toolchain):
    renderer_cfg = registry.renderer_config(renderer)
    thread_guard = renderman_support.thread_guard_config(renderer_cfg)
    env_build_r = renderman_support.renderer_process_environment(renderer_cfg, build_env)
    env_render_r = renderman_support.renderer_process_environment(renderer_cfg, render_env)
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
        toolchain["mayapy"], BUILD_SCRIPT, renderer, cases_path, scene_path,
        report_path, args.width, args.height,
        extra_args=[
            "--scene-kind", scene_kind,
            "--hdr-color-space", args.hdr_color_space,
            "--redshift-map-source", args.redshift_map_source,
        ] + (["--hdr", args.hdr] if args.hdr else []),
    )
    log("build %s (%d frames)" % (tag, len(cases)))
    build_res = run_process(build_cmd, run_dir, env_build_r,
                            os.path.join(logs_dir, "build_%s.log" % tag), args.build_timeout)
    manifest["processes"]["build_%s" % tag] = build_res
    write_json(manifest_path, manifest)
    if build_res["returncode"] != 0 or build_res["timed_out"] or build_res["spawn_error"]:
        raise RuntimeError("build failed for %s: rc=%r log=%s\n%s" % (
            tag, build_res["returncode"], build_res["log_path"], tail_file(build_res["log_path"])))
    build_report = read_json(report_path)
    if build_report.get("status") != "ok":
        raise RuntimeError("build report not ok for %s: %r" % (tag, build_report.get("error")))
    try:
        build_maya_version = mt.verify_build_report_version(
            build_report, toolchain["maya_version"], renderer=tag)
    except mt.MayaToolError as exc:
        raise RuntimeError(str(exc)) from exc
    if thread_guard is not None:
        settings_report = build_report.get("renderer_settings") or {}
        if settings_report.get("thread_limit") != thread_guard["limit"]:
            raise RuntimeError(
                "thread-limit preflight failed for %s: build report limit %r != %r" % (
                    tag, settings_report.get("thread_limit"), thread_guard["limit"]))
        hook_mel = settings_report.get("thread_hook_mel")
        pre_readback = settings_report.get("readback_globals_pre") or {}
        if not hook_mel or not any(
                value == hook_mel for value in pre_readback.values() if isinstance(value, str)):
            raise RuntimeError(
                "thread-limit preflight failed for %s: pre-render hook readback missing" % tag)
        manifest.setdefault("thread_limits", {})[tag] = {
            "limit": thread_guard["limit"],
            "thread_hook_mel": hook_mel,
            "pre_render_readback": pre_readback,
            "verified_before_render": True,
        }
        write_json(manifest_path, manifest)
    cam_shape = build_report["camera"]["shape"]
    frame_count = len(cases)
    wait_renderer_idle()
    plan = dispatch.plan_render(
        toolchain["render_exe"], renderer, scene_path, cam_shape, renders_dir,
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
            if thread_guard is not None:
                frame_res = renderman_support.run_process_guarded(
                    frame_rec["command"], run_dir, env_render_r, frame_log,
                    args.render_timeout, thread_guard)
            else:
                frame_res = run_process(
                    frame_rec["command"], run_dir, render_env, frame_log,
                    args.render_timeout)
            if thread_guard is not None:
                evidence = frame_res.get("thread_guard") or \
                    renderman_support.validate_renderer_thread_log(frame_log, thread_guard)
                frame_res["thread_guard"] = evidence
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
            if thread_guard is not None and not frame_res["thread_guard"].get("ok"):
                raise RuntimeError(
                    "render thread-limit verification failed for %s frame %d: %s" % (
                        tag, frame_index, frame_res["thread_guard"].get("reason")))
            if frame_rec.get("exact_output"):
                target = frame_rec["target"]
                produced = [target] if os.path.isfile(target) else []
            else:
                produced = sorted(glob.glob(frame_prefix + "*.exr"))
            if len(produced) != 1:
                raise RuntimeError("expected one EXR for %s frame %d, got %r" % (
                    tag, frame_index, produced))
            target = frame_rec["target"]
            if not frame_rec.get("exact_output"):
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
        if thread_guard is not None:
            render_res = renderman_support.run_process_guarded(
                plan["batch"], run_dir, env_render_r, summary_log,
                args.render_timeout, thread_guard)
        else:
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
        if thread_guard is not None:
            evidence = render_res.get("thread_guard") or \
                renderman_support.validate_renderer_thread_log(summary_log, thread_guard)
            render_res["thread_guard"] = evidence
            if not evidence.get("ok"):
                manifest["processes"]["render_%s" % tag] = render_res
                write_json(manifest_path, manifest)
                raise RuntimeError(
                    "render thread-limit verification failed for %s: %s" % (
                        tag, evidence.get("reason")))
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
            info = ex.oiiotool_info(toolchain["oiio"], exr_path)
        cmd = ex.oiiotool_convert(toolchain["oiio"], exr_path, pfm_path)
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
        "build_maya_version": build_maya_version,
        "plugin": build_report.get("environment", {}).get("plugin"),
        "color_management": build_report.get("color_management_after"),
        "texture": build_report.get("texture"),
    }
    return records, group_meta


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--renderers", default=",".join(default_dome_renderers()),
                        action=_ExplicitStoreAction,
                        help="comma separated registered Dome experiment renderer subset "
                             "(default: Dome experiment renderers with matching cases; capability default: %(default)s)")
    parser.add_argument("--width", type=int, default=256)
    parser.add_argument("--height", type=int, default=256)
    parser.add_argument("--hdr", default=None)
    parser.add_argument("--hdr-color-space", default="Linear Rec.709 (sRGB)")
    parser.add_argument("--redshift-map-source", choices=("shader", "texture"), default="shader")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--build-timeout", type=float, default=600.0)
    parser.add_argument("--render-timeout", type=float, default=2400.0)
    mt.add_tool_arguments(parser)
    parser.set_defaults(renderers_explicit=False)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    _validate_run_arguments(parser, args)
    toolchain = _resolve_toolchain(parser, args)
    explicit_renderers = bool(getattr(args, "renderers_explicit", False))
    if explicit_renderers:
        resolve_dome_renderers(parser, args.renderers)
    cases = _load_dome_cases(parser, args)
    if explicit_renderers:
        renderers = resolve_dome_renderers(parser, args.renderers, cases=cases)
    else:
        renderers = list(default_dome_renderers(cases))
        if not renderers:
            parser.error("no registered Dome experiment renderer matches the selected cases")
    for renderer in list(renderers):
        if not registry.supports_maya_version(renderer, toolchain["maya_version"]):
            if explicit_renderers:
                parser.error(
                    "renderer %s requires Maya %s, but target Maya %s was selected" % (
                        renderer, ",".join(registry.maya_versions(renderer) or ()),
                        toolchain["maya_version"]))
            renderers.remove(renderer)
    if not renderers:
        parser.error("no selected Dome renderer supports target Maya %s" % toolchain["maya_version"])
    selected_set = set(renderers)
    run_cases = [case for case in cases if case["renderer"] in selected_set]

    hdr_path = None
    if args.hdr:
        hdr_path = os.path.abspath(args.hdr)
        if not os.path.isfile(hdr_path):
            raise SystemExit("HDRI file missing: %s" % hdr_path)
    if any(case.get("material") == "hdri" for case in run_cases) and hdr_path is None:
        raise SystemExit("HDRI cases require --hdr pointing to an existing readable file")

    run_dir = os.path.abspath(args.out_dir)
    input_paths = [("--cases", os.path.abspath(args.cases))]
    if hdr_path:
        input_paths.append(("--hdr", hdr_path))
    validate_dome_run_dir_target(run_dir, args.overwrite, input_paths=input_paths)
    _check_dome_tools(toolchain)
    probe_info = _probe_dome_maya_version(toolchain)
    hdr_info = _inspect_hdr(hdr_path, toolchain["oiio"]) if hdr_path else None
    prepare_dome_run_dir(run_dir, args.overwrite, input_paths=input_paths)

    for sub in ("input", "scenes", "renders", "json", "logs", "pfm",
                "app_build", "app_render", "tmp_build", "tmp_render"):
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    app_build = prepare_app_dir(
        os.path.join(run_dir, "app_build"), toolchain["maya_version"], toolchain["maya_env"])
    app_render = prepare_app_dir(
        os.path.join(run_dir, "app_render"), toolchain["maya_version"], toolchain["maya_env"])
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
    manifest.update(mt.manifest_environment(toolchain, probe_info))
    manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
    all_records = []
    try:
        for renderer in renderers:
            rc = [c for c in run_cases if c.get("renderer") == renderer]
            if not rc:
                raise RuntimeError("no selected Dome cases for %s" % renderer)
            groups = {}
            for case in rc:
                groups.setdefault(case_group(case, case.get("scene_kind", "illumination")), []).append(case)
            for group, group_cases in groups.items():
                records, meta = render_group(renderer, group, group_cases, run_dir, args,
                                             build_env, render_env, manifest, manifest_path, toolchain)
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
