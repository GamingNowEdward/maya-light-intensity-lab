# Rendering experiments and reproduction (headless Maya 2024 / 2027)

[中文](RENDERING_zh.md)

These experiments run entirely with **headless `mayapy` + headless batch `Render.exe`**; they never start, read or operate a user's foreground Maya client, and never modify existing user scenes, user preferences or any product repository. All intermediate artifacts are written only to user-selected experiment run directories. `--maya-version 2024|2027` selects the target Maya year (default `2024`).

## 1. Execution flow

`python scripts/run_experiment.py --phase <pilot|calibration|validation> --out-dir <run-dir>` executes in order (renderer validation, scene node/attribute/intensity-model and per-frame/batch render strategy are determined by `config/renderers.json`, per-renderer configs and `light_lab/registry.py`; actual Maya operations live in `light_lab/adapters/`; see [Renderer configuration and extension guide](RENDERERS.md) for adding a renderer):

Before any run directory is created or overwritten, `scripts/run_experiment.py`, `scripts/run_dome_experiment.py` and `scripts/run_lookdev_test.py` complete all early checks: argument validation; target version selection and strict versioned Windows tool resolution through `light_lab/maya_tools.py` (`--maya-version 2024|2027`, default `2024`, resolving `Maya<version>` `mayapy.exe`/`Render.exe`, `~/Documents/maya/<version>/Maya.env` and Arnold `maya<version>/bin/oiiotool.exe`, with optional explicit `--mayapy`, `--render-exe`, `--maya-env` and `--oiio` overrides and no cross-version fallback); loading and validating the complete case list (safe case IDs unique per renderer, registered capability-compatible renderer, finite numerical fields); renderer resolution and case matching; existence of `mayapy`, `Render.exe`, `oiiotool` and the build script (an explicitly supplied missing `Maya.env` fails; an absent auto-resolved `Maya.env` is tolerated and left uncopied); actual Maya version verification by starting `mayapy` in an isolated temporary profile and requiring `cmds.about(version=True)` to match the target year before overwrite; Dome HDRI presence and `oiiotool --info` inspection; and overwrite policy. A missing or unreadable HDRI, or an `oiiotool --info` nonzero return code, timeout or execution error, fails during preflight before any run directory is overwritten. Default `--renderers` selects only registered renderers with the matching Area/Dome experiment capability and at least one case in the selected cases; for example `probe_redshift_default` and `calibration_redshift_normalized` default to `redshift` only, a Dome case list defaults to the renderers present in it, and an explicitly selected renderer with no matching case fails immediately. `--overwrite` requires `.light_lab_run` and only then removes the old run directory; it refuses non-run directories and refuses when a case JSON or HDR input (or the lookDev source scene) lies inside the directory that would be deleted. Any preflight failure leaves existing run artifacts and sentinel files untouched. `run_experiment.py --extract-only` reads an existing run directory in place and bypasses render preflight, Maya version probing and deletion. Both independent `light_lab.extract` and `--extract-only` inherit the Maya version recorded in `<run-dir>/json/render_manifest.json` when `--maya-version` is omitted; legacy manifests without a recorded version default to 2024. An explicit `--maya-version` that conflicts with the manifest-recorded version fails before any PFM or `measurements_raw.json` output is written. Explicit `--oiio` (`--oiiotool` alias) still overrides the tool path when no conflicting version is requested. Creating a new run keeps its default `--maya-version 2024`. Manifests record `maya_version` (target), `maya_version_actual`, `maya_api_version_actual`, `tools` (resolved paths and `version-default`/`override` sources) and versioned `app_dirs`; build reports are re-checked against the target year after scene construction.

1. **Prepare isolated profiles**: create `app_build/<version>/Maya.env` and `app_render/<version>/Maya.env` under this run directory, copying `~/Documents/maya/<version>/Maya.env` or the explicit `--maya-env` file (used for Redshift plugin paths and other environment variables); point `MAYA_APP_DIR`, `TEMP`, `TMP`, `TMPDIR` at this run's isolated directory.
2. **Build scenes**: for each renderer invoke
   `mayapy -B light_lab/maya_build.py --renderer <r> --cases <cases_r.json> --scene-out scenes/<r>.ma --report-out json/build_report_<r>.json`,
   where `mayapy` is the resolved target-version interpreter.
   The build report contains Maya/plugin/OCIO versions, fresh light-node native defaults and enums, experiment-write readback, per-keyframe parameter readback, color management and renderer setting readback; its `environment.maya_version` must match the target year.
3. **Headless batch render**: after confirming no other `Render.exe`/`mayabatch.exe` is running, invoke
   `Render.exe -r <r> -cam <camShape> -s 1 -e <N> -im renders/<r>/raw scenes/<r>.ma`.
   Maya animation frames are output as `raw.0001.exr` … `raw.NNNN.exr`, with frame k strictly matching case k.
   **Redshift exception**: on this machine Redshift 2027.1.0 batch-rendering 11 frames hit an OptiX RT reset at frame 9 with wrong light state on later frames; therefore Redshift launches `Render.exe -s k -e k` separately per frame (independent process and log per frame), and outputs are renamed to `raw.0001.exr` … `raw.NNNN.exr`. This also prevents frames from depending on other frames' GPU cache state.
4. **Validate logs**: scan render logs for watermark / license failure markers (all empty here); require return code 0 and every expected EXR present.
5. **Extract statistics**: `light_lab/extract.py` resolves the default oiiotool from the target version (`Arnold/maya<version>/bin/oiiotool.exe`, overridable with `--oiio`, with `--oiiotool` retained as an alias; no cross-version fallback). When `--maya-version` is omitted it inherits the version recorded in the run's `json/render_manifest.json` (`maya_version`, falling back to `maya_version_actual`); legacy manifests without a recorded version default to 2024. An explicit `--maya-version` conflicting with the recorded version fails before writing any output. It then calls `oiiotool <frame>.exr -o <frame>.pfm` to convert to 32-bit float PFM, reads it with pure stdlib and computes full-frame, center-third and 5×5 patch linear luminance statistics; writes `json/measurements_raw.json`. Direct CLI usage: `python -m light_lab.extract --run-dir <run-dir> [--maya-version 2027] [--oiio <oiiotool.exe>]`.

## 2. Test scenes (identical geometry and camera across all three renderers)

The repository uses two scene profiles:

- `lab` (default): `1×1` reference light, 4×4 unit receiver plane, orthographic camera width 1.6, light at `(-2.8, 2.8, 3.5)` (distance about 5.3 units) — used for primary calibration/validation and 0.5×/1×/2× size probes.
- `real_cm`: `10×10 cm` receiver card, orthographic camera at `(0,0,35)` with width `10 cm`, light at `(-16, 12, 28)` (distance about 34.4 cm) — used for real-size area validation (light sizes 2.5–20 cm, rectangular aspects 4:1/1:4).

The following are shared settings of the `lab` reference scene; `real_cm` only replaces receiver/camera/light position and size, while renderer settings, pure-diffuse gray material (albedo 0.5), ACEScg, raw 32-bit float linear EXR, direct light only, 256×256, etc. are identical.

| Item | Setting |
|---|---|
| Receiver | 4×4 unit plane at `z=0`, normal `+Z`; pure diffuse, linear albedo `0.5` (no specular/reflection/refraction/emission) |
| Receiver material | Arnold `aiStandardSurface` (`base=1, baseColor=0.5, specular=0, transmission=0, subsurface=0, sheen=0, coat=0, emission=0`); Redshift `RedshiftMaterial` (`diffuse_weight=1, diffuse_color=0.5, diffuse_indirect=0, refl/refr/transl/sheen/coat/emission weight=0`); V-Ray `VRayMtl` (`color=0.5, diffuseColorAmount=1, reflectionColor=0, refractionColor=0`) |
| Camera | Orthographic camera at `(0,0,6)` looking along `-Z`, `orthographicWidth=1.6` (frame covers only the central 1.6×1.6 region of the receiver) |
| Area light | 1×1 unit rectangular area light (reference size), pure white `(1,1,1)`, position `(-2.8, 2.8, 3.5)`, local `-Z` axis aimed at origin; light body outside the orthographic camera frame |
| Environment | No sky dome, no other lights, no textures, no maps, no motion blur, no depth of field |
| Resolution | `256×256`, pixel aspect 1 |
| Working color space | OCIO `ACEScg` (`cmEnabled=True, renderingSpaceName=ACEScg`), OCIO config filename `cg-config-v2.1.0_aces-v1.3_ocio-v2.2.ocio` |
| Output | 32-bit float linear EXR, no tone mapping/color-management transform/auto exposure/output clamping |

### Key per-renderer settings

- **Arnold**: `defaultArnoldDriver.aiTranslator='exr'`, `halfPrecision=False`, `colorManagement=0`, `exrTiled=False`; `defaultArnoldRenderOptions`: `AASamples=5`, `enableAdaptiveSampling=False`, `lightSamples=4`, all GI depths and samples 0 (direct light only), `ignoreImagers=True`, denoise off, `use_sample_clamp=False`, `abortOnLicenseFail=True`; light `aiSamples=4`, `normalize=True`, `aiSpread=1`, `decayRate=2`.
- **Redshift**: `redshiftOptions`: `imageFormat=1` (EXR), `exrBits=32`, `exrCompression=4`, denoise/tonemap/post effects/color management off, `GIEnabled=False`, `unifiedMinSamples=16`, `unifiedMaxSamples=16`, `abortOnLicenseFail=True`; primary light experiments use the **fresh-node default** `normalize=False` (`--redshift-normalize false`, default), secondary comparison `normalize=True` uses `--redshift-normalize true` in a separate run; other settings `unitsType=0` (Image), `areaShape=0` (Rectangle), `areaSamples=16`, `areaSpread=1`, `decayType=0` (Inverse-square), `colorMode=0`. The primary calibration grid ceiling is kept below Redshift's output saturation threshold (measured output luminance ceiling about `21.1`, near the fp16 upper bound; e.g. `normalize=False, I=400, E=2` predicted brightness 23.1 is clipped to about 21.1).
- **V-Ray**: `vraySettings`: `imageFormatStr='exr'`, `imgOpt_exr_bitsPerChannel=32`, `imgOpt_exr_compression=3`, `cmap_type=0`, `cmap_gamma=1`, output clamping/auto exposure/DoF/motion blur off, `giOn=False`, `globopt_ray_maxIntens_on=False`, `useFixedSampler=True`, `fixedSubdivs=4`, `adaptiveSampling=False`, `samplerType=4`, `rtv_denoise=False`, `sRGBOn=False`; light `intensityMult` animatable, `uSize=1`, `vSize=1`, `units=0` (default/image), `shapeType=0` (Rectangle), `invisible=True`, `decayRate=2`, `noDecay=False`, `useRectTex=False`.

## 3. Case-to-frame mapping

Each case changes only the area light's intensity parameter and (size probes only) the uniform area-light transform scale `scaleX=scaleY=scaleZ`:

- Arnold: keyframe `areaLightShape.intensity`, `areaLightShape.exposure`; also record `aiExposure` readback (consistent with `exposure`).
- Redshift: keyframe `areaLightShape.intensity`, `areaLightShape.exposure`.
- V-Ray: keyframe `areaLightShape.intensityMult` (the "Intensity" scalar attribute of VRayLightRectShape in Maya).
- All renderers: keyframe `areaLight.scaleX/Y/Z` (1.0 for reference cases, 0.5 / 2.0 for size probes).

After creating all keyframes, the build script sets `currentTime` per frame and reads back values, numerically checking against requested values (intensity/exposure error < 1e-6 relative/absolute, scale error < 1e-6); build aborts on failure.

## 4. Measurement metrics and quality gates

- Metrics: full-frame `mean_luma` (scene-linear RGB converted to per-pixel luminance with Rec.709 weights `0.2126 R + 0.7152 G + 0.0722 B`, then averaged over the full frame), plus saved `mean_r/g/b`, center-third mean, min/max pixel values, 5×5 patch mean luminance and patch relative standard deviation.
- Quality gates: build readback passes; render return code 0; no watermark/license failure markers in logs; all EXR frames present and mapped one-to-one to cases; PFM resolution 256×256; all pixels finite (NaN/Inf is an error); full-frame mean luminance > 0.
- Failed/rejected renders never enter fit or validation data.

## 5. Reproduction commands

```powershell
python -m unittest discover -s tests
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
# generate the fixed validation case file data/validation_cases.json from calibration constants (committed)
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
# secondary comparison: Redshift explicit normalize=True
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
# real-size area validation (automatically uses real_cm scene, 24 frames: 8 shapes × 3 renderers)
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
# supplied lookDev scene derived-copy test (--source-scene <path-to-lookdev-scene> read-only, derived copies under <lookdev-run-dir>)
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
# Dome, area-mode and geometry sweeps (2026-12-23); replace placeholders with actual paths, pass HDRI through CLI only
python scripts/generate_dome_cases.py
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --hdr <path-to-hdr> --out-dir <dome-illumination-run-dir> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json --hdr <path-to-hdr> --out-dir <dome-orientation-run-dir> --width 256 --height 256 --overwrite
# exposure probe root must contain run_shader_em1/, run_shader_e1/, run_texture_em1/, run_texture_e1/
python scripts/analyze_dome_calibration.py --illumination-run <dome-illumination-run-dir> --orientation-run <dome-orientation-run-dir> --redshift-exposure-probe <redshift-exposure-probe-root> --out-dir data
python scripts/generate_area_mode_cases.py --out-dir <area-mode-case-dir>
# run each *_lab.json (lab) and *_real.json (real_cm) under <area-mode-case-dir> with run_experiment.py --phase custom;
# output subdirectories must be <area-modes-run-root>/<mode>_lab and <area-modes-run-root>/<mode>_real,
# <mode> in arnold_unnorm, vray_u1, vray_u2, vray_u3, vray_u4; Arnold adds --arnold-normalize false,
# V-Ray adds --vray-units <1..4>; --real-baseline-run points to the real_size phase run directory
python scripts/analyze_area_modes.py --run-root <area-modes-run-root> --real-baseline-run <real-size-run-dir> --out-dir data
python scripts/generate_area_geometry_cases.py --out-dir <area-geometry-case-dir>
# run each geometry_<mode>.json with run_experiment.py --phase custom --scene-profile geometry;
# output subdirectories must be <area-geometry-run-root>/geometry_<mode> (9 mode keys)
python scripts/analyze_area_geometry.py --run-root <area-geometry-run-root> --out-dir data
```

`run_experiment.py` supports `--phase custom --cases-json`, `--arnold-normalize true/false`, `--redshift-units 0..4`, `--vray-units 0..4` and `--scene-profile geometry`. Default renderer selection follows the actual phase cases: `probe_redshift_default` and `calibration_redshift_normalized` default to `redshift` only (the explicit `--renderers redshift` in the secondary command remains equivalent), while mixed phases default to the Area experiment renderers present in their case lists. The raw runs above live in user-selected run directories (not committed, ignored by `.gitignore`); full results and methods are in [Dome, area-mode and geometry calibration](dome-area-calibration/README.md).

All headless runners keep Maya 2024 as the default; select Maya 2027 or replace individual tools with explicit overrides:

```powershell
# Maya 2027 target using version-resolved tools (no cross-version fallback)
python scripts/run_experiment.py --phase pilot --renderers arnold --maya-version 2027 --out-dir <maya2027-run-dir> --overwrite
# Optional explicit tool overrides (any runner)
python scripts/run_experiment.py --phase custom --cases-json <cases.json> --renderers arnold --maya-version 2027 --mayapy <mayapy.exe> --render-exe <Render.exe> --maya-env <Maya.env> --oiio <oiiotool.exe> --out-dir <maya2027-run-dir> --overwrite
python scripts/run_dome_experiment.py --cases <cases.json> --hdr <path-to-hdr> --maya-version 2027 --out-dir <dome-run-dir> --overwrite
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir> --maya-version 2027
# Omit --maya-version to inherit the manifest version (legacy manifests default to 2024); explicit conflicts fail before writing
python -m light_lab.extract --run-dir <run-dir> --maya-version 2027 --oiio <oiiotool.exe>
python scripts/run_experiment.py --phase pilot --extract-only --maya-version 2027 --out-dir <existing-run-dir>
```

### lookDev scene derived-test notes

`scripts/run_lookdev_test.py` opens `lookDev_v01_1_ARN.mb` specified by `--source-scene` read-only and generates three derived `.mb` files under `<lookdev-run-dir>/scenes/` (never writing back to the source scene). Before overwriting a marked run directory it performs the same version/tool preflight (including the `mayapy` version probe) and refuses a run directory containing the source scene; its manifest records the same version fields and its isolated profiles use `app_build/<version>` / `app_render/<version>`.

- Disconnect color texture connections on the 3 area lights and set pure white `(1,1,1)`; delete the dome light and missing dome HDR/texture nodes; replace the materials on all 3 meshes with pure-diffuse gray (albedo 0.5, each renderer's native material).
- Keep the actual transforms of the original 3 area lights (`lgt_fill / lgt_key / lgt_rim`): world position, rotation and `50×50 cm` scale (`area_cm2=2500`).
- Arnold source parameters: exposure uniformly `-2` stops relative to the scene originals (`14.0 / 15.5 / 19.0`, `intensity=1`, `normalize=True`) to avoid Redshift's ~`21.1` output saturation; Redshift/V-Ray target lights are converted per light with the area-aware model (`Redshift default I=1, E≈0.712/2.212/5.712`; `V-Ray intensityMult≈1.636/4.626/52.338`) and native lights are created at the same positions.
- Render at `500×400`, raw 32-bit float linear EXR, direct light only, no denoise/tone map/clamp; same camera `cameraShape1`. Compare full-frame mean luma and 5×5 patch means across the three renderers.

- The user-selected run directory is ignored by `.gitignore`; generated outputs are written only to the run directory, and `data/` is written explicitly by `build_curated_data.py` (legacy three-renderer data) and `analyze_renderman.py` (RenderMan namespaces) without overwriting other engines' data.
- Windows installation paths are resolved by `--maya-version` in `light_lab/maya_tools.py` (`mayapy.exe`, `Render.exe`, `~/Documents/maya/<version>/Maya.env`, Arnold `maya<version>/bin/oiiotool.exe`), with explicit `--mayapy`, `--render-exe`, `--maya-env` and `--oiio` overrides; `light_lab/extract.py` uses the same versioned oiiotool resolution (`--oiio`, legacy alias `--oiiotool`) and inherits the manifest-recorded version when `--maya-version` is omitted (legacy data defaults to 2024; explicit conflicts fail before writes). Tools are never auto-searched or installed, and a missing tool never falls back to another Maya version. The actual Maya version is probed via `mayapy` before overwrite and re-checked from build reports; `Render.exe` and `oiiotool.exe` are not independently version-probed, so their default paths rely on version selection and explicit overrides are user-supplied.
- Measured run environment (historical data): Maya 2024 (API 20240200), Windows 10.0.26300, Arnold 7.4.5.2 / MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7 (logs 7.40.02 / core 7.40.01).

### Maya 2027 support and smoke verification

All Area, Dome, lookDev and extraction entry points support `--maya-version 2027` and the explicit tool overrides. Historical constants and measured records remain Maya 2024 data; no Maya 2027 re-calibration has been performed. On the current machine with Maya 2027 (actual version `2027`, API `20270300`, MtoA `5.6.4`) and Arnold `maya2027` oiiotool, a one-frame synthetic Area smoke test (one Arnold case, `intensity=100`, `exposure=0`, 64×64, built and rendered in a fresh isolated temporary directory with a copied 2027 `Maya.env`) completed scene build, `Render.exe` batch render and EXR→PFM extraction: requested/actual Maya `2027`/`2027`, one measurement with full-frame mean luma `0.3612221816`, no watermark/license hits, and the user's `Documents/maya/2027/Maya.env` SHA-256 remained unchanged. A matching run without `--maya-version` (default Maya 2024, API `20240200`, MtoA `5.5.6.2`) also completed with requested/actual `2024`/`2024`, the same mean luma `0.3612221816`, and an unchanged `Documents/maya/2024/Maya.env` SHA-256. These smoke runs cover only the synthetic Area/Arnold path; Dome illumination/orientation, derived lookDev scenes, Redshift and V-Ray were not smoke-tested. Extraction version inheritance, conflict rejection and explicit `--oiio` overrides are covered by the offline test suite.

### RenderMan 28.0 / Maya 2027 rendering notes

RenderMan is supported on the Maya 2027 path only (`config/renderers/renderman.json` declares `maya_versions: ["2027"]`) and uses the existing registration/adapter/runner framework and writes results into shared `data/` renderer namespaces while preserving historical fields:

- **Headless renderer description:** `scripts/run_experiment.py`, `scripts/run_dome_experiment.py` and `scripts/run_renderman_real_scene.py` add the RenderMan `etc` directory resolved from `RMANTREE`/Pixar install root to `MAYA_RENDER_DESC_PATH` for the isolated render process; `Render.exe -r renderman` loads RenderMan for Maya 28.0 (`RenderMan_for_Maya.py`).
- **Output and dispatch:** RenderMan writes exact `-im` paths without frame suffixes, so `plugin.exact_image_file=true` and one frame per `Render.exe` process are used; each process outputs a 32-bit float linear EXR (`d_openexr`, `exrpixeltype=float`), and extraction remains the shared oiiotool EXR→PFM path.
- **CPU thread limit:** `renderer_settings.thread_limit=20` is preflight-checked via build-report readback of the isolated pre-render hook (`preRenderMel`/`preMel` append `-numThreads 20` in the render process only), and every render log is monitored/validated for the observed `20 render threads` line. Missing or >20 evidence fails the run; user preferences are not modified.
- **Explicit opt-in:** RenderMan sets `experiment_opt_in: true`; old commands without `--renderers renderman` never select it and never start RenderMan renders. Default case generation excludes it; explicit `--renderers renderman` includes it (including built-in phases such as `--phase calibration`/`validation`).
- **Area experiments and conversion:** `run_experiment.py` accepts `--renderman-area-normalize true/false` (default `false`, fresh-node default) for `PxrRectLight.areaNormalize`. RenderMan cases are stored in merged shared JSON: `data/validation_cases.json` (`renderer=renderman` entries), `data/real_size_validation.json#renderers.renderman.cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`, and `data/area_geometry.json#renderers.renderman.cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`; `scripts/renderman_supplement_cases.py --out-dir <case-dir>` regenerates the supplementary JSON files from shared data/config, then use `--phase custom --cases-json <case-json> --renderers renderman --scene-profile real_cm|geometry`. Size mapping doubles RenderMan xy transform scale (z unchanged) and maps reference area to physical area ×4 once; normalized conversion uses `exposure = source exposure − log2(C_R/C_A)`, default `areaNormalize=False` uses its measured/validated reference-area factor ×4 (`--area-cm2`/`--reference-area-cm2` vs `--physical-area-cm2` are mutually exclusive; both modes are `measured_validated` after the 36-frame supplementary closure).
- **Orthographic camera alignment and dome wiring:** the RenderMan adapter sets renderable orthographic camera film apertures to `2.0 × 2.0` so the screen window matches `orthographicWidth`; perspective cameras are untouched. Dome HDRI uses native `PxrDomeLight.lightColorMap` (equirectangular path) with `colorMapGamma=(1,1,1)`; a connected Maya `file` node rendered black in RenderMan 28.
- **Real-scene runner:** `scripts/run_renderman_real_scene.py` copies `light_conversion_reference.ma` read-only into the ignored run directory, derives four static RenderMan condition scenes (A–D) with xy scale ×2 (z unchanged), `areaNormalize=True` and corrected normalized factor, enforces the same tool/version/thread preflight and renders one frame per process; `scripts/analyze_renderman.py` curates RenderMan data into shared namespaces offline from preserved run directories. The first committed RenderMan data was offline from preserved runs; the supplementary closure later rendered 36 new frames documented in [RenderMan support](renderman/README.md). Full commands, before/after measured comparisons and results are there.
