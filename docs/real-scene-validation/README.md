# Real-scene validation of rectangular area-light calibration: modes, GI, occlusion and geometric scope

[中文报告](README_zh.md) · [Project README](../../README.md) · [Curated data](../../data/real_scene_validation.json)

Date: 2026-12-22. Scope: research synthesis of the measured evidence in the upstream render-validation report and the QA datasets `qa_rs`, `qa_vray`, `qa_gi`, `qa_vray_precision` and `qa_vray_geometry` of the sibling `lightConvert` project. This repository remains standalone: the report has no runtime dependency, does not modify `lightConvert` or its calibration, and does not ship the `light_conversion_reference.ma` scene or rendered EXRs; historical data and tests are unchanged.

## Summary

- **The calibration model constrains light parameters in a defined mode, not general image equality.** The `light_conversion_reference.ma` conversion uses Arnold `normalize=True`, the explicit Redshift `normalize=True` variant and V-Ray `units=0`. Real `LightConverter` readback agrees with the model to about `10^-4` or better, while rendered residuals are up to percent scale.
- **The original Lambert full-frame differences were mainly a GI bounce-budget mismatch.** Redshift was 1-bounce Arnold versus 4-bounce Redshift; V-Ray's default BF + Light Cache at `dmc_depth = 3` sits near the 4-bounce plateau. Matched bounces put Redshift within `0.02%` of Arnold in this scene; V-Ray still differs by `-0.6120%` at 4 bounces (`F`) and `-0.7930%` at 1 bounce (`E`), and those GI-on runs were not re-tested occlusion-free.
- **V-Ray's GI-off direct-light residual is localized to light-rectangle mutual occlusion.** With default `VRayLightRectShape.invisible = False`, the rear Rim rectangle blocks some Key/Fill shadow rays in the three-light frame; single-light frames change those occlusion conditions. Setting `Rim.invisible = True` (or all three) brings the measured result to approximate equality, `D ≈ A + B + C`, and changes the three-light difference versus Arnold from `-0.3141%` to `+0.0373%`. `invisible=True` also hides camera-visible light rectangles, so it is a diagnostic control, not a product fix.
- **Additivity is conditional.** Arnold is additive to float precision, Redshift to zero-mean sampling noise, and V-Ray is additive on an unoccluded synthetic plane; the scene `D - (A+B+C)` test is not a same-condition linearity test when single-light scenes hide other light rectangles.
- **Geometry is a candidate mechanism, not a per-light decomposition.** On an independent synthetic plane, distance and light-size residuals stay positive, while incidence angle is the only sign-changing axis (`+0.2871%` at `0°` to `-0.8836%` at `75°`). Higher sampling does not remove the residual. The original PBR `+6.91%` difference is not root-caused, and Lambert results must not be extrapolated to PBR.

## 1. Metric, denominators and evidence

- **Raw-RGB Rec.709-weighted proxy, not physical `Y`.** For every raw linear EXR pixel, this report computes `Y = 0.2126 R + 0.7152 G + 0.0722 B` directly on encoded linear RGB and averages it over the frame: 518,400 pixels at 960×540, or 65,536 pixels on the 256×256 synthetic plane. The scene working space is ACEScg, so this is a reproducible weighted comparison proxy, not ACEScg physical luminance or a colorimetric measurement. No display transform is applied to the metric.
- **Relative difference.** `Δ = (B - A) / A × 100%`. Cross-engine matched comparisons use Arnold `mean Y` at the same condition as denominator. Within-engine GI gains use `D` (GI off) for `E - D`, `E` (1 bounce) for `F - E`, and `D` for `F - D`.
- **V-Ray direct residual.** Per pixel `r = D - (A + B + C)`. `vs sum%` divides by mean `A + B + C`; `vs D%` divides by mean `D`; differences versus Arnold divide by Arnold `D`. The decomposition of `V-Ray D - Arnold D` also uses Arnold `D` as denominator. Percentages with different denominators or conditions are never subtracted to assign causality.
- **Visuals are aids only.** The six figures under `images/` are display/derived products (illustrative clipping, exposure and non-OCIO display transfer may apply); numbers in the tables and [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) are authoritative. Raw linear EXR statistics and run scenes remain in the upstream QA evidence tree, not in this documentation package.

## 2. Calibration model: modes and applicability to this scene

For rectangular lights, the light-intensity-lab model defines native effective intensities `J_A = intensity_A × 2^exposure_A`, `J_R = intensity_R × 2^exposure_R`, and `J_V = intensityMult_V`.

```text
Primary (Redshift normalize=False, fresh default; V-Ray units=0):
  S = J_A = k_AR × A × J_R = k_AV × A × J_V
  k_AR = 4.000374317, k_AV = 4.006909711, k_RV = 1.001633696
  J_R = k_RV × J_V  (the area factor cancels)

Redshift normalize=True variant (area-normalized; not the fresh-node default):
  S = J_A = k_AR_norm × J_R_norm,  k_AR_norm = 1.000093578
  J_R_norm = k_R_norm,V × A × J_V, k_R_norm,V = 4.006534787
```

Here `A = width_cm × height_cm` is the rectangular emitting area relative to the `1×1 cm` reference (`A = 1` gives the unit constants).

- **Two mode families must not be mixed.** Redshift fresh default `normalize=False, unitsType=0` and V-Ray `units=0` are area-sensitive; Arnold `normalize=True` and explicit Redshift `normalize=True` are area-normalized. The default Redshift scale differs from the normalized variant by about `4×`; applying `k_AR` to a `normalize=True` target is a mode error.
- **Calibration evidence.** On white rectangular lights with a neutral diffuse plane and direct lighting only, 26 calibration plus 20 validation frames gave maximum validation relative error `0.01705%` (mean `0.00358%`). Controlled real-size rectangles covered `6.25–400 cm²` (maximum model error `0.018%` Redshift/Arnold, `0.150%` V-Ray/Arnold, `0.247%` Redshift/V-Ray); a derived lookDev test with three `50×50 cm` lights (`A = 2500 cm²`) gave `0.200%` full-frame spread. These are direct-only, neutral-diffuse calibration conditions.
- **The scene uses a hybrid of the two families.** Arnold source lights are `normalize=True`; Redshift targets explicitly use the `normalize=True` variant; V-Ray targets use `units=0` and therefore need the area factor. The actual conversion succeeded 3/3 with no `WARN`/`ERROR`.

| Lamp | Source color / Arnold exposure (`intensity=1`, `normalize=True`) | Area `A` (cm²) | Redshift target `normalize=True` exposure | V-Ray target `intensityMult` |
|---|---|---:|---:|---:|
| Key | `(1.00, 0.86, 0.72)` / `7.80` | `3.6×3.6 = 12.96` | `7.79986525` | `4.2916021347` |
| Fill | `(0.74, 0.86, 1.00)` / `5.35` | `4.2×4.2 = 17.64` | `5.34986496` | `0.5770351887` |
| Rim | `(0.78, 0.88, 1.00)` / `8.50` | `1.8×1.8 = 3.24` | `8.49986458` | `27.8869094849` |

- Redshift exposure is lower by about `0.000135 EV` (`≈ -0.0094%` effective intensity) solely from `k_AR_norm`; V-Ray `intensityMult` matches `2^exposure / (k_AV × A)` within `3×10^-8`, with `uSize = vSize = 1` and the source transform scale preserved. Calibration differences are at the `10^-4` scale or smaller and cannot explain the rendered percent-level residuals.
- **Model limitation.** The model predicts equal direct-only brightness under its calibrated material/geometry enclosure. It does not predict equal final images once GI, multi-light shadow occlusion, curved geometry and different renderer transport implementations enter; the rest of this report measures those departures.

## 3. Three-light A–F matrix, GI mismatch and reproduction

Conditions: `A/B/C` = Key/Fill/Rim only with GI off; `D` = all three with GI off; `E` = all three with 1 diffuse GI bounce; `F` = all three with 4 diffuse bounces. All 18 main renders are 960×540, 32-bit float linear EXR, no denoising or tone mapping, neutral Lambert (`color=0.5`, `diffuse=1.0`). Values are full-frame `mean Y`; parenthesized percentages are relative to Arnold at the same condition.

| Condition | GI / diffuse bounces | Arnold | Redshift (vs Arnold) | V-Ray (vs Arnold) |
|---|---|---:|---:|---:|
| A (Key only) | off / 0 | 0.148814 | 0.148788 (-0.0176%) | 0.1486405 (-0.1167%) |
| B (Fill only) | off / 0 | 0.028394 | 0.028390 (-0.0131%) | 0.0283271 (-0.2350%) |
| C (Rim only) | off / 0 | 0.120760 | 0.120736 (-0.0199%) | 0.1211122 (+0.2913%) |
| D (all three) | off / 0 | 0.297969 | 0.297916 (-0.0177%) | 0.2970327 (-0.3141%) |
| E (all three) | on / 1 | 0.363161 | 0.363115 (-0.0126%) | 0.360281 (-0.7930%) |
| F (all three) | on / 4 | 0.376431 | 0.376387 (-0.0119%) | 0.374128 (-0.6120%) |

![Direct-only A/B/C and D with GI off](images/direct_lighting.png)

*Figure 1. GI-off direct-light single lights A/B/C and combined D. Visual only; see the table and curated JSON for values.*

**Within-engine GI gains** (denominators stated in the header):

| Engine | `E - D` relative to `D` | `F - E` relative to `E` | `F - D` relative to `D` |
|---|---:|---:|---:|
| Arnold | +21.879% | +3.654% | +26.333% |
| Redshift | +21.885% | +3.655% | +26.340% |
| V-Ray | +21.293% | +3.843% | +25.955% |

- Bounce semantics were checked independently on a 160×90 probe: `1 vs 0` gains were `+21.959% / +21.905% / +21.302%`, `2 vs 1` were `+2.683% / +2.718% / +2.908%`, and `4 vs 2` were `+0.891% / +0.909% / +0.907%` (Arnold / Redshift / V-Ray). For Redshift and V-Ray, bounce value `1` is already the first indirect bounce; GI off requires `GIEnabled=False` (Redshift) or `giOn=False` (V-Ray).
- V-Ray default BF + Light Cache at `dmc_depth=3` gained `+26.021%` over GI off versus `+25.961%` for 4-bounce BF/BF, a frame `mean Y` difference of `+0.047%` (`0.374412` vs `0.374236`). It is an approximation near the 4-bounce plateau, not an equivalent reproduction of 4-bounce BF/BF.

**Original Lambert QA differences and reproduction** (proxy uses 4-bounce `F`; V-Ray `F` approximates its default near-4-bounce configuration):

| Quantity | Original QA | Proxy in `qa_gi` | Difference |
|---|---:|---:|---:|
| Arnold Lambert reference | 0.363185 | `arnold_E` 0.363161 | -0.0067% |
| Redshift Lambert | 0.376392 | `redshift_F` 0.376387 | -0.0014% |
| V-Ray Lambert | 0.374316 | `vray_F` 0.374128 | -0.0502% |
| Redshift vs Arnold | +3.6363% | `(RS_F - Arnold_E) / Arnold_E = +3.6418%` | +0.0055 pp |
| V-Ray vs Arnold | +3.0646% | `(Vray_F - Arnold_E) / Arnold_E = +3.0198%` | -0.0448 pp |

- The original Redshift Lambert `+3.64%` is reproduced at the frame-mean level by comparing 4-bounce Redshift with 1-bounce Arnold; matched-bounce Redshift differs from Arnold by `-0.0126%` (`E`) and `-0.0119%` (`F`). This supports bounce-budget mismatch as the explanation in this scene.
- V-Ray's original `+3.06%` is mostly the near-4-bounce versus 1-bounce mismatch, but a matched-bounce residual remains: `-0.7930%` at `E` and `-0.6120%` at `F`. Those V-Ray GI-on renders kept default `invisible=False`. Because GI-on 1/4-bounce conditions were not re-run with occlusion-free settings, `-0.6120%` cannot be split by subtracting the GI-off `-0.3141%` across conditions or denominators, and the GI-off occlusion diagnosis is not assumed to carry over unchanged.
- **PBR is separate.** The original-material Redshift render was `+6.91%` (Arnold `0.145283`, Redshift `0.155324`); its cause was not isolated. The V-Ray original-material run converted materials to `VRayMtl` and is not an equality comparison. Do not extrapolate the Lambert GI or occlusion findings to PBR.

![Diffuse GI bounce comparison D/E/F](images/gi_bounce_comparison.png)

*Figure 2. Conditions D (GI off), E (1 diffuse bounce) and F (4 diffuse bounces). Visual only.*

### 3.1 Full-frame versus local and regional statistics

Regional masks are defined once from Arnold direct-only A/B/C/D and applied unchanged to all 18 images. `F - D` GI gains below are relative to `D`; cross-engine differences at `F` are relative to Arnold `F`.

| Direct-light dominant region | Pixel share | Arnold D `mean Y` | `F - D` gain (Arnold / Redshift / V-Ray) | V-Ray `F` vs Arnold | Redshift `F` vs Arnold |
|---|---:|---:|---|---:|---:|
| Key (Key ≥ 60%) | 50.50% | 0.22846 | +37.816% / +37.830% / +37.691% | -0.984% | -0.013% |
| Fill (Fill ≥ 50%) | 6.70% | 0.09262 | +132.985% / +133.154% / +133.509% | -1.918% | -0.010% |
| Rim (Rim ≥ 50%) | 20.24% | 0.59399 | +8.678% / +8.673% / +8.244% | -0.384% | -0.011% |
| Mixed | 22.57% | 0.24894 | +28.758% / +28.771% / +28.347% | +0.055% | -0.012% |

- By direct-light brightness quintile of Arnold `D`, `F - D` gains in darkest Q1 were `+116.288% / +116.398% / +123.236%`, versus `+4.938% / +4.929% / +4.602%` in brightest Q5. V-Ray versus Arnold was `-6.976%` at `D` and `-3.988%` at `F` in Q1, but `+0.273%` (`D`) and `-0.048%` (`F`) in Q5.
- Redshift `F` stays within `-0.013%` to `-0.010%` in the four regions, and `-0.041%` to `+0.013%` across Q1–Q5. In a 5×5 screen grid every Redshift cell is within `-0.03%` to `+0.02%`; 21/25 V-Ray cells are within `±1.0%`, with the worst lower-right dark cell at `-11.35%`.
- Thus full-frame agreement does not imply local equivalence. Redshift's matched-bounce agreement is also spatial/regional; V-Ray's whole-frame residual is concentrated in dark Key/Fill areas, and the GI gain is largest where direct light is weak (Fill-dominant and darkest quintiles).

![GI contribution heatmap, absolute F minus D increment](images/gi_contribution_heatmap.png)

*Figure 3. Absolute `F - D` GI increment `ΔY = Y_F - Y_D` on a shared visual scale (values beyond the display range are clipped). Visual only.*

![Cross-engine signed difference heatmaps at matched D/E/F](images/lighting_error_heatmap.png)

*Figure 4. Signed `ΔY = Y_engine - Y_Arnold` heatmaps for Redshift and V-Ray at matched D/E/F on a shared visual scale. Blue is darker, red is brighter; visual only.*

## 4. V-Ray Rim occlusion: evidence, side effects and remaining residual

At 960×540, GI off, baseline `D = 0.2970327` versus `A + B + C = 0.2980798`: mean `r = -1.0471×10^-3`, `vs sum% = -0.3513%` (`vs D% = -0.3525%`), mean absolute residual `1.047×10^-3`, maximum absolute residual `0.05491`. 82,466 pixels (`15.91%`) lie more than `10^-4` below the sum and all are negative; `84.09%` satisfy `|r| ≤ 10^-4`. The residual is spatially localized in the upper-right background (negative-residual bbox `x=193..959`, `y=253..539`); the upper-right 10% block has `D = 0.054312` versus sum `0.091199` (`-40.45%`). At pixel `(959, 536)`, `A = 0.069899`, `B = 0.016606`, `C = 0`, sum `= 0.086505`, baseline `D = 0.034231` (39.6% of the sum).

- **Established controls.** `VRayLightRectShape.invisible` defaults to `False`. At 960×540, setting only `Rim.invisible = True`, or all active lights `invisible = True`, gives measured `D ≈ A + B + C` (both read `0.2980798` at reported precision): `vs sum% = -0.0000%` (mean signed about `-1.59×10^-8`, mean absolute about `4.68×10^-8`). `99.998%` of pixels satisfy `|r| ≤ 10^-4`, with only 8 contour-edge pixels at `|r| > 10^-4` (max `0.00701`). Inside the dark 20%, the mean residual is approximately zero at reported precision (`+1.0×10^-10`; `vs sum% ≈ +1.2×10^-7%`), with maximum absolute residual about `4.2×10^-8`, not exactly zero. The difference versus Arnold changes from `-0.3141%` to `+0.0373%`, exactly the net offset of `A + B + C` versus Arnold `D`. A/B images are unchanged; C differs in only 3 pixels by `≤ 5.1×10^-4`, so emission itself is not switched off.
- **320×180 screening (reported separately from 960).** Only `Rim.invisible = True`, all lights `invisible = True`, or all shadows off removes the residual; `Key`, `Fill`, or `Key+Fill` invisible alone changes nothing (residual remains `-0.35196%`). All shadows off gives `D mean = 0.371062` and zero residual (`vs sum% ≈ -0.00001%`), showing the source is multi-light shadow-ray occlusion, not direct-light summation or BRDF. At 320, C has 2 camera-visible light-rectangle pixels at the top edge (mean about `0.190`); baseline A/B/C gives a small `-0.00157%` apparent residual, while using a C control rendered with the same `invisible` setting gives `+2.6×10^-10`; 320 and 960 evidence are not pooled.
- **Ruled-out alternatives at 960 unless noted.** `cutoffThreshold=0`; `fixedSubdivs=16` (320 `fixedSubdivs=14`); native pure-diffuse `VRayMtl`; probability-light and consistent-lighting-element switches; cutoff, clamp, default/hidden-light flags, GI interpolation (GI off, `GI rays: 0`); `useMIS`, `occludeLights`, `primaryVisibility`, `castsShadows` and related flags. `shadowBias=0` (320×180 screening) shifts the mean but leaves the residual (`-0.3510%`). Disabling the light tree with the undocumented V-Ray core environment variable `VRAY_DIRECT_EVAL_LIGHT_TREE=0` removes the light-tree log but leaves the residual at `-0.3540%` (mean absolute `2.065×10^-3`, negative pixels `52.05%`); it is an isolated diagnostic only, not a Maya-exposed supported attribute or a product dependency.
- **Side effect of `invisible=True`.** It also hides the light rectangle from camera visibility: at 320, 2 top-edge pixels in C; at 960, 3 pixels with maximum change `5.1×10^-4`. `primaryVisibility=False` neither changes baseline D nor removes the occlusion. Therefore `invisible=True` is a diagnostic control on copies, not a delivered production fix; camera-visible emitter semantics must be evaluated separately.
- **Decomposition (denominator Arnold `D`).** Total `V-Ray D - Arnold D = -0.3141%` consists of `V-Ray D - V-Ray (A+B+C) = -0.3514%` and `V-Ray (A+B+C) - Arnold D = +0.0373%`. The `-0.3514%` here is relative to Arnold `D`, distinct from the `-0.3513%` `vs sum%` value above.
- **Residual after occlusion removal.** Darkest 20% (103,680 px, Arnold `D` threshold `Y ≤ 0.114455`) still differs from Arnold by `-1.2091%`; darkest 10% (51,840 px, `Y ≤ 0.094005`) by `-2.0709%`. Single lights in the darkest 20% are A `-0.901%`, B `-0.657%`, C `-12.017%` (C region mean only `0.00296`, absolute difference about `0.00036`). These single-light differences persist under `invisible=True`, pure `VRayMtl`, `cutoff=0` and higher sampling. Whole-frame signed mean changes to `+0.0373%`, but per-pixel mean absolute difference (`0.002347`) and RMSE (`0.004901`) versus Arnold remain, so global bias is corrected without pixel-level equivalence.

The interpretation most consistent with the controls and spatial distribution is that a default-visible V-Ray rectangular light participates in other lights' shadow-ray intersection, while `invisible=True` removes that intersection but preserves emission. That internal explanation is an inference from rendered controls; V-Ray source code was not inspected. The remaining single-light/shadow/implementation differences are not fully decomposed.

![V-Ray occlusion photos and residual heatmaps](images/vray_occlusion.png)

*Figure 5. Top: Arnold D, V-Ray baseline (`invisible=False`), and the all-lights `invisible=True` control. Bottom: residual heatmaps `r = D - (A+B+C)` on a shared visual scale; blue negative, white zero, red positive. Visual only.*

## 5. Conditions for additivity

The theoretical additivity formula is `D = A + B + C`; in these tests it holds only when single-light and combined-light renders share the same optical and sampling conditions:

1. **Same renderer settings and light isolation.** Only the target renderer's intended lights may be active; inactive lights must be hidden and/or disconnected from the active light set; sampling, GI state, clamping and linear output must match.
2. **Same light-geometry visibility rules.** In V-Ray, single-light scenes hide the other light rectangles, removing inter-light shadow-ray occlusion. Thus baseline scene `D - (A+B+C)` is not a fixed renderer bias or converter error. Arnold `D - (A+B+C)` is pixel-exact additive (signed `+2.5×10^-8%`, mean absolute `4.1×10^-8`); Redshift is zero-mean sampling noise (signed `+0.00039%`, mean absolute `3.35×10^-4`, about `0.11%` of the sum).
3. **Same linear GI transport.** Bounce budgets must match before comparing engines: 0/1/4 diffuse bounces differ by tens of percent, and V-Ray default BF + Light Cache depth 3 is not equivalent to BF/BF depth 4. Additivity of direct-light images says nothing about cross-engine GI equality.
4. **No nonlinear post or saturation.** No denoising, tone mapping, color transforms or highlight clipping in the measured EXRs; Redshift data also stay below its roughly `21.1` output ceiling.
5. **Supporting plane control.** On the independent synthetic plane, three real-converted lights give combined-minus-sum residuals of `+1.095×10^-9%` (Arnold) and `+2.543×10^-8%` (V-Ray), with `0%` pixels `|Δ| > 10^-4`. The plane's overall V-Ray-minus-Arnold `-0.0689%` is the weighted combination of single-light `+0.2676% / +0.0600% / -0.3277%`, not non-additivity. Conversely, the scene's `-0.3513%` should not be generalized to all three-light scenes.

## 6. Geometric sensitivity and high sampling

`qa_vray_geometry` used an independent synthetic scene: a 40×40 cm neutral Lambert plane (`color=0.5`, `diffuse=1.0`), orthographic camera, 256×256, GI off, 32-bit float linear EXR, no denoising or tone mapping. Each condition re-paired an adjusted Arnold rectangular light with V-Ray through the real `LightConverter` (`intensityMult` formula agreement `≤ 2.70×10^-8`). V-Ray targets were set `invisible=True` only to prevent large `6×6`/`8×8 cm` lights entering the camera image from becoming camera-visible geometry and producing a black frame; intensity, color, area and matrix were unchanged and the base geometry gave `+0.2871%` both before and after the override. Relative difference is `(V - A) / A`; base `mean Y` is Arnold `0.07337216`, V-Ray `0.07358281`.

| Axis | Conditions | V-Ray minus Arnold | Reading |
|---|---|---|---|
| Distance (`2×2 cm`, `0°`) | `d = 4 / 6 / 8 / 12 / 16 cm` | `+0.5811% / +0.4064% / +0.2871% / +0.1430% / +0.0645%` | Positive throughout, decreasing toward far field; log–log slopes Arnold `-1.81437`, V-Ray `-1.81811` (difference `-0.00374`); not sufficient alone to flip sign |
| Light size (`d = 8 cm`, `0°`) | side `0.5 / 1 / 2 / 4 / 8 cm` (area `0.25→64 cm²`) | `+0.2952% / +0.3102% / +0.2871% / +0.2010% / +0.0465%` | Positive throughout; `intensityMult × A = 7.98620` constant; area log slopes `-0.13806` vs `-0.13850` (difference `-0.000437`); normalization is fundamentally correct |
| Incidence angle (`d = 8 cm`, `2×2 cm` light, rotate receiver) | `0 / 15 / 30 / 45 / 60 / 75°` | `+0.2871% / +0.2548% / +0.1586% / -0.0114% / -0.2892% / -0.8836%` | **Only sign-changing axis**, zero crossing around `43–45°`; normalized V/A angular response ratio `1.00000→0.98824`, `ln` slope `+0.00863`; spans about `1.17 pp` |

- **Controls.** White, Key warm `(1,0.86,0.72)` and Rim cool `(0.78,0.88,1.0)` lights give bit-identical R/G/B relative differences (spread `≤ 1.1×10^-5 pp`), ruling out channel/gamma bias. A native pure-diffuse pair (Arnold `aiStandardSurface`, V-Ray `VRayMtl`) reproduces Lambert at base, `dist_4`, `size_8`, `angle_75` with `0.000000 pp` difference, so this is not a `lambert1` translation artifact. On a 3 cm wide field (`plane_wide`), adding a touching `0.5 cm`-radius Lambert sphere moves the frame difference from `+0.2668%` to `+0.2822%` (`+0.015 pp`) and raises RMSE from `2.03×10^-4` to `4.10×10^-4`: local spatial residuals grow, but the global sign does not flip.
- **High-sampling control.** Arnold `AA6/light8` and V-Ray `fixedSubdivs=10` versus `AA8/light16` and `fixedSubdivs=14`: base `+0.28711% → +0.28684%`; distance 4 `+0.581108% → +0.581086%`; size 8 `+0.046522% → +0.046101%`; angle 75 `-0.883584% → -0.889899%`; native-material angle 75 identical. Changes are `≤ 0.0063 pp` and direction/magnitude persist, so the residual is not an undersampling artifact.
- **Relation to the scene.** Binning `qa_gi` single lights by Arnold direct-light brightness, Key/Fill are `-1.125% / -1.288%` in darkest Q1 and `+0.045% / +0.052%` in brightest Q5; Rim is `+0.757% / +0.230%` in Q4/Q5 and `-0.490%` in Q1 (`42.94%` pixels have Arnold zero). This agrees in direction with "slightly brighter near normal/bright regions, darker at grazing/dim regions", but real surfaces add curvature normals, shadow boundaries, occlusion, pixel weighting and sampling. The angle trend is a candidate geometry mechanism, not a unique attribution of each lamp's `0.12–0.29%` frame-mean difference to a specific angle, distance or size, and no pixel-level or `0.1%`-level equivalence is claimed (high-sampling grazing/near-field residuals remain about `0.89%`).

![V-Ray geometry response across distance, size and incidence angle](images/vray_geometry_response.png)

*Figure 6. V-Ray minus Arnold relative response across the distance, light-size and incidence-angle sweeps. Visual only; CSR/JSON tables are authoritative.*

## 7. Applicability boundaries and causal caution

- **Versions and scene:** Maya 2024; MtoA 5.5.6.2 / Arnold 7.4.5.2; Redshift 2027.1.0 (`redshift-core 2026.12`, GPU RTX 5080); V-Ray for Maya 7.40.02 (core 7.40.01, CPU 24 threads). `light_conversion_reference.ma` copies use frame 1, `CAM_render` (50 mm, `filmFit=1`), 960×540 (and 320×180 screening), ACEScg working space, no textures, environment lights or HDRI. Lambert copies use `lambert1` (`color=0.5`, `diffuse=1.0`) directly; PBR and material-converted versions are outside the Lambert conclusions.
- **Calibration model coverage:** rectangular white lights, neutral pure-diffuse receiver, direct lighting only; primary mode Arnold `normalize=True` / Redshift default `normalize=False, unitsType=0` / V-Ray `units=0`; secondary variant Redshift `normalize=True`; controlled areas `6.25–400 cm²` and a derived three-light `50×50 cm` test. Not covered: Arnold `normalize=False`, Redshift `unitsType=1..4`, V-Ray `units=1..4`, non-rectangular lights (Disc/Sphere/Cylinder/Mesh), IES/spot/point, textured or color-temperature emission, domes/environment light, GI, glossy/reflective/refractive/SSS materials, extreme size/distance/view combos, or systematic `>400 cm²` single-light scans. Redshift output above roughly `21.1` is clipped and outside the valid linear range.
- **V-Ray occlusion evidence:** GI off only, static three lights, Lambert and pure-diffuse `VRayMtl`, 960×540 and 320×180, CPU, one camera, one frame. GI-on 1/4-bounce runs were not re-tested with occlusion controlled. `invisible=True` is diagnostic only; `VRAY_DIRECT_EVAL_LIGHT_TREE` is undocumented and unsupported for product use. Remaining single-light and shadow-implementation residuals are not fully decomposed.
- **Geometry experiment:** 5–6 single-variable points per axis, one orthographic synthetic plane, no continuous response curves or 2D interaction grid; incidence angle was varied by rotating the receiver while keeping the light direction fixed. High sampling leaves `<0.01 pp` possible shifts but no multi-seed variance study; direction and magnitude are supported, not exact per-light decomposition.
- **Unresolved PBR difference:** Redshift `+6.91%` on original PBR materials remains un-attributed; V-Ray original materials were converted to `VRayMtl`. Neither should inherit the Lambert GI/occlusion/geometry conclusions.
- **Repository boundary:** these findings validate/limit a calibration model; they do not modify calibration constants. This documentation package has no runtime dependency on `lightConvert`; it references curated data and figures, not source scenes or rendered EXR files.

## 8. Reproduction steps

1. **Prepare and isolate the environment.** Use the locked Maya/renderer versions above with working licenses in an isolated profile (not a user's live Maya session). Open scene copies with `executeScriptNodes=False`; keep original scene, reference images and upstream QA outputs read-only. From the `light-intensity-lab` root, optionally check the offline model without Maya:
   `python -m unittest discover -s tests` and `python -m light_lab constants`.
2. **Run the upstream evidence pipelines.** In the sibling `lightConvert` repository, use the entry scripts recorded in each QA report, plus the `qa_rs` and `qa_vray` entry steps for the original QA and PBR references. Build only derived copies under each QA directory; do not edit product code or calibration.
3. **Reproduce modes and baseline mismatch.** For A–F, render 18 frames at 960×540 in 32-bit float linear EXR with no denoise, tone map or post. Use Arnold `GIDiffuseDepth=0/1/4`, Redshift `GIEnabled=False` (off) or `numGIBounces=1/4`, and V-Ray `giOn=False` or `primaryEngine=secondaryEngine=2` (BF/BF) with `dmc_depth=1/4`; fixed profiles are Arnold `AA6/light8/GI diffuse samples 4`, Redshift unified `128–512` with BF `1024` rays, V-Ray `fixedSubdivs=10`. Run the `160×90` bounce probe and the default BF + Light Cache depth 3 probe separately, and compute the original-difference proxies `RS_F vs Arnold_E` and `Vray_F vs Arnold_E`.
4. **Run the Rim-occlusion controls.** In GI-off scene copies, render A–D baselines and variants: only `Rim.invisible=True`, all lights `invisible=True`, only `Key`/`Fill`/`Key+Fill` invisible, all shadows off, `cutoffThreshold=0`, `fixedSubdivs=16` (960) / `14` (320), and native pure-diffuse `VRayMtl`. Screen at 320×180 (`fixedSubdivs=6`) and confirm at 960×540 (`fixedSubdivs=10`), reporting the two resolutions separately. Record camera-visible light-rectangle pixels before using any `invisible=True` control in analysis; never treat it as a production fix.
5. **Run the synthetic geometry matrix.** Build the 40×40 cm Lambert plane and orthogonal camera (256×256), re-run the real `LightConverter` for every paired source condition, and verify `intensityMult` against the area-aware formula. Render 27 conditions × 2 engines = 54 main EXRs, plus 8 high-sampling extreme frames (Arnold `AA8/light16`, V-Ray `fixedSubdivs=14`). Keep V-Ray target `invisible=True` for camera visibility only, and verify the base result is unchanged by that control.
6. **Compute metrics on raw linear EXRs.** Apply `Y = 0.2126R + 0.7152G + 0.0722B` to unclipped linear RGB; compute full-frame means (518,400 px at 960×540; 65,536 px at 256×256), Arnold-fixed region masks (Key/Fill/Rim/Mixed, Q1–Q5, 5×5 grid, dark 10%/20%), and residuals with the denominators defined in Section 1. Verify finite, non-negative pixels and linear/no-denoise/no-tone-map metadata; never use display PNGs or clipped previews for numerical claims.
7. **Reconcile and curate.** Check conversion readback, light isolation, script-node cleanup, source/reference hashes, and separate 320/960 results. Produce the curated [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) and the six figures under `images/` as separate derived artifacts, then cross-check that every reported percentage states its numerator/denominator and condition. Raw QA renders/scenes remain external evidence; regenerated outputs stay ignored and are not required at runtime.

## 9. Data, figures and evidence links

- Curated numeric summary: [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json).
- Six figures (relative under `images/`, produced separately as visual aids): [`direct_lighting.png`](images/direct_lighting.png), [`gi_bounce_comparison.png`](images/gi_bounce_comparison.png), [`gi_contribution_heatmap.png`](images/gi_contribution_heatmap.png), [`lighting_error_heatmap.png`](images/lighting_error_heatmap.png), [`vray_occlusion.png`](images/vray_occlusion.png) and [`vray_geometry_response.png`](images/vray_geometry_response.png).
- Upstream reporting and reproducible evidence entry points live in the external `lightConvert` project: the render-validation report and the QA directories `qa_gi`, `qa_vray_precision`, `qa_vray_geometry`, `qa_rs` and `qa_vray` (working records are in Chinese).
