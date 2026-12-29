# 数据说明

[English](DATA.md)

`data/` 是精炼、可分享的实测结果数据（纯 JSON/CSV，无渲染图或大文件）。原始 EXR、PFM、日志、隔离 Maya profile、场景 `.ma` 保存在用户指定的实验运行目录下（运行目录由 `.gitignore` 忽略，不提交）；渲染器节点/属性/插件/强度模型/工作模式/实验参数与能力描述位于 `config/`（见 [渲染器配置与接入说明](RENDERERS_zh.md)），实测常数只放在 `data/`。`data/` 中历史三渲染器部分由 `scripts/build_curated_data.py` 从显式传入的运行目录生成；RenderMan 结果由 `scripts/analyze_renderman.py`（从保留运行目录离线整理）追加到渲染器命名空间，不覆盖历史字段。全部历史 Arnold/Redshift/V-Ray 字段、数值、系数与语义保持不变：

- 主标定（`--calibration-run <calibration-run-dir>`）：Arnold、Redshift 新建默认 `normalize=False`、V-Ray
- 主验证（`--validation-run <validation-run-dir>`）：同上
- 次要对照标定（`--redshift-normalized-run <redshift-normalized-run-dir>`）：Redshift 显式 `normalize=True`
- 真实尺寸验证（`--real-size-run <real-size-run-dir>`）：10×10 cm 卡片场景，8 个形状 ×3 渲染器
- 给定 lookDev 场景派生副本测试（`--lookdev-run <lookdev-run-dir>`）：Arnold/Redshift/V-Ray

## 1. 文件清单

| 文件 | 内容 |
|---|---|
| `mapping.json` | 最终换算模型（schema v2）：作用域、面积感知公式（`area_cm2`）、主常数、`variants.redshift_normalize_true` 变体常数与尺寸探针、拟合质量摘要。离线模型 `light_lab/model.py` 读取此文件并支持 `area_cm2`。 |
| `real_size_validation.json` | 真实尺寸验证（24 帧，8 形状）：各形状逐渲染器亮度、`R/A` `V/A` `R/V` 实测/理论比值与误差、5×5 cm 三方亮度匹配、面积对数-对数拟合。 |
| `real_size_measurements.csv` | 真实尺寸验证逐帧测量（8 形状 × 3 渲染器 = 24 行）。 |
| `lookdev_scene_test.json` | 给定 lookDev 场景派生副本测试（Arnold/Redshift/V-Ray）：三渲染器 mean luma、patch 离散度、灯光转换参数与回读、说明。 |
| `lookdev_scene_measurements.csv` | 给定 lookDev 场景测试 3 渲染器汇总行。 |
| `calibration_fit.json` | 主标定拟合细节：逐渲染器自由幂律检验与过原点拟合残差、三常数闭合校验。 |
| `redshift_normalize_true.json` | 次要变体（Redshift `normalize=True`）的常数、自由/过原点拟合与尺寸探针。 |
| `size_probe.json` | 主标定尺寸探针：Arnold、Redshift 默认、V-Ray 在统一缩放 0.5×/2× 下实测/单位尺寸预测比值与等效面积指数。 |
| `calibration_cases.json` | 32 个历史主标定 run case（26 个标定网格 + 6 个尺寸探针）后追加 11 个 RenderMan 标定 case（9 个网格 + 2 个探针）的完整参数与角色；RenderMan case 为显式 opt-in。 |
| `redshift_normalized_cases.json` | 11 个次要 Redshift `normalize=True` case（9 个网格 + 2 个尺寸探针）。 |
| `validation_cases.json` | 20 个固定验证 case（由主标定常数一次性生成并提交，不随后续重拟合改变）。 |
| `measurements.csv` | 主标定 + 验证全部 52 帧的逐帧测量与哈希（不含 pilot/诊断）。 |
| `measurements_redshift_normalized.csv` | 次要 Redshift `normalize=True` 标定 11 帧的测量。 |
| `validation.csv` | 20 个验证 case 的输入、目标 Arnold 等效亮度 `S`、实测/预测亮度、相对误差。 |
| `validation.json` | 验证汇总：逐 case 误差与按 `group`（4 个亮度档）统计的离散度/最大误差。 |
| `native_defaults.json` | 三渲染器新建灯光节点默认值、枚举、属性存在性、主实验配置回读、接收材质回读；`variants.redshift_normalize_true` 记录次要配置。 |
| `provenance.json` | 三个 run 的环境：Maya/插件/OCIO 版本、分辨率、场景 sha256、进程耗时、水印/许可命中记录（均为空）、Redshift `normalize` 与逐帧进程信息。 |
| RenderMan 共享命名空间 | `mapping.json#renderers.renderman`（`size_mapping`、`scales.default/normalized`、状态、历史因子）；`calibration_fit.json#per_renderer.renderman`（实验室 1×1 标定/拟合/尺寸探针/`size_alignment`/历史摘要）；`validation.json#renderers.renderman`；`area_geometry.json#renderers.renderman`；`area_modes.json#renderers.renderman`；`dome_calibration.json#renderers.renderman`；`real_size_validation.json#renderers.renderman`；`real_scene_validation.json#renderers.renderman`；`provenance.json#renderers.renderman`。历史顶层字段未动；不再保留独立 RenderMan 数据 JSON。 |
| 合并后的 `validation_cases.json` | 20 条固定 legacy 验证 case 后追加 12 条 RenderMan case（同一渲染器条目；legacy 前缀不变）。 |
| 合并后的 `calibration_cases.json` | 32 条 legacy 标定 case 后追加 11 条 RenderMan 标定/尺寸探针 case；legacy 前缀不变。 |
| 合并后的 `dome_illumination_cases.json` / `dome_orientation_cases.json` | legacy 60 条照明 + 6 条方向 case 后追加 12 条 RenderMan 照明 + 2 条方向 case。 |
| RenderMan case 存放 | RenderMan 验证 case 追加在 `validation_cases.json`；真实尺寸 default/normalized case 在 `real_size_validation.json#renderers.renderman.cases`；几何 default/normalized case 在 `area_geometry.json#renderers.renderman.cases`；Dome case 追加在共享 Dome case 文件。原 15 个平行 RenderMan JSON 在迁移后已删除。 |

## 2. 关键字段

### mapping.json → constants（主：Redshift `normalize=False` 新建默认）

- `g_arnold`, `g_redshift`, `g_vray`：1×1 参考灯下单位有效强度产生的全画面平均线性亮度（`Y = g_r × J_r`），是场景/相机/材质相关的斜率，用于拟合与预测。
- `arnold_per_redshift`：`k_AR ≈ 4.000374317`，1×1 cm 下 `J_A = k_AR × J_R`；任意矩形灯面积 `area_cm2` 下 `J_A = k_AR × area_cm2 × J_R`。
- `arnold_per_vray`：`k_AV ≈ 4.006909711`，1×1 cm 下 `J_A = k_AV × J_V`；任意矩形灯 `J_A = k_AV × area_cm2 × I_V`。
- `redshift_per_vray`：`k_RV ≈ 1.001633696`，`J_R = k_RV × J_V`（面积项在 Redshift 默认 ↔ V-Ray 之间抵消）。
- `redshift_per_arnold`、`vray_per_arnold`、`vray_per_redshift` 为对应倒数。
- `formulas.area_coefficient` 与 `common_scale` 描述 `area_cm2 = width_cm × height_cm`（相对 1×1 cm 参考灯，Maya 默认单位 cm）的面积修正；已在 `real_size_validation.json` 的 6.25–400 cm² 矩形上验证。

### mapping.json → variants.redshift_normalize_true.constants（次要：Redshift `normalize=True`）

- `g_redshift_normalized`、`arnold_per_redshift_normalized`（≈ `1.000093578`）、`redshift_normalized_per_arnold`、`redshift_normalized_per_vray`（≈ `4.006534787`）、`vray_per_redshift_normalized`。
- 该节还包含 `fit_quality` 与 `size_probe`（Redshift `normalize=True` 的 0.5×/2× 探针）。

### measurements.csv

每行一帧：`phase`（calibration/validation）、`role`（calibration/size_probe/validation）、`group`/`split_mode`（验证分组）、`renderer`、`case_id`、`intensity`、`exposure`、`light_scale`、`native_effective`（`J_r`）、`arnold_equivalent`（按最终主常数或验证目标折算的 `S`）、分辨率、`mean_r/g/b`、`mean_luma`、`center_mean_luma`、`min_rgb`、`max_rgb`、5×5 分区均值/相对标准差、`exr_relpath`（相对对应 run 目录）、`exr_sha256`。

- 原始帧与 run 目录不提交；需要复核像素时按 `docs/RENDERING_zh.md` 重跑实验，`exr_sha256` 可用于核对重跑输出是否一致（Redshift 逐帧独立进程后各帧独立；不同时间/版本可能产生微小采样差异）。
- `arnold_equivalent` 在标定行是由主常数反算的等效 Arnold 亮度；在验证行是生成 `validation_cases.json` 时指定的目标亮度 `S`（`v012=12, v048=48, v192=192, v768=768`）。
- `measurements_redshift_normalized.csv` 的 `arnold_equivalent` 按变体常数 `arnold_per_redshift_normalized` 折算。

### validation.json

- `groups.<group>.target_arnold_equivalent`：该组目标 `S`。
- `max_abs_rel_error_pct` / `mean_abs_rel_error_pct`：组内所有 case 相对 `Y_pred = g_A × S` 的误差百分比。
- `spread_pct_all`：组内所有 5 个 case 实测亮度 `(max-min)/mean`。
- `canonical_cases`：只用标准拆分（Arnold/Redshift 默认 `intensity=1` 的 exposure 拆分 + V-Ray 单一 intensity）时的跨渲染器离散度与最大误差。

### provenance.json

- `runs.calibration` / `runs.validation` / `runs.redshift_normalized_calibration` / `runs.real_size_validation`：每个 run 的进程返回码/耗时（Redshift 逐帧子进程列表在对应 run 目录的 `json/render_manifest.json`）/水印许可命中、逐渲染器 Maya 与插件版本、OCIO 配置、颜色管理、相机/灯光 shape 名、分辨率、`redshift_normalize`、场景 profile、相对路径与 sha256。
- `lookdev_scene_test`：给定 lookDev 场景派生副本测试的源场景路径、状态、耗时与各阶段进程/水印命中记录。
- 运行目录/场景/EXR 路径均为相对项目根的路径；仅插件安装文件（`Program Files` 下的插件 `.mll`）作为环境记录保留本机绝对路径。

### Dome、面光模式与几何补充精炼数据（2026-12-23）

三份 JSON 的 schema 均从 v1（`maya_light_lab_dome_calibration_v1`、`maya_light_lab_area_modes_v1`、`maya_light_lab_area_geometry_v1`）升级为 v2；v1 的 `run_dir_rel` / `baseline_run_dir_rel`（会把本机输入运行目录路径写入正式数据）已移除，改为与输入目录路径无关的稳定实验语义 ID：

- `dome_calibration.json`（`maya_light_lab_dome_calibration_v2`）/ `dome_measurements.csv`：Dome 白/彩色常量、指定 8k HDRI、方向背景 yaw 0°/30°、Redshift Shader/Texture 曝光探针；含资产文件名、大小、SHA-256、分辨率/通道/格式（不记录本地路径）。case 为 `dome_illumination_cases.json`、`dome_orientation_cases.json`。`illumination.run_id = dome_illumination`，`orientation.run_id = dome_orientation`；曝光探针各 run 为 `dome_exposure_probe_<shader|texture>_<neg1|pos1>`。
- `area_modes.json`（`maya_light_lab_area_modes_v2`）/ `area_modes_real_size.csv`：Arnold `normalize=false` 与 V-Ray `units=1..4` 的 lab 标定、尺寸探针、real_cm 8 形状与新 `k`/`p`；既有常数在 `baseline.existing_constants` 保留并核对未变。各 mode 的 `lab.run_id = area_modes_<mode>_lab`、`real_size.run_id = area_modes_<mode>_real_size`，`real_size.baseline_run_id = real_size_arnold_normalize_true`。
- `area_geometry.json`（`maya_light_lab_area_geometry_v2`）/ `area_geometry_measurements.csv`：9 个面积模式在合成 40×40 cm 灰卡上的面积（1/4/16 cm²）、距离（4/8/16 cm）、入射角（0/30/60/75°）扫描与逐条件比值。各 mode 的 `run_id = area_geometry_<mode>`。
- 兼容性：v1 → v2 是字段级破坏性变更；读取方应将 `run_dir_rel` 改为 `run_id`、`baseline_run_dir_rel` 改为 `baseline_run_id`。语义 ID 是固定实验标识，不是文件系统路径；实际运行目录只通过分析脚本参数传入，不写入正式数据，可位于任意用户指定位置。
- 可追溯性：`exr_relpath` 仍是相对各自 run 目录的路径，`exr_sha256`、HDR 资产 `sha256` 等真实指纹保持不变；`dome_measurements.csv` 保留逐帧指纹。HDRI 资产不提交，公开摘要只记录文件名、大小、SHA-256、分辨率/通道/色彩空间。

### RenderMan 合并精炼数据（2026-12-24）

RenderMan 结果以命名空间节追加到共享 `data/` 文件；全部 legacy Arnold/Redshift/V-Ray 字段与数值保持不变（已与 Git HEAD 离线对比核验），旧默认命令不会隐式选择 opt-in RenderMan 触发新渲染。关键字段：

- `mapping.json#renderers.renderman`：`size_mapping`（`scale_multiplier x/y/z = 2/2/1`、`reference_area_to_physical_area_factor = 4`）、`reference_area_cm2 = 1.0`、`scales.default`（`arnold_per_effective = 4.0002869147412`、`area_power = 1`、`measurement_status = measured_validated`、`directly_validated = true`、`previous_status = derived_unverified`、`legacy_factor = 1.0358568736784475`）与 `scales.normalized`（`arnold_per_effective = 1.0000717286853`、`area_power = 0`、`measurement_status = measured_validated`、`directly_validated = true`）。补测闭环后两模式均验证（default：8 真实尺寸面积 + 8 几何条件；normalized：受控及正式真实尺寸/几何/实景）。配置 `config/renderers/renderman.json` 以 `mapping_v2`、键 `renderman_default` / `renderman_normalized` 读取。
- `calibration_fit.json#per_renderer.renderman`（`maya_light_lab_renderman_calibration_v1`）：`historical_arnold_reference.g_arnold`；`renderer_and_settings`；`size_mapping`；`size_alignment`（数值 kernel 推导 `C_R/C_A = 1.0000717`、分解核对、积分收敛、实验室尺寸探针预测/残差）；`modes.default/normalized` 实测原始行、拟合与 `legacy_arnold_per_effective_same_scale`；`summary`（历史同尺度因子 `1.0358569`、归一化尺寸对齐因子 `1.0000717`、default 尺寸对齐参考面积因子 `4.0002869`、拟合误差）；`historical_published_summary`；便捷别名 `free_law` / `through_origin`；补测后两模式 `measured_validated` 并保留 `previous_status`。
- `validation.json#renderers.renderman`（`maya_light_lab_renderman_validation_v1`）：12 条实验室验证行，带 `scope_status = historical_same_transform_scale_1x1_lab_validation`、`constants_used`（`g_arnold`、历史同尺度 `k`、归一化尺寸对齐常数）、分组、case 与 EXR 哈希；legacy 顶层验证摘要未动。
- `area_geometry.json#renderers.renderman`（`maya_light_lab_renderman_geometry_v1`）：历史同尺度实测 `modes.default/normalized.conditions/axis_summaries`；`size_correction` 逐条件数值 kernel 推导、数值模型残差与尺寸映射后推导 1.0 比值；`size_aligned_correction_sweep` 修正后归一化/default 实测扫描（16 新渲染，最大绝对 `0.00665%`/`0.00664%`，模式差 `1.59e-5%`，`supplementary_audit` 含预检/20 线程/XY×2/Z1/回读核查）；`summary` 数值残差（最大 `0.0073%`）与实测扫描摘要；`cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`；legacy 顶层模式未动。
- `area_modes.json#renderers.renderman`（`maya_light_lab_renderman_area_modes_v1`）：RenderMan default/normalized 模式行为、`area_basis`、两模式均 `measured_validated` 且 default 保留 `previous_status=derived_unverified`、参考/物理因子 4、历史因子对照、真实尺寸摘要与 `supplementary_validation`；legacy 模式未动。
- `dome_calibration.json#renderers.renderman`（`maya_light_lab_renderman_dome_v1`）：白/彩色/HDRI Dome 拟合及与历史 Arnold/V-Ray 对比、yaw 0°/30° 方向指标、基线 `-90°`；legacy Dome 数据未动。
- `real_size_validation.json#renderers.renderman`（`maya_light_lab_renderman_real_size_validation_v2`）：`reference_vs_physical_area` 定义（因子 4）；`constants_used`；`shapes` 逐形状参考/物理面积、历史 Arnold、`before_formal_normalized`、`controls`、`factors`、`corrected_formal_mapping_prediction`、`normalized_formal_exposure_measured`、`default_size_aligned_measured`、`numeric_geometry`；`summary`（修正前最大 `24.9863%`、受控修正后最大 `0.0261%`、补测前正式预测 `0.0332%`、补测 formal 归一化最大 `0.0332%`、default 多面积最大 `0.0332%`、default 与 normalized 差 `0.0%`、空间 Pearson 范围、两模式 `measured_validated`）；`cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`；`supplementary_audit`（16 新渲染，预检/20 线程/XY×2/Z1/回读核查）；`historical_before_size_correction`；`offline_audit`（24 研究渲染）；legacy 顶层 shapes/summary 未动。
- `real_scene_validation.json#renderers.renderman`（`maya_light_lab_renderman_real_scene_validation_v2`）：`source_scene`、`scene_setup`、`size_mapping`、`reference_vs_physical_area`、`conversion`（归一化因子 `1.0000717`、xy×2 z 不变、公式、灯光参考/实际 scale、面积、曝光）、`conditions` A–D 修正前/仅曝光/仅尺寸/联合/隐藏运行及 `corrected_formal_mapping_prediction`、`formal_exposure_measured` 与 `factors`；`conversion.measured_validation_status`；`additivity` 含 formal 运行；`isolation_intensity_zero_vs_hide_others`；`summary`（修正前最大 `44.2503%`、受控修正后最大 `0.0190%`、补测前预测 `0.0262%`、补测正式实测最大 `0.0262%`）；`run_artifacts`；`offline_audit`（16 研究渲染）；`supplementary_audit`（4 正式渲染，20 线程/XY×2/Z1/回读/源场景核查）；`historical_before_size_correction`；legacy 顶层实景数据未动。
- `provenance.json#renderers.renderman`（`maya_light_lab_renderman_provenance_v1`）：运行时/版本/设置（`thread_limit=20`）、只读历史输入名、分析时冻结输入哈希、生成的命名空间输出路径、`case_inputs`（合并 case 位置）、`standalone_renderman_data_files: []`、验证范围（`measured_directly`、`derived_or_not_directly_measured`、`not_measured`）及复现入口。不保存本机绝对路径或临时运行目录路径。
- 迁移审计：原 15 个平行 RenderMan JSON（`calibration_renderman`、`renderman_calibration`、`renderman_validation`、`renderman_validation_cases`、`renderman_real_size_validation`、`renderman_real_size_default_cases`、`renderman_real_size_normalized_cases`、`renderman_geometry`、`renderman_geometry_default_cases`、`renderman_geometry_normalized_cases`、`renderman_dome`、`renderman_dome_illumination_cases`、`renderman_dome_orientation_cases`、`renderman_real_scene_validation`、`renderman_provenance`）已合并并删除。与 Git HEAD 离线对比确认共享文件中每个 legacy 字段/数值/系数保持不变，仅追加新命名空间键/条目。

## 3. 重新生成

```powershell
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
# 从共享数据/配置生成补测 RenderMan case JSON（不渲染；详见 docs/renderman/README_zh.md）
python scripts/renderman_supplement_cases.py --out-dir <rm-supplement-cases-dir>
# RenderMan 命名空间由保留的隔离 run 目录离线整理（不渲染；详见 docs/renderman/README_zh.md）
python scripts/analyze_renderman.py --calibration-default <rm-cal-default-run> --calibration-normalized <rm-cal-normalized-run> --validation-run <rm-validation-run> --real-size-default <rm-real-size-before-default-run> --real-size-normalized <rm-real-size-before-normalized-run> --real-size-only-size <rm-real-size-scale2x-formal-exp-run> --real-size-only-exposure <rm-real-size-scale1-source-exp-run> --real-size-joint <rm-real-size-scale2x-source-exp-run> --real-size-normalized-formal <rm-real-size-normalized-formal-run> --real-size-default-aligned <rm-real-size-default-aligned-run> --real-size-arnold-pfm-dir <frozen-arnold-real-size-pfm-dir> --geometry-default <rm-geometry-default-run> --geometry-normalized <rm-geometry-normalized-run> --geometry-normalized-formal <rm-geometry-normalized-formal-run> --geometry-default-aligned <rm-geometry-default-aligned-run> --real-scene-run <rm-real-scene-before-run> --real-scene-only-size <rm-real-scene-scale2x-formal-exp-run> --real-scene-only-exposure <rm-real-scene-scale1-source-exp-run> --real-scene-joint <rm-real-scene-scale2x-source-exp-run> --real-scene-hide <rm-real-scene-scale2x-source-exp-hide-run> --real-scene-formal <rm-real-scene-formal-run> --historical-real-scene-arnold-pfm-dir <frozen-arnold-real-scene-pfm-dir> --dome-illumination <rm-dome-illumination-run> --dome-orientation <rm-dome-orientation-run> --historical-orientation-pfm-dir <frozen-vray-orientation-pfm-dir> --out-dir data
```

注意：`generate_validation_cases.py` 会用当时的 `data/mapping.json` 重写 `data/validation_cases.json`；已提交的验证 case 是用当前已发布主常数生成的固定集合。若只重跑验证而不改变常数，直接执行 validation run 与 `build_curated_data.py` 即可。`build_curated_data.py` 的各 run 目录参数均可按上面的命令显式指定（不依赖既有运行目录）。真实尺寸汇总 `real_size_validation.json` / `real_size_measurements.csv` 由 `analyze_real_size.py` 写出，lookDev 测试汇总由 `run_lookdev_test.py` 写出。

2026-12-23 新增实验脚本与精炼数据（命令详见 [Dome、面光模式与几何标定](dome-area-calibration/README_zh.md)）：

```powershell
python scripts/generate_dome_cases.py
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --hdr <path-to-hdr> --out-dir <dome-illumination-run-dir> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json --hdr <path-to-hdr> --out-dir <dome-orientation-run-dir> --width 256 --height 256 --overwrite
# 曝光探针根目录必须包含 run_shader_em1/、run_shader_e1/、run_texture_em1/、run_texture_e1/
python scripts/analyze_dome_calibration.py --illumination-run <dome-illumination-run-dir> --orientation-run <dome-orientation-run-dir> --redshift-exposure-probe <redshift-exposure-probe-root> --out-dir data
python scripts/generate_area_mode_cases.py --out-dir <area-mode-case-dir>
# 用 run_experiment.py --phase custom --cases-json <case-file> 运行 <area-mode-case-dir> 下各 *_lab.json（lab）与 *_real.json（real_cm）；
# 输出子目录必须为 <area-modes-run-root>/<mode>_lab 与 <area-modes-run-root>/<mode>_real，
# <mode> 取 arnold_unnorm、vray_u1、vray_u2、vray_u3、vray_u4；Arnold 加 --arnold-normalize false，
# V-Ray 加 --vray-units <1..4>；--real-baseline-run 指向 real_size phase 生成的运行目录
python scripts/analyze_area_modes.py --run-root <area-modes-run-root> --real-baseline-run <real-size-run-dir> --out-dir data
python scripts/generate_area_geometry_cases.py --out-dir <area-geometry-case-dir>
# 用 run_experiment.py --phase custom --scene-profile geometry 运行各 geometry_<mode>.json；
# 输出子目录必须为 <area-geometry-run-root>/geometry_<mode>（9 个 mode 键）
python scripts/analyze_area_geometry.py --run-root <area-geometry-run-root> --out-dir data
```

`run_experiment.py` 支持扩展参数 `--phase custom --cases-json`、`--arnold-normalize true/false`、`--redshift-units 0..4`、`--vray-units 0..4`、`--renderman-area-normalize true/false` 和 `--scene-profile geometry`；HDRI 路径一律通过 `--hdr`/`<path-to-hdr>` 传入，不在脚本或数据中硬编码本机路径。原始输出只写入用户指定的运行目录。

RenderMan 数据（完整命令见 [RenderMan 支持](renderman/README_zh.md)）在 Maya 2027 上单独整理，不需要为了重生成历史三渲染器文件而执行：

```powershell
python scripts/analyze_renderman.py --calibration-default <rm-cal-default-run> --calibration-normalized <rm-cal-normalized-run> --validation-run <rm-validation-run> --real-size-default <rm-real-size-default-run> --real-size-normalized <rm-real-size-normalized-run> --geometry-default <rm-geometry-default-run> --geometry-normalized <rm-geometry-normalized-run> --dome-illumination <rm-dome-illumination-run> --dome-orientation <rm-dome-orientation-run> --real-scene-run <rm-real-scene-run> --historical-orientation-pfm-dir <frozen-vray-orientation-pfm-dir> --historical-real-scene-arnold-pfm-dir <rm-real-scene-run>/pfm_static/arnold --out-dir data
```
