"""Regression checks for path-independent analyzer outputs and semantic run IDs."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
for path in (ROOT, SCRIPTS):
    if path not in sys.path:
        sys.path.insert(0, path)

AREA_MODES = ("arnold_unnorm", "vray_u1", "vray_u2", "vray_u3", "vray_u4")
GEOMETRY_MODES = ("arnold_norm_true", "vray_units0")


def write_json(path, payload):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=True)
        handle.write("\n")


def write_pfm(path, width, height, values):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(("PF\n%d %d\n-1.0\n" % (width, height)).encode("ascii"))
        handle.write(struct.pack("<%df" % len(values), *values))


def digest(label):
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def stats(value):
    return {
        "full": {
            "mean_luma": float(value),
            "mean_rgb": [float(value)] * 3,
            "min_rgb": 0.0,
            "max_rgb": float(value),
        }
    }


def measurement(case_id, renderer, intensity, exposure, native_effective,
                mean_luma, exr_relpath):
    return {
        "case_id": case_id,
        "renderer": renderer,
        "role": "calibration",
        "intensity": float(intensity),
        "exposure": float(exposure),
        "native_effective": float(native_effective),
        "stats": stats(mean_luma),
        "exr_relpath": exr_relpath,
        "exr_sha256": digest(case_id),
    }


def build_area_modes_fixture(root, baseline_dirname):
    baseline_dir = os.path.join(root, baseline_dirname)
    shapes = (("sq2", 2.0, 2.0), ("sq4", 4.0, 4.0))
    baseline_cases = []
    baseline_measurements = []
    for index, (label, width_cm, height_cm) in enumerate(shapes, 1):
        case_id = "real_arnold_%s" % label
        baseline_cases.append({
            "id": case_id, "renderer": "arnold", "role": "real_size",
            "shape_label": label, "intensity": 1.0, "exposure": 0.0,
            "light_width_cm": width_cm, "light_height_cm": height_cm,
            "light_area_cm2": width_cm * height_cm,
        })
        effective = width_cm * height_cm
        baseline_measurements.append(measurement(
            case_id, "arnold", 1.0, 0.0, effective, 2.0 * effective,
            "renders/arnold/raw.%04d.exr" % index))
    write_json(os.path.join(baseline_dir, "cases.json"), baseline_cases)
    write_json(os.path.join(baseline_dir, "json", "measurements_raw.json"),
               {"measurements": baseline_measurements})

    run_root = os.path.join(root, "area_mode_runs")
    lab_rows = ((1.0, 0.0), (1.0, 1.0), (2.0, 0.0), (4.0, 0.0))
    for name in AREA_MODES:
        renderer = "arnold" if name == "arnold_unnorm" else "vray"
        lab_dir = os.path.join(run_root, "%s_lab" % name)
        lab_cases = []
        lab_measurements = []
        for index, (intensity, exposure) in enumerate(lab_rows, 1):
            case_id = "cal_%s_%02d" % (name, index)
            effective = (intensity * (2.0 ** exposure)
                         if renderer == "arnold" else intensity)
            lab_cases.append({
                "id": case_id, "renderer": renderer, "role": "calibration",
                "intensity": intensity, "exposure": exposure,
            })
            lab_measurements.append(measurement(
                case_id, renderer, intensity, exposure, effective, effective,
                "renders/%s/raw.%04d.exr" % (renderer, index)))
        write_json(os.path.join(lab_dir, "cases.json"), lab_cases)
        write_json(os.path.join(lab_dir, "json", "measurements_raw.json"),
                   {"measurements": lab_measurements})

        real_dir = os.path.join(run_root, "%s_real" % name)
        real_cases = []
        real_measurements = []
        for index, (label, width_cm, height_cm) in enumerate(shapes, 1):
            case_id = "real_%s_%s" % (name, label)
            real_cases.append({
                "id": case_id, "renderer": renderer, "role": "real_size",
                "shape_label": label, "intensity": 1.0, "exposure": 0.0,
                "light_width_cm": width_cm, "light_height_cm": height_cm,
                "light_area_cm2": width_cm * height_cm,
            })
            real_measurements.append(measurement(
                case_id, renderer, 1.0, 0.0, 1.0, 1.0,
                "renders/%s/raw.%04d.exr" % (renderer, index)))
        write_json(os.path.join(real_dir, "cases.json"), real_cases)
        write_json(os.path.join(real_dir, "json", "measurements_raw.json"),
                   {"measurements": real_measurements})
    return run_root, baseline_dir


def build_area_geometry_fixture(root, run_root_name):
    run_root = os.path.join(root, run_root_name)
    conditions = (
        ("reference", "ref_side2_d8_a0", 2.0, 2.0, 4.0, 8.0, 0.0),
        ("distance", "side2_d4_a0", 2.0, 2.0, 4.0, 4.0, 0.0),
    )
    for name in GEOMETRY_MODES:
        renderer = "arnold" if name == "arnold_norm_true" else "vray"
        run_dir = os.path.join(run_root, "geometry_%s" % name)
        cases = []
        measurements = []
        for index, (axis, label, width_cm, height_cm, area_cm2,
                    distance_cm, angle_deg) in enumerate(conditions, 1):
            case_id = "geom_%s_%s" % (name, label)
            cases.append({
                "id": case_id, "renderer": renderer, "role": "geometry",
                "geometry_axis": axis, "condition_label": label,
                "light_width_cm": width_cm, "light_height_cm": height_cm,
                "light_area_cm2": area_cm2, "distance_cm": distance_cm,
                "incidence_angle_deg": angle_deg,
            })
            mean_luma = 1.0 if axis == "reference" else 0.4
            if renderer == "vray":
                mean_luma *= 1.1
            measurements.append(measurement(
                case_id, renderer, 1.0, 0.0, 1.0, mean_luma,
                "renders/%s/raw.%04d.exr" % (renderer, index)))
        write_json(os.path.join(run_dir, "cases.json"), cases)
        write_json(os.path.join(run_dir, "json", "measurements_raw.json"),
                   {"measurements": measurements})
    return run_root


def build_dome_fixture(root, illumination_name="illumination-input",
                       orientation_name="orientation-input",
                       probe_name="probe-input"):
    hdr_asset = {
        "basename": "fixture.hdr", "size_bytes": 123, "sha256": digest("hdr"),
        "width": 8, "height": 4, "channels": 3, "format_description": "float hdr",
    }
    illumination_dir = os.path.join(root, illumination_name)
    illum_rows = ((1.0, 0.0), (1.0, 1.0), (2.0, 0.0), (4.0, 0.0))
    illum_measurements = []
    for index, (intensity, exposure) in enumerate(illum_rows, 1):
        case_id = "ill_white_arnold_%02d" % index
        effective = intensity * (2.0 ** exposure)
        mean_luma = 0.5 * effective
        record = measurement(
            case_id, "arnold", intensity, exposure, effective, mean_luma,
            "renders/arnold/constant/raw.%04d.exr" % index)
        record.update({
            "group": "constant", "scene_kind": "illumination",
            "role": "dome_calibration", "material": "white",
            "normalize": True, "color": [1.0, 1.0, 1.0],
            "exposure_applies": True, "yaw_world_degrees": 0.0,
        })
        record["stats"]["full"]["mean_rgb"] = [mean_luma] * 3
        illum_measurements.append(record)
    write_json(os.path.join(illumination_dir, "json", "measurements_raw.json"), {
        "schema": "fixture_dome_raw", "case_count": len(illum_measurements),
        "hdr_asset": hdr_asset, "hdr_color_space": "Linear Rec.709 (sRGB)",
        "measurements": illum_measurements,
    })

    orientation_dir = os.path.join(root, orientation_name)
    pfm_dir = os.path.join(orientation_dir, "pfm", "fixture")
    orientation_records = []
    for renderer in ("arnold", "vray"):
        for yaw in (0.0, 30.0):
            case_id = "ori_%s_yaw%g" % (renderer, yaw)
            pfm_path = os.path.join(pfm_dir, "%s.pfm" % case_id)
            values = [1.0 + 0.1 * index + (0.5 if renderer == "vray" else 0.0)
                      + 0.01 * yaw for index in range(12)]
            write_pfm(pfm_path, 2, 2, values)
            orientation_records.append({
                "case_id": case_id, "renderer": renderer,
                "yaw_world_degrees": yaw,
                "exr_relpath": "renders/%s/orientation/raw.0001.exr" % renderer,
                "pfm_path": pfm_path,
                "keyframe_readback": {"readback": {"rotateY": yaw}},
            })
    manifest = {"groups": {
        "%s_orientation" % renderer: {"resolution": [2, 2]}
        for renderer in ("arnold", "vray")
    }}
    write_json(os.path.join(orientation_dir, "json", "measurements_raw.json"), {
        "case_count": len(orientation_records), "hdr_asset": hdr_asset,
        "hdr_color_space": "Linear Rec.709 (sRGB)",
        "measurements": orientation_records,
    })
    write_json(os.path.join(orientation_dir, "json", "render_manifest.json"), manifest)

    probe_root = os.path.join(root, probe_name)
    probe_values = {
        "shader": {"em1": 0.2164143, "e1": 0.2164143},
        "texture": {"em1": 0.1082326, "e1": 0.4329289},
    }
    for mode in ("shader", "texture"):
        for label, exponent in (("em1", -1.0), ("e1", 1.0)):
            case_id = "p_%s_%s" % (mode, label)
            record = {
                "case_id": case_id, "renderer": "redshift", "material": "hdri",
                "intensity": 1.0, "exposure": exponent,
                "native_effective": 1.0, "exposure_applies": None,
                "keyframe_readback": {"readback": {"exposure0": exponent}},
                "stats": stats(probe_values[mode][label]),
                "exr_relpath": "renders/redshift/hdri/raw.0001.exr",
                "exr_sha256": digest(case_id),
            }
            write_json(os.path.join(
                probe_root, "run_%s_%s" % (mode, label), "json", "measurements_raw.json"),
                {"measurements": [record]})
    return illumination_dir, orientation_dir, probe_root


class AnalyzerPathIndependenceTests(unittest.TestCase):
    def assert_no_path_leak(self, output_bytes, input_root):
        for token in (b"run_dir_rel", b"baseline_run_dir_rel", b"outputs/",
                      os.path.abspath(input_root).encode("utf-8")):
            self.assertNotIn(token, output_bytes)

    def test_area_modes_output_is_independent_of_input_directory(self):
        import analyze_area_modes
        with tempfile.TemporaryDirectory(prefix="light-lab-area-modes-") as temp:
            outputs = []
            for index, names in enumerate((("input-alpha", "baseline-alpha"), (
                    "input-beta-renamed", "baseline-beta")), 1):
                input_root = os.path.join(temp, names[0])
                run_root, baseline_dir = build_area_modes_fixture(input_root, names[1])
                out_dir = os.path.join(temp, "out-%d" % index)
                with contextlib.redirect_stdout(io.StringIO()):
                    status = analyze_area_modes.main([
                        "--run-root", run_root,
                        "--real-baseline-run", baseline_dir,
                        "--out-dir", out_dir,
                    ])
                self.assertEqual(status, 0)
                payload = Path(out_dir, "area_modes.json").read_bytes()
                self.assert_no_path_leak(payload, input_root)
                doc = json.loads(payload.decode("utf-8"))
                self.assertEqual(doc["schema"], "maya_light_lab_area_modes_v2")
                for name in AREA_MODES:
                    self.assertEqual(doc["modes"][name]["lab"]["run_id"],
                                     "area_modes_%s_lab" % name)
                    self.assertEqual(doc["modes"][name]["real_size"]["run_id"],
                                     "area_modes_%s_real_size" % name)
                    self.assertEqual(doc["modes"][name]["real_size"]["baseline_run_id"],
                                     "real_size_arnold_normalize_true")
                outputs.append((payload, Path(
                    out_dir, "area_modes_real_size.csv").read_bytes()))
            self.assertEqual(outputs[0], outputs[1])

    def test_area_geometry_output_is_independent_of_input_directory(self):
        import analyze_area_geometry
        with tempfile.TemporaryDirectory(prefix="light-lab-area-geometry-") as temp:
            outputs = []
            for index, name in enumerate(("geometry-input-alpha", "geometry-input-beta"), 1):
                input_root = os.path.join(temp, name)
                run_root = build_area_geometry_fixture(input_root, "semantic-runs")
                out_dir = os.path.join(temp, "out-%d" % index)
                with contextlib.redirect_stdout(io.StringIO()):
                    status = analyze_area_geometry.main([
                        "--run-root", run_root, "--out-dir", out_dir,
                    ])
                self.assertEqual(status, 0)
                payload = Path(out_dir, "area_geometry.json").read_bytes()
                self.assert_no_path_leak(payload, input_root)
                doc = json.loads(payload.decode("utf-8"))
                self.assertEqual(doc["schema"], "maya_light_lab_area_geometry_v2")
                for mode in GEOMETRY_MODES:
                    self.assertEqual(doc["modes"][mode]["run_id"],
                                     "area_geometry_%s" % mode)
                outputs.append((payload, Path(
                    out_dir, "area_geometry_measurements.csv").read_bytes()))
            self.assertEqual(outputs[0], outputs[1])

    def test_dome_output_is_independent_of_input_directory(self):
        import analyze_dome_calibration
        with tempfile.TemporaryDirectory(prefix="light-lab-dome-") as temp:
            outputs = []
            for index, names in enumerate((("dome-alpha", "input-a-illum", "input-a-orient",
                                            "input-a-probe"), (
                    "dome-beta", "renamed-illum", "renamed-orient", "renamed-probe")), 1):
                input_root = os.path.join(temp, names[0])
                illum, orient, probe = build_dome_fixture(
                    input_root, names[1], names[2], names[3])
                out_dir = os.path.join(temp, "out-%d" % index)
                with contextlib.redirect_stdout(io.StringIO()):
                    analyze_dome_calibration.main([
                        "--illumination-run", illum,
                        "--orientation-run", orient,
                        "--redshift-exposure-probe", probe,
                        "--out-dir", out_dir,
                    ])
                payload = Path(out_dir, "dome_calibration.json").read_bytes()
                self.assert_no_path_leak(payload, input_root)
                doc = json.loads(payload.decode("utf-8"))
                self.assertEqual(doc["schema"], "maya_light_lab_dome_calibration_v2")
                self.assertEqual(doc["illumination"]["run_id"], "dome_illumination")
                self.assertEqual(doc["orientation"]["run_id"], "dome_orientation")
                expected_probe_ids = {
                    ("shader", "-1.0"): "dome_exposure_probe_shader_neg1",
                    ("shader", "1.0"): "dome_exposure_probe_shader_pos1",
                    ("texture", "-1.0"): "dome_exposure_probe_texture_neg1",
                    ("texture", "1.0"): "dome_exposure_probe_texture_pos1",
                }
                for mode in ("shader", "texture"):
                    for exposure, run in doc["redshift_exposure_mode_probe"][mode]["runs"].items():
                        self.assertEqual(run["run_id"], expected_probe_ids[(mode, exposure)])
                outputs.append((payload, Path(
                    out_dir, "dome_measurements.csv").read_bytes()))
            self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
