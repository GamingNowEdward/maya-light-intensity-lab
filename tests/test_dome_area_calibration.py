"""Checks for the dome calibration, area-mode and area-geometry curated data."""

import json
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

AREA_PATH = os.path.join(ROOT, "data", "area_modes.json")
DOME_PATH = os.path.join(ROOT, "data", "dome_calibration.json")
GEOMETRY_PATH = os.path.join(ROOT, "data", "area_geometry.json")
LEGACY_PATH_KEYS = {"run_dir_rel", "baseline_run_dir_rel"}


def iter_strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_strings(item)
    elif isinstance(value, str):
        yield value


def iter_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from iter_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_keys(item)


def assert_decoupled_run_fields(testcase, doc):
    testcase.assertFalse(LEGACY_PATH_KEYS.intersection(iter_keys(doc)))
    for value in iter_strings(doc):
        lower = value.lower()
        testcase.assertNotIn("outputs/", lower)
        testcase.assertNotRegex(lower, r"(?<![a-z0-9])p(?:\d+|x)[_-]")
        testcase.assertNotIn("\\", value)


def assert_sha256_hex(testcase, value):
    testcase.assertIsInstance(value, str)
    testcase.assertEqual(len(value), 64)
    int(value, 16)


class AreaModesDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(AREA_PATH, "r", encoding="utf-8") as handle:
            cls.doc = json.load(handle)

    def test_schema_existing_and_new_constants(self):
        doc = self.doc
        self.assertEqual(doc["schema"], "maya_light_lab_area_modes_v2")
        existing = doc["baseline"]["existing_constants"]
        self.assertAlmostEqual(existing["arnold_per_redshift"], 4.000374316520818, places=12)
        self.assertAlmostEqual(existing["arnold_per_vray"], 4.0069097111599605, places=12)
        arnold = doc["modes"]["arnold_unnorm"]["recommended_profile"]
        self.assertEqual(arnold["factor"], 4.0)
        self.assertEqual(arnold["power"], 1)
        v1 = doc["modes"]["vray_u1"]["recommended_profile"]
        self.assertEqual(v1["power"], 0)
        self.assertAlmostEqual(v1["factor"], 6.377634195707588, places=10)
        v2 = doc["modes"]["vray_u2"]["recommended_profile"]
        self.assertEqual(v2["power"], 1)
        self.assertAlmostEqual(v2["factor"], 0.008014286109283243, places=13)
        v3 = doc["modes"]["vray_u3"]["recommended_profile"]
        self.assertEqual(v3["power"], 0)
        self.assertAlmostEqual(v3["factor"], 4355.871291817964, places=9)
        v4 = doc["modes"]["vray_u4"]["recommended_profile"]
        self.assertEqual(v4["power"], 1)
        self.assertAlmostEqual(v4["factor"], 5.473848845179782, places=9)

    def test_fit_and_real_size_tolerances(self):
        doc = self.doc
        for name, info in doc["modes"].items():
            with self.subTest(mode=name):
                lab = info["lab"]
                free = lab["free_law"]
                self.assertAlmostEqual(free["intensity_exponent"], 1.0, delta=5e-4)
                self.assertLess(free["max_abs_rel_residual"], 0.0005)
                self.assertLess(lab["through_origin"]["max_abs_rel_error"], 0.0005)
                real = info["real_size"]
                fit = real["log_log_fit"]
                self.assertLess(fit["max_abs_relative_error_pct_vs_lab_k_rounded_power"], 0.25)
                self.assertAlmostEqual(fit["area_exponent"],
                                       0.0 if fit["rounded_power"] == 0 else 1.0,
                                       delta=0.002)
                self.assertEqual(fit["max_abs_log_residual"] < 0.0005, True)

    def test_semantic_run_ids_and_fingerprints(self):
        doc = self.doc
        self.assertEqual(
            set(doc["modes"]),
            {"arnold_unnorm", "vray_u1", "vray_u2", "vray_u3", "vray_u4"},
        )
        for name, info in doc["modes"].items():
            self.assertEqual(info["lab"]["run_id"], "area_modes_%s_lab" % name)
            self.assertEqual(info["real_size"]["run_id"],
                             "area_modes_%s_real_size" % name)
            self.assertEqual(info["real_size"]["baseline_run_id"],
                             "real_size_arnold_normalize_true")
            for shape in info["real_size"]["shapes"]:
                assert_sha256_hex(self, shape["mode"]["exr_sha256"])
                assert_sha256_hex(self, shape["arnold_normalized_baseline"]["exr_sha256"])
        first = doc["modes"]["arnold_unnorm"]["real_size"]["shapes"][0]
        self.assertEqual(first["mode"]["exr_sha256"],
                         "9690999aa9bad6597c32bf26b640c97844b8c07632b1d54c0b21d0a011aa88b6")
        self.assertEqual(first["arnold_normalized_baseline"]["exr_sha256"],
                         "9eabd8022ac8aa213941fd0f895d9fd3ca6df7720014b7d63c5ac54137504247")
        assert_decoupled_run_fields(self, doc)

    def test_no_absolute_paths_in_curated_data(self):
        for value in iter_strings(self.doc):
            self.assertNotIn("C:/", value)
            self.assertNotIn("C:\\", value)
            self.assertNotIn("Program Files", value)


class CompareRgbRegressionTests(unittest.TestCase):
    def test_nonzero_mean_pearson_uses_pixel_count_and_channel_metrics_stay_correct(self):
        scripts_dir = os.path.join(ROOT, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from analyze_dome_calibration import _compare_rgb

        a = [0.10, 0.10, 0.10, 0.20, 0.20, 0.20,
             0.30, 0.30, 0.30, 0.40, 0.40, 0.40]
        b = [0.15, 0.15, 0.15, 0.18, 0.18, 0.18,
             0.36, 0.36, 0.36, 0.41, 0.41, 0.41]
        pixels = len(a) // 3

        def luma(values):
            return [0.2126 * values[i] + 0.7152 * values[i + 1] + 0.0722 * values[i + 2]
                    for i in range(0, len(values), 3)]

        def pearson(xs, ys):
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            vx = sum((x - mx) ** 2 for x in xs)
            vy = sum((y - my) ** 2 for y in ys)
            return cov / math.sqrt(vx * vy)

        la, lb = luma(a), luma(b)
        expected_luma = pearson(la, lb)
        expected_log = pearson([math.log(x) for x in la], [math.log(y) for y in lb])
        result = _compare_rgb(a, b)
        self.assertEqual(result["pixel_count"], pixels)
        self.assertAlmostEqual(result["luma_pearson"], expected_luma, places=12)
        self.assertAlmostEqual(result["log_luma_pearson"], expected_log, places=12)

        channels = len(a)
        mean_abs = sum(abs(x - y) for x, y in zip(a, b)) / channels
        l1_rel = sum(abs(x - y) for x, y in zip(a, b)) / sum(abs(y) for y in b)
        self.assertAlmostEqual(result["mean_abs_diff"], mean_abs, places=12)
        self.assertAlmostEqual(result["max_abs_diff"], 0.06, places=12)
        self.assertAlmostEqual(result["l1_relative_to_reference"], l1_rel, places=12)

        # The old code divided the pixel-luma sum by the 3*pixel RGB count,
        # which produced a different correlation on nonzero-mean images.
        wrong_la = luma(a)
        wrong_lb = luma(b)
        wrong_ma, wrong_mb = sum(wrong_la) / channels, sum(wrong_lb) / channels
        wrong_cov = sum((x - wrong_ma) * (y - wrong_mb)
                        for x, y in zip(wrong_la, wrong_lb))
        wrong_va = sum((x - wrong_ma) ** 2 for x in wrong_la)
        wrong_vb = sum((y - wrong_mb) ** 2 for y in wrong_lb)
        wrong_pearson = wrong_cov / math.sqrt(wrong_va * wrong_vb)
        self.assertGreater(abs(result["luma_pearson"] - wrong_pearson), 1e-3)

        # Identical nonzero-mean images have correlation 1.0 in both domains.
        identical = _compare_rgb(a, a)
        self.assertAlmostEqual(identical["luma_pearson"], 1.0, places=12)
        self.assertAlmostEqual(identical["log_luma_pearson"], 1.0, places=12)


class DomeCalibrationDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DOME_PATH, "r", encoding="utf-8") as handle:
            cls.doc = json.load(handle)

    def test_schema_asset_and_color_space(self):
        doc = self.doc
        self.assertEqual(doc["schema"], "maya_light_lab_dome_calibration_v2")
        asset = doc["scope"]["hdr_asset"]
        self.assertEqual(asset["basename"], "brown_photostudio_07_8k_adj.hdr")
        self.assertEqual(asset["size_bytes"], 100876871)
        self.assertEqual(
            asset["sha256"],
            "473b16b46eaf60807a3a26936d67fd415c9f7b658bdabe75742c4bba69137bb9")
        self.assertEqual(doc["scope"]["hdr_color_space"], "Linear Rec.709 (sRGB)")

    def test_illumination_ratios_and_mode_coverage(self):
        doc = self.doc
        illum = doc["illumination"]
        for material in ("white", "color", "hdri"):
            for renderer in ("arnold", "redshift", "vray"):
                modes = illum["ratios"][material][renderer]
                if renderer in ("arnold", "redshift"):
                    self.assertEqual(set(modes), {"normalize=true", "normalize=false"})
                else:
                    self.assertEqual(set(modes), {"default"})
                for mode, ratio in modes.items():
                    self.assertLess(abs(ratio["relative_to_arnold_default"] - 1.0), 0.01,
                                    (material, renderer, mode))
        # Redshift HDRI uses the Shader mapSource and ignores exposure0; its
        # fit must therefore use intensity only and still match Arnold.
        redshifts = illum["fits"]["hdri"]["redshift"]
        for mode, fit in redshifts.items():
            self.assertFalse(fit["exposure_applies"], mode)
            self.assertEqual(fit["sample_count"], 4)

    def test_redshift_exposure_mode_probe(self):
        probe = self.doc["redshift_exposure_mode_probe"]
        expected_ids = {
            ("shader", "-1.0"): "dome_exposure_probe_shader_neg1",
            ("shader", "1.0"): "dome_exposure_probe_shader_pos1",
            ("texture", "-1.0"): "dome_exposure_probe_texture_neg1",
            ("texture", "1.0"): "dome_exposure_probe_texture_pos1",
        }
        for mode in ("shader", "texture"):
            for exposure, run in probe[mode]["runs"].items():
                self.assertEqual(run["run_id"], expected_ids[(mode, exposure)])
                assert_sha256_hex(self, run["exr_sha256"])
                self.assertTrue(run["exr_relpath"].startswith("renders/"))
        self.assertEqual(
            probe["shader"]["runs"]["-1.0"]["exr_sha256"],
            "a2250ae535c385abc3bf60032aa119626a968999a40e1ca2045ed5406b02bd34")
        self.assertAlmostEqual(probe["shader"]["ratio_pos_over_neg"], 1.0, delta=0.01)
        self.assertTrue(probe["shader"]["shader_ignores_exposure0"])
        self.assertFalse(probe["shader"]["resolved_exposure_applies"])
        self.assertAlmostEqual(probe["texture"]["ratio_pos_over_neg"], 4.0, delta=0.05)
        self.assertTrue(probe["texture"]["resolved_exposure_applies"])

    def test_semantic_run_ids_and_decoupled_paths(self):
        doc = self.doc
        self.assertEqual(doc["illumination"]["run_id"], "dome_illumination")
        self.assertEqual(doc["orientation"]["run_id"], "dome_orientation")
        assert_decoupled_run_fields(self, doc)

    def test_orientation_alignment_and_rotation(self):
        orientation = self.doc["orientation"]
        comps = orientation["against_vray_reference"]
        for yaw in ("yaw_0", "yaw_30"):
            for renderer in ("arnold", "redshift"):
                metrics = comps[yaw][renderer]
                self.assertEqual(metrics["pixel_count"], 65536, (yaw, renderer))
                self.assertGreater(metrics["luma_pearson"], 0.99, (yaw, renderer))
                self.assertLess(metrics["l1_relative_to_reference"], 0.05, (yaw, renderer))
        # Rotating the dome by 30 degrees must materially change the image.
        for renderer, metrics in orientation["rotation_change_last_vs_first"].items():
            self.assertLess(metrics["luma_pearson"], 0.8, renderer)

    def test_no_absolute_paths_in_curated_data(self):
        for value in iter_strings(self.doc):
            self.assertNotIn("C:/", value)
            self.assertNotIn("C:\\", value)
            self.assertNotIn("Program Files", value)


@unittest.skipUnless(os.path.isfile(GEOMETRY_PATH), "area geometry curated data not generated yet")
class AreaGeometryDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(GEOMETRY_PATH, "r", encoding="utf-8") as handle:
            cls.doc = json.load(handle)

    def test_schema_and_mode_coverage(self):
        doc = self.doc
        self.assertEqual(doc["schema"], "maya_light_lab_area_geometry_v2")
        expected_modes = ("arnold_norm_true", "arnold_norm_false", "redshift_default",
                          "redshift_norm_true", "vray_units0", "vray_units1",
                          "vray_units2", "vray_units3", "vray_units4")
        for name in expected_modes:
            self.assertIn(name, doc["modes"])
            self.assertEqual(doc["modes"][name]["run_id"],
                             "area_geometry_%s" % name)
        self.assertEqual(doc["scene"]["axes"]["distance_cm"], [4.0, 8.0, 16.0])
        self.assertEqual(doc["scene"]["axes"]["area_cm2"], [1.0, 4.0, 16.0])
        self.assertEqual(doc["scene"]["axes"]["incidence_angle_deg"], [0.0, 30.0, 60.0, 75.0])
        for info in doc["modes"].values():
            for items in info["conditions"].values():
                for item in items:
                    assert_sha256_hex(self, item["exr_sha256"])
                    self.assertTrue(item["exr_relpath"].startswith("renders/"))
        first = doc["modes"]["arnold_norm_true"]["conditions"]["reference"][0]
        self.assertEqual(first["exr_sha256"],
                         "035477c0ed9974e44c76b791c688d63f942e5a8f14315a76c05a5e05ba0f3017")
        assert_decoupled_run_fields(self, doc)

    def test_no_absolute_paths(self):
        for value in iter_strings(self.doc):
            self.assertNotIn("C:/", value)
            self.assertNotIn("C:\\", value)


if __name__ == "__main__":
    unittest.main()
