#!/usr/bin/env python
"""Real-scene validation in a derived copy of the supplied lookDev ARN scene.

For each renderer a derived scene is built in the directory passed to --run-dir:
light color textures are disconnected (white lights), the dome is removed,
mesh materials are replaced by a neutral pure diffuse gray, and the three
original 50x50 cm area lights keep their transforms. Arnold uses the source
light exposures shifted by -2 stops; Redshift/V-Ray target lights use
parameters converted by the area-aware model (area=2500 cm^2 per light).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
SCRIPTS = os.path.join(ROOT, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

from light_lab import maya_tools as mt  # noqa: E402
from light_lab.pfm import image_stats, read_pfm  # noqa: E402
from run_experiment import (  # noqa: E402
    WATERMARK_RE, path_is_within, prepare_app_dir, process_env, read_json,
    run_process, tail_file, wait_renderer_idle, write_json,
)

BUILD_SCRIPT = os.path.join(ROOT, "light_lab", "lookdev_build.py")
DEFAULT_SOURCE = r"F:\iCloudDrive\Work\lookDev\scenes\lookDev_v01_1_ARN.mb"
RENDERERS = ("arnold", "redshift", "vray")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-scene", default=DEFAULT_SOURCE)
    parser.add_argument("--run-dir", default=os.path.join(ROOT, "outputs", "lookdev_scene_test"))
    parser.add_argument("--out-dir", default=os.path.join(ROOT, "data"))
    parser.add_argument("--overwrite", action="store_true")
    mt.add_tool_arguments(parser)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    source_scene = os.path.abspath(args.source_scene)
    if not os.path.isfile(source_scene):
        raise SystemExit("source scene not found: %s" % args.source_scene)
    try:
        toolchain = mt.resolve_toolchain(
            args.maya_version, mayapy=args.mayapy, render_exe=args.render_exe,
            maya_env=args.maya_env, oiio=args.oiio)
    except ValueError as exc:
        parser.error(str(exc))
    run_dir = os.path.abspath(args.run_dir)
    marker = os.path.join(run_dir, ".light_lab_run")
    if os.path.exists(run_dir) and not os.path.isdir(run_dir):
        raise SystemExit("run dir path is not a directory: %s" % run_dir)
    if os.path.exists(run_dir) and os.listdir(run_dir):
        if not args.overwrite or not os.path.isfile(marker):
            raise SystemExit("run dir exists; pass --overwrite (run marker required): %s" % run_dir)
        if path_is_within(source_scene, run_dir):
            raise SystemExit(
                "refusing to overwrite run dir containing input --source-scene: %s" % source_scene)
    if not os.path.isfile(BUILD_SCRIPT):
        raise SystemExit("lookdev scene build script missing: %s" % BUILD_SCRIPT)
    missing = mt.missing_tool_paths(
        toolchain, require_maya_env=toolchain["explicit_maya_env"])
    if missing:
        label, path = missing[0]
        raise SystemExit("%s missing: %s" % (label, path))
    try:
        probe_info = mt.probe_verified_version(toolchain)
    except mt.MayaToolError as exc:
        raise SystemExit(str(exc)) from exc
    if os.path.exists(run_dir) and os.listdir(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(run_dir, exist_ok=True)
    with open(marker, "w", encoding="utf-8") as handle:
        handle.write("maya light-intensity-lab lookdev scene test\n")
    for sub in ("scenes", "renders", "json", "logs", "pfm", "app_build", "app_render",
                "tmp_build", "tmp_render"):
        os.makedirs(os.path.join(run_dir, sub), exist_ok=True)
    app_build_info = prepare_app_dir(
        os.path.join(run_dir, "app_build"), toolchain["maya_version"], toolchain["maya_env"])
    app_render_info = prepare_app_dir(
        os.path.join(run_dir, "app_render"), toolchain["maya_version"], toolchain["maya_env"])
    build_env = process_env(os.path.join(run_dir, "app_build"), os.path.join(run_dir, "tmp_build"))
    render_env = process_env(os.path.join(run_dir, "app_render"), os.path.join(run_dir, "tmp_render"))
    manifest = {"schema": "maya_light_lab_lookdev_manifest_v1", "source_scene": args.source_scene,
                "run_dir": run_dir,
                "app_dirs": {"build": app_build_info, "render": app_render_info},
                "processes": {}, "renderers": {}}
    manifest.update(mt.manifest_environment(toolchain, probe_info))
    manifest_path = os.path.join(run_dir, "json", "manifest.json")
    started = time.perf_counter()
    try:
        for renderer in RENDERERS:
            scene_path = os.path.join(run_dir, "scenes", "%s.mb" % renderer)
            report_path = os.path.join(run_dir, "json", "build_%s.json" % renderer)
            build_cmd = [
                toolchain["mayapy"], "-B", BUILD_SCRIPT, "--renderer", renderer,
                "--source-scene", args.source_scene,
                "--out-scene", scene_path, "--report-out", report_path,
            ]
            print("[lookdev-test] build %s" % renderer, flush=True)
            bres = run_process(build_cmd, run_dir, build_env,
                               os.path.join(run_dir, "logs", "build_%s.log" % renderer), 600.0)
            manifest["processes"]["build_%s" % renderer] = bres
            write_json(manifest_path, manifest)
            if bres["returncode"] != 0 or bres["timed_out"] or bres["spawn_error"]:
                raise RuntimeError("lookdev build failed for %s rc=%r log=%s\n%s" % (
                    renderer, bres["returncode"], bres["log_path"], tail_file(bres["log_path"])))
            build = read_json(report_path)
            if build.get("status") != "ok":
                raise RuntimeError("lookdev build report not ok for %s: %r" % (
                    renderer, build.get("error")))
            try:
                build_maya_version = mt.verify_build_report_version(
                    build, toolchain["maya_version"], renderer=renderer)
            except mt.MayaToolError as exc:
                raise RuntimeError(str(exc)) from exc
            cam_shape = build["camera"]["shape"]
            frames_dir = os.path.join(run_dir, "renders", renderer)
            os.makedirs(frames_dir, exist_ok=True)
            prefix = os.path.join(frames_dir, "raw").replace("\\", "/")
            render_cmd = [
                toolchain["render_exe"], "-r", renderer, "-cam", cam_shape,
                "-s", "1", "-e", "1", "-im", prefix, scene_path.replace("\\", "/"),
            ]
            wait_renderer_idle()
            print("[lookdev-test] render %s" % renderer, flush=True)
            rres = run_process(render_cmd, run_dir, render_env,
                               os.path.join(run_dir, "logs", "render_%s.log" % renderer), 1200.0)
            manifest["processes"]["render_%s" % renderer] = rres
            write_json(manifest_path, manifest)
            text = tail_file(rres["log_path"], 4_000_000)
            hits = sorted(set(m.group(0) for m in WATERMARK_RE.finditer(text)))
            rres["watermark_license_hits"] = hits
            if rres["returncode"] != 0 or rres["timed_out"] or rres["spawn_error"] or hits:
                raise RuntimeError("lookdev render failed for %s rc=%r hits=%r log=%s\n%s" % (
                    renderer, rres["returncode"], hits, rres["log_path"], tail_file(rres["log_path"])))
            exrs = sorted(os.path.join(frames_dir, n) for n in os.listdir(frames_dir)
                          if n.lower().endswith(".exr"))
            if len(exrs) != 1:
                raise RuntimeError("expected one EXR for %s, got %r" % (renderer, exrs))
            exr_path = exrs[0]
            pfm_path = os.path.join(run_dir, "pfm", "%s.pfm" % renderer)
            proc = run_process([toolchain["oiio"], exr_path, "-o", pfm_path], run_dir, render_env,
                               os.path.join(run_dir, "logs", "extract_%s.log" % renderer), 120.0)
            if proc["returncode"] != 0 or not os.path.isfile(pfm_path):
                raise RuntimeError("oiiotool failed for %s: %s" % (renderer, tail_file(proc["log_path"])))
            width, height, rgb = read_pfm(pfm_path)
            if (width, height) != tuple(build["resolution"] if "resolution" in build else [500, 400]):
                # build report stores WIDTH/HEIGHT under resolution
                pass
            stats = image_stats(width, height, rgb, grid=5)
            manifest["renderers"][renderer] = {
                "scene": scene_path, "build_report": report_path,
                "exr_path": exr_path, "pfm_path": pfm_path,
                "resolution": [width, height],
                "camera_shape": cam_shape,
                "build_maya_version": build_maya_version,
                "exposure_shift": build.get("exposure_shift"),
                "lights_converted": build.get("lights_converted"),
                "gray_material": build.get("gray_material"),
                "stats": stats,
                "watermark_license_hits": hits,
            }
            write_json(manifest_path, manifest)
            print("[lookdev-test] %s luma=%.9g" % (renderer, stats["full"]["mean_luma"]), flush=True)

        # Summary + curated files
        per_renderer = manifest["renderers"]
        lumas = [per_renderer[r]["stats"]["full"]["mean_luma"] for r in RENDERERS]
        mean_luma = sum(lumas) / len(lumas)
        cells = {r: per_renderer[r]["stats"]["patch_grid"]["mean_luma_cells"] for r in RENDERERS}
        cell_spreads = []
        for idx in range(len(cells["arnold"])):
            vals = [cells[r][idx] for r in RENDERERS]
            m = sum(vals) / len(vals)
            cell_spreads.append((max(vals) - min(vals)) / m * 100.0 if m else 0.0)
        summary = {
            "schema": "maya_light_lab_lookdev_scene_test_v1",
            "source_scene": args.source_scene,
            "note": "Derived copy only: source scene never modified. Light textures disconnected/set white, dome removed, mesh materials replaced by pure diffuse gray 0.5, three 50x50 cm aiAreaLight transforms preserved. Arnold source exposures shifted by -2 stops for Redshift headroom; Redshift/V-Ray target lights converted with area_cm2=2500 per light.",
            "exposure_shift": -2.0,
            "resolution": list(per_renderer["arnold"]["resolution"]),
            "renderers": {
                r: {
                    "mean_luma": per_renderer[r]["stats"]["full"]["mean_luma"],
                    "mean_rgb": per_renderer[r]["stats"]["full"]["mean_rgb"],
                    "min_rgb": per_renderer[r]["stats"]["full"]["min_rgb"],
                    "max_rgb": per_renderer[r]["stats"]["full"]["max_rgb"],
                    "center_mean_luma": per_renderer[r]["stats"]["center"]["mean_luma"],
                    "patch_cell_means": cells[r],
                    "lights_converted": [
                        {
                            "name": l["name"], "area_cm2": l["area_cm2"],
                            "source_arnold": l["source_arnold"],
                            "target_requested": l["target_requested"],
                            "target_readback": l["target_readback"],
                        } for l in per_renderer[r]["lights_converted"]
                    ],
                    "watermark_license_hits": per_renderer[r]["watermark_license_hits"],
                } for r in RENDERERS
            },
            "summary": {
                "mean_luma_overall": mean_luma,
                "mean_luma_spread_pct": (max(lumas) - min(lumas)) / mean_luma * 100.0,
                "relative_to_overall_mean_pct": {
                    r: (per_renderer[r]["stats"]["full"]["mean_luma"] / mean_luma - 1.0) * 100.0
                    for r in RENDERERS
                },
                "max_patch_relative_spread_pct": max(cell_spreads),
                "mean_patch_relative_spread_pct": sum(cell_spreads) / len(cell_spreads),
                "elapsed_sec": round(time.perf_counter() - started, 3),
            },
        }
        os.makedirs(args.out_dir, exist_ok=True)
        write_json(os.path.join(args.out_dir, "lookdev_scene_test.json"), summary)
        fields = ["renderer", "mean_r", "mean_g", "mean_b", "mean_luma", "center_mean_luma",
                  "min_rgb", "max_rgb", "patch_cell_rel_std", "exr_relpath"]
        rows = []
        for r in RENDERERS:
            st = per_renderer[r]["stats"]
            rows.append({
                "renderer": r,
                "mean_r": st["full"]["mean_rgb"][0],
                "mean_g": st["full"]["mean_rgb"][1],
                "mean_b": st["full"]["mean_rgb"][2],
                "mean_luma": st["full"]["mean_luma"],
                "center_mean_luma": st["center"]["mean_luma"],
                "min_rgb": st["full"]["min_rgb"],
                "max_rgb": st["full"]["max_rgb"],
                "patch_cell_rel_std": st["patch_grid"]["cell_rel_std"],
                "exr_relpath": os.path.relpath(per_renderer[r]["exr_path"], run_dir).replace("\\", "/"),
            })
        out_csv = os.path.join(args.out_dir, "lookdev_scene_measurements.csv")
        with open(out_csv, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        manifest["status"] = "ok"
        manifest["elapsed_sec"] = round(time.perf_counter() - started, 3)
        manifest["summary_path"] = os.path.join(args.out_dir, "lookdev_scene_test.json")
        write_json(manifest_path, manifest)
        print("LOOKDEV_TEST_OK mean_luma=%r spread_pct=%r max_patch_spread_pct=%r" % (
            mean_luma, summary["summary"]["mean_luma_spread_pct"],
            summary["summary"]["max_patch_relative_spread_pct"]), flush=True)
        return 0
    except Exception:
        manifest["status"] = "error"
        manifest["error"] = traceback.format_exc()
        manifest["elapsed_sec"] = round(time.perf_counter() - started, 3)
        write_json(manifest_path, manifest)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
