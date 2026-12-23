"""Extract linear-RGB statistics from rendered EXR files (stdlib + oiiotool).

Reads <run_dir>/cases.json and <run_dir>/json/render_manifest.json, converts
every rendered EXR to PFM with oiiotool, computes full-frame / patch stats,
and writes <run_dir>/json/measurements_raw.json. When the Maya version is not
specified, extraction inherits the version recorded in the render manifest;
legacy manifests without a recorded version default to 2024. An explicit
version that conflicts with the manifest fails before any output is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import traceback

from . import maya_tools as mt
from . import registry
from .pfm import PfmError, image_stats, read_pfm

DEFAULT_MAYA_VERSION = mt.DEFAULT_MAYA_VERSION
DEFAULT_OIIOTOOL = mt.default_oiio_path(DEFAULT_MAYA_VERSION)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def manifest_maya_version(manifest):
    """Return the Maya target year recorded by a render manifest, or None."""
    if not isinstance(manifest, dict):
        return None
    for key in ("maya_version", "maya_version_actual"):
        value = manifest.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        year = mt.version_year(value)
        if year not in mt.SUPPORTED_MAYA_VERSIONS:
            raise ValueError(
                "render manifest records unsupported Maya version %r in %s" % (value, key))
        return year
    return None


def resolve_extract_maya_version(run_dir, requested_version=None, manifest=None):
    """Resolve extraction target from an explicit version and/or the run manifest.

    Unspecified versions inherit the manifest-recorded version (legacy manifests
    without one default to Maya 2024). An explicit version conflicting with the
    recorded manifest version raises ValueError before any extraction output is
    produced. Returns (effective_version, recorded_version).
    """
    run_dir = os.path.abspath(run_dir)
    if manifest is None:
        manifest_path = os.path.join(run_dir, "json", "render_manifest.json")
        if os.path.isfile(manifest_path):
            manifest = read_json(manifest_path)
    recorded = manifest_maya_version(manifest)
    if requested_version is not None:
        requested = mt.validate_maya_version(requested_version)
        if recorded is not None and recorded != requested:
            raise ValueError(
                "Maya version conflict for %s: render manifest records %s, "
                "but --maya-version %s was requested" % (run_dir, recorded, requested))
        return requested, recorded
    if recorded is not None:
        return recorded, recorded
    return mt.DEFAULT_MAYA_VERSION, None


def native_effective(case):
    """Native effective intensity scale for the case's renderer/mode."""
    return registry.effective_intensity(
        case["renderer"], float(case["intensity"]), case.get("exposure", 0.0),
        kind=case.get("light_kind", "area"), mode=case.get("mode"), context=case)


def oiiotool_convert(oiiotool, exr_path, pfm_path, timeout=120):
    os.makedirs(os.path.dirname(os.path.abspath(pfm_path)), exist_ok=True)
    cmd = [oiiotool, exr_path, "-o", pfm_path]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0 or not os.path.isfile(pfm_path):
        raise RuntimeError("oiiotool EXR->PFM failed rc=%s stderr=%s stdout=%s" % (
            proc.returncode, (proc.stderr or "")[-1000:], (proc.stdout or "")[-1000:]))
    return cmd


def oiiotool_info(oiiotool, exr_path, timeout=60):
    cmd = [oiiotool, "--info", "-v", exr_path]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        text = (proc.stdout or "") + (proc.stderr or "")
        return {"command": cmd, "returncode": proc.returncode, "text": text[:20000]}
    except Exception as exc:
        return {"command": cmd, "error": repr(exc)}


def extract_run(run_dir, oiiotool=None, timeout=120, maya_version=None):
    run_dir = os.path.abspath(run_dir)
    manifest = read_json(os.path.join(run_dir, "json", "render_manifest.json"))
    effective_version, _recorded_version = resolve_extract_maya_version(
        run_dir, requested_version=maya_version, manifest=manifest)
    if oiiotool is None:
        oiiotool = mt.default_oiio_path(effective_version)
    cases = read_json(os.path.join(run_dir, "cases.json"))
    if not os.path.isfile(oiiotool):
        raise RuntimeError("oiiotool missing: %s" % oiiotool)
    by_renderer = {}
    for case in cases:
        by_renderer.setdefault(case["renderer"], []).append(case)
    pfm_root = os.path.join(run_dir, "pfm")
    results = []
    info_cache = {}
    renderers_meta = {}
    for renderer, renderer_cases in by_renderer.items():
        if renderer not in manifest.get("renderers", {}):
            raise RuntimeError("render manifest missing renderer %s" % renderer)
        rman = manifest["renderers"][renderer]
        width, height = int(rman["resolution"][0]), int(rman["resolution"][1])
        files = rman["files"]
        build_report = read_json(rman["build_report"])
        if build_report.get("status") != "ok":
            raise RuntimeError("build report for %s is not ok" % renderer)
        keyframes = {kf["case_id"]: kf for kf in build_report["keyframes"]}
        first_info = None
        for case in renderer_cases:
            cid = case["id"]
            if cid not in files:
                raise RuntimeError("no rendered EXR mapped for %s/%s" % (renderer, cid))
            exr_path = os.path.abspath(files[cid])
            if not os.path.isfile(exr_path):
                raise RuntimeError("rendered EXR missing: %s" % exr_path)
            if renderer not in info_cache:
                info_cache[renderer] = oiiotool_info(oiiotool, exr_path)
            pfm_path = os.path.join(pfm_root, renderer, "%s.pfm" % cid)
            cmd = oiiotool_convert(oiiotool, exr_path, pfm_path, timeout=timeout)
            w, h, rgb = read_pfm(pfm_path)
            if (w, h) != (width, height):
                raise RuntimeError("resolution mismatch for %s/%s: expected %dx%d got %dx%d" % (
                    renderer, cid, width, height, w, h))
            stats = image_stats(w, h, rgb, grid=5)
            if stats["full"]["mean_luma"] <= 0.0:
                raise RuntimeError("non-positive mean luminance for %s/%s" % (renderer, cid))
            kf = keyframes.get(cid)
            if not kf:
                raise RuntimeError("build report missing keyframe readback for %s" % cid)
            rec = {
                "case_id": cid,
                "renderer": renderer,
                "role": case.get("role", "unspecified"),
                "frame": kf["frame"],
                "intensity": float(case["intensity"]),
                "exposure": float(case.get("exposure", 0.0)),
                "light_scale": float(case.get("light_scale", 1.0)),
                "native_effective": native_effective(case),
                "requested": kf["requested"],
                "keyframe_readback": kf["readback"],
                "exr_path": exr_path,
                "exr_relpath": os.path.relpath(exr_path, run_dir).replace("\\", "/"),
                "exr_sha256": sha256_file(exr_path),
                "pfm_conversion_command": cmd,
                "stats": stats,
            }
            results.append(rec)
        renderers_meta[renderer] = {
            "case_count": len(renderer_cases),
            "resolution": [width, height],
            "scene": rman.get("scene"),
            "exr_info_first_frame": info_cache.get(renderer),
            "plugin": build_report.get("environment", {}).get("plugin"),
            "renderer_settings": build_report.get("renderer_settings"),
        }
    payload = {
        "schema": "maya_light_lab_measurements_raw_v1",
        "run_dir": run_dir,
        "oiiotool": oiiotool,
        "case_count": len(results),
        "renderers": renderers_meta,
        "measurements": results,
    }
    out_path = os.path.join(run_dir, "json", "measurements_raw.json")
    write_json(out_path, payload)
    return out_path, payload


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True)
    parser.add_argument(
        "--maya-version", choices=mt.SUPPORTED_MAYA_VERSIONS, default=None,
        help="Target Maya version for the default oiiotool path (default: reuse the "
             "version recorded in the run manifest; runs without one default to 2024)")
    parser.add_argument(
        "--oiio", "--oiiotool", dest="oiio", default=None,
        help="Explicit oiiotool.exe override (alias: --oiiotool; "
             "default: version-resolved Arnold maya<version>/bin/oiiotool.exe)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        oiio_override = mt.normalize_override(args.oiio, "oiio")
    except ValueError as exc:
        parser.error(str(exc))
    try:
        out_path, payload = extract_run(
            args.run_dir, oiiotool=oiio_override, maya_version=args.maya_version)
        print("EXTRACT_OK %d measurements -> %s" % (payload["case_count"], out_path))
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
