import json
import math
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from light_lab.model import (  # noqa: E402
    convert, native_effective, params_for_arnold_equivalent, split_effective,
    to_arnold_equivalent,
)


def fake_mapping():
    return {
        "constants": {
            "arnold_per_redshift": 2.0,
            "arnold_per_vray": 0.5,
            "redshift_per_vray": 0.25,
            "redshift_per_arnold": 0.5,
            "vray_per_arnold": 2.0,
            "vray_per_redshift": 4.0,
        }
    }


class ModelTests(unittest.TestCase):
    def test_native_effective(self):
        self.assertEqual(native_effective("arnold", 2.0, 3.0), 16.0)
        self.assertEqual(native_effective("redshift", 10.0, -1.0), 5.0)
        self.assertEqual(native_effective("vray", 30.0, 7.0), 30.0)

    def test_arnold_equivalent_and_conversions(self):
        m = fake_mapping()
        self.assertAlmostEqual(to_arnold_equivalent("redshift", 10.0, 1.0, mapping=m), 40.0)
        self.assertAlmostEqual(to_arnold_equivalent("vray", 30.0, 0.0, mapping=m), 15.0)
        # V-Ray 30 == Arnold J_A 15 == Redshift J_R 7.5
        p = convert("vray", 30.0, 0.0, "arnold", mode="exposure", mapping=m)
        self.assertEqual(p["intensity"], 1.0)
        self.assertAlmostEqual(p["exposure"], math.log2(15.0), places=12)
        p = convert("vray", 30.0, 0.0, "redshift", mode="exposure", mapping=m)
        self.assertEqual(p["intensity"], 1.0)
        self.assertAlmostEqual(p["exposure"], math.log2(7.5), places=12)
        # Round trip back to V-Ray
        p = convert("redshift", 1.0, math.log2(7.5), "vray", mapping=m)
        self.assertAlmostEqual(p["intensity"], 30.0, places=10)

    def test_split_modes_preserve_effective(self):
        m = fake_mapping()
        for renderer in ("arnold", "redshift"):
            for mode, fixed, expected_i in (
                ("exposure", None, 1.0),
                ("intensity", None, None),
                ("fixed_exposure", 2.5, None),
                ("fixed_intensity", 4.0, 4.0),
            ):
                params = params_for_arnold_equivalent(
                    renderer, 64.0, mode=mode, fixed=fixed, mapping=m)
                if expected_i is not None:
                    self.assertAlmostEqual(params["intensity"], expected_i, places=9)
                if mode == "fixed_exposure":
                    self.assertAlmostEqual(params["exposure"], 2.5)
                # Map back to Arnold-equivalent brightness.
                back = to_arnold_equivalent(renderer, params["intensity"], params["exposure"], mapping=m)
                self.assertAlmostEqual(back, 64.0, places=9)
        v = params_for_arnold_equivalent("vray", 64.0, mode="exposure", mapping=m)
        # V-Ray ignores split mode: only intensity exists.
        self.assertEqual(v, {"intensity": 128.0, "exposure": 0.0})

    def test_vray_split_ignores_mode(self):
        params = split_effective("vray", 12.5, mode="fixed_intensity", fixed=3.0)
        self.assertEqual(params, {"intensity": 12.5, "exposure": 0.0})

    def test_area_scaling_and_normalized_tokens(self):
        m = fake_mapping()
        # Fake mapping: k_AR=2, k_AV=0.5. Area 25 scales radiance-family tokens.
        self.assertAlmostEqual(
            to_arnold_equivalent("redshift", 10.0, 0.0, mapping=m, area_cm2=25.0), 500.0)
        self.assertAlmostEqual(
            to_arnold_equivalent("vray", 30.0, 0.0, mapping=m, area_cm2=25.0), 375.0)
        self.assertAlmostEqual(
            to_arnold_equivalent("arnold", 2.0, 3.0, mapping=m, area_cm2=25.0), 16.0)
        p = params_for_arnold_equivalent("redshift", 500.0, mode="intensity",
                                         mapping=m, area_cm2=25.0)
        self.assertAlmostEqual(p["intensity"], 10.0)
        self.assertAlmostEqual(p["exposure"], 0.0)
        p = convert("redshift", 10.0, 0.0, "arnold", mapping=m, area_cm2=25.0)
        self.assertAlmostEqual(p["exposure"], math.log2(500.0), places=10)
        with self.assertRaises(ValueError):
            to_arnold_equivalent("redshift", 1.0, 0.0, mapping=m, area_cm2=0.0)
        with self.assertRaises(ValueError):
            params_for_arnold_equivalent("vray", 1.0, mapping=m, area_cm2=-1.0)

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            native_effective("unknown", 1.0)
        with self.assertRaises(ValueError):
            native_effective("vray", 0.0)
        with self.assertRaises(ValueError):
            native_effective("arnold", 1.0, float("nan"))
        with self.assertRaises(ValueError):
            split_effective("arnold", 1.0, mode="bogus")
        with self.assertRaises((ValueError, TypeError)):
            split_effective("arnold", 1.0, mode="fixed_exposure", fixed=None)

    def test_load_mapping_rejects_inconsistent_constants(self):
        from light_lab.model import load_mapping
        bad = fake_mapping()
        bad["constants"]["redshift_per_vray"] = 2.0
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mapping.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(bad, handle)
            with self.assertRaises(ValueError):
                load_mapping(path)


if __name__ == "__main__":
    unittest.main()
