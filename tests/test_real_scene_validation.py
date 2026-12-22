import json
import math
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_PATH = os.path.join(ROOT, "data", "real_scene_validation.json")


def rel_pct(b, a):
    return 100.0 * (b - a) / a


def loglog_slope(xs, ys):
    xm = sum(xs) / len(xs)
    ym = sum(ys) / len(ys)
    return sum((x - xm) * (y - ym) for x, y in zip(xs, ys)) / sum(
        (x - xm) ** 2 for x in xs
    )


def iter_strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_strings(item)
    elif isinstance(value, str):
        yield value


class RealSceneValidationDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DATA_PATH, "r", encoding="utf-8") as handle:
            cls.doc = json.load(handle)
        cls.weights = cls.doc["definitions"]["luminance_proxy"]["weights"]
        cls.gi = cls.doc["gi_af_matrix"]

    def weighted_y(self, rgb):
        return sum(w * c for w, c in zip(self.weights, rgb))

    def test_schema_definitions_versions_and_source_identifiers(self):
        doc = self.doc
        self.assertEqual(doc["schema"], "maya_light_lab_real_scene_validation_v1")
        self.assertEqual(doc["definitions"]["luminance_proxy"]["weights"], [0.2126, 0.7152, 0.0722])
        self.assertFalse(doc["definitions"]["luminance_proxy"]["physical_luminance"])
        self.assertFalse(doc["definitions"]["luminance_proxy"]["display_transform_applied"])
        self.assertEqual(doc["definitions"]["luminance_proxy"]["working_color_space"], "ACEScg")
        for dims, count in doc["definitions"]["luminance_proxy"]["pixel_counts"].items():
            width, height = (int(x) for x in dims.split("x"))
            self.assertEqual(width * height, count)

        versions = doc["versions"]
        self.assertEqual(versions["maya"], "2024")
        self.assertEqual(versions["mtoa"], "5.5.6.2")
        self.assertEqual(versions["arnold"], "7.4.5.2")
        self.assertEqual(versions["redshift"], "2027.1.0")
        self.assertEqual(versions["redshift_core"], "2026.12")
        self.assertEqual(versions["vray_for_maya"], "7.40.02")
        self.assertEqual(versions["vray_core"], "7.40.01")
        self.assertEqual(versions["working_color_space"], "ACEScg")
        self.assertEqual(versions["frames_tested"], [1])
        self.assertEqual(versions["cameras_tested"], ["CAM_renderShape"])

        scene = doc["scene_and_lights"]
        self.assertEqual(scene["scene_id"], "mayama.ma")
        self.assertRegex(scene["scene_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(scene["lights"]), 3)
        self.assertEqual([l["role"] for l in scene["lights"]], ["Key", "Fill", "Rim"])
        self.assertEqual([l["area_cm2"] for l in scene["lights"]], [12.96, 17.64, 3.24])
        self.assertEqual(scene["conversion"]["converted"], 3)
        self.assertLess(scene["conversion"]["max_vray_model_relative_error_scene_lights"], 3.0e-8)
        self.assertEqual(scene["lambert_material"]["test_diffuse"], 1.0)
        self.assertEqual(scene["lambert_material"]["color"], [0.5, 0.5, 0.5])

        catalog = doc["source_catalog"]
        expected_hashes = {"qa_rs": 4, "qa_vray": 2, "qa_gi": 18}
        for source_id, count in expected_hashes.items():
            info = catalog[source_id]
            self.assertNotIn("relative_root", info)
            self.assertEqual(len(info["render_sha256"]), count)
            for digest in info["render_sha256"].values():
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
            for report in info["structured_reports"]:
                self.assertFalse(report.startswith(("/", "\\")))
                self.assertNotIn(":", report)
        for source_id in ("qa_vray_precision", "qa_vray_geometry"):
            info = catalog[source_id]
            self.assertNotIn("relative_root", info)
            for report in info["structured_reports"]:
                self.assertFalse(report.startswith(("/", "\\")))
                self.assertNotIn(":", report)
        self.assertNotIn("relative_path", catalog["summary_document"])
        self.assertIn("used_for", catalog["summary_document"])
        self.assertEqual(doc["render_settings"]["qa_vray_geometry"]["conversion_model_k"],
                         4.0069097111599605)

        # No absolute, private-machine or cross-repository relative paths in the curated data file.
        absolute_or_private = re.compile(
            r"[A-Za-z]:[\\/]|/Users/|AppData|Program Files|ProgramData|Desktop|Documents/maya|\.mll\b",
            re.IGNORECASE,
        )
        for text in iter_strings(doc):
            self.assertNotIn("\\", text)
            self.assertIsNone(absolute_or_private.search(text), text)
            self.assertNotIn("lightConvert/", text)
            self.assertNotIn("../", text)

    def test_proxy_formula_recomputes_all_mean_y_values(self):
        originals = self.doc["original_lambert_renders"]["measurements"]
        for name, row in originals.items():
            with self.subTest(original=name):
                self.assertAlmostEqual(self.weighted_y(row["meanRGB"]), row["meanY"], places=12)
                self.assertEqual(row["pixels"], 960 * 540)

        for engine, conditions in self.gi["images"].items():
            for cond, row in conditions.items():
                with self.subTest(engine=engine, condition=cond):
                    self.assertAlmostEqual(self.weighted_y(row["meanRGB"]), row["meanY"], places=12)
                    self.assertEqual(row["pixels"], 960 * 540)
                    self.assertEqual(row["shape"][0] * row["shape"][1], 960 * 540)
                    self.assertEqual(row["nonFiniteValues"], 0)
                    self.assertEqual(row["fractionAnyChannelBelow0"], 0.0)

        color_rows = self.doc["geometry_plane_experiment"]["controls"]["color"]["rows"]
        for row in color_rows:
            with self.subTest(color_condition=row["condition"]):
                arnold_y = self.weighted_y(row["arnoldMeanRGB"])
                vray_y = self.weighted_y(row["vrayMeanRGB"])
                self.assertAlmostEqual(rel_pct(vray_y, arnold_y), row["relPctY"], places=10)
                for channel in range(3):
                    expected = rel_pct(row["vrayMeanRGB"][channel], row["arnoldMeanRGB"][channel])
                    self.assertAlmostEqual(expected, row["relPctRGB"][channel], places=10)

    def test_original_lambert_and_gi_reproduce_original_differences(self):
        section = self.doc["original_lambert_renders"]
        m = section["measurements"]
        comp = section["comparisons"]

        rs_pbr = rel_pct(m["qa_rs_original_pbr_redshift"]["meanY"],
                         m["qa_rs_original_pbr_arnold"]["meanY"])
        rs_lambert = rel_pct(m["qa_rs_lambert_redshift"]["meanY"],
                             m["qa_rs_lambert_arnold"]["meanY"])
        vray_lambert = rel_pct(m["qa_vray_lambert_vray"]["meanY"],
                               m["qa_rs_lambert_arnold"]["meanY"])
        self.assertAlmostEqual(comp["qa_rs_original_pbr_redshift_vs_arnold_pct"], rs_pbr, places=9)
        self.assertAlmostEqual(comp["qa_rs_lambert_redshift_vs_arnold_pct"], rs_lambert, places=9)
        self.assertAlmostEqual(comp["qa_vray_lambert_vs_qa_rs_lambert_arnold_pct"],
                               vray_lambert, places=9)
        self.assertAlmostEqual(rs_pbr, 6.9112030844, places=6)
        self.assertAlmostEqual(rs_lambert, 3.6363048816, places=6)
        self.assertAlmostEqual(vray_lambert, 3.0646160439, places=6)

        gi = self.gi["images"]
        proxy = section["gi_proxy_check"]
        self.assertAlmostEqual(
            proxy["qa_rs_arnold_lambert_vs_qa_gi_arnold_E_pct"],
            rel_pct(gi["arnold"]["E"]["meanY"], m["qa_rs_lambert_arnold"]["meanY"]),
            places=9,
        )
        self.assertAlmostEqual(
            proxy["qa_rs_redshift_lambert_vs_qa_gi_redshift_F_pct"],
            rel_pct(gi["redshift"]["F"]["meanY"], m["qa_rs_lambert_redshift"]["meanY"]),
            places=9,
        )
        self.assertAlmostEqual(
            proxy["qa_vray_lambert_vs_qa_gi_vray_F_pct"],
            rel_pct(gi["vray"]["F"]["meanY"], m["qa_vray_lambert_vray"]["meanY"]),
            places=9,
        )
        rs_proxy = rel_pct(gi["redshift"]["F"]["meanY"], gi["arnold"]["E"]["meanY"])
        vray_proxy = rel_pct(gi["vray"]["F"]["meanY"], gi["arnold"]["E"]["meanY"])
        self.assertAlmostEqual(proxy["redshift_F_minus_arnold_E_pct"], rs_proxy, places=9)
        self.assertAlmostEqual(proxy["vray_F_minus_arnold_E_pct"], vray_proxy, places=9)
        self.assertAlmostEqual(rs_proxy, 3.6417929544, places=6)
        self.assertAlmostEqual(vray_proxy, 3.0197778653, places=6)
        self.assertAlmostEqual(proxy["delta_proxy_minus_original_pp"]["redshift"],
                               rs_proxy - rs_lambert, places=9)
        self.assertAlmostEqual(proxy["delta_proxy_minus_original_pp"]["vray"],
                               vray_proxy - vray_lambert, places=9)
        self.assertLess(abs(proxy["delta_proxy_minus_original_pp"]["redshift"]), 0.01)
        self.assertGreater(proxy["delta_proxy_minus_original_pp"]["vray"], -0.05)
        self.assertLess(proxy["delta_proxy_minus_original_pp"]["vray"], 0.0)

        caveat_text = " ".join(section["caveats"]).lower()
        self.assertIn("pbr", caveat_text)
        self.assertIn("vraymtl", caveat_text)
        self.assertIn("bf+lc", caveat_text)

    def test_gi_gains_matched_bounce_and_mismatch_proxy_denominators(self):
        images = self.gi["images"]
        within = self.gi["within_engine_gi"]
        for engine in ("arnold", "redshift", "vray"):
            y = {c: images[engine][c]["meanY"] for c in "ABCDEF"}
            expected = {
                "first_bounce_E_minus_D": (y["D"], y["E"], rel_pct(y["E"], y["D"])),
                "deeper_bounces_F_minus_E": (y["E"], y["F"], rel_pct(y["F"], y["E"])),
                "all_gi_F_minus_D": (y["D"], y["F"], rel_pct(y["F"], y["D"])),
            }
            for key, (mean_a, mean_b, value) in expected.items():
                with self.subTest(engine=engine, pair=key):
                    row = within[engine][key]
                    self.assertAlmostEqual(row["meanY_a"], mean_a, places=12)
                    self.assertAlmostEqual(row["meanY_b"], mean_b, places=12)
                    self.assertAlmostEqual(row["meanRelativePct_b_vs_a"], value, places=9)
            self.assertGreater(expected["first_bounce_E_minus_D"][2], 21.0)
            self.assertLess(expected["first_bounce_E_minus_D"][2], 22.1)
            self.assertGreater(expected["deeper_bounces_F_minus_E"][2], 3.6)
            self.assertLess(expected["deeper_bounces_F_minus_E"][2], 3.9)
            self.assertGreater(expected["all_gi_F_minus_D"][2], 25.9)
            self.assertLess(expected["all_gi_F_minus_D"][2], 26.4)

        # Matched-bounce cross-engine comparison, denominator = Arnold same condition.
        cross = self.gi["cross_engine_matched"]
        for cond in "ABCDEF":
            a = images["arnold"][cond]["meanY"]
            r = images["redshift"][cond]["meanY"]
            v = images["vray"][cond]["meanY"]
            pairs = {
                "redshift_minus_arnold": (r, a),
                "vray_minus_arnold": (v, a),
                "vray_minus_redshift": (v, r),
            }
            for pair, (b, base) in pairs.items():
                with self.subTest(condition=cond, pair=pair):
                    row = cross[cond][pair]
                    self.assertAlmostEqual(row["meanY_a"], base, places=12)
                    self.assertAlmostEqual(row["meanY_b"], b, places=12)
                    self.assertAlmostEqual(row["signedMeanY_b_minus_a"], b - base, places=12)
                    self.assertAlmostEqual(row["meanRelativePct_b_vs_a"], rel_pct(b, base), places=9)
        for cond in "ABCDEF":
            self.assertLess(abs(cross[cond]["redshift_minus_arnold"]["meanRelativePct_b_vs_a"]), 0.03)
        for cond in "DEF":
            self.assertLess(abs(cross[cond]["redshift_minus_arnold"]["meanRelativePct_b_vs_a"]), 0.02)
        self.assertAlmostEqual(cross["D"]["vray_minus_arnold"]["meanRelativePct_b_vs_a"], -0.3140594684, places=6)
        self.assertAlmostEqual(cross["E"]["vray_minus_arnold"]["meanRelativePct_b_vs_a"], -0.7930332612, places=6)
        self.assertAlmostEqual(cross["F"]["vray_minus_arnold"]["meanRelativePct_b_vs_a"], -0.6119579204, places=6)

        proxy = self.gi["original_mismatch_proxy"]
        rs_f_vs_e = rel_pct(images["redshift"]["F"]["meanY"], images["arnold"]["E"]["meanY"])
        v_f_vs_e = rel_pct(images["vray"]["F"]["meanY"], images["arnold"]["E"]["meanY"])
        self.assertAlmostEqual(proxy["redshift_F_minus_arnold_E"]["meanRelativePct_b_vs_a"],
                               rs_f_vs_e, places=9)
        self.assertAlmostEqual(proxy["vray_F_minus_arnold_E"]["meanRelativePct_b_vs_a"],
                               v_f_vs_e, places=9)
        self.assertAlmostEqual(rs_f_vs_e, 3.6417929544, places=6)
        self.assertAlmostEqual(v_f_vs_e, 3.0197778653, places=6)

        # V-Ray default BF+LC depth 3 is close to, but not identical with, 4-bounce BF/BF.
        probe = self.gi["bounce_semantics_probes"]
        proxy_probe = probe["vray_default_BF_LC_depth3_proxy"]
        off = proxy_probe["GI_off_meanY"]
        lc3 = proxy_probe["BF_LC_depth3_meanY"]
        bf4 = proxy_probe["BF_BF_depth4_meanY"]
        self.assertAlmostEqual(proxy_probe["default_vs_GI_off_pct"], rel_pct(lc3, off), places=8)
        self.assertAlmostEqual(proxy_probe["BF_BF_depth4_vs_GI_off_pct"], rel_pct(bf4, off), places=8)
        self.assertAlmostEqual(proxy_probe["default_vs_BF_BF_depth4_pct"], rel_pct(lc3, bf4), places=8)
        self.assertGreater(rel_pct(lc3, bf4), 0.01)
        self.assertLess(rel_pct(lc3, bf4), 0.06)
        self.assertEqual(probe["resolution_by_engine"]["vray"], [960, 540])
        self.assertEqual(probe["resolution_by_engine"]["arnold"], [160, 90])
        self.assertEqual(probe["resolution_by_engine"]["redshift"], [160, 90])
        self.assertAlmostEqual(
            probe["vray_direct_additivity_probe_160x90"]["meanRelativePct"],
            -0.3524381333, places=6,
        )

    def test_gi_linearity_and_sum_vs_d_denominators(self):
        images = self.gi["images"]
        linearity = self.gi["linearity_direct_additivity"]
        for engine in ("arnold", "redshift", "vray"):
            y = {c: images[engine][c]["meanY"] for c in "ABCD"}
            sum_abc = y["A"] + y["B"] + y["C"]
            row = linearity[engine]
            with self.subTest(engine=engine):
                self.assertAlmostEqual(row["sumABC_meanY"], sum_abc, places=12)
                self.assertAlmostEqual(row["D_meanY"], y["D"], places=12)
                self.assertAlmostEqual(row["D_minus_sum_meanY"], y["D"] - sum_abc, places=12)
                self.assertAlmostEqual(row["signedMeanY_b_minus_a"], y["D"] - sum_abc, places=12)
                self.assertAlmostEqual(row["meanRelativePct_vs_sum"], rel_pct(y["D"], sum_abc), places=9)
                self.assertEqual(row["pixel_formula"], "D - (A + B + C)")
                self.assertTrue(row["allInputsGiOff"])
        self.assertLess(abs(linearity["arnold"]["meanRelativePct_vs_sum"]), 1.0e-5)
        self.assertLess(linearity["redshift"]["meanRelativePct_vs_sum"], 0.001)
        self.assertGreater(linearity["redshift"]["meanRelativePct_vs_sum"], 0.0)
        self.assertAlmostEqual(linearity["vray"]["meanRelativePct_vs_sum"], -0.3512739744, places=6)
        self.assertLess(linearity["vray"]["meanAbsY"], 0.00105)
        self.assertGreater(linearity["vray"]["meanAbsY"], 0.00104)
        self.assertLess(linearity["arnold"]["meanAbsY"], 1.0e-7)
        self.assertGreater(linearity["redshift"]["meanAbsY"], 3.0e-4)

        v = linearity["vray"]
        vs_d = 100.0 * v["D_minus_sum_meanY"] / v["D_meanY"]
        self.assertAlmostEqual(vs_d, -0.3525122583, places=6)
        self.assertLess(vs_d, v["meanRelativePct_vs_sum"])
        self.assertGreater(abs(vs_d - v["meanRelativePct_vs_sum"]), 0.001)

    def test_gi_region_spatial_conclusion_and_grid(self):
        regions = self.gi["regions"]["rows"]
        for region_name, region in regions.items():
            for engine, row in region["engines"].items():
                y = row["meanY"]
                with self.subTest(region=region_name, engine=engine):
                    self.assertAlmostEqual(row["gi_gain_E_D_pct"], rel_pct(y["E"], y["D"]), places=9)
                    self.assertAlmostEqual(row["gi_gain_F_E_pct"], rel_pct(y["F"], y["E"]), places=9)
                    self.assertAlmostEqual(row["gi_gain_F_D_pct"], rel_pct(y["F"], y["D"]), places=9)
            arnold_d = region["engines"]["arnold"]["meanY"]["D"]
            for engine in ("redshift", "vray"):
                expected_d = rel_pct(region["engines"][engine]["meanY"]["D"], arnold_d)
                self.assertAlmostEqual(region["engines"][engine]["cross_D"][f"{engine}_minus_arnold_pct"],
                                       expected_d, places=9)
            arnold_f = region["engines"]["arnold"]["meanY"]["F"]
            for engine in ("redshift", "vray"):
                expected_f = rel_pct(region["engines"][engine]["meanY"]["F"], arnold_f)
                self.assertAlmostEqual(region["engines"][engine]["cross_F"][f"{engine}_minus_arnold_pct"],
                                       expected_f, places=9)

        fill_gains = [regions["light_fill_dominant"]["engines"][e]["gi_gain_F_D_pct"]
                      for e in ("arnold", "redshift", "vray")]
        q1_gains = [regions["direct_q1_darkest"]["engines"][e]["gi_gain_F_D_pct"]
                    for e in ("arnold", "redshift", "vray")]
        q5_gains = [regions["direct_q5_brightest"]["engines"][e]["gi_gain_F_D_pct"]
                    for e in ("arnold", "redshift", "vray")]
        self.assertTrue(all(g > 130.0 for g in fill_gains))
        self.assertTrue(all(116.0 < g < 124.0 for g in q1_gains))
        self.assertTrue(all(4.0 < g < 5.0 for g in q5_gains))
        center_gains = [regions["center_third"]["engines"][e]["gi_gain_F_D_pct"]
                        for e in ("arnold", "redshift", "vray")]
        self.assertTrue(all(28.0 < g < 29.0 for g in center_gains))
        for engine in ("arnold", "redshift", "vray"):
            gains = [regions[f"direct_q{i}{suffix}"]["engines"][engine]["gi_gain_F_D_pct"]
                     for i, suffix in ((1, "_darkest"), (2, ""), (3, ""), (4, ""), (5, "_brightest"))]
            self.assertTrue(all(a > b for a, b in zip(gains, gains[1:])))
        self.assertTrue(all(a > b for a, b in zip(gains, gains[1:])))

        cells = self.gi["grid5x5_cells"]
        self.assertEqual(set(cells), {f"{e}_{c}" for e in ("arnold", "redshift", "vray") for c in "ABCDEF"})
        self.assertTrue(all(len(v) == 25 for v in cells.values()))
        summary = self.gi["grid5x5_summary"]
        arnold_gains = [rel_pct(f, d) for f, d in zip(cells["arnold_F"], cells["arnold_D"])]
        rs_diffs = [rel_pct(r, a) for r, a in zip(cells["redshift_F"], cells["arnold_F"])]
        vray_diffs = [rel_pct(v, a) for v, a in zip(cells["vray_F"], cells["arnold_F"])]
        self.assertAlmostEqual(summary["arnold_F_minus_D_gain_pct"]["min"], min(arnold_gains), places=9)
        self.assertAlmostEqual(summary["arnold_F_minus_D_gain_pct"]["max"], max(arnold_gains), places=9)
        self.assertAlmostEqual(summary["redshift_F_vs_arnold_F_pct"]["min"], min(rs_diffs), places=9)
        self.assertAlmostEqual(summary["redshift_F_vs_arnold_F_pct"]["max"], max(rs_diffs), places=9)
        self.assertAlmostEqual(summary["vray_F_vs_arnold_F_pct"]["min"], min(vray_diffs), places=9)
        self.assertAlmostEqual(summary["vray_F_vs_arnold_F_pct"]["max"], max(vray_diffs), places=9)
        self.assertEqual(summary["vray_F_vs_arnold_F_pct"]["cells_within_abs_1pct"],
                         sum(1 for x in vray_diffs if abs(x) <= 1.0))
        self.assertEqual(summary["vray_F_vs_arnold_F_pct"]["cells_abs_over_1pct"],
                         sum(1 for x in vray_diffs if abs(x) > 1.0))
        worst_index = min(range(25), key=lambda i: vray_diffs[i])
        self.assertEqual(summary["vray_F_vs_arnold_F_pct"]["worst_cell"]["index_row_major"], worst_index)
        self.assertAlmostEqual(summary["vray_F_vs_arnold_F_pct"]["worst_cell"]["relPct"],
                               vray_diffs[worst_index], places=9)
        self.assertGreater(max(abs(x) for x in rs_diffs), 0.02)
        self.assertLess(max(abs(x) for x in rs_diffs), 0.04)
        self.assertLess(min(vray_diffs), -11.0)
        self.assertEqual(summary["vray_F_vs_arnold_F_pct"]["cells_within_abs_1pct"], 20)

    def _assert_residual_group_consistent(self, group, label):
        y = group["meanY"]
        sum_abc = group["sumABC_meanY"]
        self.assertAlmostEqual(y["A"] + y["B"] + y["C"], sum_abc, places=12, msg=label)
        residual = y["D"] - sum_abc
        self.assertAlmostEqual(group["D_minus_sum_meanY"], residual, places=12, msg=label)
        self.assertAlmostEqual(group["residual_vs_sum_pct"], 100.0 * residual / sum_abc, places=9, msg=label)
        self.assertAlmostEqual(group["residual_vs_D_pct"], 100.0 * residual / y["D"], places=9, msg=label)

    def test_vray_occlusion_baseline_invisible_and_additivity_controls(self):
        oc = self.doc["vray_occlusion_controls"]
        full = oc["full_frame_960"]
        for name, group in full.items():
            with self.subTest(group=name):
                self._assert_residual_group_consistent(group, name)
                self.assertEqual(group["pixels"], 960 * 540)

        base = full["baseline_qa_gi"]
        self.assertAlmostEqual(base["residual_vs_sum_pct"], -0.3512739744, places=6)
        self.assertAlmostEqual(base["residual_vs_D_pct"], -0.3525122583, places=6)
        self.assertAlmostEqual(base["vs_arnold_pct"]["D"], -0.3140594684, places=6)
        self.assertAlmostEqual(base["decomposition_pct_of_arnold_D"]["total_VD_minus_AD"], -0.3140594684, places=6)
        self.assertAlmostEqual(
            base["decomposition_pct_of_arnold_D"]["part_VD_minus_Vsum"]
            + base["decomposition_pct_of_arnold_D"]["part_Vsum_minus_AD"],
            base["decomposition_pct_of_arnold_D"]["total_VD_minus_AD"],
            places=8,
        )

        for name in ("invisible_all", "invisible_rim_only"):
            group = full[name]
            with self.subTest(control=name):
                self.assertLess(abs(group["residual_meanY"]), 1.0e-7)
                self.assertLess(abs(group["residual_vs_sum_pct"]), 1.0e-4)
                self.assertGreater(group["vs_arnold_pct"]["D"], 0.03)
                self.assertLess(group["vs_arnold_pct"]["D"], 0.05)
                self.assertAlmostEqual(group["vs_arnold_pct"]["D"], 0.0373399, places=5)
                self.assertAlmostEqual(group["dark20"]["residual_vs_sum_pct"], 1.0e-7, places=7)
                self.assertLess(abs(group["dark20"]["residual_maxAbsY"]), 1.0e-7)
                self.assertAlmostEqual(group["dark20"]["D_vs_arnold_pct"], -1.2090984, places=5)
                self.assertAlmostEqual(group["dark10"]["D_vs_arnold_pct"], -2.0709219, places=5)
                self.assertAlmostEqual(group["residual_maxAbsY"], 0.0070088095, places=8)
                self.assertEqual(group["residual_negFrac_gt1e4"], 3.858024691358025e-06)
        self.assertAlmostEqual(full["invisible_all"]["meanY"]["D"], full["invisible_rim_only"]["meanY"]["D"],
                               places=9)
        self.assertLess(abs(full["invisible_all"]["meanY"]["D"] - full["invisible_all"]["sumABC_meanY"]), 1.0e-7)

        side = oc["camera_visibility_side_effects"]["resolution_960"]
        self.assertAlmostEqual(side["invisible_vs_baseline_A_maxAbsY"],
                               full["invisible_all"]["delta_vs_baseline"]["A"]["maxAbsY"], places=12)
        self.assertLess(side["invisible_vs_baseline_A_maxAbsY"], 1.0e-7)
        self.assertLess(side["invisible_vs_baseline_B_maxAbsY"], 3.0e-8)
        self.assertLess(side["invisible_vs_baseline_C_maxAbsY"], 0.0006)
        self.assertAlmostEqual(side["invisible_vs_baseline_C_maxAbsY"], 0.0005088404, places=8)
        self.assertEqual(side["invisible_C_pixels_changed"], 3)
        self.assertEqual(side["invisible_residual_pixels_abs_over_1e-4"], 8)
        self.assertAlmostEqual(side["invisible_dark20_residual_maxAbsY"], 4.1889026747e-08, places=12)

        screen = oc["initial_320_screen"]
        for name, group in screen.items():
            with self.subTest(group_320=name):
                self._assert_residual_group_consistent(group, name)
                self.assertEqual(group["pixels"], 320 * 180)
        sbase = screen["screen_baseline"]
        sall = screen["screen_invisible_all"]
        srim = screen["screen_invisible_rim_D"]
        self.assertAlmostEqual(sbase["residual_vs_sum_pct"], -0.3519603916, places=6)
        self.assertLess(abs(sall["residual_vs_sum_pct"]), 1.0e-6)
        self.assertAlmostEqual(srim["residual_vs_sum_pct"], -0.0015695230, places=6)
        self.assertAlmostEqual(srim["meanY"]["D"], sall["meanY"]["D"], places=9)
        self.assertAlmostEqual(sall["meanY"]["D"], 0.2980923859874443, places=9)
        for name in ("screen_invisible_key_D", "screen_invisible_fill_D", "screen_invisible_keyfill_D"):
            group = screen[name]
            self.assertAlmostEqual(group["meanY"]["D"], sbase["meanY"]["D"], places=9)
            self.assertAlmostEqual(group["residual_vs_sum_pct"], sbase["residual_vs_sum_pct"], places=6)
        self.assertAlmostEqual(screen["screen_cutoff0_all"]["residual_vs_sum_pct"],
                               sbase["residual_vs_sum_pct"], places=6)
        self.assertAlmostEqual(screen["screen_cutoff0p1_all"]["residual_vs_sum_pct"], -5.5273836606, places=5)
        self.assertAlmostEqual(screen["screen_fixed14"]["residual_vs_sum_pct"], -0.3511995863, places=6)
        self.assertAlmostEqual(screen["screen_vrayMtl"]["residual_vs_sum_pct"],
                               sbase["residual_vs_sum_pct"], delta=1.5e-5)
        self.assertLess(abs(screen["screen_noshadow"]["residual_vs_sum_pct"]), 1.0e-4)
        self.assertAlmostEqual(screen["screen_bias0"]["residual_vs_sum_pct"], -0.3509458127, places=5)
        self.assertAlmostEqual(screen["screen_lighttree_env0"]["residual_vs_sum_pct"], -0.3585686396, places=5)

        probes = oc["single_light_probes_320"]
        self.assertEqual(probes["all_lights_disabled_D"]["meanY"], 0.0)
        self.assertAlmostEqual(probes["fp_base_D_render"]["deltaPct"], -2.1406602152e-07, places=10)
        self.assertGreater(probes["light_invisible_true_D"]["meanY"], 0.2970)
        self.assertLess(abs(probes["light_primaryVisibility_false_D"]["deltaVsBaseD_pct"]), 1.0e-6)
        self.assertGreater(probes["light_shadows_false_all_D"]["meanY"], 0.37)
        self.assertIn("camera-visible", oc["camera_visibility_side_effects"]["resolution_320"]["note"])

    def test_vray_exclusions_and_sampling_controls(self):
        full = self.doc["vray_occlusion_controls"]["full_frame_960"]
        base = full["baseline_qa_gi"]
        for name in ("cutoff0", "fixed16", "vrrayMtl_pure_diffuse"):
            with self.subTest(control=name):
                self.assertAlmostEqual(full[name]["residual_vs_sum_pct"],
                                       base["residual_vs_sum_pct"], delta=0.002)
                self.assertAlmostEqual(full[name]["vs_arnold_pct"]["D"],
                                       base["vs_arnold_pct"]["D"], delta=0.003)
                self.assertAlmostEqual(full[name]["decomposition_pct_of_arnold_D"]["total_VD_minus_AD"],
                                       full[name]["vs_arnold_pct"]["D"], places=8)
        lt = full["lighttree_env0"]
        self.assertAlmostEqual(lt["residual_vs_sum_pct"], -0.3540252633, places=5)
        self.assertGreater(lt["residual_meanAbsY"], 1.9 * base["residual_meanAbsY"])
        self.assertGreater(lt["residual_negFrac_gt1e4"], 0.5)
        self.assertLess(lt["residual_posFrac_gt1e4"], 0.4)
        self.assertLess(lt["residual_negFrac_gt1e4"] + lt["residual_posFrac_gt1e4"], 1.0)
        self.assertGreater(lt["residual_absLe1e4Frac"], 1.0e-7)

        sampling = self.doc["sampling_controls"]
        high960 = sampling["vray_occlusion_960_fixedSubdivs_16"]
        self.assertEqual(high960["fixedSubdivs"], 16)
        self.assertAlmostEqual(high960["high_residual_vs_sum_pct"], full["fixed16"]["residual_vs_sum_pct"], places=9)
        self.assertAlmostEqual(high960["baseline_residual_vs_sum_pct"], base["residual_vs_sum_pct"], places=9)
        self.assertLess(abs(high960["residual_vs_sum_change_pp"]), 0.001)
        self.assertLess(abs(high960["D_vs_arnold_change_pp"]), 0.002)
        high320 = sampling["vray_occlusion_320_fixedSubdivs_14"]
        screen = self.doc["vray_occlusion_controls"]["initial_320_screen"]
        self.assertAlmostEqual(high320["high_residual_vs_sum_pct"],
                               screen["screen_fixed14"]["residual_vs_sum_pct"], places=9)
        self.assertLess(abs(high320["residual_vs_sum_change_pp"]), 0.002)

        noise = sampling["geometry_plane_base_std_vs_high"]
        rows = noise["rows"]
        self.assertEqual([r["condition"] for r in rows], ["base", "noise_high"])
        self.assertEqual(rows[0]["profile"], "std")
        self.assertEqual(rows[1]["profile"], "high")
        self.assertLess(rows[1]["vrayPixelStdY"], rows[0]["vrayPixelStdY"])
        for row in rows:
            self.assertAlmostEqual(row["relPct"], rel_pct(row["vrayMeanY"], row["arnoldMeanY"]), places=9)
        self.assertAlmostEqual(noise["biasChangeHighMinusStdPp"],
                               rows[1]["relPct"] - rows[0]["relPct"], places=9)
        self.assertGreater(noise["biasChangeHighMinusStdPp"], -0.001)
        self.assertLess(noise["biasChangeHighMinusStdPp"], 0.0)
        self.assertAlmostEqual(noise["arnoldHighMinusStdPct"],
                               rel_pct(rows[1]["arnoldMeanY"], rows[0]["arnoldMeanY"]), places=9)
        self.assertAlmostEqual(noise["vrayHighMinusStdPct"],
                               rel_pct(rows[1]["vrayMeanY"], rows[0]["vrayMeanY"]), places=9)

        extreme = sampling["geometry_plane_high_sampling_extreme"]
        erows = {r["condition"]: r for r in extreme["rows"]}
        self.assertEqual(set(erows), {"dist_4", "size_8", "angle_75", "native_angle_75"})
        for cond, row in erows.items():
            with self.subTest(condition=cond):
                low = rel_pct(row["lowVrayMeanY"], row["lowArnoldMeanY"])
                high = rel_pct(row["highVrayMeanY"], row["highArnoldMeanY"])
                self.assertAlmostEqual(row["lowRelPct"], low, places=9)
                self.assertAlmostEqual(row["highRelPct"], high, places=9)
                self.assertAlmostEqual(row["biasChangePp"], high - low, places=9)
                self.assertAlmostEqual(row["arnoldHighMinusLowPct"],
                                       rel_pct(row["highArnoldMeanY"], row["lowArnoldMeanY"]), places=9)
                self.assertAlmostEqual(row["vrayHighMinusLowPct"],
                                       rel_pct(row["highVrayMeanY"], row["lowVrayMeanY"]), places=9)
                self.assertEqual(row["lowRelPct"] > 0, row["highRelPct"] > 0)
        self.assertLess(max(abs(r["biasChangePp"]) for r in erows.values()), 0.0064)
        self.assertLess(abs(erows["dist_4"]["biasChangePp"]), 1.0e-4)
        self.assertLess(abs(erows["size_8"]["biasChangePp"]), 0.001)
        self.assertAlmostEqual(erows["angle_75"]["biasChangePp"], -0.0063150180, places=8)
        self.assertGreater(erows["angle_75"]["highRelPct"], -0.90)
        self.assertLess(erows["angle_75"]["highRelPct"], -0.88)
        self.assertEqual(erows["angle_75"]["highRelPct"], erows["native_angle_75"]["highRelPct"])

    def test_geometry_three_sweeps_recompute_trends(self):
        geo = self.doc["geometry_plane_experiment"]
        self.assertEqual(geo["conditions"]["resolution"], [256, 256])
        self.assertEqual(geo["conditions"]["pixels"], 65536)
        self.assertEqual(geo["conditions"]["receiver_plane_cm"], [40, 40])
        self.assertFalse(geo["conditions"]["GI_on"])
        self.assertTrue(geo["conditions"]["vray_target_invisible"])

        # Distance sweep.
        distance = geo["sweeps"]["distance"]
        rows = distance["rows"]
        self.assertEqual([r["distance_cm"] for r in rows], [4.0, 6.0, 8.0, 12.0, 16.0])
        rels = [rel_pct(r["vrayMeanY"], r["arnoldMeanY"]) for r in rows]
        for row, expected in zip(rows, rels):
            self.assertAlmostEqual(row["relPct"], expected, places=9)
        self.assertTrue(all(x > 0 for x in rels))
        self.assertTrue(all(a > b for a, b in zip(rels, rels[1:])))
        self.assertAlmostEqual(rels[0], 0.5811081267, places=6)
        self.assertAlmostEqual(rels[-1], 0.0644670951, places=6)
        self.assertAlmostEqual(min(rels), distance["relPctRange"][0], places=9)
        self.assertAlmostEqual(max(rels), distance["relPctRange"][1], places=9)
        xs = [math.log(r["distance_cm"]) for r in rows]
        arnold_slope = loglog_slope(xs, [math.log(r["arnoldMeanY"]) for r in rows])
        vray_slope = loglog_slope(xs, [math.log(r["vrayMeanY"]) for r in rows])
        self.assertAlmostEqual(distance["arnoldLogLogSlope"], arnold_slope, places=9)
        self.assertAlmostEqual(distance["vrayLogLogSlope"], vray_slope, places=9)
        self.assertAlmostEqual(distance["ratioLogLogSlope"], vray_slope - arnold_slope, places=9)

        # Size/area sweep.
        size = geo["sweeps"]["size"]
        srows = size["rows"]
        self.assertEqual([r["sizeCm"] for r in srows], [0.5, 1.0, 2.0, 4.0, 8.0])
        k = geo["conditions"]["conversion_model_k"]
        constants = []
        srels = []
        for row in srows:
            self.assertAlmostEqual(row["areaCm2"], row["sizeCm"] ** 2, places=9)
            product = row["vrayIntensityMult"] * row["areaCm2"]
            constants.append(product)
            self.assertAlmostEqual(product, row["vrayIntensityMultTimesArea"], places=10)
            self.assertAlmostEqual(product, 7.986204624176025, places=8)
            expected_mult = (2.0 ** 5.0) / (k * row["areaCm2"])
            self.assertLess(abs(row["vrayIntensityMult"] / expected_mult - 1.0), 3.0e-8)
            expected_rel = rel_pct(row["vrayMeanY"], row["arnoldMeanY"])
            srels.append(expected_rel)
            self.assertAlmostEqual(row["relPct"], expected_rel, places=9)
        self.assertTrue(all(x > 0 for x in srels))
        self.assertAlmostEqual(max(srels), 0.3102448221, places=6)
        self.assertAlmostEqual(min(srels), 0.0465216607, places=6)
        self.assertAlmostEqual(min(srels), size["relPctRange"][0], places=9)
        self.assertAlmostEqual(max(srels), size["relPctRange"][1], places=9)
        areas = [r["areaCm2"] for r in srows]
        aslope = loglog_slope([math.log(a) for a in areas], [math.log(r["arnoldMeanY"]) for r in srows])
        vslope = loglog_slope([math.log(a) for a in areas], [math.log(r["vrayMeanY"]) for r in srows])
        self.assertAlmostEqual(size["arnoldLogLogSlopeVsArea"], aslope, places=9)
        self.assertAlmostEqual(size["vrayLogLogSlopeVsArea"], vslope, places=9)
        self.assertAlmostEqual(size["ratioLogLogSlopeVsArea"], vslope - aslope, places=9)
        small = [r for r in srows if r["areaCm2"] <= 4.0]
        small_slope = loglog_slope([math.log(r["areaCm2"]) for r in small],
                                   [math.log(r["arnoldMeanY"]) for r in small])
        self.assertAlmostEqual(size["smallSizeSlopeArnold_area_le_4cm2"], small_slope, places=9)
        self.assertAlmostEqual(size["intensityMultTimesArea_constant"], 7.986204624176025, places=12)

        # Angle sweep.
        angle = geo["sweeps"]["angle"]
        arows = angle["rows"]
        self.assertEqual([r["thetaDeg"] for r in arows], [0.0, 15.0, 30.0, 45.0, 60.0, 75.0])
        arels = []
        base_arnold = arows[0]["arnoldMeanY"]
        base_vray = arows[0]["vrayMeanY"]
        for row in arows:
            self.assertAlmostEqual(row["cosTheta"], math.cos(math.radians(row["thetaDeg"])), places=12)
            expected_rel = rel_pct(row["vrayMeanY"], row["arnoldMeanY"])
            arels.append(expected_rel)
            self.assertAlmostEqual(row["relPct"], expected_rel, places=9)
            self.assertAlmostEqual(row["arnoldNormToTheta0"], row["arnoldMeanY"] / base_arnold, places=12)
            self.assertAlmostEqual(row["vrayNormToTheta0"], row["vrayMeanY"] / base_vray, places=12)
        self.assertTrue(all(a > b for a, b in zip(arels, arels[1:])))
        self.assertTrue(all(x > 0 for x in arels[:3]))
        self.assertTrue(all(x < 0 for x in arels[3:]))
        self.assertAlmostEqual(arels[0], 0.2871063442, places=6)
        self.assertAlmostEqual(arels[-1], -0.8835835419, places=6)
        self.assertAlmostEqual(min(arels), angle["relPctRange"][0], places=9)
        self.assertAlmostEqual(max(arels), angle["relPctRange"][1], places=9)
        ratios = [r["vrayNormToTheta0"] / r["arnoldNormToTheta0"] for r in arows]
        self.assertTrue(all(a > b for a, b in zip(ratios, ratios[1:])))
        self.assertAlmostEqual(ratios[-1], 0.9883266162, places=8)
        expected_ratio_slope = loglog_slope(
            [math.log(r["cosTheta"]) for r in arows],
            [math.log(r["vrayNormToTheta0"] / r["arnoldNormToTheta0"]) for r in arows],
        )
        self.assertAlmostEqual(angle["normalized_ratio_loglog_slope_vs_cos_theta"],
                               expected_ratio_slope, places=9)
        self.assertAlmostEqual(ratios[0], 1.0, places=12)

    def test_geometry_controls_color_material_occluder_and_plane_additivity(self):
        controls = self.doc["geometry_plane_experiment"]["controls"]

        color = controls["color"]["rows"]
        self.assertEqual([r["condition"] for r in color], ["base", "color_key", "color_rim"])
        for row in color:
            spread = max(row["relPctRGB"]) - min(row["relPctRGB"])
            self.assertAlmostEqual(row["channelRelPctSpread"], spread, places=12)
            self.assertLess(spread, 1.2e-5)
        self.assertEqual(color[1]["color"], [1.0, 0.86, 0.72])
        self.assertEqual(color[2]["color"], [0.78, 0.88, 1.0])

        native = controls["native_material"]["rows"]
        self.assertEqual(len(native), 4)
        for row in native:
            self.assertEqual(row["nativeMinusLambertBiasPp"], 0.0)
            self.assertAlmostEqual(row["nativeRelPct"], row["lambertRelPct"], places=12)
            self.assertAlmostEqual(row["nativeArnoldMeanY"], row["lambertArnoldMeanY"], places=12)
            self.assertAlmostEqual(row["nativeVrayMeanY"], row["lambertVrayMeanY"], places=12)
        self.assertEqual(controls["native_material"]["max_abs_native_minus_lambert_bias_pp"], 0.0)

        occluder = controls["occluder_geometry"]
        plane, occ = occluder["rows"]
        self.assertEqual(plane["condition"], "plane_wide")
        self.assertEqual(occ["condition"], "occluder_wide")
        for row in occluder["rows"]:
            self.assertAlmostEqual(row["relPct"], rel_pct(row["vrayMeanY"], row["arnoldMeanY"]), places=9)
        self.assertGreater(plane["relPct"], 0.0)
        self.assertGreater(occ["relPct"], 0.0)
        self.assertAlmostEqual(occ["relPct"] - plane["relPct"],
                               occluder["occluderMinusPlaneBiasPp"], places=9)
        self.assertAlmostEqual(occluder["occluderMinusPlaneBiasPp"], 0.0153918803, places=6)
        self.assertGreater(occ["rmseDeltaY"], plane["rmseDeltaY"])
        self.assertGreater(occ["meanAbsDeltaY"], plane["meanAbsDeltaY"])

        add = controls["plane_three_light_additivity"]
        singles = {r["condition"]: r for r in add["single_conditions"]}
        self.assertEqual(set(singles), {"sum_A", "sum_B", "sum_C", "sum_ABC"})
        for cond in ("sum_A", "sum_B", "sum_C", "sum_ABC"):
            row = singles[cond]
            self.assertAlmostEqual(row["relPct"], rel_pct(row["vrayMeanY"], row["arnoldMeanY"]), places=9)
        self.assertAlmostEqual(singles["sum_ABC"]["relPct"], -0.0689194763, places=6)
        self.assertLess(singles["sum_C"]["relPct"], 0.0)
        self.assertGreater(singles["sum_A"]["relPct"], 0.0)
        self.assertGreater(singles["sum_B"]["relPct"], 0.0)
        for engine in ("arnold", "vray"):
            row = add["additivity_combined_minus_singles"][engine]
            sum_singles = sum(singles[c][f"{engine}MeanY"] for c in ("sum_A", "sum_B", "sum_C"))
            combined = singles["sum_ABC"][f"{engine}MeanY"]
            self.assertAlmostEqual(row["meanYsumSingles"], sum_singles, places=12)
            self.assertAlmostEqual(row["meanYcombined"], combined, places=12)
            self.assertAlmostEqual(row["signedDeltaMeanY"], combined - sum_singles, places=12)
            self.assertAlmostEqual(row["relPctOfSum"], rel_pct(combined, sum_singles), places=9)
            self.assertLess(abs(row["relPctOfSum"]), 1.0e-7)
            self.assertEqual(row["fracPixelsAbsOver1e-4"], 0.0)
        self.assertLess(abs(add["additivity_combined_minus_singles"]["arnold"]["relPctOfSum"]), 1.0e-8)
        self.assertLess(abs(add["additivity_combined_minus_singles"]["vray"]["relPctOfSum"]), 1.0e-7)

    def test_boundaries_state_untested_scope_and_nonclaims(self):
        text = " ".join(self.doc["boundaries"]).lower()
        required_fragments = [
            "not acescg",
            "gi-open",
            "not rerun with invisible",
            "diagnostic control",
            "not a product fix",
            "single-light",
            "synthetic plane",
            "pbr",
            "16-bit half",
            "bf+lc",
            "no pixel-level",
            "first static frame",
            "vray_direct_eval_light_tree",
            "entering the camera",
        ]
        for fragment in required_fragments:
            self.assertIn(fragment, text)
        self.assertGreaterEqual(len(self.doc["boundaries"]), 10)


if __name__ == "__main__":
    unittest.main()
