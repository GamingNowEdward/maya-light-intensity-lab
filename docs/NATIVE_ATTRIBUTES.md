# Native area-light attributes of the three renderers (measured in Maya 2024)

[中文](NATIVE_ATTRIBUTES_zh.md)

This document records attribute names, aliases, defaults, enums and the configuration written by these experiments when creating fresh light nodes. Data come from `json/build_report_*.json` in the validation run directory (`--validation-run`, summarised in `data/native_defaults.json`) and `attributeAlias` records in saved `.ma` scenes.

## 1. Overview

| Renderer | Light shape node type | Intensity attribute | Exposure attribute | Normalize / units | Effective brightness (measured here) |
|---|---|---|---|---|---|
| Arnold | `aiAreaLight` | `intensity` (default `1.0`) | `exposure` (default `0.0`, aliased with `aiExposure`) | `normalize` default `True` (alias `aiNormalize`) | `J_A = intensity × 2^exposure` |
| Redshift | `RedshiftPhysicalLight` | `intensity` (default `100.0`) | `exposure` (default `0.0`) | `normalize` fresh default `False` (kept by primary experiments); explicit `normalize=True` is the secondary comparison; `unitsType=0` (Image) | `J_R = intensity × 2^exposure` (primary conclusion `normalize=False, unitsType=0`; `normalize=True` constants in the report) |
| V-Ray | `VRayLightRectShape` | `intensityMult` (default `30.0`; Maya attribute alias `intensity`, both niceName `Intensity`) | None | `units=0` (Default/image); no `normalize` attribute | `J_V = intensityMult` (UI Intensity) |

Key points:

- Arnold and Redshift `exposure` are both EV stops: with fixed `intensity`, `+1 exposure` doubles linear luminance (measured below). A light therefore has two writable parameters but only one brightness degree of freedom: `intensity` and `2^exposure` appear only as a product.
- V-Ray `VRayLightRectShape` **has no exposure attribute**. Maya's displayed "Intensity" corresponds to canonical attribute `intensityMult` (saved `.ma` files contain `attributeAlias {"lightColor","color","intensityMult","intensity"}`; `cmds.objExists("shape.intensity")` is True, but `intensityMult` should be written/read — both are aliases of the same scalar).
- **Redshift's `normalize` is the key switch for the primary results**: a fresh `RedshiftPhysicalLight` defaults to `normalize=False`, which this repository's primary calibration/validation uses; brightness is then area-sensitive (like V-Ray `units=0`), and at the 1×1 reference size 1 `intensity × 2^exposure` unit equals about 4.000374 Arnold effective units. Explicitly setting `normalize=True` makes behavior nearly identical to Arnold `normalize=True` (approximately area-invariant under near-field geometric redistribution), equal to about 1.000094 Arnold effective units at 1×1; this mode is calibrated separately as the secondary comparison, see `docs/FINDINGS.md` and `variants.redshift_normalize_true` in `data/mapping.json`.
- In the supplied lookDev scene `lookDev_v01_1_ARN.mb`, all three area lights have `intensity=1.0` and only adjust `exposure` (16 / 17.5 / 21), showing the artistic habit of putting brightness in exposure on the Arnold side; the V-Ray scene `lookDev_v01_1_VRAY.mb` has three `VRayLightRectShape` lights using `intensityMult` 7.5 / 80 / 25 (`units=0`) with textured light colors, not an equal-brightness pairing, so they are not fitted directly here.

## 2. Arnold `aiAreaLight`

Fresh-node defaults (Maya 2024 / MtoA 5.5.6.2):

| Attribute | Default | Notes |
|---|---:|---|
| `intensity` | `1.0` | Linear intensity multiplier, niceName `Intensity` |
| `exposure` / `aiExposure` | `0.0` | EV stops; both niceNames `Ai Exposure`; saved-scene `attributeAlias` is `{"exposure","aiExposure","normalize","aiNormalize"}`; reading/writing `exposure` and `aiExposure` read back identical (builder checks per frame) |
| `normalize` / `aiNormalize` | `True` | Area-light normalization switch (on by default); niceName `Ai Normalize` |
| `color` | `(1,1,1)` | Light color |
| `aiSamples` | `1` | Light samples; experiments set `4` |
| `aiSpread` | `1.0` | Emitting hemisphere spread fraction |
| `decayRate` | `2` | Inverse-square decay |
| `aiDiffuse` / `aiSpecular` | `1.0` / `1.0` | Diffuse/specular contribution |

Experiment writes: `color=(1,1,1)`, `normalize=True`, `aiSamples=4`, `aiSpread=1`, `decayRate=2`, `aiDiffuse=1`, `aiSpecular=1`; per-frame animation of `intensity` and `exposure`.

## 3. Redshift `RedshiftPhysicalLight`

Fresh-node defaults (Maya 2024 / Redshift 2027.1.0):

| Attribute | Default | Enum / notes |
|---|---:|---|
| `intensity` | `100.0` | niceName `Intensity` |
| `exposure` | `0.0` | niceName `Exposure`, EV stops |
| `normalize` | `False` | niceName `Normalize`; **fresh default off**, primary calibration/validation keeps default `False`; explicit `normalize=True` is the secondary comparison |
| `unitsType` | `0` | `Image:Luminous Power (lm):Luminance (cd/m^2):Radiant Power (W):Radiance (W/sr/m^2)` |
| `areaShape` | `0` | `Rectangle:Disc:Sphere:Cylinder:Mesh` |
| `areaSamples` | `16` | Area-light samples |
| `areaSpread` | `1.0` | Emitting spread |
| `areaVisibleInRender` | `False` | Whether the light geometry is visible in renders |
| `colorMode` | `0` | `Color:Temperature:Temperature And Color` |
| `temperature` | `6500.0` | Color temperature |
| `decayType` | `0` | `Inverse-square:None:Linear` |
| `legacyNonAreaLightIntensity` | `True` | Legacy behavior flag (recorded read-only) |
| `enableLegacyNonAreaLightIntensity` | `False` | Experiments keep default |

Experiment writes (primary calibration/validation): keep fresh default `normalize=False`; `unitsType=0`, `areaShape=0` (Rectangle), `areaSamples=16`, `areaSpread=1`, `areaVisibleInRender=False`, `colorMode=0`, `temperature=6500`, `decayType=0`, `on=True`; per-frame animation of `intensity` and `exposure`. The secondary comparison run explicitly sets `normalize=True`.

Normalization note: **fresh default `normalize=False` and explicit `normalize=True` have very different semantics**.

- `normalize=False` (fresh default, primary conclusion): brightness is area-sensitive (radiance-like semantics, almost identical to V-Ray `units=0`). Scaling the area-light transform by 0.5×/2× yields `0.25895×` and `3.51808×` of the reference-size prediction (equivalent area exponent about `1.88`, slightly below 2 because of near-field geometry). At the 1×1 reference size, 1 `intensity × 2^exposure` unit ≈ **4.000374** Arnold effective units.
- `normalize=True` (secondary comparison): nearly identical to Arnold `normalize=True`; under near-field geometric redistribution brightness is approximately area-invariant (0.5× → `1.03581×`, 2× → `0.87950×`, equivalent exponent about `-0.11800`, matching Arnold `1.03576 / 0.87959 / -0.11790`); at the 1×1 reference size ≈ **1.000094** Arnold effective units.

If a target plugin must convert Redshift default lights of different sizes, it must account for area/near-field geometry effects; if both sides are explicitly set to `normalize=True`, the secondary constants can be used (see `docs/FINDINGS.md` and `variants.redshift_normalize_true` in `data/mapping.json`).

Real-size validation (`data/real_size_validation.json`, rectangular light area 6.25–400 cm², aspect 1:1/4:1/1:4) confirms Redshift default `normalize=False` unit-effective-intensity luminance relative to Arnold scales strictly as `4.000374317 × area_cm2` (max error 0.018%, area exponent 0.99993); in `data/lookdev_scene_test.json` three converted `50×50 cm` (`area_cm2=2500`) area lights show matching Redshift default and Arnold/V-Ray brightness (full-frame spread 0.200%). The offline model/CLI therefore uses `area_cm2 = width_cm × height_cm` (rectangular lights, Maya default unit cm).

## 4. V-Ray `VRayLightRectShape`

Fresh-node defaults (Maya 2024 / V-Ray 7, plugin reported version `7`, logs 7.40.02 / core 7.40.01):

| Attribute | Default | Enum / notes |
|---|---:|---|
| `intensityMult` | `30.0` | Maya canonical attribute, alias `intensity`, niceName `Intensity`; **no exposure** |
| `uSize` / `vSize` | `1.0` / `1.0` | Rectangular emitting surface U/V sizes |
| `units` | `0` | `default:Lumens:lm/m/m/sr:Watts:w/m/m/sr` |
| `shapeType` | `0` | `Rectangle:Disc` |
| `colorMode` | `0` | `Color:Temperature` |
| `color` / `lightColor` | `(1,1,1)` | `color` is the actual light color; `lightColor` is for viewport display (saved scene `attributeAlias {"lightColor","color"}`) |
| `invisible` | `False` | Hide from camera; True in the supplied lookDev V-Ray scene, experiments set `True` (the light body is outside the camera frame anyway) |
| `useRectTex` | `False` | Rectangular texture switch (off in experiments) |
| `decayRate` | `2` | Inverse-square decay |
| `noDecay` | `False` | No-decay switch (off) |
| `subdivs` | `8` | Light sampling subdivisions (recorded read-only) |

Experiment writes: `units=0`, `shapeType=0` (Rectangle), `colorMode=0`, `uSize=1`, `vSize=1`, `invisible=True`, `decayRate=2`, `noDecay=False`, `useRectTex=False`, `enabled=True`, `shadows=True`, `color=(1,1,1)`; per-frame animation of `intensityMult`.

V-Ray `units=0` is the default "Default (image)" mode and behaves closer to "constant radiance": scaling the light transform to 2× (area 4×) gives about `3.5175×` brightness, scaling to 0.5× (area 0.25×) about `0.2589×`, almost identical to Redshift default `normalize=False` (`3.5181× / 0.25895×`). It has no `normalize` attribute like Arnold/Redshift.

`units=1..4` (`Lumens / lm/m/m/sr / Watts / w/m/m/sr`) were added on 2026-12-23: all are linear in intensity (free exponent `1±1×10⁻⁴`); `units=1/3` are `p=0` area-insensitive (relative to Arnold `k=6.377634195707588 / 4355.871291817964`, size probes show the normalized-family geometric response); `units=2/4` are `p=1` area-sensitive (`k=0.008014286109283243 / 5.473848845179782`); real_cm 5×5 cm max error `0.156%–0.157%`. See `data/area_modes.json` and [Dome, area-mode and geometry calibration](dome-area-calibration/README.md).

Redshift Dome supplementary measurements (2026-12-23): with `mapSource=Shader`, `exposure0` does not affect emission (static `intensity=1, exposure0=±1` both `0.2164143`); with `mapSource=Texture` it applies (`0.1082326 → 0.4329289`, 4×); constant colors also apply `exposure0`. `RedshiftDomeLight.normalize` true/false differs by ≤0.002% in constant and HDRI brightness.

Real-size validation (rectangular lights 6.25–400 cm², aspect 1:1/4:1/1:4, `data/real_size_validation.json`) confirms V-Ray `units=0` brightness also scales with area, with `V-Ray/Arnold` ratio error against `4.006909711 × area_cm2` at most 0.150% (area exponent 1.00009); `VRayLightRectShape` `uSize/vSize` stay 1 and area comes from transform `scaleX × scaleY` (cm²). In the lookDev `50×50 cm` light test (`area_cm2=2500`), V-Ray and Arnold/Redshift brightness spread is 0.200%.
