# Key findings: Arnold / Redshift / V-Ray area-light intensity mapping

[中文](FINDINGS_zh.md)

This document summarises the core conclusions of the standalone experiment repository. The main measurements come from custom synthetic single-area-light scenes rendered headlessly in Maya 2024; §9 adds the follow-up real-scene multi-light validation on read-only copies of `light_conversion_reference.ma` (synchronised from the render-validation study of the external `lightConvert` project), without changing calibration constants or code. Product repositories and supplied lookDev scenes were not modified. Method details are in [METHOD.md](METHOD.md), native attributes in [NATIVE_ATTRIBUTES.md](NATIVE_ATTRIBUTES.md), the render workflow in [RENDERING.md](RENDERING.md), data fields in [DATA.md](DATA.md); the real-scene validation report ([English](real-scene-validation/README.md) / [中文](real-scene-validation/README_zh.md)) and curated data [`../data/real_scene_validation.json`](../data/real_scene_validation.json) contain full tables, controls and raw-record indexes.

## 1. Summary of conclusions

The three renderers' effective light intensities are defined as:

```text
Arnold:    J_A = intensity_A × 2^exposure_A        (aiAreaLight, normalize=True default)
Redshift:  J_R = intensity_R × 2^exposure_R        (RedshiftPhysicalLight, normalize=False fresh default)
V-Ray:     J_V = intensity_V                        (VRayLightRectShape.intensityMult, no exposure, units=0)
```

With a 1×1 cm white rectangular area light and identical geometry/camera/pure-diffuse receiver, the primary conclusion (**Redshift kept at fresh default `normalize=False`**) is:

```text
J_A = 4.000374317 × J_R = 4.006909711 × J_V
```

For any rectangular light, let `area_cm2 = width_cm × height_cm` (Maya cm², relative to the 1×1 cm reference light, default `1.0`); the area-aware primary formula is:

```text
S = J_A = 4.000374317 × area_cm2 × J_R = 4.006909711 × area_cm2 × J_V
```

(`area_cm2` applies to Redshift default `normalize=False` and V-Ray `units=0`; Arnold `normalize=True` and Redshift `normalize=True` are area-normalized and do not use this term.)

Measured constants (from `data/mapping.json`):

### Primary conclusion (Redshift `normalize=False`, fresh default)

| Constant | Value | Meaning |
|---|---:|---|
| `arnold_per_redshift` | `4.000374316520818` | 1 Redshift default effective-intensity unit = 4.000374317 Arnold effective-intensity units |
| `arnold_per_vray` | `4.0069097111599605` | 1 V-Ray `intensityMult` unit = 4.006909711 Arnold effective-intensity units |
| `redshift_per_vray` | `1.0016336957799554` | 1 V-Ray `intensityMult` unit = 1.001633696 Redshift default effective-intensity units |
| `redshift_per_arnold` | `0.2499766074065074` | 1 Arnold effective-intensity unit = 0.249976607 Redshift default effective-intensity units |
| `vray_per_arnold` | `0.24956888776775307` | 1 Arnold effective-intensity unit = 0.249568888 V-Ray `intensityMult` |
| `vray_per_redshift` | `0.998368968828786` | 1 Redshift default effective-intensity unit = 0.998368969 V-Ray `intensityMult` |

### Secondary variant (Redshift explicit `normalize=True`)

| Constant | Value | Meaning |
|---|---:|---|
| `arnold_per_redshift_normalized` | `1.000093578058513` | 1 Redshift `normalize=True` effective-intensity unit = 1.000093578 Arnold effective-intensity units |
| `redshift_normalized_per_arnold` | `0.9999064306975208` | 1 Arnold effective-intensity unit = 0.999906431 Redshift `normalize=True` units |
| `redshift_normalized_per_vray` | `4.00653478741319` | 1 V-Ray `intensityMult` unit = 4.006534787 Redshift `normalize=True` units |
| `vray_per_redshift_normalized` | `0.2495922419397356` | 1 Redshift `normalize=True` unit = 0.249592242 V-Ray `intensityMult` |

**Core conclusions:**

- **Redshift default (`normalize=False`) and V-Ray `units=0` are almost 1:1**: `1` V-Ray `intensityMult` ≈ `1.00163` Redshift default effective-intensity units; both are about `4×` relative to Arnold (Redshift 4.0004, V-Ray 4.0069, difference 0.16%).
- **Arnold default `normalize=True` effective-intensity unit is about 1/4 of those**: 1 Arnold effective unit ≈ `0.25` V-Ray `intensityMult` ≈ `0.24998` Redshift default effective units.
- **This explains the practical behaviour**: with a 1×1 reference light, Redshift default `intensity=1, exposure=1` gives equivalent Arnold brightness `J_A ≈ 8.00075`, whereas Arnold `intensity=1, exposure=1` gives only `J_A = 2`, so Redshift default is about **4× brighter**; more importantly, Redshift default and V-Ray brightness grow roughly with light area while Arnold `normalize=True` stays approximately area-invariant, so enlarging lights in real scenes (e.g. lookDev's 50×/100× scaling) sharply widens the gap: Redshift `1,1` is very bright while Arnold `1,1` is nearly dark.
- **Only when Redshift is explicitly set to `normalize=True`** does it match Arnold almost 1:1 (`1.00009`), but that is a non-default mode and old conclusions must not be applied to fresh Redshift lights; it is listed separately in the secondary table and `variants.redshift_normalize_true`.
- For **V-Ray ↔ Redshift default** conversion, use approximately 1:1 (0.16% difference; area terms cancel); for **Arnold ↔ V-Ray / Redshift default**, besides the 1×1 constants, multiply/divide by light area `area_cm2` (see area validation in §7/§8).

## 2. Conventions and boundaries

- **Brightness convention**: untone-mapped 32-bit float linear EXR, full-frame mean scene-linear luminance `Y = mean(0.2126R + 0.7152G + 0.0722B)`; RGB channels are measured equal under white light and gray surface.
- **Test scenes**: `lab` scene is a 1×1 unit white rectangular area light + 4×4 pure-diffuse plane (linear albedo 0.5) + orthographic camera; `real_cm` scene is a 10×10 cm pure-diffuse card + orthographic camera (width 10 cm, distance 35 cm) + area light about 34.4 cm away (sizes 2.5–20 cm, aspects 1:1/4:1/1:4). Both have black environment, direct light only, no denoise/clamp/auto exposure, ACEScg, raw 32-bit float linear EXR, `256×256`, changing only light intensity/size parameters per frame.
- **Normalization baseline**: Arnold `normalize=True` (fresh default); Redshift primary keeps `normalize=False` (fresh default), `unitsType=0` (Image); secondary variant uses a separate run with explicit `normalize=True`; V-Ray `units=0` (Default/image), `shapeType=0` (Rectangle), `uSize=vSize=1`.
- **Measured range (primary)**: Arnold `J_A ∈ [8, 2048]`, Redshift default `J_R ∈ [2.5, 640]`, V-Ray `J_V ∈ [2.5, 320]` (each covering 8 doubling steps); Redshift upper limit restricted by ~`21.1` output saturation (see §11). Secondary Redshift `normalize=True`: `J_R ∈ [2.5, 640]` (max luminance 2.31). Validation `S ∈ {12, 48, 192, 768}`. Real-size validation: rectangular areas `6.25 … 400 cm²`, aspects `1:1 / 4:1 / 1:4`; lookDev derived scene: three `50×50 cm` (`2500 cm²`) area lights.
- **Key difference**: Redshift `normalize=False` and `normalize=True` have different semantics (former radiance-like, area-sensitive; latter power-normalized, approximately area-invariant) and must be calibrated separately.

## 3. Brightness-parameter semantics of the three renderers

| Renderer | Node type | Intensity attribute (measured default) | Exposure attribute (default) | Effective-intensity formula in experiments |
|---|---|---|---|---|
| Arnold | `aiAreaLight` | `intensity` = `1.0` | `exposure` = `0.0` (`aiExposure` value alias; EV stops) | `J_A = intensity × 2^exposure` |
| Redshift | `RedshiftPhysicalLight` | `intensity` = `100.0` | `exposure` = `0.0` (EV stops) | `J_R = intensity × 2^exposure` (primary: `normalize=False, unitsType=0`; variant: `normalize=True`) |
| V-Ray | `VRayLightRectShape` | `intensityMult` = `30.0` (Maya alias `intensity`, UI Intensity) | **No exposure attribute** | `J_V = intensityMult` (`units=0`) |

Key points:

- Arnold `exposure`/`aiExposure` and `normalize`/`aiNormalize` are recorded as `attributeAlias` in saved `.ma` scenes; experiments read back both and values match per frame. V-Ray `intensity` is an attribute alias of `intensityMult` (`attributeAlias {"intensityMult","intensity"}`), and conversion plugins should write `intensityMult`.
- Arnold and Redshift `exposure` is not an independent brightness term; it only scales `intensity` through `2^exposure`; the two parameters have only 1 brightness degree of freedom. V-Ray has only one scalar `intensityMult`.
- Full defaults/enums are in [NATIVE_ATTRIBUTES.md](NATIVE_ATTRIBUTES.md) and `data/native_defaults.json`.

## 4. Calibration results

### 4.1 Primary calibration (26 grid frames, Redshift `normalize=False`)

- Arnold: `intensity {32,128,512} × exposure {-2,0,+2}` (9 frames)
- Redshift default: `intensity {10,40,160} × exposure {-2,0,+2}` (9 frames, `J_R 2.5 … 640`, avoiding ~21.1 saturation)
- V-Ray: `intensityMult {2.5,5,10,20,40,80,160,320}` (8 frames)

| Renderer | Frames | Free power-law intensity exponent `a` (SE) | Exposure coefficient `b` (SE) | Equivalent exposure base `exp(b)` | Through-origin `g_r` (`Y = g_r J_r`) | Free-fit max relative residual | Through-origin max relative residual |
|---|---:|---|---|---|---:|---:|---:|
| Arnold | 9 | `0.999997728` (`3.51e-6`) | `0.693144286` (`2.43e-6`) | `1.99999421` | `0.003612305813` | `0.00132%` | `0.00322%` |
| Redshift default | 9 | `0.999989245` (`1.03e-5`) | `0.693142110` (`7.13e-6`) | `1.99998986` | `0.014450575398` | `0.00595%` | `0.00662%` |
| V-Ray | 8 | `0.999968297` (`1.50e-5`) | — (no exposure) | — | `0.014474183242` | `0.01102%` | `0.02338%` |

- Expected `a = 1`, `b = ln 2 = 0.693147181`; all agree with expectation at standard-error scale; free-fit max relative residual ≤ 0.011%, through-origin one-parameter model max relative residual ≤ 0.0234%.
- Cross-renderer constants: `k_AR = g_R/g_A = 4.000374317`, `k_AV = g_V/g_A = 4.006909711`, `redshift_per_vray = g_V/g_R = 1.001633696`; closure `k_AR × redshift_per_vray = k_AV` (relative error < 1e-15). See `data/calibration_fit.json`.

### 4.2 Secondary variant (Redshift `normalize=True`, 9 grid frames)

The secondary run uses the same grid `intensity {10,40,160} × exposure {-2,0,+2}` (`J_R 2.5 … 640`, max luminance 2.31), rendered one process per frame. See `data/redshift_normalize_true.json` and `data/mapping.json`.

| Renderer | Frames | Intensity exponent `a` (SE) | Exposure coefficient `b` (SE) | Exposure base `exp(b)` | `g_r` | Free max relative residual | Through-origin max relative residual |
|---|---:|---|---|---|---:|---:|---:|
| Redshift `normalize=True` | 9 | `0.999984438` (`1.22e-5`) | `0.693138776` (`8.48e-6`) | `1.99998319` | `0.003612643846` | `0.00706%` | `0.01062%` |

- `arnold_per_redshift_normalized = g_R_norm/g_A = 1.000093578`; `redshift_normalized_per_vray = g_V/g_R_norm = 4.006534787`.
- Note `arnold_per_redshift / arnold_per_redshift_normalized ≈ 4.0000`: `normalize=True` shrinks the default-mode scale by about 4× (and removes the area-scaling term); the two must not be mixed.

### 4.3 Real-size area validation (`real_size`, 24 frames)

In the `real_cm` scene, render 8 rectangular shapes (`2.5×2.5`, `5×5`, `10×10`, `20×20`, `10×2.5`, `2.5×10`, `20×5`, `5×20` cm; area `6.25 … 400 cm²`, aspect `1:1 / 4:1 / 1:4`) with fixed native parameters per shape for all three renderers: Arnold `I=1, E=7.6439911896` (`J_A=200.0187`), Redshift default `I=1, E=1` (`J_R=2`), V-Ray `intensityMult=1.9967379377`. These parameters are predicted equal-brightness at 5×5 cm (25 cm²) by the area model; keeping them fixed for other shapes validates how cross-renderer unit-brightness ratios scale with area.

| Metric | Measured | vs area-aware model |
|---|---:|---:|
| Area log-log slope `d ln(f_R/f_A)/d ln(area)` | `0.9999305` | expected `1.0` |
| Area log-log slope `d ln(f_V/f_A)/d ln(area)` | `1.0000937` | expected `1.0` |
| Max error of `f_R/f_A` vs `k_AR × area_cm2` (8 shapes) | — | `0.0180%` |
| Max error of `f_V/f_A` vs `k_AV × area_cm2` (8 shapes) | — | `0.1499%` |
| Max error of `f_R/f_V` vs `k_RV` (8 shapes) | — | `0.2467%` |
| 5×5 cm tri-renderer measured mean luma (A / R / V) | `0.0210469 / 0.0210472 / 0.0210292` | spread `0.0857%` |

- All frame pixels are finite and unsaturated (max pixel across all 24 frames `0.313`, far below Redshift's ~`21.1` ceiling); aspect ratio does not change the `area_cm2` scaling law (same-area 25 cm² shapes 5×5, 10×2.5, 2.5×10 have `R/A` errors `+0.0015% / -0.0018% / -0.0050%`).
- Evidence: `data/real_size_validation.json`, `data/real_size_measurements.csv` (raw run directory via experiment argument `--run-dir <real-size-run-dir>`). The offline model/CLI provides the same formula via `--area-cm2` (default `1.0`).

## 5. Conversion formulas and two-parameter splitting

Let primary constants be `k_AR = arnold_per_redshift = 4.000374317`, `k_AV = arnold_per_vray = 4.006909711`, `k_RV = redshift_per_vray = 1.001633696` (Redshift default `normalize=False`).

Six-direction equivalent-brightness relations (primary):

```text
Arnold    → Redshift :  intensity_R × 2^exposure_R = (intensity_A × 2^exposure_A) / k_AR
Redshift  → Arnold   :  intensity_A × 2^exposure_A = k_AR × (intensity_R × 2^exposure_R)
Arnold    → V-Ray    :  intensity_V = (intensity_A × 2^exposure_A) / k_AV
V-Ray     → Arnold   :  intensity_A × 2^exposure_A = k_AV × intensity_V
Redshift  → V-Ray    :  intensity_V = (intensity_R × 2^exposure_R) / k_RV
V-Ray     → Redshift :  intensity_R × 2^exposure_R = k_RV × intensity_V
```

If the Redshift target/source explicitly uses `normalize=True`, use the variant constants: `k_AR_norm = 1.000093578`, `k_R_norm,V = 4.006534787` (`S = k_AR_norm × J_R_norm`, `J_R_norm = k_R_norm,V × J_V`). The offline model uses renderer token `redshift_normalized` for this mode; `redshift` means default `normalize=False`.

**Splitting rules for two-parameter ends (Arnold/Redshift)**: the conversion target has only one brightness degree of freedom, so a convention must be chosen to split target effective intensity `J_target` into `intensity` and `exposure`:

1. **Default (recommended)**: `intensity = 1.0`, `exposure = log2(J_target)` (matches the artistic habit of the supplied Arnold scene).
2. **Put everything in intensity**: `exposure = 0.0`, `intensity = J_target`.
3. **Keep target's existing exposure**: given `E_0`, `exposure = E_0`, `intensity = J_target / 2^E_0`.
4. **Keep target's existing intensity**: given `I_0`, `intensity = I_0`, `exposure = log2(J_target / I_0)`.

A V-Ray target can only set `intensityMult = J_V`.

Examples (default split `intensity=1`; recompute with `python -m light_lab convert ...`):

| Source renderer parameters | Target Arnold (`I=1`) | Target Redshift default (`normalize=False, I=1`) | Target V-Ray `intensityMult` | Target Redshift `normalize=True` (`I=1`) |
|---|---|---|---:|---:|
| Redshift default `I=1, E=1` | `E = 3.000135` | `E = 1.000000` | `1.996738` | `E = 3.000000` |
| Redshift default `I=1, E=0` | `E = 2.000135` | `E = 0.000000` | `0.998369` | `E = 2.000000` |
| Redshift default `I=100, E=0` | `E = 8.643991` | `E = 6.643856` | `99.836897` | `E = 8.643856` |
| Arnold `I=1, E=0` | `E = 0.000000` | `E = -2.000135` | `0.249569` | `E = -0.000135` |
| Arnold `I=1, E=8` | `E = 8.000000` | `E = 5.999865` | `63.889635` | `E = 7.999865` |
| Arnold `I=1, E=17.5` (supplied-scene key-light scale) | `E = 17.500000` | `E = 15.499865` | `46261.0374` | `E = 17.499865` |
| V-Ray `intensityMult=1` | `E = 2.002490` | `E = 0.002355` | `1.000000` | `E = 2.002355` |
| V-Ray `intensityMult=30` (default) | `E = 6.909381` | `E = 4.909246` | `30.000000` | `E = 6.909246` |
| V-Ray `intensityMult=100` | `E = 8.646346` | `E = 6.646211` | `100.000000` | `E = 8.646211` |

Examples keeping other parameters: V-Ray `30` → Arnold keeping `intensity=4`: `exposure=4.909381`; V-Ray `30` → Redshift default keeping `exposure=4`: `intensity=1.878063` (recompute with CLI `--mode fixed_intensity --fixed 4` / `--mode fixed_exposure --fixed 4`). Note: **all values in the table are mappings at the 1×1 reference light size (`area_cm2=1`)**.

Area conversion examples (`area_cm2=25`, i.e. a 5×5 cm light):

- Redshift default `I=1, E=1` → Arnold `I=1, E=7.643991`; → V-Ray `intensityMult=1.996738` (V-Ray and Redshift share area semantics, so the area term cancels).
- Arnold `I=1, E=10` → V-Ray `intensityMult=10.222342`; → Redshift default `I=1, E=3.356009`.
- General formulas: `I_V = (I_A × 2^E_A) / (4.006909711 × area_cm2)`; with Arnold target `I=1`, `E_A = log2(arnold_per_redshift × area_cm2 × I_R × 2^E_R)`. Add `--area-cm2 <cm²>` to the CLI, e.g. `python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold --area-cm2 25`.

## 6. Independent validation (20 frames, not used for fitting)

Generate 4 independent brightness levels `S ∈ {12, 48, 192, 768}` from primary constants; each level renders Arnold/Redshift default (canonical `I=1` split, fixed `I=4` alternative split) and V-Ray single intensity, 5 frames × 4 levels = 20 frames. Model prediction `Y_pred = g_A × S`, `g_A = 0.003612305813`.

| Validation group | Target `S` | Group mean measured luminance | All 5-frame spread `(max−min)/mean` | Canonical-split 3-renderer spread | Group max relative error |
|---|---:|---:|---:|---:|---:|
| v012 | 12 | `0.0433491` | `0.00556%` | `0.00556%` | `0.00662%` |
| v048 | 48 | `0.173398` | `0.02055%` | `0.01661%` | `0.01705%` |
| v192 | 192 | `0.693577` | `0.00692%` | `0.00547%` | `0.00639%` |
| v768 | 768 | `2.77431` | `0.00786%` | `0.00510%` | `0.00563%` |

Per-case relative errors of the 20 validation cases (relative to model prediction `Y = g_A × S`, in `%`):

| Group | Arnold `I=1` split | Arnold `I=4` split | Redshift default `I=1` split | Redshift default `I=4` split | V-Ray single intensity |
|---|---:|---:|---:|---:|---:|
| v012 | `+0.00106` | `+0.00267` | `+0.00662` | `+0.00281` | `+0.00379` |
| v048 | `+0.00043` | `+0.00323` | `+0.00305` | `-0.00350` | `+0.01705` |
| v192 | `+0.00256` | `+0.00106` | `+0.00092` | `-0.00053` | `+0.00639` |
| v768 | `+0.00052` | `+0.00198` | `+0.00563` | `-0.00224` | `+0.00555` |

- Across all 20 frames, max absolute relative error **0.0170%**, mean **0.00358%**; canonical-split cross-renderer brightness spread at the same `S` ≤ **0.0166%**.
- Two different parameter splits (`I=1` and `I=4`) agree at the same `S`, validating the two-parameter collapse `J_A/J_R = intensity × 2^exposure` and the offline conversion model. Row data in `data/validation.csv`, `data/validation.json`.

## 7. Light-size/area probes (normalization semantics and single-constant boundaries)

The primary calibration run and secondary run each render 2 extra frames: fix middle brightness parameters (Arnold `I=128,E=0`, Redshift `I=100,E=0`, V-Ray `I=30`) and uniformly scale the area-light transform by 0.5× and 2.0× (area 0.25× and 4×). `ratio` = measured luminance / (unit-size calibration slope × current effective intensity); `p` = equivalent area exponent `d ln Y / d ln scale` (`p=0` independent of size, `p≈2` approximately proportional to area).

| Renderer/mode | `ratio @ scale=0.5` | `ratio @ scale=2.0` | Equivalent exponent `p` | Interpretation |
|---|---:|---:|---:|---|
| Arnold `normalize=True` (default) | `1.03576` | `0.87959` | `-0.11790` | Approximately area-invariant; near-field solid-angle/cosine redistribution gives +3.6% / −12.0% |
| Redshift `normalize=False` (default, primary) | `0.25895` | `3.51808` | `1.88201` | Approximately grows with area (theoretical scaling 0.25× and 4×; near-field geometry shifts slightly) |
| V-Ray `units=0` (default) | `0.25892` | `3.51753` | `1.88200` | Almost identical to Redshift default |
| Redshift `normalize=True` (secondary variant) | `1.03581` | `0.87950` | `-0.11800` | Almost identical to Arnold `normalize=True` |

This shows a very symmetric three-renderer/two-family behavior:

- **Normalized family** (Arnold `normalize=True`, Redshift `normalize=True`): same effective-intensity scale at 1×1 (about 1:1), almost identical size behavior (±3.6%/−12% geometric effects).
- **Default/radiance family** (Redshift `normalize=False`, V-Ray `units=0`): effective-intensity scales nearly 1:1 at 1×1 (0.16% difference), almost identical size behavior (0.5×→~0.259×, 2×→~3.518×).
- **The two families differ by about 4× at 1×1**, with opposite area-scaling behavior (grows with light scale vs approximately invariant).

**Implications for plugins:**

- 1×1 constants are the special case `area_cm2=1`; real lights must read actual rectangular emitting area `area_cm2 = width_cm × height_cm` and substitute into `S = J_A = k_AR × area_cm2 × J_R = k_AV × area_cm2 × I_V` (Redshift default / V-Ray), or use the area-independent normalized family (Arnold / Redshift `normalize=True`).
- For **V-Ray ↔ Redshift default**, the area term cancels and the ratio is about `1.00163` regardless of area/shape (measured max `f_R/f_V` error 0.247%); for **Arnold ↔ V-Ray / Redshift default**, one must multiply/divide by `area_cm2` (otherwise a 50× enlarged light would be off by about `2500×`).
- Area-aware conversion is implemented in `light_lab.model` and CLI (`--area-cm2`), and directly validated on 6.25–400 cm² rectangles (8 shapes) and the three lookDev `50×50 cm` (`2500 cm²`) lights; larger areas, non-rectangular shapes and extreme distances/view angles are not systematically covered.
- If a plugin wants to avoid the area term, it can explicitly set `normalize=True` on target Redshift and use `redshift_normalized` constants for an approximately 1:1 mapping with Arnold; however V-Ray `units=0` is still in the area-sensitive family, and `units=1..4` were not validated here.

## 8. Supplied lookDev scene derived test and read-only inspection

Read-only inspection of original scenes (not saved or rewritten):

- `lookDev_v01_1_ARN.mb` (read-only): renderer `arnold`; all 3 `aiAreaLight` (`lgt_fill`, `lgt_key`, `lgt_rim`) have `intensity=1.0`, `exposure` `16.0 / 17.5 / 21.0`, `normalize=True`, with `color` connected to `file_lgt_fill/key/rim` textures; also an `aiSkyDomeLight` (`intensity=1.0, aiExposure=-1.0`, color connected to texture); all 3 area-light transforms scaled `50×50 cm` (`area_cm2=2500`).
- `lookDev_v01_1_VRAY.mb` (read-only): renderer `vray`; the corresponding 3 `VRayLightRectShape` use `intensityMult` `7.5 / 80.0 / 25.0` (`units=0`), colors connected to `file_lgt_*` textures, transform scales about `100/50/50`; also a `VRayLightDomeShape`.

These two original scenes are artistic look scenes with different light roles, textured colors, different areas/scales and dome lights; Arnold/V-Ray intensity ratios vary with light (not an equal-brightness pairing), so the original scenes are not used directly for calibration.

**Derived-copy real-scene test** (`scripts/run_lookdev_test.py`, `data/lookdev_scene_test.json`): opens `lookDev_v01_1_ARN.mb` specified by `--source-scene` read-only and generates three derived `.mb` files under `<lookdev-run-dir>/` (never writing back to the source scene):

- Disconnect the 3 area-light color textures and set white; delete dome light, dome HDR and light-texture nodes; replace the 3 mesh materials with pure-diffuse gray (albedo 0.5, each renderer's native shader); keep the 3 area lights' original world transforms (position/rotation/`50×50 cm` scale, `area_cm2=2500`).
- Arnold source lights: `intensity=1, normalize=True`, exposures lowered uniformly by 2 stops from the original scene to `14.0 / 15.5 / 19.0` (avoiding Redshift's ~21.1 saturation); Redshift default target lights converted with the area-aware model to `I=1, E≈0.712153 / 2.212153 / 5.712153`; V-Ray target lights converted to `intensityMult≈1.635575 / 4.626104 / 52.338389` (all created at the same world positions/scales with readback).
- Render `500×400` raw linear EXR, direct light only, no denoise/tone map/clamp; same camera `cameraShape1`. Results:

| Renderer | Full-frame mean luma | Relative to mean |
|---|---:|---:|
| Arnold | `0.1673823` | `+0.047%` |
| Redshift default | `0.1674318` | `+0.076%` |
| V-Ray | `0.1670977` | `-0.123%` |

Tri-renderer mean luma spread **0.200%**; maximum 5×5 patch relative spread **0.432%** (mean `0.246%`). This directly validates the area-aware model under real `50×50 cm` area lights (`2500 cm²`, 6.25× larger than the `400 cm²` upper bound of the `real_size` grid) and real lookDev geometry/three-light superposition; the residual 0.2% is consistent with material/BRDF differences.

## 9. Real-scene validation supplement (follow-up research: `light_conversion_reference.ma` three lights, GI and precision boundaries)

> This section is synchronised from the real-scene QA study of the external `lightConvert` project (original record date 2026-12-22), distilling conclusions relevant to this repository's calibration. The full report, all controls, figures and raw-record index are in [Real-scene validation (English)](real-scene-validation/README.md) / [中文](real-scene-validation/README_zh.md); machine-readable curated data are in [`data/real_scene_validation.json`](../data/real_scene_validation.json). This section does not modify any calibration constants, data or code in this repository.

### 9.1 Scene, conventions and historical context

- Scene and modes: Maya 2024, render copies of `light_conversion_reference.ma` opened read-only (original file SHA-256 unchanged; frame 1, camera `CAM_render` 50 mm, `filmFit=1`, 960×540, plus 320×180 same-composition screening); three overlapping geometry groups shown one at a time, no textures, environment lights or HDRI. Copies use Arnold `normalize=True`, Redshift target explicit `normalize=True` variant (`k_AR_norm=1.000093578`) and V-Ray `units=0` (with area term). The real `LightConverter` converted three Arnold area lights Key/Fill/Rim (areas 12.96 / 17.64 / 3.24 cm²) 3/3 successfully, 0 `WARN`/`ERROR`, with new-light registration/sets/readback passing. Primary comparison material is neutral Lambert `lambert1` (`color=0.5, diffuse=1.0`, no reflection/specular); additionally original PBR, converted `VRayMtl` original material, and pure-diffuse `VRayMtl` precision control. Conversion-induced intensity differences are about −0.0094% (Redshift Exposure about −0.000135 EV) and ≤3×10⁻⁸ (V-Ray readback), far below rendered differences.
- Metric convention: raw linear EXR, no denoise/tone mapping/post-processing (`qa_gi`, `qa_rs`, precision investigation are 32-bit float; `qa_vray` originals are 16-bit half). Full-frame/regional/per-pixel brightness uses the Rec.709-weighted comparison proxy `Y = 0.2126 R + 0.7152 G + 0.0722 B`; working space is ACEScg, so `Y` is **not ACEScg physical or colorimetric luminance**, only a same-convention relative comparison. Relative difference `Δ = (B−A)/A × 100%`, with explicitly distinct denominators (see 9.3, 9.5); percentages with different conditions or denominators are not subtracted directly to assign cause.
- Historical context: earlier QA on the same neutral Lambert version measured Redshift +3.64% and V-Ray +3.06% relative to Arnold, original PBR Redshift +6.91% (`qa_rs`: Arnold 0.145283, Redshift 0.155324); `qa_vray` original-material version converted to `VRayMtl` (mean 0.16026), not an equality comparison. Subsequent `qa_gi` shows Lambert +3.64% mainly comes from different GI bounce budgets (Arnold 1, Redshift 4), V-Ray +3.06% mainly from the "near-4-bounce plateau vs Arnold 1 bounce" GI depth difference, neither a converter calibration error; **PBR +6.91% root cause is not isolated**, and Lambert GI/occlusion conclusions must not be extrapolated to PBR. Earlier uncertain explanations of V-Ray multi-light residuals were corrected by the precision investigation to light-rectangle occlusion (9.3). These real-scene findings bound the precision of calibration constants without changing the calibration/validation conclusions of §4–§8.

### 9.2 Original QA difference reconciliation and GI bounces

| Condition | GI / bounces | Arnold `mean Y` | Redshift (vs Arnold) | V-Ray (vs Arnold) |
|---|---:|---:|---:|---:|
| D | off / 0 | 0.297969 | 0.297916（−0.0177%） | 0.297033（−0.3141%） |
| E | on / 1 | 0.363161 | 0.363115（−0.0126%） | 0.360281（−0.7930%） |
| F | on / 4 | 0.376431 | 0.376387（−0.0119%） | 0.374128（−0.6120%） |

- Original QA reconciliation: `qa_rs` Lambert Arnold 0.363185 ≈ `arnold_E` 0.363161 (−0.0067%), Redshift 0.376392 ≈ `redshift_F` 0.376387 (−0.0014%); original +3.6363% difference reproduced as +3.6418%. `qa_vray` Lambert V-Ray 0.374316 ≈ `vray_F` 0.374128 (−0.0502%); original +3.0646% reproduced as +3.0198%. After matching bounces, Redshift differs from Arnold by within 0.02% (D/E/F: −0.0177% / −0.0126% / −0.0119%). Within-engine GI gains (`E−D` over D, `F−E` over E, `F−D` over D): `E−D` +21.879% / +21.885% / +21.293%, `F−E` **+3.654% / +3.655% / +3.843%**, `F−D` +26.333% / +26.340% / +25.955% (Arnold / Redshift / V-Ray); the 160×90 probe confirms bounce semantics: Redshift/V-Ray bounce value 1 is already the first indirect bounce (GI off uses `GIEnabled=False` / `giOn=False` respectively).
- V-Ray default BF + Light Cache, `dmc_depth=3` gains +26.021% over GI off, versus +25.961% for 4-bounce BF/BF (full-frame `mean Y` 0.374412 vs 0.374236, +0.047% difference), only a platform approximation, not equivalent to 4-bounce BF. V-Ray E/F used default `invisible=False` light geometry; the precision investigation covers GI off only and **GI was not re-tested occlusion-free**; −0.6120% (or −0.7930%) is a full-frame observation at matched bounces under default light visibility, and must not be compared across conditions/denominators with GI-off −0.3141% to split direct/indirect cause.

### 9.3 Direct-light additivity, V-Ray light-rectangle occlusion and `invisible` side effect

GI-off full-frame `mean Y` (A/B/C single lights, D three lights):

| Condition | Lights | Arnold | Redshift (vs Arnold) | V-Ray (vs Arnold) |
|---|---|---:|---:|---:|
| A | Key only | 0.148814 | 0.148788（−0.0176%） | 0.1486405（−0.1167%） |
| B | Fill only | 0.028394 | 0.028390（−0.0131%） | 0.0283271（−0.2350%） |
| C | Rim only | 0.120760 | 0.120736（−0.0199%） | 0.1211122（+0.2913%） |
| A+B+C | Sum of three single-light frames | 0.297969 | 0.297914 | 0.2980798 |
| D | All three combined | 0.297969 | 0.297916（−0.0177%） | 0.2970327（**−0.3141%**） |

- **Additivity requires preserving occlusion geometry**: Arnold `D−(A+B+C)` is pixel-exact additive (signed +2.5×10⁻⁸%, mean absolute 4.1×10⁻⁸); Redshift is zero-mean noise scale (signed +0.00039%, mean absolute 3.35×10⁻⁴, 0.1125% of sum), with D vs Arnold −0.0177%. V-Ray baseline `D−(A+B+C)` is −1.0471×10⁻³, `vs sum` **−0.3513%** (or −0.3525% with D as denominator), mean absolute 1.047×10⁻³, max absolute 0.05491; 82,466 pixels (15.91%) fall more than 10⁻⁴ below the sum, all negative, while the remaining 84.09% satisfy `|r|≤10⁻⁴`, with residuals concentrated in the upper-right background (where Rim contributes zero).
- **Root cause**: `VRayLightRectShape.invisible` defaults to `False`, so the light rectangle itself participates in shadow-ray occlusion tests from other lights; the rear Rim rectangle `(3.2, 4.8, −3.6)` blocks some shadow rays that should reach visible Key/Fill points. Single-light A/B/C scenes keep only one visible light rectangle and hide the others, changing occlusion conditions; therefore `D vs A+B+C` is not a same-condition linearity test and must not be treated as fixed renderer bias or converter intensity error.
- **Controls and restoration**: at 960×540, only `Rim.invisible=True` or all lights `invisible=True` gives `D = 0.2980798 = A+B+C`, `(D−sum)/sum` is `−0.0000%` (signed mean about −1.6×10⁻⁸), 99.998% of pixels additive within float precision, with only 8 contour-edge pixels `|r|>10⁻⁴` (max 0.00701), max residual 0 in the darkest 20%; D vs Arnold changes from −0.3141% to **+0.0373%** (equal to the net offset +0.0373% of `A+B+C` vs Arnold D), removing the extra multi-light deviation. Lights still emit normally: A/B images unchanged (max diff ≤9×10⁻⁸), C differs in only 3 pixels by ≤5.1×10⁻⁴. 320×180 screening likewise only recovers additivity with Rim/all `invisible=True` or all shadows off; with all shadows off, D=0.371062 and residual goes to zero (`vs sum` −0.00001%), proving the source is multi-light shadow-ray occlusion rather than direct-light summation or BRDF itself.
- **Ruled out**: cutoff (`cutoffThreshold=0` unchanged; 0.1 changes the image), higher sampling (`fixedSubdivs` 10/14/16 stable), native pure-diffuse `VRayMtl`, probability-light/consistent-lighting-element switches, default/hidden lights, GI interpolation (`GI rays: 0` with GI off), `shadowBias=0` (D becomes −0.2407% but residual remains −0.3510%), output clamp, multiple visibility switches (`useMIS`/`occludeLights`/`primaryVisibility`/`castsShadows`/`receiveShadows`/`ignoreSelfShadowing`, etc.) all fail to remove the residual; disabling the light tree via internal environment variable `VRAY_DIRECT_EVAL_LIGHT_TREE=0` in an isolated process still leaves residual −0.3540% (mean absolute residual 2.065×10⁻³, negative pixels 52.05%), **ruling out the light tree** (not a Maya attribute, no corresponding switch in `vraySettings`, diagnostic only, not used in product code).
- **Side effect of `invisible=True`**: it also hides light rectangles from camera visibility. At 320×180 the C image has 2 camera-visible light-rectangle pixels at the top edge; at 960×540 only 3 pixels differ, max 5.1×10⁻⁴. `primaryVisibility=False` neither removes occlusion nor changes baseline D (max diff 2.1×10⁻⁷). Thus `invisible=True` is only a diagnostic control on scene copies, not a delivered product solution; production use must separately evaluate camera-visible light geometry and product semantics, and calibration must not be modified based on it.
- **Residual after removing mutual occlusion (observed fact)**: the darkest 20% region (lowest 20% of Arnold D, 103,680 px, `Y≤0.114455`) still differs from Arnold by −1.2091% (darkest 10%: −2.0709%); single lights in that region vs Arnold are A −0.901%, B −0.657%, C −12.017% (C-region mean only 0.00296, absolute difference about 0.00036). These single-light differences persist under `invisible`, pure `VRayMtl`, `cutoff=0` and higher sampling, belonging to independent V-Ray vs Arnold implementation differences in area-light/shadow/geometry evaluation, **not fully decomposed**. After removing occlusion, though the full-frame signed mean is corrected to +0.0373%, per-pixel spatial differences remain (mean absolute 0.002347, RMSE 0.004901, much larger than the mean signed difference +1.11×10⁻⁴); only global mean bias is corrected, and pixel-level or 0.1%-level equivalence is not claimed.

### 9.4 Single-light geometric dependence: distance, area, incidence angle

`qa_vray_geometry` runs one-variable real renders in an independent synthetic scene (40×40 cm plane, `lambert1` equivalent `color=0.5, diffuse=1.0`, orthographic camera, 256×256, frame 1, 32-bit float linear EXR, GI off, no denoise/tone map): each condition adjusts the Arnold source light and uses the real `LightConverter` to generate a paired V-Ray target light; V-Ray targets uniformly set `invisible=True`, only to avoid 6×6/8×8 cm large lights entering the camera under default `invisible=False` and causing an all-black frame (64×64 probe recovers 0.0346396 vs Arnold 0.03462; baseline +0.2871% both before and after override), without changing intensity, color, geometry or matrix. This experiment gives direction and magnitude, not per-light inversion of the real `light_conversion_reference.ma` scene.

| Axis | Conditions and measurements (V-Ray vs Arnold) | Conclusion |
|---|---|---|
| Distance | 2×2 cm light, 0°; d=4/6/8/12/16 cm: **+0.5811% / +0.4064% / +0.2871% / +0.1430% / +0.0645%**; log–log slopes Arnold −1.81437, V-Ray −1.81811 (diff −0.00374) | Sub-percent transfer difference slightly brighter near field, approaching 0 far field; dominant distance falloff almost identical, not a fixed-ratio error, insufficient alone to flip sign |
| Light size/area | distance 8 cm, 0°; side 0.5/1/2/4/8 cm (area 0.25→64 cm², 256×): **+0.2952% / +0.3102% / +0.2871% / +0.2010% / +0.0465%**; `intensityMult × A = 7.98620` constant; area log slopes Arnold −0.13806, V-Ray −0.13850 (diff −0.000437) | Area/normalization fundamentally correct; residual moves ~0.26 pp toward 0 as size grows, equivalent area exponent residual tiny; not an order-of-magnitude normalization error |
| Incidence angle | distance 8 cm, fixed 2×2 cm light, rotating receiver; 0/15/30/45/60/75°: **+0.2871% / +0.2548% / +0.1586% / −0.0114% / −0.2892% / −0.8836%**, zero crossing ~43–45°; normalized V/A angular response ratio 1.00000→0.98824, `ln` slope +0.00863 | **Only sign-changing geometric axis**; V-Ray angular response steeper (slightly brighter near normal, darker at grazing), 0–75° span ~1.17 pp, magnitude covers the real-scene single-light 0.12–0.29% differences |

- Other controls: warm/cool color R/G/B relative differences bit-identical (range ≤1.1×10⁻⁵ pp); native pure-diffuse material pair (Arnold `aiStandardSurface` / V-Ray `VRayMtl`) matches Lambert (difference 0.000000 pp); high-sampling control (Arnold AA6/light8→AA8/light16, V-Ray `fixedSubdivs` 10→14) changes ≤0.0063 pp with direction/magnitude preserved, not undersampling; adding a touching 0.5 cm-radius Lambert sphere adds only +0.015 pp (RMSE 2.03×10⁻⁴→4.10×10⁻⁴), not flipping sign. Plane three-light superposition relative to the sum of single lights has residuals Arnold +1.095×10⁻⁹%, V-Ray +2.543×10⁻⁸% (no pixel `|Δ|>10⁻⁴`), additive to numerical precision on simple geometry; the plane's three-light −0.0689% is a weighted combination of three single lights +0.2676% / +0.0600% / −0.3277%, so one cannot extrapolate "any three lights are necessarily non-additive/additive"; real-scene additivity depends on whether light-rectangle occlusion geometry is preserved.
- Direction consistent with real-scene single-light spatial bins (read-only reference): Key/Fill dark Q1 relative differences −1.125% / −1.288%, brightest Q5 +0.045% / +0.052%; Rim bright Q4/Q5 +0.757% / +0.230%, dark Q1 −0.490% (42.94% of pixels are 0 in Arnold; V-Ray mean only +1.5×10⁻⁶). This is a candidate geometric mechanism, **not a unique attribution of Key/Fill/Rim to a specific incidence angle/distance/size**; real scenes add curved normals, shadow boundaries, occlusion, pixel weighting and sampling distribution; pixel-level/0.1%-level equivalence is not claimed (high-sampling grazing/near-field residual reaches ~0.89%). Each axis has only 5–6 single-variable points, not continuous curves or 2D interaction grids; the angle axis fixes light direction and rotates only the receiver.

### 9.5 Regional/pixel metrics and real-scene applicability boundaries

Regional masks are fixed from Arnold direct-only A/B/C/D and applied to all 18 main renders (`qa_gi` default light visibility). `F−D` GI gain and cross-engine differences at matched 4 bounces:

| Region (direct-light dominant) | Pixel share | Arnold D `mean Y` | F−D gain Arnold / Redshift / V-Ray | V-Ray−Arnold (D / F) | Redshift−Arnold F |
|---|---:|---:|---|---:|---:|
| Key (Key ≥ 60%) | 50.50% | 0.22846 | +37.816% / +37.830% / +37.691% | −0.895% / −0.984% | −0.013% |
| Fill (Fill ≥ 50%) | 6.70% | 0.09262 | **+132.985% / +133.154% / +133.509%** | −2.138% / −1.918% | −0.010% |
| Rim (Rim ≥ 50%) | 20.24% | 0.59399 | +8.678% / +8.673% / +8.244% | +0.016% / −0.384% | −0.011% |
| Mixed | 22.57% | 0.24894 | +28.758% / +28.771% / +28.347% | +0.375% / +0.055% | −0.012% |

- Quintiles (by Arnold D direct-light brightness): darkest Q1 `F−D` gain +116.288% / +116.398% / +123.236%, V-Ray−Arnold (D / F) −6.976% / −3.988%; brightest Q5 gain +4.938% / +4.929% / +4.602%, V-Ray−Arnold (D / F) +0.273% / −0.048%; Redshift−Arnold F in Q1–Q5 is −0.041%～+0.013%. In the 5×5 grid Redshift is −0.03%～+0.02% per cell; V-Ray has 21/25 cells within ±1.0%, worst dark lower-right cell −11.35%. GI gains are largest in Fill-dominant region (~+133%) and darkest 20% (~+116%～+123%), smallest in Rim-dominant (~+8.7%), explaining why original differences concentrate in shadow, ground and indirect-light areas. V-Ray's D residual and dark/upper-right background concentration include light-rectangle occlusion: in Rim-dominant region the direct residual is nearly zero (+0.016%); matched-GI −0.6120% (F) is a full-frame observation under default light settings and is not further split into direct/indirect cause.
- **Applicability boundaries**: real-scene evidence covers only Maya 2024 + listed plugin versions, CPU V-Ray, frame 1 single camera, 960×540/320×180 same composition, static Arnold rectangular three lights, Lambert and one pure-diffuse `VRayMtl`; occlusion diagnostics cover GI off only. Geometry experiments cover only a 40×40 cm synthetic plane (main 0.5 cm orthographic field, occlusion/wide-field control 3 cm), 256×256, single frame, GI off, 5–6 single-variable points/axis; not tested: per-pixel normals/occlusion of real complex geometry, glossy/reflective/refractive/SSS/textured materials, Dome/non-rectangular lights, environment light, DoF/motion blur/multi-frame/animation, GPU, other cameras/settings/seeds or higher sampling limits; higher sampling/filtering may still shift by <0.01 pp. The all-black phenomenon when large V-Ray lights enter the camera image under default `invisible=False` is a camera–light interaction boundary, not an intensity/area conversion issue. PBR +6.91% and dark-region single-light residuals are not fully decomposed; `VRAY_DIRECT_EVAL_LIGHT_TREE` is an undocumented diagnostic variable used only for isolated control; floating-point edges (8 contour pixels) are not claimed bit-exact. All of these bound precision in real-scene multi-light/GI settings without modifying the calibration constants and synthetic-scene conclusions of §4–§8.

## 10. Limits and untested scope

- **Measured range (primary)**: Arnold `J_A ∈ [8, 2048]`, Redshift default `J_R ∈ [2.5, 640]`, V-Ray `J_V ∈ [2.5, 320]`; validation `S ∈ {12, 48, 192, 768}`; real-size 8 shapes area `6.25–400 cm²` (aspect 1:1/4:1/1:4); lookDev derived scene three `50×50 cm` (`2500 cm²`) lights with exposures lowered by 2 stops to `14.0/15.5/19.0`. Redshift output clips/saturates above about `21.1` (fp16/internal ceiling; single-frame probe: `normalize=False, I=400, E=2, J=1600` predicted mean luminance 23.12, measured 20.17, max pixel 21.11), so linear fits/validation are not placed in the saturated region. Extreme exposures/very high HDR outside this range are unverified.
- **Materials and lighting**: only pure-diffuse neutral gray (albedo 0.5), direct light only, no GI/reflection/refraction/specular were tested. Measured constants include small pure-diffuse BRDF and renderer implementation differences (`k_AV` about 0.17% above 4, `k_AR` about 0.009% above 4, `k_AR_norm` about 0.009% above 1); other materials/indirect light may slightly change the brightness relation.
- **Light types/shapes**: untextured white rectangular area lights were tested: `real_size` covers 6.25–400 cm², aspect 1:1/4:1/1:4 (single light, 10×10 cm card scene), lookDev derived test covers three superimposed `50×50 cm` (2500 cm²) lights; the area formula holds for rectangular lights. Untested: non-rectangular Disc/Sphere/Cylinder/Mesh shapes, IES/point/spot lights, light color/temperature, emitting textures; controlled single-light size matrices >400 cm² and systematic different distance/view scans were not done, so area laws must not be extrapolated blindly to arbitrary shapes/extreme geometry. Rectangular area is changed via transform `scaleX×scaleY`; V-Ray `uSize/vSize != 1` combined with transform scaling was not separately verified (plugins should consistently compute world emitting area `width_cm×height_cm` and add regression tests).
- **Normalization and unit modes**: primary conclusions cover Arnold `normalize=True` (default), Redshift `normalize=False, unitsType=0` (default), V-Ray `units=0` (default); variant covers Redshift `normalize=True, unitsType=0`. Untested: Arnold `normalize=False`, Redshift `unitsType=1..4`, V-Ray `units=1..4`, `shapeType=1` (Disc), `subdivs`/sampling variations. (Note: supplementary 2026-12-23 experiments added Arnold `normalize=false`, V-Ray `units=1..4` and Redshift Dome exposure behavior; see §11.)
- **Redshift render stability**: on this machine Redshift batch-rendering 11 consecutive frames hit an OptiX RT reset at frame 9 with abnormal light state in later frames; it was changed to one process per frame for Redshift (`raw.0001.exr` … generated independently), so results do not depend on multi-frame batch state. Whether other versions/machines behave likewise is unknown; per-frame rendering is recommended when reproducing Redshift.
- **Versions and platform**: only Windows 10 + Maya 2024 (API 20240200) + Arnold 7.4.5.2 / MtoA 5.5.6.2 + Redshift 2027.1.0 + V-Ray 7 (logs 7.40.02 / core 7.40.01); other versions/drivers/CPU-GPU implementations may change the decimal digits of constants. Arnold watermark/license failure paths were not verified (log scan for `watermark`/`license failure` had no hits; the user confirmed the environment licenses normally).
- **lookDev derived-test boundaries**: to compare brightness across renderers, the derived copies replaced the 3 mesh materials with pure-diffuse gray, removed dome and missing HDR, disconnected light textures and made them white, and lowered Arnold exposures by 2 stops; thus this test validates light geometry/area/multi-light positions and conversion consistency, not original lookDev textured light colors, dome fill, complex PBR materials or indirect light.
- **Not a plugin**: this repository only measures and provides offline conversion models/constants; it does not implement a light-conversion plugin or modify `materialConvert` or other product code.

## 11. Dome, area-mode and geometry calibration (2026-12-23)

Full reports, methods, tables and reproduction commands for this independent experiment set are in [Dome, area-mode and geometry calibration (English)](dome-area-calibration/README.md) / [中文](dome-area-calibration/README_zh.md); curated data are in `data/dome_calibration.json`, `data/area_modes.json`, `data/area_geometry.json`. Existing area constants were not changed.

- **Dome**: read-only `brown_photostudio_07_8k_adj.hdr` (8192×4096, SHA-256 `473b16b4…137bb9`, `Linear Rec.709 (sRGB)` → ACEScg) and white/colored constants, in a 256×256 gray-card direct-light scene covering intensity/exposure and normalize true/false. Relative to Arnold default, constant differences are ≤0.037% and HDRI ≤0.313%; through-origin linear residual ≤0.041%. Calibration profiles use `factor=1.0, power=0` to preserve raw `J` without fixed-factor compensation for filtering/sampling. Redshift `mapSource=Shader` ignores `exposure0` (exposure ±1 mean luma both `0.2164143`), `mapSource=Texture` applies it (`0.1082326/0.4329289`, 4×); config uses `exposure_condition={"mapSource":0}`. HDRI background at yaw 0°/30° has luminance correlation with V-Ray `0.995083–0.998825` (log luminance `0.996010–0.997079`), and after rotating 30° same-engine correlation drops to `0.108–0.115` (log luminance `0.192–0.202`).
- **Coefficients of new Area modes**: Arnold `normalize=false`: `k=4.0,p=1` (lab free intensity exponent 0.999998, real_cm area slope 1.000000, max error 0.000024%). V-Ray `units=1..4`: `k=6.377634195707588 / 0.008014286109283243 / 4355.871291817964 / 5.473848845179782` (see data files and report), `p=0 / 1 / 0 / 1`; lab linear residual ≤0.0224%, real_cm 5×5 cm error ≤0.157%. Redshift `unitsType=1..4` untested and not guessed.
- **Geometric applicability**: 40×40 cm gray card, 3 cm orthographic view, GI-off single-variable sweeps (area 1–16 cm², distance 4–16 cm, incidence 0–75°). Redshift default/normalized relative to Arnold varies ≤0.012 pp on each axis; Arnold true/false and Redshift true/false paired modes agree geometrically (<0.001%). V-Ray `units=0..4` unnormalized deviations vs Arnold: reference `+0.265%..+0.273%` (`+0.273%` is the `units=0` example), 75° `−0.812%..−0.803%` (`−0.803%` is the `units=0` example); raw ratios across the five modes under the same condition span at most `0.008901 pp`, and after each mode is divided by its own reference point the normalized response difference is at most `0.001787 pp` (`≤0.004 pp` refers to this convention). For the `units=0` example, 30°/60° are `+0.157%/−0.298%`, distance relative change `−0.20..+0.25 pp`, area `−0.075..+0.02 pp`, angle 0°→75° about `−1.07 pp` (only sign-changing axis). Normalized-family absolute response still varies with near-field geometry (side 1/4 cm: 0.825–1.056; d 4/16 cm: 3.054/0.273; 30/60/75°: 0.882/0.526/0.275); the model does not claim pixel-level or 0.1%-level equivalence and applies no fixed-factor compensation.

## 12. Reproduction and evidence

```powershell
python -m unittest discover -s tests
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
```

- Offline model/CLI: `python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold` (1×1 outputs `exposure=3.000135`); adding `--area-cm2 25` outputs `exposure=7.643991` for a 5×5 cm light; `python -m light_lab convert --from vray --intensity 30 --to redshift` (1×1 default split `exposure=4.909246`); `python -m light_lab constants` prints both primary constants and `normalize=True` variant constants.
- Raw evidence: each experiment run directory (`<calibration-run-dir>`, `<validation-run-dir>`, `<redshift-normalized-run-dir>`, `<real-size-run-dir>`, `<lookdev-run-dir>`; containing EXR/PFM/scenes/logs/build_report/render_manifest, run directories ignored by `.gitignore`); curated data in `data/` (including `real_size_validation.json`, `real_size_measurements.csv`, `lookdev_scene_test.json`, `lookdev_scene_measurements.csv`). Curated data for §9 real-scene validation are in [`data/real_scene_validation.json`](../data/real_scene_validation.json); full tables, figures and raw-record index in [Real-scene validation (English)](real-scene-validation/README.md) / [中文](real-scene-validation/README_zh.md).
- Environment and hashes: `data/provenance.json` (Maya/plugin/OCIO versions, scene sha256, process durations, empty watermark-license hit records, Redshift per-frame process records, real_size and lookDev test process records).
- Tests: all 59 offline unittests pass (PFM statistics, fitting and closure, model conversion and splitting, primary/secondary constant checks, area-aware conversion, real-size data thresholds, recomputation of constants and validation thresholds from `measurements.csv`, Dome/area-mode/geometry curated-data semantic-ID and input-directory-independence regression, renderer registry and virtual-renderer extension tests).
