# Renderer configuration and extension guide

[中文](RENDERERS_zh.md)

This repository resolves renderer-specific knowledge from configuration and keeps measured calibration data separate from those descriptions. The core modules no longer branch on renderer names when they build experiments, scenes, render plans, basic analysis or area intensity conversions.

## 1. Architecture

Three concepts are kept separate:

| Concept | Where it lives | Examples |
|---|---|---|
| Renderer | `config/renderers.json` + `config/renderers/<id>.json` | `arnold`, `redshift`, `vray`, or a new renderer |
| Light kind | `lights` in a renderer config | `area`, `dome` (a renderer may support only one) |
| Operating mode | `modes` in a renderer config | normalization on/off, unit modes, legacy conversion variants |

Responsibility split:

- [`config/renderers.json`](../config/renderers.json) indexes renderer configs, declares conversion tokens, shared scene profiles, Area real-size shapes and shared Dome experiment materials/orientation values.
- `config/renderers/<id>.json` describes node types, attributes, plugin/render dispatch flags, intensity models, Area behavior, experiment grids, renderer settings and capabilities.
- [`light_lab/registry.py`](../light_lab/registry.py) is the single read-only query layer. It validates configs, resolves tokens/modes, answers capability and calibrated-status queries, computes effective intensity semantics and loads measured calibration data.
- `light_lab/adapters/<id>.py` isolates the small set of renderer-specific Maya operations behind a five-function interface.
- `data/` remains the only home for measured constants. `data/mapping.json` is the historical measured schema; new renderers can use a separate calibration data file referenced by config.

Set `LIGHT_LAB_RENDERERS_CONFIG` to an alternative manifest path (or a directory containing `renderers.json`) to load an out-of-tree configuration tree or a test fixture.

## 2. Configuration reference

### 2.1 Manifest (`config/renderers.json`)

Required schema: `maya_light_lab_renderers_v1`.

- `renderers`: ordered `{renderer_id: relative_config_path}`. The order is preserved by `registry.renderer_ids()` and legacy case generation. Renderer IDs must be canonical lowercase identifiers matching `^[a-z][a-z0-9_-]*$` (starting with a lowercase letter; path separators, dots, whitespace, shell punctuation and other dangerous characters are rejected), and each renderer config's `id` must match its manifest key. The three legacy built-in IDs, the added `renderman` ID and virtual test IDs remain valid.
- `tokens`: ordered `{token: {"renderer": id, "mode": mode}}`. Legacy tokens are preserved: `arnold`, `redshift`, `vray`, `redshift_normalized`; measured RenderMan tokens `renderman` (`default`, `p=1`) and `renderman_normalized` (`normalized`, `p=0`) follow them. A token is only registered here when its mode has a calibration data source and conversion capability.
- `scene_profiles`: geometry parameters shared by synthetic scenes (`receiver_size`, `camera_position`, `orthographic_width`, `light_position`, clip planes).
- `area_experiment.real_size_shapes`: shared label/width/height shape list for real-size Area experiments.
- `dome_experiment`: shared `default_hdr_color_space`, material/color list, orientation yaws and orientation-camera settings.

### 2.2 Renderer config (`config/renderers/<id>.json`)

Required schema: `maya_light_lab_renderer_v1`.

| Field | Meaning |
|---|---|
| `id`, `display_name` | Renderer identity and display label |
| `adapter` | Dotted Python module implementing the adapter interface |
| `plugin.name` | Maya plugin name used when loading the renderer |
| `plugin.render_command` | Token passed to `Render.exe -r` (defaults to renderer id) |
| `plugin.render_one_frame_per_process` | Render one frame per process (used for Redshift and RenderMan) |
| `plugin.exact_image_file` | Optional; pass the exact target image path to `-im` per frame (RenderMan for Maya writes the exact path without a frame suffix) |
| `plugin.renderer_description_env` | Optional; name of the environment variable (for example `MAYA_RENDER_DESC_PATH`) that receives the renderer description directory resolved from the renderer install root |
| `plugin.maya_versions` | Optional metadata listing target Maya versions supported by the renderer (RenderMan: `["2027"]`) |
| `capabilities` | Lists per capability: `lights`, `experiment`, `analysis`, `conversion`. `lights` must be a non-empty duplicate-free list that exactly matches the `lights.<kind>` keys, and every kind listed under `experiment`, `analysis` or `conversion` must be one of those supported light kinds. |
| `default_mode` | Mode used when none is selected explicitly |
| `modes.<name>` | `options`, `area_behavior` (`type`: `normalized`/`scaled`/`unknown`, `area_power`: `0`/`1`/`null`), `capabilities` (`experiment`, `conversion`) and optional `calibration_key` |
| `lights.<kind>` | `node_type`, `creation` (`shading_node` or `transform_node`), naming fields, `attributes`, `intensity_model`, `configure` static/option/required attribute descriptions, readback lists; Dome also has `yaw_baseline_degrees`, color channels and orientation readback attrs |
| `receiver_material` | Material node type, creation style, required/optional parameters (`"albedo"` placeholder) and output attribute |
| `renderer_settings` | Experiment renderer options node/settings (consumed by the adapter); optional `thread_limit` plus `thread_count_log_regex` enable CPU thread-limit preflight readback and live log monitoring |
| `build_cli` | Optional mapping from canonical options to legacy build CLI flags (`arg -> type`) |
| `experiment.area` / `experiment.dome` | Per-renderer experiment grids, probe points, ID patterns, real-size inputs, normalize modes and orientation patterns |
| `calibration` | Data source description: `format` (`mapping_v2` or `scales_v1`) and `file` path relative to the project/config root |

The intensity model describes both the native effective formula and Maya attribute names:

```json
{
  "intensity_model": {
    "type": "intensity_exposure",
    "intensity_attr": "gainAttr",
    "exposure_attr": "expAttr",
    "exposure_base": 2.0,
    "supports_split": true
  }
}
```

`type` is `intensity_exposure` or `intensity_only`. `exposure_ignored_when` can describe contextual exceptions (used by Redshift Dome HDRI Shader mode). Area modes declare whether brightness scales with light area through `area_behavior`; measured scale factors never live in this file.

### 2.3 Measured calibration data

Historical renders keep using [`data/mapping.json`](../data/mapping.json) through format `mapping_v2` with compatibility keys such as `redshift_default`, `vray_default`, `redshift_normalize_true`, `arnold_normalized`. Nothing in `data/mapping.json` was rewritten.

A new renderer can add measured data without code changes:

```json
{
  "schema": "maya_light_lab_calibration_scales_v1",
  "scales": {
    "default": {"arnold_per_effective": 2.5}
  }
}
```

Reference it from the renderer config as `"calibration": {"format": "scales_v1", "file": "data/calibration_<id>.json"}` and set `calibration_key` on the convertible mode. The Area power comes from the mode's `area_behavior`; the factor comes from this data file.

### 2.4 Uncalibrated renderers

A renderer can be used for experiments as soon as its config and adapter load, even when its calibration file is absent or its mode has `capabilities.conversion: false`:

- case generation, scene building, render dispatch and basic analysis use the configured mode/intensity model;
- `light_lab.model` area conversion checks `capabilities.conversion`, the mode's conversion capability, configured calibration source and data availability; if any is missing it raises `ValueError` with a "not calibrated for conversion" reason instead of guessing constants.

### 2.5 One light kind only

A renderer may define only `lights.area` or only `lights.dome`, listing that kind in `capabilities.lights`. `registry.supports_light()` drives builders and generators: queries or functions for the missing kind fail clearly, while default case generation selects only renderers that support the requested kind.

### 2.6 Built-in RenderMan configuration notes

- `config/renderers/renderman.json` registers `PxrRectLight`, `PxrDomeLight`, `PxrDiffuse`, RIS direct-only settings (`PxrPathTracer`, fixed 64 samples, 32-bit float linear EXR), `experiment_opt_in: true` (explicit `--renderers renderman` required; old default commands never select it), the area `size_mapping` (`scale_multiplier x/y/z = 2/2/1`, reference-to-physical area factor 4) and modes `default` (`areaNormalize=False`, `p=1`, `calibration_status=measured_validated` with `previous_status=derived_unverified` after supplementary multi-area real-size and geometry validation, factor `4.0002869147412` per reference cm²) and `normalized` (`areaNormalize=True`, `p=0`, `calibration_status=measured_validated`, factor `1.0000717286853`); `build_cli` exposes `--renderman-area-normalize true/false` for synthetic runs. Calibration uses `mapping_v2` in shared `data/mapping.json#renderers.renderman.scales` with keys `renderman_default`/`renderman_normalized`; legacy same-scale `1.0358568736784475` is retained only for historical comparison.
- `renderer_settings.thread_limit=20` is enforced before/during render by `light_lab/renderman_support.py` and `light_lab/renderman_runtime.py`: the isolated scene pre-render hook appends `-numThreads 20` to RenderMan commands, build reports record readback, render logs must show `20 render threads`, and a live log guard terminates process trees if an observed count exceeds 20. The adapter also aligns renderable orthographic camera film apertures to `2.0 × 2.0` for correct RenderMan screen-window framing and uses native `PxrDomeLight.lightColorMap` for HDRI wiring.

## 3. Adapter interface

Each adapter module provides five callables:

```python
def create_light(cmds, renderer_cfg, kind): ...
def configure_light(cmds, renderer_cfg, kind, transform, shape,
                    options=None, color=None): ...
def create_receiver_material(cmds, renderer_cfg, receiver,
                             albedo=0.5, name="receiver_mat"): ...
def wire_dome_hdri(cmds, renderer_cfg, transform, shape,
                   hdr_path, color_space, options=None): ...
def configure_renderer(cmds, renderer_cfg, width, height, frame_count): ...
```

The built-in adapters [`light_lab/adapters/arnold.py`](../light_lab/adapters/arnold.py), [`redshift.py`](../light_lab/adapters/redshift.py), [`vray.py`](../light_lab/adapters/vray.py) and [`renderman.py`](../light_lab/adapters/renderman.py) are thin: most node creation, attribute assignment, material creation and attribute readback are handled by shared configuration-driven helpers in [`light_lab/maya_util.py`](../light_lab/maya_util.py). True special Maya operations (renderer option node creation, HDRI wiring, rare attribute quirks) stay in the adapters. The RenderMan adapter additionally uses [`light_lab/renderman_support.py`](../light_lab/renderman_support.py) and [`light_lab/renderman_runtime.py`](../light_lab/renderman_runtime.py) for renderer description discovery, 20-thread preflight/runtime guards, and exact-image/orthographic-camera handling.

## 4. Registry query API

Common queries from `light_lab.registry`:

```python
registry.renderer_ids()                 # registered renderers (optionally kind="area")
registry.token_names()                  # conversion tokens (legacy names preserved)
registry.resolve_token("redshift_normalized")
registry.supports_light("vray", "area")
registry.supports("vray", "conversion", "area")
registry.mode_config("vray", "units_2")
registry.area_behavior("redshift", "default")
registry.intensity_model("arnold", "dome")
registry.light_config("redshift", "dome")
registry.capabilities("vray")
registry.adapter("vray")
registry.plugin("vray")["name"]
registry.render_command("vray")
registry.render_one_frame_per_process("redshift")
registry.effective_intensity("redshift", 1.0, 1.0, kind="area")
registry.calibration_status("redshift")
registry.calibration_status("renderman")
registry.is_calibrated("new_renderer")
```

`python -m light_lab renderers [--json]` prints a summary of the active configuration. Existing CLI commands remain unchanged: `convert`, `constants`, `effective`.

## 5. Generic pipeline

- **Case generation**: [`light_lab/experiments.py`](../light_lab/experiments.py) exposes `area_pilot_cases`, `area_calibration_cases`, `area_real_size_cases`, `dome_illumination_cases` and `dome_orientation_cases`; default (`renderers=None`) generation excludes renderers with `experiment_opt_in`, while explicit selections include them. Case writers merge by renderer to preserve other renderers when updating shared case JSON files. `light_lab.cases` keeps the legacy phase names (`pilot`, `calibration`, `real_size`, fixed `validation_cases.json`) and delegates generic Area cases to config data. `scripts/generate_dome_cases.py` is config-driven and accepts an optional `--renderers` subset.
- **Scene building**: [`maya_build.py`](../light_lab/maya_build.py) and [`dome_build.py`](../light_lab/dome_build.py) read renderer id, node/attribute names, intensity model, scene profiles and mode options through the registry, then call the loaded adapter. No builder code needs editing for a new renderer.
- **Render dispatch**: [`light_lab/dispatch.py`](../light_lab/dispatch.py) builds scene build commands and render plans from registry/plugin flags (`render_command`, `render_one_frame_per_process`, `exact_image_file`); `scripts/run_experiment.py` and `scripts/run_dome_experiment.py` use it. Per-frame renderers can pass exact target image paths (RenderMan); the runners check `plugin.maya_versions` against the target Maya version (explicit mismatches are rejected before output, implicit defaults filter unsupported renderers) and honour `renderer_settings.thread_limit` with build-report readback before render plus runtime log verification/monitoring during render. Their default `--renderers` selects only non-opt-in renderers that have both the corresponding experiment capability (Area or Dome) and at least one case in the selected case list (RenderMan declares `experiment_opt_in` and requires explicit `--renderers renderman`): `probe_redshift_default` and `calibration_redshift_normalized` therefore default to `redshift` only, and a Dome case list containing one legacy renderer defaults to that renderer. Explicitly listed renderers without that capability or without matching cases are rejected before any run output is written. [`light_lab/maya_tools.py`](../light_lab/maya_tools.py) resolves Windows tools strictly for `--maya-version 2024|2027` (default `2024`) with explicit `--mayapy`/`--render-exe`/`--maya-env`/`--oiio` overrides and no cross-version fallback. All three headless runners (`run_experiment.py`, `run_dome_experiment.py`, `run_lookdev_test.py`) complete all early checks (arguments, target-version tool resolution, full case loading/validation including safe IDs and finite numerical fields, renderer matching, tool and build-script existence, actual `mayapy` version probe in an isolated temporary profile, Dome HDRI existence/inspection (missing/unreadable files and nonzero, timed-out or failed `oiiotool --info` runs fail before overwrite), and overwrite/input checks) before creating or overwriting the run directory: `--overwrite` deletes only a marked run directory (`.light_lab_run`), refuses non-run directories, and refuses when a case JSON, HDR input or lookDev source scene lies inside the directory that would be deleted. Manifests record requested/actual Maya versions and resolved tools; `run_experiment.py --extract-only` reads an existing run directory in place without render preflight, Maya probing or deletion. Like independent `light_lab.extract`, it inherits the manifest-recorded version when `--maya-version` is omitted (legacy manifests default to 2024), rejects an explicit version conflicting with the manifest before any output write, and still accepts `--oiio` as a tool-path override.
- **Extraction and basic analysis**: [`extract.py`](../light_lab/extract.py) and [`analysis.py`](../light_lab/analysis.py) derive native effective intensity and two-parameter behavior from the configured intensity model; `fit_through_origin`, `fit_free_law` and `calibration_report` work for registered renderers. `calibration_report` raises `ValueError` for an empty measurement list, a list with no valid records after filtering (`role == "calibration"` and `light_scale == 1.0`), an explicitly empty `renderers` selection, or a selected renderer with no valid records; single-renderer and subset selections retain the existing constants and values.
- **Area intensity conversion**: [`light_lab/model.py`](../light_lab/model.py) resolves tokens through the registry, validates split support/`area_behavior` and reads factors from calibration data. Existing legacy mapping-v2 behavior and precision are preserved, including `redshift_normalized`, `load_mapping`, `convert`, `split_effective`, `params_for_arnold_equivalent` and `--area-cm2`. For RenderMan, `resolve_light_areas` distinguishes reference area (`--area-cm2` / `--reference-area-cm2`, nominal source transform-scale area) from physical area (`--physical-area-cm2`, actual emitting area after size mapping); both are mutually exclusive and passing both raises `ValueError` to prevent double compensation. Both RenderMan modes are now `measured_validated`/`directly_validated=true` in `calibration_status`, `mode_config` and `renderers --json`; default retains `previous_status=derived_unverified` as history (multi-area real-size and geometry sweeps measured after initial derivation), normalized includes controlled and formal constant-exposure renders.

## 6. Adding a renderer

1. Add `config/renderers/<id>.json` (and an entry in `config/renderers.json`).
2. Create `light_lab/adapters/<id>.py` with the five functions above (reuse `light_lab.maya_util` where possible).
3. Declare the supported light kind(s), modes and `area_behavior`; add only the modes you really support.
4. For experiments, fill `experiment.area` and/or `experiment.dome` grids/patterns and shared manifest sections if needed. No measured constants here.
5. Register a conversion token only if the mode has conversion capability and measured calibration data; otherwise leave it experiment-only or report `calibration_status` as uncalibrated until data exists.
6. Verify offline:
   - `python -m unittest tests.test_renderer_registry` exercises a temporary virtual renderer (area-only and dome-only) through registry, case generation, scene-builder helpers, render plans, analysis and conversion, including the uncalibrated refusal and adding a `scales_v1` data file.
   - `python -m light_lab renderers` shows the new renderer/modes.
   - `python -m unittest discover -s tests` runs all compatibility regressions.

For a real render, build cases with the generic experiment helpers or `--phase custom --cases-json`, then use the existing headless workflow in [RENDERING.md](RENDERING.md). For the mandatory end-to-end onboarding and acceptance workflow (authorization, 20-thread verification, baseline freeze, size/area semantics, independent validation, formal renders, shared-data regeneration, measured-vs-derived labels, evidence templates and acceptance checklist), see the [New-renderer onboarding and acceptance guide](RENDERER_ACCEPTANCE.md). Specialized lookDev/geometry/dome analysis scripts continue to model the three original renderers and their historical data formats; generic extension does not require changing them.

## 7. Compatibility and remaining boundaries

- Shared `data/` files keep every historical Arnold/Redshift/V-Ray field, value, coefficient and semantics unchanged (verified offline against Git HEAD); RenderMan additions live only in namespaced sections (`renderers.renderman`, `per_renderer.renderman`, appended case entries).
- Legacy tokens, CLI arguments, module constants (`RENDERERS`, `RENDERER_TOKENS`, `TWO_PARAM_TOKENS`, `MAPPING_PATH`, `SPLIT_MODES`) and legacy function signatures remain available.
- `build_cli` keeps existing build flags (`--arnold-normalize`, `--redshift-normalize`, `--redshift-units`, `--vray-units`) for the original renderers; RenderMan adds `--renderman-area-normalize true/false`; a new renderer uses its default mode options unless it configures legacy flag mappings.
- The derived lookDev builder and specialized analysis scripts (`lookdev_build.py`, `build_curated_data.py`, `analyze_real_size.py`, `analyze_area_*.py`, `analyze_dome_calibration.py`, `run_lookdev_test.py`) retain their original three-renderer research-specific branches and output schemas; `build_curated_data.py`, `analyze_real_size.py`, `analyze_area_modes.py`, `analyze_area_geometry.py` and `analyze_dome_calibration.py` preserve existing RenderMan `renderers`/`per_renderer.renderman` namespaces and case entries when regenerating shared files. `run_lookdev_test.py` additionally uses the shared versioned tool resolver and version preflight. This is intentional for historical research reproducibility, not part of the generic extension path. RenderMan curated data is produced by `scripts/analyze_renderman.py` into shared namespaces (legacy fields untouched); its read-only reference-scene build/run scripts are `scripts/renderman_real_scene_build.py` / `scripts/run_renderman_real_scene.py`.
- RenderMan tokens are appended after the legacy tokens; historical data/coefficients remain unchanged and RenderMan uses `mapping_v2` under `data/mapping.json#renderers.renderman`. RenderMan-specific files remaining are config/adapter/runtime/helper modules, scripts, tests and bilingual docs; no dedicated RenderMan data JSON remains. See [RenderMan support](renderman/README.md).
- The mapping-v2 loader accepts the legacy keys plus the namespaced `renderman_default`/`renderman_normalized` entries; new standalone renderers may still use `scales_v1` data files. No external converter runtime dependency is introduced.
