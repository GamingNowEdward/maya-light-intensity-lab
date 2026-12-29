# New-renderer onboarding and acceptance guide

[中文](RENDERER_ACCEPTANCE_zh.md) · Scope: mandatory workflow for adding a renderer, a new light kind/mode, or a new calibration/validation capability to this repository. It is distilled from the RenderMan 28.0 / Maya 2027 integration and its size-alignment closure; see [Renderer configuration and extension guide](RENDERERS.md), [RenderMan support](renderman/README.md) and [Data reference](DATA.md). The guide applies unless the user explicitly overrides a rule in writing.

## 1. Purpose, automatic delivery boundary and mandatory gate

A task is **not delivered** merely because code compiles, offline tests pass, a numeric model exists, or a first render is close. The executing agent advances automatically through: authorized scope -> configuration/adapters/CLI -> calibrations and holdout tests -> end-to-end formal renders -> shared data curation -> regression tests -> bilingual documentation/index/links -> self-audit. The agent stops only for a real blocker listed in Section 15.

- **Completion gate:** after the executor finishes the checklist in Section 14, the **main agent performs independent acceptance** (review, independent offline re-test and/or evidence inspection, feedback re-test). Only after that acceptance may anyone declare the task complete. The executor reports "ready for independent acceptance", never "accepted by main agent".
- **No substituted evidence:** a derived prediction, numeric kernel result, extrapolation or offline unit test is **not** a substitute for a required measurement, and must be labelled as derived in data/docs. "Not measured" must remain visible.
- **No gratuitous rendering:** reuse preserved EXRs/PFMs/logs when the question is offline analysis; add renders only for genuinely missing gaps, never repeat an existing render set for convenience. Never start other renderers when the authorization is for one renderer only.
- **No scope creep:** filling one gap does not authorize unrelated materials, GI, GPU, other versions, re-rendering frozen engines or new research questions. If scope must change, ask first; otherwise continue automatically.
- **When the user forbids rendering:** finish all authorized offline/code/doc work, mark every gap as `render_forbidden_unmeasured` in the data/docs/acceptance report, do not fake a pass, and escalate the blocked acceptance criterion.

## 2. Scope, authorization and render budget

Before rendering, write an explicit scope note in a task-local temporary working directory (ignored by Git, not formal docs) covering:

1. Target renderer, plugin, Maya/renderer versions, platform, CPU/GPU mode and light kinds/modes in scope.
2. Authorized actions: offline-only, calibration renders, supplementary renders for named gaps, bug-fix re-renders, or no renders.
3. Frozen engines/data explicitly placed out of scope (e.g. Arnold/Redshift/V-Ray baselines).
4. Existing reusable run directories/EXRs/PFMs and their hashes; an inventory of missing gaps and planned new frame count.
5. Acceptance evidence expected (shared data fields, docs, tests, logs).

Do not re-render frozen engines or repeat completed frames. Each additional render beyond the planned gap inventory requires a concrete failure/uncertainty reason recorded in logs.

## 3. Version, isolation, CPU limit and preflight/runtime verification

Every CPU render test (pilot, calibration, preview, validation, acceptance) must:

- pin the exact Maya/renderer/plugin versions in the build report and run manifest; reject an unsupported Maya/renderer version before writing run output; record actual `mayapy`/renderer executable versions;
- use isolated `MAYA_APP_DIR`/temporary profile directories; never write user preferences, source scenes or supplied read-only reference scenes; verify source-scene SHA-256 unchanged before and after;
- set a **single-task limit of 20 threads**, with **no concurrent jobs exceeding 20 threads total on the machine**; run render jobs sequentially;
- **preflight check:** write the thread limit into the isolated scene/process (for RenderMan: pre-render hook appending `-numThreads 20`), then read back the hook/setting from the build report before starting the renderer;
- **runtime check:** monitor each render log and verify the actual renderer thread line (RenderMan: `Rendering with ... 20 render threads`); terminate the process tree if an observed value exceeds 20; fail the run if the line is missing. Record observed values per frame;
- if the thread limit cannot be confirmed before or during rendering, **pause all new renders and report the blocker**; do not rely on defaults or assume a setting worked.

Example verification evidence: build report `renderer_settings.thread_limit=20` and pre-render hook readback; per-frame `observed_render_threads`; audit object `all_logs_20_render_threads`, `thread_preflight_verified` (see `data/provenance.json#renderers.renderman.supplementary_renders`).

## 4. Baseline freeze and historical comparison

- Treat existing public renderer data/coefficients as frozen unless explicitly in scope. Snapshot hashes of frozen files and historical run inputs before generating new data.
- Shared data changes must be append-only namespaced additions for the new renderer; verify offline against `git show HEAD:<file>` that every historical key/value/coefficient in shared files and config is unchanged (see Section 10).
- Preserve old results as explicit historical comparison (`historical_before_*`, `previous_status`), not silently rewritten; keep before/after tables for regressions/replacements.
- `AGENTS.md` is the only Chinese-only rule file; keep user edits intact and use it as the mandatory entry to this guide.

## 5. Light attributes, defaults, physical emitting size and area semantics

Before converting parameters, measure/read back the fresh-node defaults and actual geometry behavior:

1. Record fresh-node attributes and enum/default values (intensity/exposure/normalize/areaNormalize/units/color; whether width/height exist; transform vs shape ownership).
2. Determine the **physical emitting rectangle** convention from paired lab geometry/numeric kernel/measurement, not from the transform scale alone. RenderMan example: Arnold `aiAreaLight` physical edge = `2 × transform scale`; `PxrRectLight` physical edge = `1 × transform scale`; equal-scale conversion therefore requires `xy = 2 × source scale`, `z` unchanged (or an explicit equivalent physical mapping).
3. Separate **reference area** (nominal source/Arnold transform-scale area `width_cm × height_cm`, `area_cm2=1` reference light) from **physical area** (`reference_area × (multiplier_x × multiplier_y)`; RenderMan factor 4). Store the mapping in renderer config/data (`scale_multiplier`, `reference_area_to_physical_area_factor`).
4. Never double-compensate: apply the size-scale mapping once to geometry and the area factor once to exposure/intensity; if CLI accepts `--physical-area-cm2`, convert it back with the inverse mapping once and reject supplying both reference and physical areas. Use round-trip checks (`model.convert` vs `model.to_arnold_equivalent`) in tests.
5. Keep area power `p` (`1` scaled/radiance-like vs `0` normalized) and `area_basis` explicit; read back actual `scale`, `areaNormalize`, `exposure`, `intensity` from built scenes and compare with requested case values and physical/reference area metadata.
6. Do not infer that a physically normalized mode validates a physically scaled/default mode: mode formulas and area factors must be derived and measured separately.

## 6. Adapter, registry, configuration, CLI and legacy compatibility

- Add a renderer config (`config/renderers/<id>.json`) validated by the registry; declare capabilities, light kinds, node/attribute mapping, intensity model, modes, area behavior, calibration source, renderer settings, thread guard and `plugin.maya_versions`. New/experimental renderers that must not be selected by old commands declare `experiment_opt_in: true`.
- Implement the five adapter callables (`create_light`, `configure_light`, `create_receiver_material`, `wire_dome_hdri`, `configure_renderer`); keep special runtime hooks in small shared support modules.
- Register conversion tokens only with conversion capability and calibration evidence; mode statuses (`measured_validated` / `derived_unverified` / `not_measured`) and `previous_status` must be visible through registry `calibration_status`, `mode_config`, `renderers --json` and data.
- CLI: keep legacy arguments and semantics; add explicit mutually exclusive area flags where needed; print metadata/status in JSON; reject ambiguous combinations with non-zero exit; never change legacy token values (`arnold`, `redshift`, `vray`, `redshift_normalized`).
- Old-command compatibility: default experiment/case selection excludes `experiment_opt_in` renderers; explicit `--renderers <id>` is required; explicit unsupported Maya version fails before writing output; legacy scripts regenerate shared files without overwriting other renderer namespaces; tests must prove these.
- Validate every generated case list before deleting/overwriting a run directory; refuse non-run directories and inputs inside the overwrite target.

## 7. Independent calibration and holdout validation

- Calibrate the native intensity/exposure law and each mode's area behavior independently (lab reference geometry, e.g. 1×1 cm light/diffuse receiver, direct-only, fixed samples, un-tone-mapped linear EXR). Report through-origin and free-law residuals, exponents, exposure base, size probes.
- Derive cross-renderer constants only from measured anchor values + explicit geometry convention; keep the derivation labelled (e.g. numeric Lambert kernel ratio `C_R/C_A`); never copy a normalized-mode constant onto a default/non-normalized mode without its area/reference mapping and direct validation.
- Use holdout validation levels/splits **not on the calibration grid**; freeze case inputs when published. Record historical same-scale validation separately from size-aligned conversion validation (RenderMan `scope_status=historical_same_transform_scale_1x1_lab_validation`).
- Test full formal parameters with actual renders (see Section 8): formal exposure constants, not only source-exposure predictions; keep predicted vs measured columns separate.

## 8. End-to-end formal-parameter renders

A capability is not accepted until the **production conversion path** is exercised end-to-end on actual scenes:

- Build scenes with the formal mapping (not hand-patched exceptions): scale readback shows `xy = 2×reference`, `z=1`, `areaNormalize` correct, converted exposure matches `model.convert`; verify via readback and source scene hash.
- For Area lights validate across a capability matrix: at least multiple areas/aspects (reference and physical metadata), distance and incidence-angle sweeps in both normalized and default modes when both are offered, real-scene single lights and combined all-light case (additivity/isolation). Reuse existing frames where valid; supplement only missing gaps.
- For Dome validate constant colors, supplied HDRI brightness/exposure linearity and orientation baseline when capability is declared.
- Keep raw EXRs/PFMs/logs in ignored run dirs; write hashes, observed means, relative errors, spatial Pearson/scaled residuals, additivity/isolation and per-run audits into shared data. Never commit raw render output.
- If an anomaly appears, do not accept or hide it: follow Section 13, fix and re-test the affected minimal set.

## 9. Capability matrix and applicability

Record each capability as `measured`, `derived`, `not measured`, `not applicable`, or `render_forbidden_unmeasured` with scope limits:

| Area | Minimum evidence when capability is claimed | RenderMan example status |
|---|---|---|
| Native intensity/exposure & defaults | lab 1×1 calibration, fits, probes, fresh readback | measured (historical same-scale lab) |
| Normalized mode size-aligned conversion | holdout formal exposure + real-size/geometry/real-scene | measured validated |
| Default/non-normalized mode | multi-area real-size + geometry/scale mapping, separate factor/status | measured validated (no real-scene A–D default render) |
| Geometry area/distance/incidence | full corrected sweep in both modes | measured validated (16 frames) |
| Real-scene single light/all lights & isolation | A–D conditions, additivity, intensity-zero vs hide | measured validated (formal A–D 4 frames; controlled 16 reused) |
| Dome constant/HDRI/orientation | constant/colored/HDRI fits, yaw baseline comparison | measured (if capability offered) |
| GI/PBR/textures/occlusion/animation/multi-camera/GPU/XPU | separate authorized study | not measured / not applicable |

If an item is not applicable to the renderer/light kind or not authorized, mark it explicitly; do not force an untested claim or silently omit it from docs.

## 10. Shared data, reproducible regeneration and historical compatibility

- Append new renderer data into existing shared public files under namespaces (e.g. `mapping.json#renderers.<id>`, `calibration_fit.json#per_renderer.<id>`, `validation.json#renderers.<id>`, `area_geometry.json#renderers.<id>`, `area_modes.json#renderers.<id>`, `dome_calibration.json#renderers.<id>`, `real_size_validation.json#renderers.<id>`, `real_scene_validation.json#renderers.<id>`, `provenance.json#renderers.<id>`); case lists may be appended or stored in namespace `cases`. Prefer no new renderer-only data JSON; only genuinely unique research evidence may remain as a documented exception.
- Every generator/analyzer must preserve unknown renderer namespaces and case entries when re-running (use shared merge helpers); test this. Legacy data fields/values/coefficients/semantics must remain byte-for-value compatible; verify with an offline Git HEAD subset check:
  ```powershell
  git show HEAD:data/mapping.json
  # recursive check: every HEAD dict/list/leaf still present and unchanged; new keys only appended
  ```
- Record data sources, frozen input hashes, run counts, thread/readback audits, reproduction scripts and commands, and validation scope in provenance. No temporary/output paths or local absolute paths in formal data/docs; use stable relative links or placeholders.
- Provide case regeneration from shared data/config (e.g. `scripts/renderman_supplement_cases.py --out-dir <case-dir>`) and offline curation commands with placeholders; do not rely on pre-existing temp files.

## 11. Measured vs derived labeling

- `measured_validated`: directly rendered evidence exists and passes acceptance metrics (include run count, readbacks, logs, before/after).
- `derived_unverified`: computed/derived only (numeric model, extrapolation, prediction from another mode) without direct matching renders; permitted as an interim label but must not be presented as measured and closes only by authorized measurement.
- `not_measured` / `not_applicable`: explicitly documented in validation scope; includes forbidden-render gaps (`render_forbidden_unmeasured`).
- Keep `previous_status`/historical sections when a status changes from derived to measured; update `validation_scope`, docs and tests in all languages. Offline tests/unit tests verify code/data consistency only, never substitute for rendering.

## 12. Error metrics and decidable acceptance criteria

Default metric: full-frame linear mean luma `0.2126 R + 0.7152 G + 0.0722 B` on un-tone-mapped float EXRs (or PFM converted without clipping/tone mapping); report full-frame mean, relative difference `(test/reference − 1)×100%`, per-channel, spatial Pearson, scaled mean absolute residual, additivity `D−(A+B+C)` and isolation. State the exact resolution, samples, direct-only/GI status and denominator.

Baseline acceptance thresholds (tighten only with measured evidence; deviations require explicit rationale and limits):
- calibration fit max relative residual ≤ `0.01%` (best effort far lower; RenderMan `1.7e-7`); free-law exponents close to expected within documented fit error;
- mode size-aligned mean luma error vs frozen reference ≤ `0.05%` across the capability range (RenderMan formal real-size max `0.0332%`, formal real-scene max `0.0262%`), spatial Pearson ≥ `0.999` (RenderMan ≥ `0.9997`), scaled mean absolute residual ≤ `0.02` (RenderMan ≤ `0.011`);
- corrected geometry sweep max absolute error ≤ `0.02%` (RenderMan ≤ `0.00665%`) and measured-minus-numeric residual documented;
- readback/audit booleans all true: preflight limit, 20-thread logs, `z=1`/`xy=2×reference` (or configured mapping) scale equality, areaNormalize match, exposure match, single mapping/no double compensation, source scene unchanged;
- additivity mean absolute residual consistent with sampling; isolation ≤ stated noise threshold; channels consistent with no residual color-management difference.
- Explain threshold basis from noise/model residual and observed data; every failure needs investigation and record; never widen thresholds just to pass.

## 13. Anomaly localization, fix and re-test until closure

Standard sequence: inspect scene/build-report readbacks and raw manifests -> verify scale mapping/areaNormalize/exposure/intensity and single mapping -> factorize size vs exposure vs geometry (controls) -> compare with numeric Lambert kernel/analytic expectation -> inspect PFM/EXR stats and logs -> localize code/data/docs/tests cause -> fix -> re-render only the minimal affected set (with authorization and 20-thread guard) -> re-curate shared data -> re-run offline tests/audits -> update bilingual docs and provenance. Example: RenderMan's old single `k=1.0358569` absorbed the 2× vs 1× physical-edge difference; size-alignment correction + supplementary default/geometry/formal renders closed the gap. Record failed cases, root cause, fix, retest numbers and residual limits; an unresolved anomaly is a blocker, not a pass.

## 14. Independent acceptance checklist and evidence template

Executor self-check (must be complete before handing to main agent):

- [ ] Scope/authorization/budget recorded; no frozen engine or repeated render touched; render-forbidden gaps marked.
- [ ] Version/isolation/20-thread preflight and runtime logs verified; source scene hashes unchanged; no parallel excess threads.
- [ ] Fresh defaults, physical size convention, reference vs physical area, size mapping and CLI mutex tested; no double compensation; readbacks match.
- [ ] Adapter/registry/CLI/opt-in/old-command compatibility and shared-data regeneration preserve other renderers; Git HEAD legacy subset check passes.
- [ ] Both modes independently calibrated and validated on holdout/formal renders; derived vs measured labels correct; evidence in shared namespaces with hashes/audits.
- [ ] Full corrected capability matrix rendered as applicable; single/all-light/additivity/isolation and Dome (if applicable) closed; anomalies fixed/retested.
- [ ] Bilingual docs/index/links/AGENTS entry updated; no temp paths/labels; `python -m unittest discover -s tests` passes; no commit unless requested.
- [ ] Ready-for-acceptance report to main agent with exact commands, numbers, logs/evidence paths (relative), errors, limits, remaining unique files list.

Evidence template (fill in task output, not formal docs):

```json
{
  "renderer": "<id>", "versions": {"maya": "<version>", "renderer": "<version>"},
  "scope": {"authorized": "offline|calibration|supplementary|none", "frozen": ["arnold", "redshift", "vray"], "gaps_closed": []},
  "thread_audit": {"limit": 20, "preflight_readback": true, "logs_20_threads": true, "observed": [20], "run_count": 0},
  "size_semantics": {"physical_edge_multiplier": 1.0, "reference_to_physical_area": 4.0, "scale_readback_ok": true, "no_double_compensation": true},
  "calibration": {"mode_status": {"default": "measured_validated|derived_unverified|render_forbidden_unmeasured", "normalized": ""}, "fit_max_rel_pct": 0.0},
  "measurements": {"before_max_abs_pct": 0.0, "after_max_abs_pct": 0.0, "geometry_max_abs_pct": 0.0, "real_scene_A_to_D_pct": {}, "spatial_pearson_min": 0.0},
  "regeneration": {"scripts": [], "shared_data_paths": [], "git_head_legacy_check": true},
  "tests": {"command": "python -m unittest discover -s tests", "result": "OK", "count": 0},
  "limits_and_blocks": [], "ready_for_independent_acceptance": true
}
```

Main-agent independent acceptance then reviews source diff, independently re-runs offline tests/Git HEAD check/data audits, inspects render evidence/logs and either accepts or returns a concrete feedback list for re-test.

## 15. Blocking escalation and non-applicable items

Escalate only for true blockers: cannot verify thread limit before/during render; license/scene/tool mismatch; render authorization missing/forbidden; an anomaly whose diagnosis needs scope expansion or additional unauthorized renders; corrupted/missing frozen reference; or acceptance criterion impossible within agreed scope. Provide what is blocked, evidence tried, minimal requested decision. Do not pause for routine steps such as writing scripts/tests/docs or running authorized sequential renders. Mark capability-matrix items `not applicable` with reason (e.g. renderer has no Dome light) instead of silently dropping them; mark `render_forbidden_unmeasured` only when rendering is prohibited.

## 16. Runnable examples and hygiene checks

```powershell
# Offline checks (no render)
python -m unittest discover -s tests
python -m light_lab renderers --json
python scripts/renderman_supplement_cases.py --out-dir <rm-supplement-cases-dir>
# RenderMan formal closure example (sequential, explicit opt-in, 20-thread preflight/log guard)
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_renderman_real_scene.py --source-scene <path-to-light_conversion_reference.ma> --out-dir <rm-real-scene-formal-run> --historical-arnold-renders <path-to-historical-arnold-exr-dir> --overwrite
# Required pre-delivery audit
python scripts/analyze_renderman.py --help
```

Before delivery verify: each formal doc has an English/Chinese pair with link/heading/structure/numeric parity; no temp paths, local absolute paths or temporary task/stage labels in formal directories; shared data passes Git HEAD legacy subset check; all test suites pass; no unapproved render was started.
