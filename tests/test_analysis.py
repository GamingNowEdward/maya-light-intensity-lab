import math
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.analysis import (  # noqa: E402
    calibration_report, fit_free_law, fit_through_origin, native_effective, ols,
    solve_linear,
)


def make_record(renderer, role, intensity, exposure, luma, light_scale=1.0):
    return {
        "renderer": renderer, "role": role, "intensity": intensity,
        "exposure": exposure, "light_scale": light_scale,
        "stats": {"full": {"mean_luma": luma}},
    }


class AnalysisTests(unittest.TestCase):
    def test_solve_linear_simple(self):
        sol = solve_linear([[2.0, 1.0], [1.0, 3.0]], [5.0, 10.0])
        self.assertAlmostEqual(sol[0], 1.0)
        self.assertAlmostEqual(sol[1], 3.0)

    def test_ols_exact_line(self):
        rows = [[1.0, x] for x in (0.0, 1.0, 2.0, 3.0)]
        target = [3.0 + 2.0 * x for x in (0.0, 1.0, 2.0, 3.0)]
        res = ols(rows, target)
        self.assertAlmostEqual(res["coefficients"][0], 3.0, places=9)
        self.assertAlmostEqual(res["coefficients"][1], 2.0, places=9)
        self.assertAlmostEqual(res["rms_residual"], 0.0, places=9)

    def test_native_effective(self):
        self.assertEqual(native_effective({"renderer": "arnold", "intensity": 2.0, "exposure": 3.0}), 16.0)
        self.assertEqual(native_effective({"renderer": "redshift", "intensity": 10.0, "exposure": -1.0}), 5.0)
        self.assertEqual(native_effective({"renderer": "vray", "intensity": 30.0, "exposure": 9.0}), 30.0)

    def test_fit_through_origin_and_calibration(self):
        records = []
        # Y = g * J for each renderer, with exact samples on a grid.
        for r, g in (("arnold", 0.01), ("redshift", 0.02), ("vray", 0.005)):
            for i_mul in (1.0, 2.0, 4.0):
                for ev in (-1.0, 0.0, 1.0) if r != "vray" else (0.0,):
                    i = 10.0 * i_mul
                    j = i * (2.0 ** ev) if r != "vray" else i
                    records.append(make_record(r, "calibration", i, ev, g * j))
        report = calibration_report(records)
        self.assertAlmostEqual(report["per_renderer"]["arnold"]["through_origin"]["g"], 0.01)
        self.assertAlmostEqual(report["constants"]["arnold_per_redshift"], 2.0)
        self.assertAlmostEqual(report["constants"]["arnold_per_vray"], 0.5)
        self.assertAlmostEqual(report["constants"]["redshift_per_vray"], 0.25)
        free = report["per_renderer"]["arnold"]["free_law"]
        self.assertAlmostEqual(free["intensity_exponent"], 1.0, places=9)
        self.assertAlmostEqual(free["exposure_coefficient"], math.log(2.0), places=9)

    def test_fit_free_law_rejects_wrong_exponent(self):
        recs = [make_record("vray", "calibration", i, 0.0, 0.01 * i * i) for i in (1.0, 2.0, 4.0)]
        free = fit_free_law(recs)
        self.assertAlmostEqual(free["intensity_exponent"], 2.0, places=6)

    def _calibration_grid(self):
        records = []
        for r, g in (("arnold", 0.01), ("redshift", 0.02), ("vray", 0.005)):
            for i_mul in (1.0, 2.0, 4.0):
                for ev in (-1.0, 0.0, 1.0) if r != "vray" else (0.0,):
                    i = 10.0 * i_mul
                    j = i * (2.0 ** ev) if r != "vray" else i
                    records.append(make_record(r, "calibration", i, ev, g * j))
        return records

    def test_calibration_report_rejects_empty_or_filtered_data(self):
        valid = self._calibration_grid()
        cases = [
            ([], None),
            ([], ["arnold"]),
            ([make_record("arnold", "validation", 10.0, 0.0, 0.1)], None),
            ([make_record("arnold", "calibration", 10.0, 0.0, 0.1, light_scale=0.5)], None),
            ([make_record("arnold", "calibration", 10.0, 0.0, 0.1, light_scale=2.0)],
             ["arnold"]),
            (valid, []),
            (valid, ()),
            (valid, ""),
            (valid, " , "),
        ]
        for records, renderers in cases:
            with self.subTest(renderers=renderers, count=len(records)):
                with self.assertRaises(ValueError):
                    calibration_report(records, renderers=renderers)
        with self.assertRaises(ValueError):
            calibration_report(valid, renderers=["virtual_missing"])
        with self.assertRaises(ValueError):
            calibration_report(valid[:2], renderers=["arnold"])

    def test_calibration_report_preserves_single_subset_and_values(self):
        valid = self._calibration_grid()
        full = calibration_report(valid)
        subset = calibration_report(valid, renderers=["arnold", "redshift"])
        self.assertEqual(set(subset["per_renderer"]), {"arnold", "redshift"})
        self.assertNotIn("vray", subset["per_renderer"])
        self.assertIn("arnold_per_redshift", subset["constants"])
        self.assertIn("redshift_per_arnold", subset["constants"])
        self.assertFalse(any("vray" in key for key in subset["constants"]))
        for renderer in ("arnold", "redshift"):
            self.assertEqual(
                subset["per_renderer"][renderer], full["per_renderer"][renderer])
        for key in ("g_arnold", "g_redshift", "arnold_per_redshift", "redshift_per_arnold"):
            self.assertEqual(subset["constants"][key], full["constants"][key])
        single = calibration_report(valid, renderers=["vray"])
        self.assertEqual(set(single["per_renderer"]), {"vray"})
        self.assertEqual(single["constants"], {"g_vray": full["constants"]["g_vray"]})
        self.assertEqual(single["per_renderer"]["vray"], full["per_renderer"]["vray"])
        comma = calibration_report(valid, renderers="vray")
        self.assertEqual(comma["constants"], single["constants"])


if __name__ == "__main__":
    unittest.main()
