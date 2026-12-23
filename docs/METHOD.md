# Experimental methods and fitting conventions

[中文](METHOD_zh.md)

## 1. Question and hypotheses

Goal: make the same area light produce identical scene-linear brightness under V-Ray, Redshift and Arnold in Maya, and derive the mapping between the three renderers' light-intensity parameters.

Hypotheses to test:

1. **Linearity**: with fixed geometry and material, receiver-plane linear luminance `Y` is proportional to the light's effective intensity.
2. **A two-parameter end collapses to one degree of freedom**:
   - Arnold: `J_A = intensity_A × 2^exposure_A`
   - Redshift: `J_R = intensity_R × 2^exposure_R`
   - V-Ray: `J_V = intensity_V` (Maya attribute `intensityMult`)
   Arnold/Redshift `intensity` and `exposure` affect brightness only through the product `intensity × 2^exposure`; V-Ray has only `intensity`.
3. **Redshift's `normalize` switch sets the brightness scale**: fresh `RedshiftPhysicalLight` defaults to `normalize=False`, the actual default mode and the mode used by **primary calibration/validation**; explicit `normalize=True` is calibrated separately as a **secondary comparison**. The primary cross-renderer relation (including the area term) is:
   `S = J_A = arnold_per_redshift × area_cm2 × J_R = arnold_per_vray × area_cm2 × J_V` (`Redshift normalize=False`; `area_cm2=1` is the 1×1 reference light);
   for `normalize=True`, a separate set of constants applies: `S = arnold_per_redshift_normalized × J_R` (area-independent).
4. **Light-size/area semantics**: V-Ray `units=0` and Redshift default `normalize=False` both behave closer to constant radiance (brightness scales with light area); Arnold default `normalize=True` approximately preserves total power (brightness approximately invariant to area); Redshift `normalize=True` is also approximately area-invariant. The area formula `area_cm2` is first inferred from 0.5×/1×/2× probes, then directly validated through the 24-frame real-size experiment (area 6.25–400 cm², aspect 1:1/4:1/1:4) and the lookDev derived test with three 50×50 cm lights.

## 2. Controlled variables

- **Fixed**: receiver geometry and material albedo, camera position/orthographic width/resolution, area-light position/orientation/size (1×1 reference), white light color, color space (ACEScg), output format (32-bit float linear EXR), direct light only, sampling and denoise/clamp/tone-map settings, scene content outside keyframes.
- **Varied**: only light `intensity`/`exposure` (Arnold, Redshift), `intensityMult` (V-Ray), and uniform area-light scaling `light_scale` in size probes.
- **Not used for calibration fitting**: the supplied `lookDev_v01_1_ARN.mb` / `lookDev_v01_1_VRAY.mb` scenes as-is (textured colors, dome lights, different areas/roles, and light values not paired at equal brightness); `lookDev_v01_1_ARN.mb` is used for the final real-scene validation only through a derived copy with textures/dome removed and a uniform pure-diffuse gray material (see §5.1).
- **Redshift per-frame processes**: on this machine Redshift 2027.1.0 batch-rendering 11 consecutive frames hit an OptiX RT reset at frame 9 with abnormal light state on subsequent frames; therefore Redshift launches a separate `Render.exe -s k -e k` per case to avoid cross-frame state contamination. Arnold/V-Ray use single-process animation batch rendering.
- **Redshift output ceiling**: measured Redshift clips at about `21.1` under high brightness (fp16/internal ceiling; frame probe `I=400,E=2,normalize=False` predicted 23.12, measured mean 20.17, max pixel 21.11). The primary Redshift calibration grid therefore tops out at `J_R=640` (max pixel 14.42), keeping all data in the linear unsaturated region.

## 3. Measurement convention

- For each raw linear EXR frame (converted to PFM by `oiiotool`), compute full-frame mean scene-linear luminance:
  `Y = mean_pixels(0.2126 R + 0.7152 G + 0.0722 B)`.
- Also record full-frame `mean_r/g/b`, center-third `mean_luma`, `min/max` pixel values, 5×5 patch mean luminance and patch relative standard deviation; under a white light and gray surface the three RGB channels are measured equal.
- All statistics accumulate in float64; NaN/Inf pixels and non-positive mean luminance are rejected.

## 4. Calibration fitting

Primary calibration set (`data/calibration_cases.json`, `light_scale=1.0`, Redshift kept at fresh default `normalize=False`):

| Renderer | Parameter grid | Effective intensity range | Frames |
|---|---|---|---:|
| Arnold | `intensity ∈ {32, 128, 512}` × `exposure ∈ {-2, 0, +2}` | `J_A = 8 … 2048` (8 doubling steps) | 9 |
| Redshift (`normalize=False`) | `intensity ∈ {10, 40, 160}` × `exposure ∈ {-2, 0, +2}` | `J_R = 2.5 … 640` (8 doubling steps, avoiding ~21.1 saturation) | 9 |
| V-Ray | `intensityMult ∈ {2.5, 5, 10, 20, 40, 80, 160, 320}` | `J_V = 2.5 … 320` | 8 |

### 4.1 Real-size validation (real_size, 24 frames)

In the `real_cm` scene (10×10 cm pure-diffuse card, orthographic camera width 10 cm, light at `(-16, 12, 28)`, distance about 34.4 cm), render 8 rectangular shapes × 3 renderers:

- Shapes: `2.5×2.5`, `5×5`, `10×10`, `20×20`, `10×2.5`, `2.5×10`, `20×5`, `5×20` cm; area `6.25 … 400 cm²`, aspect `1:1 / 4:1 / 1:4`.
- Fixed native parameters (so that the 5×5 cm, 25 cm² shape is theoretically matched in brightness): Arnold `intensity=1, exposure=7.6439911896` (`J_A=200.0187`); Redshift default `intensity=1, exposure=1` (`J_R=2`); V-Ray `intensityMult=1.9967379377`.
- For every shape compare the cross-renderer ratio of unit-effective-intensity luminance `f_r = Y_r / J_r` with the area-model prediction: `f_R/f_A = k_AR × area_cm2`, `f_V/f_A = k_AV × area_cm2`, `f_R/f_V = k_RV`; fit `ln(f_R/f_A)` and `ln(f_V/f_A)` linearly against `ln(area_cm2)`, expecting area exponent 1.0.
- Results: area exponents `0.99993` (R/A) and `1.00009` (V/A); maximum ratio error against the model `0.018%` (R/A), `0.150%` (V/A), `0.247%` (R/V); 5×5 cm tri-renderer deviations from the mean `+0.028% / +0.029% / -0.057%` (spread `0.0857%`). See `data/real_size_validation.json`.

### 4.2 Secondary variant (Redshift `normalize=True`, 9 grid frames)

Secondary comparison calibration (`--redshift-normalized-run <redshift-normalized-run-dir>`, `data/redshift_normalized_cases.json`): Redshift explicit `normalize=True`, using the same grid `intensity {10,40,160} × exposure {-2,0,+2}` as primary calibration, `J_R = 2.5 … 640` (max luminance 2.31, far below saturation; 9 frames + 2 size probes).

Analysis (`light_lab/analysis.py`):

1. **Free power-law check** (per-renderer OLS in log space):
   - Arnold / Redshift: `ln Y = c0 + a ln(intensity) + b × exposure`, expecting `a = 1`, `b = ln 2 ≈ 0.693147` (exposure base `exp(b) ≈ 2`).
   - V-Ray: `ln Y = c0 + a ln(intensity)`, expecting `a = 1`.
2. **Through-origin linear fit**: `Y = g_r × J_r`, `g_r = Σ(J_r Y_r) / Σ(J_r²)`; report max/mean/RMS relative residuals.
3. **Cross-renderer constants (primary, Redshift normalize=False)**:
   - `arnold_per_redshift = g_R / g_A` (Arnold effective-intensity units per Redshift effective-intensity unit)
   - `arnold_per_vray = g_V / g_A`
   - `redshift_per_vray = g_V / g_R`
   - and inverse constants; require `arnold_per_redshift × redshift_per_vray = arnold_per_vray`.
4. **Secondary variant constants (Redshift normalize=True)**:
   - `arnold_per_redshift_normalized = g_R_norm / g_A`
   - `redshift_normalized_per_vray = g_V / g_R_norm`
   - and inverse constants; closure `k_AR_norm × k_R_norm,V = k_AV`.

## 5. Validation

1. Generate independent validation parameters from the primary calibration constants and model (`data/validation_cases.json`, produced by `scripts/generate_validation_cases.py` and fixed thereafter, not changed by later refits).
2. Choose 4 Arnold-equivalent brightness levels `S ∈ {12, 48, 192, 768}` not on the calibration grid (4× geometric steps within the calibration range, luminance 0.043 … 2.77).
3. Render 5 frames per `S`:
   - Arnold: canonical split (`intensity=1, exposure=log2(S)`) and alternative split with fixed `intensity=4`;
   - Redshift (default `normalize=False`): canonical split (`intensity=1, exposure=log2(S / 4.000374…)`) and alternative split with fixed `intensity=4`;
   - V-Ray: `intensityMult = S / 4.006909…`.
4. Validation metrics: per-case percentage relative error between measured `Y_meas` and model prediction `Y_pred = g_A × S`; within each `S` group, brightness spread `(max−min)/mean` across renderers/splits. No validation frame participates in constant fitting.
5. Offline tests: `python -m unittest discover -s tests` covers PFM statistics, fitting and closure, six-direction round trips, two-parameter split modes, primary/secondary constants, area-aware conversion, real-size validation data thresholds and recomputation of constants from `measurements.csv`.

### 5.1 lookDev scene derived test (3 frames)

`scripts/run_lookdev_test.py` opens `lookDev_v01_1_ARN.mb` specified by `--source-scene` read-only, generates three derived `.mb` files under `<lookdev-run-dir>/` and renders one frame each (`500×400`, raw linear EXR, direct light only):

- Disconnect color textures from the 3 area lights and set white `(1,1,1)`; delete the dome light, dome HDR and light-texture nodes; replace all 3 mesh materials with a uniform pure-diffuse gray material (albedo 0.5, each renderer's native shader).
- Keep the original world transforms of the three area lights `lgt_fill / lgt_key / lgt_rim` (`50×50 cm`, `area_cm2=2500`, position/rotation/scale unchanged).
- Arnold source parameters: keep `intensity=1, normalize=True`, lower exposure of each light by 2 stops (`14.0 / 15.5 / 19.0`) to stay below Redshift's ~21.1 saturation ceiling; Redshift default and V-Ray target lights are converted per light with the area-aware model and native lights are created with requested/readback values recorded.
- Metrics: full-frame linear luminance `Y` and 5×5 patch mean spread across renderers. Results: mean luma for Arnold / Redshift default / V-Ray is `0.1673823 / 0.1674318 / 0.1670977`, spread `0.200%`; maximum 5×5 patch relative spread `0.432%` (mean `0.246%`).

## 6. Light-size probes

The primary calibration run additionally renders 6 frames (2 per renderer, `role=size_probe`): fix the middle brightness parameters (Arnold `I=128,E=0`, Redshift default `I=100,E=0`, V-Ray `I=30`) and uniformly scale the light transform by `light_scale ∈ {0.5, 2.0}` (area changes 0.25× and 4×). Definitions:

- `ratio(scale) = Y_meas(scale) / (g_r × J_r)`, the brightness ratio relative to the 1×1 reference-size calibration prediction;
- equivalent area exponent `p = ln(ratio(s2)/ratio(s1)) / ln(s2/s1)` (`p=0`: brightness independent of area; `p≈2`: approximately proportional to area).

The secondary comparison run performs the same 2-frame size probe for Redshift `normalize=True`. This probe bounds the applicability of a single-parameter constant across light sizes; it does not participate in primary constant fitting.

## 7. Tolerances and boundaries

- Primary fitting and validation do not rely on artificially relaxed thresholds: reports give unrounded residuals, relative errors and spreads directly; offline tests check only mathematical and data consistency.
- Applicability conditions of the constants: same area-light node types, Arnold `normalize=True`, Redshift `normalize=False, unitsType=0` (primary) / `normalize=True` (secondary variant), V-Ray `units=0` rectangular light, pure-diffuse neutral receiver, direct light only, raw linear output, and Redshift output in the non-saturated region (luminance < ~21.1). The 1×1 reference constants correspond to `area_cm2=1`; the rectangular area term `area_cm2 = width_cm × height_cm` has been validated on 6.25–400 cm² (8 shapes) and the three 50×50 cm lights in lookDev (`area_cm2=2500`). Controlled single-light scans with area much larger than 400 cm², non-rectangular shapes, and extreme distances/view angles are not systematically covered.
- For interpretation outside this scope see "Limits and untested scope" in `docs/FINDINGS.md`. The real-scene supplementary validation is follow-up research; method controls are in §8, results and boundaries in [FINDINGS.md](FINDINGS.md) §9; it does not change the calibration conventions and constants of §1–§7.

## 8. Real-scene validation methods (`light_conversion_reference.ma` copies, follow-up research)

This section records the real-scene QA method controls from the render-validation study synchronised from the external `lightConvert` project (original record date 2026-12-22); it does not participate in this repository's primary calibration/validation fitting and does not change the constants, data or code of §1–§7. For full tables, figures and the raw-record index see [Real-scene validation (English)](real-scene-validation/README.md) / [中文](real-scene-validation/README_zh.md); curated data in [`data/real_scene_validation.json`](../data/real_scene_validation.json); conclusions and boundaries in [FINDINGS.md](FINDINGS.md) §9.

### 8.1 Scene, conversion check and material controls

- Scene and versions: Maya 2024 (isolated process, `executeScriptNodes=False`); Arnold 7.4.5.2 / MtoA 5.5.6.2, Redshift 2027.1.0 (`redshift-core 2026.12`, GPU RTX 5080), V-Ray for Maya 7.40.02 (core 7.40.01, CPU 24 threads). `light_conversion_reference.ma` was opened read-only and work was done on copies (original file SHA-256 unchanged; frame 1, `CAM_render` 50 mm, `filmFit=1`, 960×540 and 320×180 screening, 16:9); three overlapping geometry groups displayed one at a time, no textures/environment lights/HDRI.
- Real conversion check: the actual `LightConverter` converted the three Arnold area lights Key/Fill/Rim (areas 12.96 / 17.64 / 3.24 cm²; Arnold `normalize=True`, explicit Redshift `normalize=True` variant, V-Ray `units=0` with the area term), verifying 3/3 converted, 0 `WARN`/`ERROR`, naming/parenting, `:defaultLightSet`, `lightList1` and Hypershade registration, key parameters and matrix readback; original lights and material assignments untouched. Target parameters were checked against this repository's area model `S = J × k × A^p`, `J_target = S / (k_target × A_target^p_target)`: Arnold `normalize=true` (k=1, p=0), Redshift `unitsType=0, normalize=true` (k=1.000093578058513, p=0), V-Ray `units=0` (k=4.0069097111599605, p=1); Redshift Exposure is lower by about 0.000135 EV (about −0.0094% intensity), V-Ray readback error <3×10⁻⁸ (recorded as calibration input differences, not a new calibration).
- Material strata: primary comparison uses Maya `lambert1` (`color=(0.5,0.5,0.5)`, `diffuse=1.0`, no reflection/specular, all three engines rendered directly without `materialConvert`); `qa_rs` original PBR uses the corresponding `aiOpenPBRSurface`/`RedshiftOpenPBRMaterial`; `qa_vray` original material was converted by `materialConvert` to `VRayMtl` (not compared for equality with Arnold/Redshift); `qa_vray_precision` swaps in a pure-diffuse `VRayMtl` (`color=0.5`, `diffuseColorAmount=1.0`, `reflectionColor=0`, reflection/refraction tracing off) to exclude material factors. Lambert conclusions are not extrapolated to PBR.

### 8.2 Data, metric conventions and denominators

- Data: `qa_rs` (original PBR/Lambert, 2 frames each at 960×540), `qa_vray` (original material/Lambert, 1 frame each, 16-bit half), `qa_gi` (18 A–F main renders, 32-bit float), `qa_vray_precision` (90 new EXRs for GI-off controls), `qa_vray_geometry` (62 256×256 geometry experiment frames). All explicitly linear, no denoising/tone mapping/imager/HDR post-processing, no display transform applied; image statistics use unclipped linear EXR, images are for visual inspection only.
- Full-frame/regional/per-pixel metrics: apply Rec.709 weights `Y = 0.2126 R + 0.7152 G + 0.0722 B` to raw linear RGB and average over all 518,400 pixels or a region; the scene working space is ACEScg, so this `Y` is only a reproducible comparison proxy, **not ACEScg physical or colorimetric luminance**. Relative difference `Δ=(B−A)/A×100%`; cross-engine matched comparisons use Arnold `mean Y` at the same condition as denominator; within-engine GI gains use D for `E−D`, E for `F−E`, D for `F−D`; V-Ray per-pixel `r = D−(A+B+C)`, `vs sum%` divides by A+B+C, `vs D%` divides by D; differences versus Arnold divide by Arnold D. Percentages with different conditions or denominators are never subtracted directly to assign cause.
- Statistic levels: full-frame `mean Y`; per-pixel residuals (signed mean, mean absolute, RMSE, max absolute, pixel count/share `|r|>10⁻⁴`); regional masks (fixed independently from Arnold direct-only A/B/C/D, applied to all 18 main renders); dark-region masks (darkest 20%/10% of Arnold D, thresholds `Y≤0.114455` / `Y≤0.094005`); direct-light luminance quintiles Q1–Q5; 5×5 screen grid; channel consistency (R/G/B relative differences) and channel range. Masks and denominators are fixed beforehand and never determined by the compared engine's render.

### 8.3 GI bounces, additivity and occlusion-geometry controls

- `qa_gi` A–F: A/B/C are Key/Fill/Rim only with GI off; D is three lights with GI off; E is three lights with 1 diffuse bounce; F is three lights with 4 bounces. Engine settings: Arnold `GIDiffuseDepth=0/1/4` (`AASamples=6`, `lightSamples=8`, `GIDiffuseSamples=4`); Redshift GI off `GIEnabled=False` (`numGIBounces` minimum is 1), E/F `GIEnabled=True, numGIBounces=1/4`, BF/BF (128–512 adaptive, BF 1024 rays); V-Ray GI off `giOn=False`, E/F `giOn=True, primaryEngine=secondaryEngine=2` (BF/BF), `dmc_depth=1/4` (CPU `fixedSubdivs=10`). A 160×90 bounce-semantics probe independently checked 0/1/2/4 bounces; V-Ray default BF + Light Cache, `dmc_depth=3` is recorded separately as a platform approximation, not equated with 4-bounce BF; GI conditions and results are reported separately and percentages are not subtracted across conditions/denominators.
- **Additivity tests must preserve occlusion geometry**: with GI off, Arnold/Redshift single lights A/B/C can be compared directly with their sum `A+B+C` and three-light D; in V-Ray single-light scenes only one light rectangle is kept visible and the other rectangles are hidden, changing occlusion conditions, so `D−(A+B+C)` is not a same-condition test. Diagnostics are confined to scene copies: turn off all shadows (`globopt_light_doShadows=False` or `shadows=False` on all three lights) or temporarily set `Rim.invisible=True` / all lights `invisible=True`, and compare with single lights A/B/C rendered under the same group; verify lights still emit (image difference, pixel count) and record side effects.
- Controls and exclusions (`qa_vray_precision`, GI off, `GI rays: 0`): `cutoffThreshold=0`/`0.1`, `fixedSubdivs` 10/14/16 (14 at 320), native pure-diffuse `VRayMtl`, probability-light/consistent-lighting-element switches, default/hidden lights, GI interpolation, `shadowBias=0`, output clamp, `useMIS`/`occludeLights`/`primaryVisibility`/`castsShadows`/`receiveShadows`/`ignoreSelfShadowing`, etc.; isolated-process V-Ray core internal environment variable `VRAY_DIRECT_EVAL_LIGHT_TREE=0` rules out the light tree (not a Maya attribute, no equivalent switch in `vraySettings`, diagnostic only, not used in product code). 320×180 screening and 960×540 confirmation are reported separately; `invisible=True` hides camera-visible light rectangles (diagnostic control only, not a product change, and calibration is not modified based on it); `primaryVisibility=False` does not remove the occlusion. The precision investigation covers GI-off direct lighting only; V-Ray GI-on (E/F) values remain observations under default light geometry, not re-tested occlusion-free, so occlusion corrections or direct/indirect causal splits are not applied.

### 8.4 Single-light geometry one-variable experiment (`qa_vray_geometry`)

- Independent synthetic scene: 40×40 cm plane (`lambert1` equivalent `color=0.5, diffuse=1.0`), orthographic camera (main experiment 0.5 cm field of view; occlusion/wide-field control 3 cm), 256×256, frame 1, 32-bit float linear EXR, GI off, no denoise/tone map; plus a native pure-diffuse material pair (Arnold `aiStandardSurface` / V-Ray `VRayMtl`) and high-sampling control.
- Paired control: for every condition the Arnold source light is adjusted and the real `LightConverter` generates the V-Ray target light, with `intensityMult` relative error to the formula ≤2.70×10⁻⁸; V-Ray targets uniformly set `invisible=True` only to prevent large lights (6×6/8×8 cm) entering the camera image under default `invisible=False` and producing a black border (64×64 probe recovers non-zero, mean 0.0346396 vs Arnold 0.03462; baseline both before and after override +0.2871%), without changing intensity, color, geometry or matrix; this handling is used only for the synthetic control.
- Single-variable axes: distance (2×2 cm light, 0°, 4/6/8/12/16 cm, 5 points), light size/area (8 cm, 0°, side 0.5/1/2/4/8 cm, area 0.25→64 cm², 5 points), incidence angle (8 cm, fixed 2×2 cm light, rotating receiver, 0/15/30/45/60/75°, 6 points), color (warm Key / cool Rim), simple occlusion/curvature (plane vs touching 0.5 cm-radius Lambert sphere), native material control, higher-sampling control (Arnold AA6/light8→AA8/light16, V-Ray `fixedSubdivs` 10→14) and three-light plane superposition (combined minus sum of single lights); each axis also records log–log slope/angular response, channel range and RMSE, etc. Each axis has only 5–6 single-variable points, not continuous curves or 2D interaction grids; the angle axis rotates the receiver while keeping light direction fixed; it does not cover per-pixel normals/occlusion of real complex geometry, glossy/reflective/refractive/SSS/textured materials, Dome/non-rectangular lights, environment light, DoF/motion blur/multi-frame, multiple seeds or higher sampling limits; it gives direction and magnitude only, and does not support unique per-light attribution or pixel-level/0.1%-level equivalence.

### 8.5 Evidence and scope

Full numerical values, full-frame/regional/pixel metrics, GI 0/1/4 and occlusion/geometry control results and untested items for real-scene validation are in [FINDINGS.md](FINDINGS.md) §9 and [Real-scene validation (English)](real-scene-validation/README.md) / [中文](real-scene-validation/README_zh.md); curated data in [`data/real_scene_validation.json`](../data/real_scene_validation.json). This research only bounds precision in real-scene multi-light/GI settings and does not modify this repository's calibration constants or code.

### 8.6 Supplementary Dome, area-mode and geometry experiment methods (2026-12-23)

- **Dome**: 256×256 lab gray card (albedo 0.5, orthographic, GI off, direct light); white/colored constants and the named 8k HDRI are built in separate scenes; each renderer's Maya `file` node uses `Linear Rec.709 (sRGB)`, `colorManagementEnabled=true`, OCIO `ACEScg`, and the HDRI Dome Transform is aligned to world direction using `yaw_degrees` baselines. Arnold/Redshift use a 4-frame `intensity×exposure` grid with separate `normalize` true/false tests; V-Ray uses 4 `intensityMult` values. Through-origin and free power-law fits are grouped by renderer/mode/material; Redshift Shader mode with HDRI uses static `exposure0=±1` probes to check whether exposure applies. Orientation uses 256×256 perspective-camera background renders (`focalLength=8`) at world yaw 0°/30°, compared per pixel with V-Ray references (Pearson correlation, mean/max absolute channel difference, L1 relative difference, same-engine pre/post rotation correlation).
- **Area**: lab 1×1 reference grid (Arnold `normalize=false` 9+2 frames; V-Ray units 1..4 4+2 frames each) fits `g`/linearity; real_cm 8 shapes (16 Arnold frames / 8 frames per V-Ray mode) are compared with the Arnold baseline from `--real-baseline-run <real-size-run-dir>` to obtain area exponent and max error. Geometry: 40×40 cm gray card, 3 cm orthographic view, 256×256, native parameters adjusted by model to maintain `S_ref=48`, 8 frames per mode (reference 2×2 cm, 8 cm, 0°; distances 4/16 cm; area sides 1/4 cm; incidence 30/60/75°). Results and full boundaries are in [Dome, area-mode and geometry calibration](dome-area-calibration/README.md).
