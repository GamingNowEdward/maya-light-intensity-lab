import csv
import json
import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.model import (  # noqa: E402
    RENDERERS, RENDERER_TOKENS, convert, load_mapping, params_for_arnold_equivalent,
    to_arnold_equivalent,
)


class MappingDataTests(unittest.TestCase):
    def test_constants_closure_and_published_values(self):
        doc = load_mapping()
        c = doc["constants"]
        # Primary: Redshift fresh-node default normalize=False, 1x1 reference light.
        self.assertAlmostEqual(c["arnold_per_redshift"], 4.000374316520818, places=11)
        self.assertAlmostEqual(c["arnold_per_vray"], 4.0069097111599605, places=11)
        self.assertAlmostEqual(c["redshift_per_vray"], 1.0016336957799554, places=11)
        self.assertAlmostEqual(c["arnold_per_redshift"] * c["redshift_per_vray"],
                               c["arnold_per_vray"], places=12)
        self.assertAlmostEqual(c["redshift_per_arnold"] * c["arnold_per_redshift"], 1.0, places=12)
        self.assertAlmostEqual(c["vray_per_arnold"] * c["arnold_per_vray"], 1.0, places=12)
        # Secondary variant: Redshift normalize=True.
        v = doc["variants"]["redshift_normalize_true"]["constants"]
        self.assertAlmostEqual(v["arnold_per_redshift_normalized"], 1.000093578058513, places=11)
        self.assertAlmostEqual(v["redshift_normalized_per_vray"], 4.00653478741319, places=11)
        self.assertAlmostEqual(v["arnold_per_redshift_normalized"] * v["redshift_normalized_per_vray"],
                               c["arnold_per_vray"], places=12)
        # Fresh default normalize=False is exactly 4x the normalize=True scale per J.
        self.assertAlmostEqual(c["arnold_per_redshift"] / v["arnold_per_redshift_normalized"],
                               4.0, places=6)

    def test_primary_and_normalized_redshift_differ_as_measured(self):
        # Same native parameters: default normalize=False is ~4x brighter than normalize=True.
        s_default = to_arnold_equivalent("redshift", 1.0, 1.0)
        s_normalized = to_arnold_equivalent("redshift_normalized", 1.0, 1.0)
        self.assertAlmostEqual(s_default, 8.000748633, places=6)
        self.assertAlmostEqual(s_normalized, 2.000187156, places=6)
        self.assertAlmostEqual(s_default / s_normalized, 4.0, places=5)
        # Arnold I=1,E=1 is 2.0; default Redshift I=1,E=1 is ~4x that.
        self.assertAlmostEqual(to_arnold_equivalent("arnold", 1.0, 1.0), 2.0, places=12)
        # V-Ray and default Redshift are nearly 1:1 (ratio 1.0016).
        self.assertAlmostEqual(to_arnold_equivalent("vray", 30.0, 0.0), 120.207291335, places=6)
        self.assertAlmostEqual(to_arnold_equivalent("redshift", 30.0, 0.0), 120.011229496, places=6)

    def test_all_directions_preserve_brightness(self):
        sources = {
            "arnold": (2.0, 3.0),
            "redshift": (100.0, 1.0),
            "redshift_normalized": (100.0, 1.0),
            "vray": (30.0, 0.0),
        }
        for src, (intensity, exposure) in sources.items():
            s_ref = to_arnold_equivalent(src, intensity, exposure)
            for dst in RENDERER_TOKENS:
                canonical = convert(src, intensity, exposure, dst, mode="exposure")
                target_s = to_arnold_equivalent(
                    dst, canonical["intensity"], canonical["exposure"])
                self.assertAlmostEqual(target_s, s_ref, delta=1e-9 * s_ref)
                for mode, fixed in (("exposure", None), ("intensity", None),
                                    ("fixed_exposure", 2.0), ("fixed_intensity", 4.0)):
                    params = convert(src, intensity, exposure, dst, mode=mode, fixed=fixed)
                    if dst not in ("vray",):
                        self.assertGreater(params["intensity"], 0.0)
                        if mode == "fixed_intensity":
                            self.assertAlmostEqual(params["intensity"], fixed)
                        if mode == "fixed_exposure":
                            self.assertAlmostEqual(params["exposure"], fixed)

    def test_measurements_csv_reproduces_constants(self):
        path = os.path.join(ROOT, "data", "measurements.csv")
        with open(path, "r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 52)
        cal = [r for r in rows if r["role"] == "calibration" and float(r["light_scale"]) == 1.0]
        self.assertEqual(len(cal), 26)
        constants = load_mapping()["constants"]
        legacy_renderers = ("arnold", "redshift", "vray")
        for renderer in legacy_renderers:
            recs = [r for r in cal if r["renderer"] == renderer]
            js = [float(r["native_effective"]) for r in recs]
            ys = [float(r["mean_luma"]) for r in recs]
            g = sum(j * y for j, y in zip(js, ys)) / sum(j * j for j in js)
            self.assertAlmostEqual(g, constants["g_" + renderer], places=11)
        with open(os.path.join(ROOT, "data", "validation.json"), encoding="utf-8") as handle:
            val = json.load(handle)
        self.assertEqual(val["case_count"], 20)
        self.assertLess(val["max_abs_rel_error_pct"], 0.05)

    def test_area_aware_conversions_with_measured_constants(self):
        # 5x5 cm light (area 25 cm^2): matches real_size sq5 and the screenshot-scale case.
        p = convert("redshift", 1.0, 1.0, "arnold", area_cm2=25.0)
        self.assertAlmostEqual(p["exposure"], 7.643991189605316, places=10)
        p = convert("redshift", 1.0, 1.0, "vray", area_cm2=25.0)
        self.assertAlmostEqual(p["intensity"], 1.9967379376575718, places=10)
        p = convert("arnold", 1.0, 10.0, "vray", area_cm2=25.0)
        self.assertAlmostEqual(p["intensity"], 10.222341642967166, places=9)
        p = convert("vray", 10.222341642967166, 0.0, "arnold", area_cm2=25.0)
        self.assertAlmostEqual(p["exposure"], 10.0, places=8)
        p = convert("arnold", 1.0, 7.643991189605316, "redshift", area_cm2=25.0)
        self.assertAlmostEqual(p["exposure"], 1.0, places=8)
        s1 = to_arnold_equivalent("redshift_normalized", 1.0, 1.0, area_cm2=1.0)
        s2 = to_arnold_equivalent("redshift_normalized", 1.0, 1.0, area_cm2=400.0)
        self.assertAlmostEqual(s1, s2, places=12)

    def test_real_size_area_law_validation_data(self):
        with open(os.path.join(ROOT, "data", "real_size_validation.json"), encoding="utf-8") as handle:
            real = json.load(handle)
        self.assertEqual(real["summary"]["shape_count"], 8)
        self.assertEqual(real["summary"]["area_range_cm2"], [6.25, 400.0])
        self.assertIn(4.0, real["summary"]["aspect_ratios"])
        self.assertIn(0.25, real["summary"]["aspect_ratios"])
        err = real["summary"]["max_abs_relative_error_pct"]
        self.assertLess(err["redshift_over_arnold"], 0.05)
        self.assertLess(err["vray_over_arnold"], 0.30)
        self.assertLess(err["redshift_over_vray"], 0.35)
        self.assertLess(real["matched_5x5_cm"]["spread_pct"], 0.20)
        for kind in ("redshift_over_arnold", "vray_over_arnold"):
            fit = real["summary"]["log_log_fit_all_shapes"][kind]
            self.assertAlmostEqual(fit["area_exponent"], 1.0, delta=0.005)
            self.assertAlmostEqual(fit["implied_k_at_1cm2"], fit["expected_k_at_1cm2"],
                                   delta=0.002 * fit["expected_k_at_1cm2"])


if __name__ == "__main__":
    unittest.main()
