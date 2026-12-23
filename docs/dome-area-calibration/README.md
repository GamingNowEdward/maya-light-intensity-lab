# Dome, area-mode and geometry calibration: normalization, unit modes and geometric applicability

[中文](README_zh.md) · 2026-12-23 · Scope: independent `light-intensity-lab` experiments on Maya 2024 using isolated headless `mayapy` + `Render.exe`; existing area coefficients were not changed. Curated results: [`../../data/dome_calibration.json`](../../data/dome_calibration.json), [`../../data/area_modes.json`](../../data/area_modes.json), [`../../data/area_geometry.json`](../../data/area_geometry.json).

## 1. Dome: white/colored constants, HDRI and orientation

- **Asset and colour pipeline:** `brown_photostudio_07_8k_adj.hdr` was referenced read-only (8192×4096, 3-channel float HDR, 100,876,871 bytes, SHA-256 `473b16b46eaf60807a3a26936d67fd415c9f7b658bdabe75742c4bba69137bb9`). Every renderer's Maya `file` node explicitly used `colorSpace = "Linear Rec.709 (sRGB)"` with `colorManagementEnabled=true` and OCIO working space `ACEScg`. HDRI transform baselines aligned the map to one world direction: V-Ray Spherical `0°`, Arnold `-90°`, Redshift `180°`.
- **Illumination scene:** 256×256 lab gray diffuse card (albedo 0.5), orthographic camera, direct light only (GI off), no denoise/clamp/tone map. Four frames per renderer/mode: Arnold/Redshift `(1,-1),(1,1),(0.5,0),(2,0)` (intensity × exposure); V-Ray `intensityMult {0.5,1,2,4}`. Arnold `aiNormalize` and Redshift `normalize` were measured true and false; V-Ray has no normalize switch.
- **Brightness results (`data/dome_calibration.json`)**, relative to the Arnold `aiNormalize=true` default:

| Renderer / mode | White constant | Colored constant `(0.8,0.35,0.15)` | HDRI | Intensity exponent (white/colored/HDRI free fits) |
|---|---:|---:|---:|---:|
| Arnold `aiNormalize=true` | 1.000000 | 1.000000 | 1.000000 | 1.000000 / 1.000000 / 0.999991 |
| Arnold `aiNormalize=false` | 1.000000 | 1.000000 | 1.000007 | 1.000000 / 1.000000 / 1.000005 |
| Redshift `normalize=false` | 1.000368 | 1.000128 | 1.003091 | 1.000263 / 0.999956 / 0.999870 |
| Redshift `normalize=true` | 1.000370 | 1.000056 | 1.003128 | 1.000295 / 0.999981 / 1.000086 |
| V-Ray Dome | 1.000266 | 0.999709 | 1.002926 | 1.000086 / 0.999867 / 1.000097 |

  Through-origin max relative residual is ≤0.041%, all relative differences are ≤0.313%, and colored constants match white after normalizing by mean color per channel. Conclusion: raw dome effective intensity `J` is approximately 1:1 across the three renderers (`factor=1.0, power=0`); small residuals come from filtering/sampling and are not compensated by a fixed factor.
- **Redshift Shader exposure behavior:** static probes (`intensity=1`, `exposure0=-1/+1`, 64×64) gave identical mean luma `0.2164143` in `mapSource=Shader` mode (exposure0 ignored), and `0.1082326` / `0.4329289` (4× ratio, exposure applied) in `mapSource=Texture` path mode. Constant colour also applies exposure. `lightConvert` encodes this with `exposure_condition: {"mapSource": 0}`: Shader sources ignore `exposure0`; Shader targets fold effective intensity into `multiplier` with `exposure0=0`, while constant/Texture targets keep `multiplier=1, exposure0=log2(J)`.
- **HDRI texture orientation:** 256×256 perspective-camera background renders (camera inside dome, `focalLength=8`) at world yaw `0°` and `30°`, rotating each renderer by its baseline plus world yaw (V-Ray `0°`, Arnold `-90°`, Redshift `180°`). Against same-yaw V-Ray references:

| World yaw | Renderer | Luminance Pearson | Log-luminance Pearson | Mean absolute channel diff | Max absolute channel diff | L1 relative diff |
|---:|---|---:|---:|---:|---:|---:|
| 0° | Arnold | 0.997900 | 0.996314 | 0.01626 | 2.732 | 2.55% |
| 0° | Redshift | 0.998825 | 0.997079 | 0.01233 | 2.168 | 1.93% |
| 30° | Arnold | 0.995083 | 0.996010 | 0.00443 | 0.780 | 1.74% |
| 30° | Redshift | 0.997290 | 0.996920 | 0.00365 | 0.556 | 1.43% |

  Rotating world yaw `0°→30°` reduced same-engine correlation to Arnold `0.1081`, Redshift `0.1095`, V-Ray `0.1151` (log-luminance `0.1923–0.2024`), confirming both the rotation and baseline alignment. High-contrast background detail still shows 1.4%–2.6% L1 differences from renderer filtering/resampling; pixel identity is not claimed.

## 2. Area: new normalization and V-Ray unit modes

- **Method:** 256×256 lab 1×1 reference scene (white rectangular light + 4×4 gray card, orthographic, GI off) calibrated `k` and linearity; real_cm shape scene (8 rectangles, area 6.25–400 cm², aspect 1:1/4:1/1:4, 10×10 cm card, light ~34.4 cm away) checked area exponent and 5×5 cm error against the Arnold `normalize=true` real_size baseline supplied via `--real-baseline-run <real-size-run-dir>`.
- **Results (`data/area_modes.json`):**

| Mode | measured `k` vs Arnold normalized | `p` | lab free intensity exponent | lab through-origin max residual | real_cm area slope | max 5×5 cm error |
|---|---:|---:|---:|---:|---:|---:|
| Arnold `normalize=false` | 4.0 | 1 | 0.999998 | 0.0032% | 1.000000 | 0.000024% |
| V-Ray `units=1` | 6.377634195707588 | 0 | 0.999991 | 0.0187% | 0.000095 | 0.1568% |
| V-Ray `units=2` | 0.008014286109283243 | 1 | 0.999984 | 0.0224% | 1.000093 | 0.1557% |
| V-Ray `units=3` | 4355.871291817964 | 0 | 1.000010 | 0.0064% | 0.000095 | 0.1555% |
| V-Ray `units=4` | 5.473848845179782 | 1 | 0.999993 | 0.0184% | 1.000093 | 0.1574% |

  Existing Arnold normalized, Redshift `unitsType=0` normalized/area-sensitive and V-Ray `units=0` constants are unchanged. V-Ray `units=1/3` are area-insensitive (`p=0`, lumens/Watts total-power modes); `units=2/4` are area-sensitive (`p=1`); `units=1/3` lab size probes match the normalized geometric family (`0.5×→1.0357`, `2×→0.8794`). Redshift `unitsType=1..4` remains unmeasured and is not guessed.

## 3. Area / distance / incidence applicability

- **Method:** synthetic 40×40 cm gray diffuse card (albedo 0.5), 3 cm orthographic view, GI off, 256×256; reference condition is a 2×2 cm light at 8 cm, 0°, with native parameters adjusted by each calibrated model to common predicted `S_ref=48`. Distance `4/8/16 cm`, area side `1/4 cm` (`1/4/16 cm²`), incidence `0/30/60/75°` (light placed at 8 cm along the incidence direction; 2×2 cm light). Eight frames per mode across nine modes (Arnold true/false, Redshift default/norm true, V-Ray units 0..4).
- **Results (`data/area_geometry.json`):**

| Mode / axis | ratio vs Arnold at reference | condition change vs that ratio (pp) | absolute response range vs reference |
|---|---:|---:|---:|
| Arnold norm true/false | 1.0000 | all axes <0.001 | area 0.825–1.056; distance 0.273–3.054; angle 0.278–0.882 |
| Redshift default | +0.0011% | area −0.0012..+0.0037; distance −0.0087..+0.0028; angle +0.0020..+0.0123 | same scale as Arnold (0.825–1.056 / 0.273–3.054 / 0.278–0.882) |
| Redshift norm true | +0.0011% | area −0.0012..+0.0037; distance −0.0087..+0.0028; angle +0.0020..+0.0124 | same as above |
| V-Ray units 0..4 | reference `+0.265%..+0.273%` (`units=0` example `+0.273%`) | area `−0.075..+0.021`; distance `−0.202..+0.253`; `units=0` angle `−1.075..−0.115`; after normalizing each mode by its own reference point, mode spread ≤`0.004 pp` (max `0.001787 pp`) | `0.825–1.056 / 0.272–3.062 / 0.275–0.881` |

  V-Ray vs Arnold unnormalized deviations (`units=0..4`, recomputed from `data/area_geometry_measurements.csv`): at reference 0° they are `+0.265%..+0.273%` (the `+0.273%` quoted elsewhere is the `units=0` example), and at 75° `−0.812%..−0.803%` (`−0.803%` is the `units=0` example); other specific points for `units=0` include 30° `+0.157%`, 60° `−0.298%`, distance 4 cm `+0.526%`, 16 cm `+0.071%`, area side 1 cm `+0.294%`, 4 cm `+0.198%`. At a fixed condition, the raw ratio spread across the five modes is at most `0.008901 pp` (75°); after dividing each mode by its own reference point, the normalized response spread is at most `0.001787 pp` (this is the quantity bounded by `≤0.004 pp`). Incidence is the only sign-changing axis (≈1.07 pp span); distance/area residuals stay within ±0.25 pp. Arnold normalized/unnormalized profiles have identical relative geometry (`factor=4, p=1` relation), as do Redshift normalized/default profiles, supporting the paired-profile model. Normalized-family absolute response still varies strongly with light size/distance/angle (near-field geometric redistribution), so the model is a cross-renderer unit calibration, not an absolute pixel-equivalence prediction; no fixed factor should compensate GI/occlusion differences.

## 4. Reproduction and raw evidence

Disposable profiles and raw run directories are chosen by the user and supplied through CLI placeholders; they are ignored by git. Pass the read-only HDRI with `<path-to-hdr>`; angle-bracket tokens are placeholders to replace with real paths. No repository script or curated data hardcodes a local path.

```powershell
python scripts/generate_dome_cases.py
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --hdr <path-to-hdr> --out-dir <dome-illumination-run-dir> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json --hdr <path-to-hdr> --out-dir <dome-orientation-run-dir> --width 256 --height 256 --overwrite
# probe root must contain run_shader_em1/, run_shader_e1/, run_texture_em1/ and run_texture_e1/
python scripts/analyze_dome_calibration.py --illumination-run <dome-illumination-run-dir> --orientation-run <dome-orientation-run-dir> --redshift-exposure-probe <redshift-exposure-probe-root> --out-dir data
python scripts/generate_area_mode_cases.py --out-dir <area-mode-case-dir>
# run each <area-mode-case-dir>/*_lab.json (lab) and *_real.json (real_cm) via run_experiment.py --phase custom;
# output subdirectories must be <area-modes-run-root>/<mode>_lab and <area-modes-run-root>/<mode>_real
# for mode in arnold_unnorm, vray_u1, vray_u2, vray_u3, vray_u4; Arnold adds --arnold-normalize false,
# V-Ray adds --vray-units <1..4>; --real-baseline-run accepts a real_size phase run directory
python scripts/analyze_area_modes.py --run-root <area-modes-run-root> --real-baseline-run <real-size-run-dir> --out-dir data
python scripts/generate_area_geometry_cases.py --out-dir <area-geometry-case-dir>
# run each <area-geometry-case-dir>/geometry_<mode>.json via run_experiment.py --phase custom --scene-profile geometry;
# output subdirectories must be <area-geometry-run-root>/geometry_<mode> for the nine mode keys
python scripts/analyze_area_geometry.py --run-root <area-geometry-run-root> --out-dir data
```

- Raw dome runs: `<dome-illumination-run-dir>/` (EXR/PFM, isolated profiles, build reports, manifests, logs), `<dome-orientation-run-dir>/`, and the static exposure probe `<redshift-exposure-probe-root>/` with `run_shader_em1/`, `run_shader_e1/`, `run_texture_em1/`, `run_texture_e1/`.
- Raw area runs: `<area-modes-run-root>/{arnold_unnorm,vray_u1..u4}_{lab,real}/` (each run directory contains `json/measurements_raw.json`, EXR/PFM, build reports, manifests, logs); baseline real_size run `<real-size-run-dir>/`.
- Raw geometry runs: `<area-geometry-run-root>/geometry_<mode>/` (9 modes × 8 frames, 256×256).
- Curated data: `data/dome_calibration.json`, `data/dome_measurements.csv`, `data/area_modes.json`, `data/area_modes_real_size.csv`, `data/area_geometry.json`, `data/area_geometry_measurements.csv`, `data/dome_illumination_cases.json`, `data/dome_orientation_cases.json`. Raw outputs are ignored by git; regenerate with the commands above.
- **Schema v2 and provenance decoupling:** the three curated JSONs upgrade from v1 (`maya_light_lab_dome_calibration_v1`, `maya_light_lab_area_modes_v1`, `maya_light_lab_area_geometry_v1`) to `maya_light_lab_dome_calibration_v2`, `maya_light_lab_area_modes_v2` and `maya_light_lab_area_geometry_v2`. The v1 `run_dir_rel` / `baseline_run_dir_rel` fields are removed and replaced by path-independent semantic IDs: `illumination.run_id = dome_illumination`, `orientation.run_id = dome_orientation`, `dome_exposure_probe_<shader|texture>_<neg1|pos1>`, `area_modes_<mode>_lab`, `area_modes_<mode>_real_size`, `real_size_arnold_normalize_true` (`baseline_run_id`) and `area_geometry_<mode>`. This is a breaking field-level change for v1 readers: read `run_id` / `baseline_run_id` instead. Raw run locations are supplied only through the analyzer CLI and never stored in curated JSON. Run-relative `exr_relpath` and the real fingerprints (`exr_sha256`, HDR asset SHA-256) are preserved for traceability; see [DATA.md](../DATA.md) for the field table.

## 5. Limits

- Pinned to Maya 2024 / MtoA 5.5.6.2 / Arnold 7.4.5.2 / Redshift 2027.1.0 / V-Ray 7.40.02 on Windows; other versions/platforms untested.
- Dome scope is limited to neutral/specified colored constant dome colours and one named HDRI, lat-long unflipped projection, no external texture modifiers; other HDRI/gradients/procedural maps, Screen/ground projection, flips, color temperature, dynamic texture switches, GPU and other shapes were not tested.
- Illumination/background comparisons use Rec.709-weighted raw linear EXR `Y` as a comparison proxy, not ACEScg physical luminance; dark pixels can amplify relative error. Orientation covers two world yaws, one perspective camera, one asset and 256×256.
- Area remains white rectangular lights only; V-Ray `units=1..4` photometric/radiometric unit conversions were not tested with other colors or scenes. Geometry axes have 2–4 single-variable points each (not continuous curves or 2-D grids); non-rectangular/curved geometry, occlusion, GI, GPU, animation, other cameras/materials/sampling limits were not tested. Residuals must not be extrapolated to pixel-level or 0.1%-level equivalence.
- Existing area coefficients are not changed; dome profiles record raw `factor=1.0` and `exposure_condition` mode behavior without compensating GI, occlusion, filtering or resampling differences.
