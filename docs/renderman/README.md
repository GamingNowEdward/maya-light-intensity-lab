# RenderMan support: Maya 2027 calibration, size alignment, geometry, dome and real-scene validation

[中文](README_zh.md) · 2026-12-24 · Scope: independent **RenderMan for Maya 28.0 / Maya 2027** measurements in this repository. Historical Arnold, Redshift and V-Ray fields, values, coefficients and semantics in the shared `data/` files are frozen and were not re-rendered; RenderMan results are appended under renderer namespaces. The first follow-up reused the existing 40 isolated research renders (24 synthetic `real_cm` frames + 16 real-scene frames) offline; a supplementary closure then added 36 new isolated Maya 2027 / RenderMan 28 RIS renders (not repeating the prior 40): 8 real-size normalized formal exposure, 8 real-size default size-aligned multi-area, 16 corrected geometry-sweep frames (8 normalized + 8 default), and 4 formal real-scene A–D frames. All new runs were sequential with preflight `thread_limit=20` readback and per-frame `20 render threads` log verification.

## 1. Environment, license, linear output and CPU limit

- **Renderer stack:** Maya 2027 (API `20270300`), Maya 2027 `mayapy` + headless `Render.exe`, RenderMan for Maya 28.0 (build `28.0 @ 2437931`), RenderMan Pro Server 28.0. The plugin was loaded only inside isolated `MAYA_APP_DIR` profiles under ignored run directories. The installed RenderMan license reported valid during the measurement session and no render log contained watermark, failed-authorization or license-checkout failure hits.
- **Renderer description discovery:** headless `Render.exe -r renderman` needs the RenderMan renderer description XML on `MAYA_RENDER_DESC_PATH`. `light_lab.renderman_support.renderer_process_environment` resolves the `RenderManForMaya-* / etc` sibling from `RMANTREE` (or the standard Pixar install root) and adds it only to the isolated render process environment.
- **Linear EXR:** every measured frame is a 32-bit float, un-tone-mapped, linear OpenEXR (`d_openexr` driver: `exrpixeltype=float`, `storage=scanline`, `compression=zips`, `asrgba=true`), with `oiio:ColorSpace: Linear`. Renders use RIS CPU (`renderVariant=ris`, `PxrPathTracer`, `maxIndirectBounces=0`, fixed `hider_minSamples=hider_maxSamples=64`, `ri_pixelVariance=0`, `numLightSamples=2`) on a pure diffuse `PxrDiffuse` receiver (`diffuseColor=0.5`) with ACEScg working space; no tone map, denoise or clamp is applied.
- **One exact output file per process:** RenderMan for Maya writes the exact `-im` image path and is dispatched one frame per `Render.exe` process (`exact_image_file=true`, `render_one_frame_per_process=true`). Each frame is monitored and validated before the next frame starts.
- **20-thread CPU limit:** the adapter installs an isolated scene pre-render hook (`defaultRenderGlobals.preRenderMel`/`preMel`) that wraps `rfm2.render.rman_cmd` and appends `-numThreads 20` in that Render.exe process only. Preflight readback is recorded in build reports (`thread_limit=20`, pre-render hook readback); every render log is checked for `Rendering with RIS ... 20 render threads`; a live log monitor terminates a process tree if an observed line exceeds 20 threads and missing evidence fails the run. All 40 reused research logs and all 36 supplementary logs observed `20 render threads`; every supplementary run has preflight readback `thread_limit=20`, hook readback, XY×2/Z=1 scale readbacks and requested/readback exposure verification in `data/provenance.json#renderers.renderman.supplementary_renders` (plus per-experiment `supplementary_audit`; historical 40-render audit remains in `offline_audit`).
- **Orthographic camera aperture alignment:** RenderMan for Maya derives its orthographic screen window from Maya film aperture values. The adapter sets renderable **orthographic** cameras to a `2.0 × 2.0` film aperture so the screen window equals `orthographicWidth` and aspect; perspective cameras are not altered.

## 2. Size convention and corrected conversion mapping

### 2.1 Physical-size convention measured

At the same Maya transform scale values (position, rotation, scale), historical Arnold `aiAreaLight` has a physical emitting rectangle whose **edge is 2× the transform scale**, while RenderMan `PxrRectLight` has a physical emitting rectangle whose **edge is 1× the transform scale** (area ratio 4). Neither node type exposes width/height attributes; the emitting rectangle is determined by the transform and each plugin's unit-quad convention. Only the paired conventions "Arnold physical edge = 2 × scale" and "RenderMan physical edge = 1 × scale" reproduce both engines' laboratory probes, all 8 `real_cm` shapes, all 8 geometry-sweep conditions and the real-scene A–D renders.

The historical 1×1 cm lab factor `k = 1.0358568736784475` (measured `g_R/g_A`) conflated the physical-size mismatch with the true normalized unit difference:

- `C_R = g_R / K_avg(RenderMan 1×1 physical) = 0.1591549409745`
- `C_A = g_A / K_avg(Arnold 2×2 physical) = 0.1591435258186`
- `C_R/C_A = 1.0000717286853` (0.0072%) — the real normalized constant difference
- legacy `k = (C_R/C_A) × K_avg(1×1)/K_avg(2×2) = 1.0000717 × 1.035783 = 1.0358569`; decomposition residual `0.0%`

Therefore the old exposure offset `−log2(k) ≈ −0.0508 EV` (linear `1/k ≈ 0.9654`, about `−3.462%` brightness) was a geometry artifact and must not be applied after physical sizes are aligned. The normalized size-aligned conversion is:

- `PxrRectLight` transform scale: `xy = 2 × source aiAreaLight scale`, `z` unchanged;
- `areaNormalize = True`;
- `target intensity = 1`, `target exposure = source exposure − log2(C_R/C_A)` (offset `−0.0001035 EV` for source intensity 1), or equivalently `J_R = J_A / 1.0000717`.

### 2.2 Reference area versus physical area (no double compensation)

- **Reference area `area_cm2`** is the nominal rectangular area in the source/Arnold transform-scale convention (`width_cm × height_cm`, relative to the 1×1 cm reference light; default `1.0`). For a converted RenderMan light this equals the source light area.
- **Physical area `physical_area_cm2`** is the actual `PxrRectLight` emitting rectangle after size mapping: `reference_area_cm2 × 4` (`scale_multiplier.x × scale_multiplier.y = 2 × 2`). For a 5×5 cm reference light the physical area is 100 cm² (10×10 cm `PxrRectLight`).
- The CLI accepts `--area-cm2` (legacy alias) or `--reference-area-cm2` for the reference area, and `--physical-area-cm2` for the actual emitting area. The two forms are mutually exclusive; supplying `physical_area_cm2` converts it back by dividing by 4 once and never applies the ×4 size factor again. Passing both raises an error to prevent double compensation. `--physical-area-cm2 100` and `--reference-area-cm2 25` yield the same conversion.

### 2.3 Modes, calibration and status (measured vs derived)

`PxrRectLight` exposes `intensity`, `exposure` (base 2), `areaNormalize` (fresh-node default `False`), `lightColor`, `diffuse`, `specular`. Lab 1×1 cm calibration (white light, 4×4 cm diffuse card, 256×256, direct only) measured `g_renderman = 0.003741831806222641` in both modes (at unit area both modes coincide):

| Mode / token | `areaNormalize` | Area behavior | `arnold_per_effective` (reference-area semantics unless noted) | Measurement status |
|---|---|---|---|---|
| `normalized` / `renderman_normalized` | `True` | `p = 0` (area-normalized) | `1.0000717286853` (size-aligned normalized constant `C_R/C_A`) | **measured + validated** by controlled source-exposure renders, formal constant-exposure real-size 8 shapes, geometry sweep 8 conditions and real-scene A–D (`measurement_status=measured_validated`, `directly_validated=true`) |
| `default` / `renderman` | `False` (fresh default) | `p = 1` (brightness scales with physical area) | `4.0002869147412 = 4 × C_R/C_A` per 1 cm² reference area | **measured + validated** after supplementary closure: 8 real-size areas (`6.25–400 cm²` reference, `25–1600 cm²` physical) and 8 geometry-sweep conditions at `areaNormalize=False` (`measurement_status=measured_validated`, `directly_validated=true`; earlier `derived_unverified` retained in `previous_status`) |

- The normalized constant is **not** copied onto the default mode: the default scale includes the measured reference-to-physical factor 4 and is independently measured and validated across multiple areas and geometry conditions. Both modes now report `measurement_status=measured_validated`, `directly_validated=true` in `data/mapping.json#renderers.renderman.scales`, registry `calibration_status`, `data/area_modes.json#renderers.renderman` and `python -m light_lab renderers --json`; the prior `derived_unverified` status is preserved as `previous_status` for history.
- Through-origin calibration residual max relative error is `1.6976e-7` in both modes; free-law intensity exponent `0.999999980`, exposure coefficient `0.693147167` (implied base `1.999999974`, max relative residual `8.57e-8`).
- Size probes at 0.5×/2× transform scale: normalized predictions `K_avg(1×1 units)` relative to unit are `1.009050` / `0.965453` (observed `1.009050` / `0.965453`); default predictions including area (`scale² × avg ratio`) are `0.252262` / `3.861813` (observed `0.252262` / `3.861814`); historical Arnold (physical 2×scale) predicts `1.035783` / `0.879495` vs observed `1.035759` / `0.879587` (residuals `−0.0023%` / `+0.0104%`).
- The historical 12-frame lab validation at the same 1×1 transform scale (`case_count=12`, max absolute error `1.0569e-5%` vs `g_arnold × target`) remains preserved in `data/validation.json#renderers.renderman` with `scope_status=historical_same_transform_scale_1x1_lab_validation`; it validates native intensity/exposure linearity at the historical reference scale and is not a size-aligned conversion proof.
- `data/calibration_fit.json#per_renderer.renderman` carries the full lab raw records, fits, probes, numeric kernel derivation, `size_alignment`, merged mapping scales and the historical `historical_published_summary`.

CLI examples (offline, no render):

```powershell
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman_normalized
# measured/validated normalized mode: exposure ≈ -0.00010348, area-independent, xy scale ×2 mapping required
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman --reference-area-cm2 25
# measured/validated default mode: reference area 25 cm² -> physical area 100 cm², exposure ≈ -6.6439597
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman --physical-area-cm2 100
# identical result without applying ×4 again
python -m light_lab renderers --json
```

## 3. Real-size `real_cm` correction: before/after measured comparison

Scene: 10×10 cm diffuse card, light ~34.4 cm away, 256×256, direct only, 8 rectangular shapes (`2.5–20 cm` reference sides; reference area `6.25–400 cm²`, physical converted area `25–1600 cm²`, aspects 1:1/4:1/1:4). All rows compare RenderMan mean luma with frozen historical Arnold (`data/real_size_validation.json` legacy top-level). Four controlled runs reuse 24 research frames: formal same-scale legacy baseline, only exposure removed (`scale 1×`, source exposure), only size fixed (`scale 2×`, formal exposure), joint (`scale 2×`, source exposure). The supplementary closure adds 16 new frames (not repeating the prior 24): 8 normalized formal constant-exposure frames and 8 size-aligned default `areaNormalize=False` multi-area frames, both at xy scale ×2, z unchanged, with reference area mapped to physical area ×4 once.

| Shape | Ref. area cm² | Physical area cm² | Before legacy normalized | Only exposure (1×, source exp) | Only size (2×, formal exp) | Joint measured (2×, source exp) | Formal prediction (pre-supplement, derived) | Spatial Pearson (joint) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| sq2p5 | 6.25 | 25 | −2.9745% | +0.5046% | −3.4754% | −0.0143% | −0.0215% | 0.999870 |
| sq5 | 25 | 100 | −1.4853% | +2.0471% | −3.4766% | −0.0155% | −0.0227% | 0.999900 |
| sq10 | 100 | 400 | +4.2915% | +8.0310% | −3.4823% | −0.0215% | −0.0287% | 0.999868 |
| sq20 | 400 | 1600 | **+24.9863%** | +29.4680% | −3.4867% | **−0.0261%** | −0.0332% | 0.999688 |
| rect10×2p5 | 25 | 100 | +0.6742% | +4.2840% | −3.4755% | −0.0144% | −0.0216% | 0.999911 |
| rect2p5×10 | 25 | 100 | +0.6157% | +4.2234% | −3.4813% | −0.0204% | −0.0276% | 0.999843 |
| rect20×5 | 100 | 400 | +11.5858% | +15.5869% | −3.4831% | −0.0223% | −0.0295% | 0.999756 |
| rect5×20 | 100 | 400 | +11.4413% | +15.4372% | −3.4851% | −0.0244% | −0.0316% | 0.999792 |

Supplementary direct formal-exposure and default-mode closure (16 new frames; xy scale ×2, z = 1 readback, `areaNormalize` true/false readback verified):

| Shape | Normalized formal exposure measured | Default `areaNormalize=False` multi-area measured | Default vs normalized difference | Spatial Pearson (normalized) |
|---|---:|---:|---:|---:|
| sq2p5 | −0.02148% | −0.02148% | 0.0% | 0.999870 |
| sq5 | −0.02271% | −0.02271% | 0.0% | 0.999900 |
| sq10 | −0.02869% | −0.02869% | 0.0% | 0.999868 |
| sq20 | **−0.03324%** | **−0.03324%** | 0.0% | 0.999688 |
| rect10×2p5 | −0.02162% | −0.02162% | 0.0% | 0.999911 |
| rect2p5×10 | −0.02758% | −0.02758% | 0.0% | 0.999843 |
| rect20×5 | −0.02950% | −0.02950% | 0.0% | 0.999756 |
| rect5×20 | −0.03157% | −0.03157% | 0.0% | 0.999792 |

- Before: legacy same-scale max absolute error `24.9863%` (`sq20`). After controlled joint measurement: max absolute meanY error `0.0261%` (`sq20`), mean `0.0199%`, spatial Pearson `0.999688–0.999911`, scaled mean absolute luma residual `0.028%–0.122%`. Pre-supplement formal prediction (derived) was `0.0332%` max; the supplementary formal normalized and default renders independently measured **`0.0332%` max absolute** (`0.033236%` at sq20; mean `0.0270%`), spatial Pearson `0.999688–0.999911`, and default and normalized mean luma agree to `0.0%` for every shape.
- Formal normalized and default cases verified reference areas `6.25–400 cm²` -> physical areas `25–1600 cm²`; all scale readbacks had `z=1` and `xy=2×reference`, max exposure readback error `1.91e-7` (normalized) / `4.97e-8` (default); audit flags all true in `supplementary_audit` (16 renders, 8 logs each run, 20 threads observed, preflight verified).
- Factorization: exposure factor `1.0358569` for every shape (removing the absorbed `k`), size factor shape-dependent `0.772191–0.994837`; product closure residual ≤ `1.77e-9`.
- Numeric Lambert kernel cross-check (reference physical arguments: legacy RM `w×h` vs Arnold `2w×2h`; corrected RM `2w×2h`): legacy numeric prediction residual `−0.0215%` to `−0.0333%`, matching the formal constant prediction across all 8 shapes; lab/real_cm absolute model residual of the same-scale runs is `−0.2196%` to `−0.2202%` (RM) and `−0.1865%` to `−0.1985%` (Arnold), largely cancelling in the cross ratio.
- Data: `data/real_size_validation.json#renderers.renderman` (`before_formal_normalized`, `controls`, `factors`, `corrected_formal_mapping_prediction`, `normalized_formal_exposure_measured`, `default_size_aligned_measured`, `numeric_geometry`, `offline_audit`, `supplementary_audit`, `historical_before_size_correction`, `cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`, `derived_size_aligned_cases`). `areaNormalize` mode internal scaling is exact (`default per-effective / normalized per-effective = physical area`, max relative error `6.2e-6%` in legacy section).

## 4. Geometry derivation and applicability bounds

The direct-diffuse kernel for a Lambert receiver `P` and a uniform rectangular emitter `L` is `K(P) = ∫_A cosθ_L cosθ_R / r² dA`. 24×32 Gauss–Legendre quadrature matches 32×48 to relative difference < `1e-12`; the average kernel `K_avg = K/A` times the normalized constant gives `Y/J`. Lab `C_R/C_A` is derived from the measured `g_R`/`g_A` and kernels (`0.023510623/0.022698415 = 1.035783` geometry ratio times `1.0000717` = legacy `1.0358569`).

For the existing same-scale geometry sweep (40×40 cm card, 3 cm orthographic view, direct only, 8 conditions: reference 2×2 cm at 8 cm 0°, distance 4/16 cm, area 1/16 cm², incidence 0°/30°/60°/75°), the measured legacy ratio vs Arnold is predicted by `(C_R/C_A) × K_avg(RM side) / (K_avg(ARN 2×side) × k_legacy)` with max absolute residual **`0.0073%`** (shape-normalized residual max `0.0056%`):

| Condition | Measured legacy ratio to Arnold | Numeric legacy ratio | Numeric residual | Corrected normalized measured | Corrected default measured |
|---|---:|---:|---:|---:|---:|
| ref_side2_d8_a0 | 1.01947621 | 1.01949968 | −0.0023% | −0.00214% | −0.00213% |
| side2_d4_a0 | 1.13287719 | 1.13295967 | −0.0073% | −0.00665% | −0.00664% |
| side2_d16_a0 | 0.98013573 | 0.98010347 | +0.0033% | +0.00332% | +0.00333% |
| side1_d8_a0 | 0.97918710 | 0.97915906 | +0.0029% | +0.00287% | +0.00289% |
| side4_d8_a0 | 1.16998532 | 1.17006509 | −0.0068% | −0.00629% | −0.00629% |
| side2_d8_a30 | 1.02186654 | 1.02189254 | −0.0025% | −0.00242% | −0.00242% |
| side2_d8_a60 | 1.02734797 | 1.02738862 | −0.0040% | −0.00388% | −0.00387% |
| side2_d8_a75 | 1.02966763 | 1.02967547 | −0.0008% | −0.00067% | −0.00067% |

With corrected mapping (`RM physical side = 2×side`, `J_R = J_A/(C_R/C_A)`), the normalized numeric prediction is `1.0`; the previously derived table is now confirmed by 16 new corrected sweep renders (8 normalized + 8 default, xy×2, z=1 readback, `areaNormalize` true/false). Measured max absolute error vs frozen Arnold: normalized `0.00665%`, default `0.00664%`; mean `0.00353%`; max normalized-vs-default difference `1.59e-5%`; measured-minus-numeric-model residual max `0.00064%` (both modes). Default mode exposures varied with reference area as required (`4 cm²` -> `1.584859`, `1 cm²` -> `3.584859`, `16 cm²` -> `−0.415141`), applying the area factor once. No prior same-scale sweep was repeated; status `measured_validated_both_modes`. The old same-scale axis variation (area `−3.951%..+14.763%`, distance `−3.859%..+11.123%`, angle `+0.234%..+1.000%`) remains fully explained by the size convention. Data: `data/area_geometry.json#renderers.renderman` (`modes`, `size_correction`, `size_aligned_correction_sweep`, `summary`, `cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`).

## 5. Real-scene A–D correction: before/after measured comparison

Derived read-only copy of `light_conversion_reference.ma` (external source SHA-256 `b880ddf464b845c6eab966526099de3025dc7f999a24c1a0718324630f337c6a`, unchanged before/after), only `|GEO|lambert` (6 meshes), neutral `lambert1` (`color=0.5`, `diffuse=1.0`, incandescence/ambient `0`), `|CAMERAS|CAM_renderShape`, 960×540 frame 1, direct lighting only (GI off), 3 lights Key/Fill/Rim (reference areas 12.96/17.64/3.24 cm²; corrected physical RenderMan areas 51.84/70.56/12.96 cm²; source exposures 7.8/5.35/8.5; colors unchanged). Before: same-scale legacy conversion with `k=1.0358569`. After controlled: xy scale ×2 + source exposure with `areaNormalize=True`; the pre-supplement formal constant prediction divides the joint mean by `C_R/C_A` (derived). Supplementary closure adds 4 actual formal renders using `scripts/run_renderman_real_scene.py`/`scripts/renderman_real_scene_build.py`: xy×2, z=1 unchanged, `areaNormalize=True`, exposure = source exposure − log2(C_R/C_A).

| Condition | Before formal published | Only exposure (1×, source exp) | Only size (2×, formal exp) | Joint measured (2×, source exp) | Formal prediction (pre-supplement) | Formal measured (supplementary) | Spatial Pearson (formal measured) |
|---|---:|---:|---:|---:|---:|---:|---:|
| A Key | +11.3652% | +15.3584% | −3.4799% | **−0.0190%** | −0.0262% | **−0.0262%** | 0.999946 |
| B Fill | **+44.2503%** | +49.4226% | −3.4742% | **−0.0130%** | −0.0202% | **−0.0202%** | 0.999900 |
| C Rim | −5.4048% | −2.0129% | −3.4704% | **−0.0091%** | −0.0163% | **−0.0163%** | 0.999923 |
| D Key+Fill+Rim | +7.7024% | +11.5680% | −3.4769% | **−0.0158%** | −0.0230% | **−0.0239%** | 0.999739 |

- Before max absolute meanY difference `44.2503%` (B Fill). After controlled max absolute `0.0190%` (A), mean `0.0142%`, spatial Pearson `0.999739–0.999946`, scaled mean absolute luma residual `0.28%–1.06%`. Supplementary formal renders measured max absolute `0.0262%` (A; B −0.0202%, C −0.0163%, D −0.0239%), mean `0.0217%`, spatial Pearson `0.999739–0.999946`, scaled mean absolute luma residual `0.28%–1.06%`; D differs from the pre-supplement derived prediction by 0.0009 percentage point from the new independent 64-spp sampling sequence. Formal audit verified conversion factor `1.0000717`, source scene SHA unchanged, all lights applied xy×2/z=1, `areaNormalize=True`, exact formal exposures, single mapping (no double compensation) and 20-thread logs (`supplementary_audit`, 4 renders). Default mode was not rendered in real scene A–D; it is validated by multi-area real-size and geometry sweeps.
- Factorization: exposure factor at 1× `1.0358569–1.0358913` (D channels slightly differ because of per-light size factors), size factor `0.866699/0.669155/1.020449/0.896201` (A/B/C/D), product closure residual ≤ `3.2e-5%`. Fill B has the largest transform scale (4.2) and shortest distance (6.99 cm), so the same nominal scale gave the largest mismatch (`+44.25%`); after size alignment all conditions share the uniform residual.
- Mean-level additivity `D−(A+B+C)`: before mean absolute `0.00261`; after joint `0.00328` (64 spp sampling texture). Isolation `intensity_zero` vs `hide_others`: A/B/C mean relative difference `0%/1.2e-6%/1.3e-6%` and scaled mean absolute luma residual `0/1.6e-8/2.4e-8`; D mean difference `+0.0027%`, scaled mean absolute luma residual `0.58%` (light-order resampling), confirming inactive `intensity=0` lights contribute nothing measurable.
- Research runner note: controlled research runs multiplied the light transform x/y/z scale by 2 (z also 2); `PxrRectLight` emits from its local XY plane so z scale does not affect the emitting rectangle. The formal mapping keeps z unchanged; the controlled runs therefore validate the xy size correction. Existing formal build script `scripts/renderman_real_scene_build.py` applies xy×2, z unchanged, `areaNormalize=True`, `exposure = source exposure − log2(C_R/C_A)`.
- Data: `data/real_scene_validation.json#renderers.renderman` (`conditions` including `formal_exposure_measured`, `conversion.measured_validation_status`, `size_mapping`, `reference_vs_physical_area`, `additivity` including formal run, `isolation_intensity_zero_vs_hide_others`, `summary.after_formal_exposure_measured`, `run_artifacts`, `offline_audit`, `supplementary_audit`, `historical_before_size_correction`).

## 6. Dome light (unchanged: no size mapping issue)

- **Wiring and brightness:** `PxrDomeLight` uses `intensity` × `2^exposure` with `lightColor` (no `normalize` switch). Constant and HDRI measurements use the 256×256 lab diffuse card, direct only. Native `PxrDomeLight.lightColorMap` with an equirectangular path and `colorMapGamma=(1,1,1)` is used for the supplied 8k HDR.
- **Constant domes:** white h-luma `0.500001871` (`+0.000374%` vs historical Arnold `0.5`); colored `(0.8, 0.35, 0.15)` h-luma `0.215615807` (`+0.000386%` vs Arnold `0.215614975`), channel-normalized per-channel h ≈ `0.5000019`; linearity residuals `<1e-9`.
- **HDRI (`brown_photostudio_07_8k_adj.hdr`, 8192×4096, SHA-256 `473b16b4…69137bb9`, color space label `Linear Rec.709 (sRGB)`):** h-luma `0.216311352`, `+0.2702%` vs historical Arnold `0.215728375` and `−0.0223%` vs historical V-Ray `0.216359686`.
- **HDRI orientation:** `PxrDomeLight` rotation baseline `−90.0°`; at world yaw `0°`/`30°` vs frozen historical V-Ray PFMs luma Pearson `0.997845`/`0.994958`, L1 relative difference `2.71%`/`1.87%`; rotating `0°→30°` drops same-engine luma Pearson to `0.1079` (historical Arnold `0.1081`). Data: `data/dome_calibration.json#renderers.renderman`; merged dome cases in `data/dome_illumination_cases.json` (72 = 60 legacy + 12 RenderMan) and `data/dome_orientation_cases.json` (8 = 6 legacy + 2 RenderMan); the dome position in `data/area_modes.json#renderers.renderman` records RenderMan modes alongside legacy area modes.

## 7. Merged data layout, scripts and compatibility

The 15 former RenderMan-parallel JSON files were merged by experiment type into shared public `data/` files under namespaced sections; all legacy Arnold/Redshift/V-Ray fields, values, coefficients and semantics are preserved byte-for-value offline against Git HEAD, and the redundant parallel copies were removed:

| Former RenderMan file | Merged location in shared public data |
|---|---|
| `calibration_renderman.json` | [`../../data/mapping.json`](../../data/mapping.json) `renderers.renderman` (`size_mapping`, `scales.default/normalized`, statuses, legacy factor) |
| `renderman_calibration.json` | [`../../data/calibration_fit.json`](../../data/calibration_fit.json) `per_renderer.renderman` (raw lab, fits, probes, `size_alignment`, `summary`, legacy summary, convenience `free_law`/`through_origin`) |
| `renderman_validation.json` + cases | [`../../data/validation.json`](../../data/validation.json) `renderers.renderman`; [`../../data/validation_cases.json`](../../data/validation_cases.json) appended 12 RenderMan cases after 20 legacy cases (RenderMan calibration cases also appended to [`../../data/calibration_cases.json`](../../data/calibration_cases.json) via the generic generator). |
| `renderman_real_size_validation.json` + default/normalized cases | [`../../data/real_size_validation.json`](../../data/real_size_validation.json) `renderers.renderman` (before/after shapes, controls, factors, derived prediction, `cases.default/normalized`, `derived_size_aligned_cases`, `historical_before_size_correction`, `offline_audit`) |
| `renderman_geometry.json` + default/normalized cases | [`../../data/area_geometry.json`](../../data/area_geometry.json) `renderers.renderman` (`modes` same-scale measured, `size_correction` numeric derivation, `summary`, `cases`, legacy `modes` untouched) |
| `renderman_dome.json` + illumination/orientation cases | [`../../data/dome_calibration.json`](../../data/dome_calibration.json) `renderers.renderman`; cases appended to [`../../data/dome_illumination_cases.json`](../../data/dome_illumination_cases.json) and [`../../data/dome_orientation_cases.json`](../../data/dome_orientation_cases.json) |
| `renderman_real_scene_validation.json` | [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) `renderers.renderman` (before/after A–D, conversion, additivity, isolation, artifacts, `offline_audit`, `historical_before_size_correction`) |
| `renderman_provenance.json` | [`../../data/provenance.json`](../../data/provenance.json) `renderers.renderman` (runtime, frozen inputs, outputs, validation scope, reproduction) |
| `area_modes` RenderMan view | [`../../data/area_modes.json`](../../data/area_modes.json) `renderers.renderman` (mode behavior/status, reference-to-physical factor, real-size summary) |

- **Config and adapter:** `config/renderers/renderman.json` declares `experiment_opt_in: true`, `calibration: {format: mapping_v2, file: data/mapping.json}` with keys `renderman_default`/`renderman_normalized`, `PxrRectLight` `size_mapping` (`scale_multiplier x/y/z = 2/2/1`, reference-to-physical area factor 4), `PxrDomeLight`, `PxrDiffuse`, RIS direct settings, 20-thread guard, `exact_image_file`, `maya_versions: ["2027"]`; `light_lab/adapters/renderman.py`, `light_lab/renderman_runtime.py`, `light_lab/renderman_support.py`, `light_lab/renderman_size.py` (shared merge helper `light_lab/curated_store.py` is renderer-agnostic). Tokens `renderman`/`renderman_normalized` remain in `config/renderers.json`.
- **Old commands never select RenderMan implicitly:** renderers declaring `experiment_opt_in` are excluded from default experiment selection and default `run_experiment.py`/`run_dome_experiment.py` renderer lists; `--renderers renderman` is required to run RenderMan experiments. Default `cases` generation, `generate_validation_cases.py` and `generate_dome_cases.py` preserve the other renderer entries when writing shared case files. `scripts/analyze_renderman.py` writes only RenderMan namespaces; legacy analyzers/builders (`build_curated_data.py`, `analyze_real_size.py`, `analyze_area_modes.py`, `analyze_area_geometry.py`, `analyze_dome_calibration.py`) preserve existing `renderers`/`per_renderer.renderman` namespaces when regenerating shared files.
- **Remaining RenderMan-only files:** config `config/renderers/renderman.json`; Python modules `light_lab/adapters/renderman.py`, `light_lab/renderman_runtime.py`, `light_lab/renderman_support.py`, `light_lab/renderman_size.py`; scripts `scripts/analyze_renderman.py`, `scripts/renderman_supplement_cases.py`, `scripts/renderman_real_scene_build.py`, `scripts/run_renderman_real_scene.py`; tests `tests/test_renderman.py`; docs `docs/renderman/README.md`/`README_zh.md`. No RenderMan-only data JSON remains.
- **Offline tests:** `tests/test_renderman.py` covers registry/config/status, CLI reference-vs-physical area and double-compensation rejection, numeric constant derivation, merged-data legacy preservation, size-correction before/after values and provenance hygiene; `python -m unittest discover -s tests` passes 117 offline tests.

Reproduction methods (offline, no render; replace `<...>` placeholders with preserved run directories):

```powershell
# Generate supplementary case JSON files from shared data/config into a user-selected directory (no render)
python scripts/renderman_supplement_cases.py --out-dir <rm-supplement-cases-dir>

# Supplementary closure commands actually used (sequential, explicit opt-in, Maya 2027, 20-thread preflight/log guard;
# replace placeholders with chosen ignored run dirs; never run these in parallel)
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_normalized_formal.json --renderers renderman --renderman-area-normalize true --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-normalized-formal-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/geometry_size_aligned_normalized_formal.json --renderers renderman --renderman-area-normalize true --maya-version 2027 --scene-profile geometry --out-dir <rm-geometry-normalized-formal-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/geometry_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile geometry --out-dir <rm-geometry-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_renderman_real_scene.py --source-scene <path-to-light_conversion_reference.ma> --out-dir <rm-real-scene-formal-run> --historical-arnold-renders <path-to-historical-arnold-exr-dir> --overwrite

# Re-curate all RenderMan shared namespaces from preserved isolated run directories (no rendering)
python scripts/analyze_renderman.py --calibration-default <rm-cal-default-run> --calibration-normalized <rm-cal-normalized-run> --validation-run <rm-validation-run> --real-size-default <rm-real-size-before-default-run> --real-size-normalized <rm-real-size-before-normalized-run> --real-size-only-size <rm-real-size-scale2x-formal-exp-run> --real-size-only-exposure <rm-real-size-scale1-source-exp-run> --real-size-joint <rm-real-size-scale2x-source-exp-run> --real-size-normalized-formal <rm-real-size-normalized-formal-run> --real-size-default-aligned <rm-real-size-default-aligned-run> --real-size-arnold-pfm-dir <frozen-arnold-real-size-pfm-dir> --geometry-default <rm-geometry-default-run> --geometry-normalized <rm-geometry-normalized-run> --geometry-normalized-formal <rm-geometry-normalized-formal-run> --geometry-default-aligned <rm-geometry-default-aligned-run> --real-scene-run <rm-real-scene-before-run> --real-scene-only-size <rm-real-scene-scale2x-formal-exp-run> --real-scene-only-exposure <rm-real-scene-scale1-source-exp-run> --real-scene-joint <rm-real-scene-scale2x-source-exp-run> --real-scene-hide <rm-real-scene-scale2x-source-exp-hide-run> --real-scene-formal <rm-real-scene-formal-run> --historical-real-scene-arnold-pfm-dir <frozen-arnold-real-scene-pfm-dir> --dome-illumination <rm-dome-illumination-run> --dome-orientation <rm-dome-orientation-run> --historical-orientation-pfm-dir <frozen-vray-orientation-pfm-dir> --out-dir data

# Other future re-renders (not required by this delivery) remain explicit opt-in
python scripts/run_experiment.py --phase calibration --renderers renderman --maya-version 2027 --out-dir <rm-cal-run> --width 256 --height 256 --overwrite
python scripts/run_experiment.py --phase validation --renderers renderman --maya-version 2027 --out-dir <rm-validation-run> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --renderers renderman --maya-version 2027 --out-dir <rm-dome-run> --width 256 --height 256 --hdr <path-to-hdr> --hdr-color-space "Linear Rec.709 (sRGB)" --overwrite
```

Case inputs for `custom` phases remain in the merged data: `data/calibration_cases.json` (`renderer=renderman` entries), `data/validation_cases.json` (`renderer=renderman` entries), `data/real_size_validation.json#renderers.renderman.cases.default/normalized` and `derived_size_aligned_cases`, `data/area_geometry.json#renderers.renderman.cases.default/normalized`, `data/dome_illumination_cases.json` and `data/dome_orientation_cases.json` (`renderer=renderman` entries). Use explicit `--renderers renderman` and `--renderman-area-normalize true/false` when rerunning them; no legacy default command selects RenderMan.

## 8. Validation scope and limitations

- **Directly measured (isolated Maya 2027 / RenderMan 28 RIS, sequential, preflight readback + logs 20 threads):**
  - reused research: lab 1×1 calibration/size probes; 12-frame same-scale historical linearity validation; real-size 24-frame factor decomposition at xy×2 source exposure; real-scene 16-frame factorization and isolation; legacy same-scale geometry sweep; dome constant/HDRI/orientation.
  - supplementary closure (36 new frames, not repeating prior 40): 8 real-size normalized formal constant-exposure frames (xy×2, z=1, `areaNormalize=True`, max abs `0.0332%`); 8 real-size default `areaNormalize=False` multi-area frames (reference `6.25–400 cm²` -> physical `25–1600 cm²`, max abs `0.0332%`, default vs normalized `0.0%`); 16 corrected geometry-sweep frames in both modes (8 normalized + 8 default, max abs `0.00665%`/`0.00664%`, mode difference `≤1.59e-5%`); 4 formal real-scene A–D frames (xy×2, z=1, max abs `0.0262%`, spatial Pearson `0.999739–0.999946`, source scene unchanged, single mapping, no double compensation). All 36 new logs observed 20 render threads and passed preflight/readback audits.
- **Derived (not a substitute for measurement):** numeric Lambert kernel ratio derivation of `C_R/C_A` from measured lab `g_R/g_A` (used to anchor the constant, then directly validated by formal renders); historical same-scale pre-correction geometry sweep ratios and legacy `k` summary (explained numerically and retained as historical comparison only). No current conversion mode or corrected sweep remains marked `derived_unverified`; default real-scene A–D was not rendered (default conversion is directly measured in real-size multi-area and geometry sweeps).
- **Not measured:** indirect/GI, PBR/specular/textured/translucent materials, shadow/occlusion scenarios, animation, multiple cameras, non-rectangular light shapes, outdoor/HDRI interactions, GPU/XPU, other Maya/RenderMan versions, non-Windows platforms, and any re-render of Arnold/Redshift/V-Ray (their data and coefficients remain frozen). Remaining mean residual `−0.009%` to `−0.026%` controlled / `−0.016%` to `−0.033%` formal is within sampling noise plus the `0.0072%` constant offset; per-pixel 64 spp differences are sampling/integration texture, not a claim of pixel-exact equality; geometry residual ≤`0.00665%` matches numeric kernel model residual ≤`0.00064%` difference.
