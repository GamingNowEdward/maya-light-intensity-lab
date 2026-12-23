# 数据说明

`data/` 是精炼、可分享的结果数据（纯 JSON/CSV，无渲染图或大文件）。原始 EXR、PFM、日志、隔离 Maya profile、场景 `.ma` 都在 `outputs/` 下且被 `.gitignore` 忽略；`data/` 由 `scripts/build_curated_data.py` 从三个 run 显式生成：

- `outputs/calibration_primary`：主标定（Arnold、Redshift 新建默认 `normalize=False`、V-Ray）
- `outputs/validation_primary`：主验证（同上）
- `outputs/calibration_redshift_normalized`：次要对照标定（Redshift 显式 `normalize=True`）
- `outputs/real_size_primary`：真实尺寸验证（10×10 cm 卡片场景，8 个形状 ×3 渲染器）
- `outputs/lookdev_scene_test_final`：给定 lookDev 场景派生副本测试（Arnold/Redshift/V-Ray）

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
| `calibration_cases.json` | 32 个主标定 run case（26 个标定网格 + 6 个尺寸探针）的完整参数与角色。 |
| `redshift_normalized_cases.json` | 11 个次要 Redshift `normalize=True` case（9 个网格 + 2 个尺寸探针）。 |
| `validation_cases.json` | 20 个固定验证 case（由主标定常数一次性生成并提交，不随后续重拟合改变）。 |
| `measurements.csv` | 主标定 + 验证全部 52 帧的逐帧测量与哈希（不含 pilot/诊断）。 |
| `measurements_redshift_normalized.csv` | 次要 Redshift `normalize=True` 标定 11 帧的测量。 |
| `validation.csv` | 20 个验证 case 的输入、目标 Arnold 等效亮度 `S`、实测/预测亮度、相对误差。 |
| `validation.json` | 验证汇总：逐 case 误差与按 `group`（4 个亮度档）统计的离散度/最大误差。 |
| `native_defaults.json` | 三渲染器新建灯光节点默认值、枚举、属性存在性、主实验配置回读、接收材质回读；`variants.redshift_normalize_true` 记录次要配置。 |
| `provenance.json` | 三个 run 的环境：Maya/插件/OCIO 版本、分辨率、场景 sha256、进程耗时、水印/许可命中记录（均为空）、Redshift `normalize` 与逐帧进程信息。 |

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

- `runs.calibration` / `runs.validation` / `runs.redshift_normalized_calibration` / `runs.real_size_validation`：每个 run 的进程返回码/耗时（Redshift 逐帧子进程列表在 `outputs/.../render_manifest.json`）/水印许可命中、逐渲染器 Maya 与插件版本、OCIO 配置、颜色管理、相机/灯光 shape 名、分辨率、`redshift_normalize`、场景 profile、相对路径与 sha256。
- `lookdev_scene_test`：给定 lookDev 场景派生副本测试的源场景路径、状态、耗时与各阶段进程/水印命中记录。
- 运行目录/场景/EXR 路径均为相对项目根的路径；仅插件安装文件（`Program Files` 下的插件 `.mll`）作为环境记录保留本机绝对路径。

### P1 新增精炼数据（2026-12-23）

- `p1_dome_calibration.json` / `p1_dome_measurements.csv`：Dome 白/彩色常量、指定 8k HDRI、方向背景 yaw 0°/30°、Redshift Shader/Texture 曝光探针；含资产文件名、大小、SHA-256、分辨率/通道/格式（不记录本地路径）。case 为 `dome_illumination_cases.json`、`dome_orientation_cases.json`。
- `p1_area_modes.json` / `p1_area_modes_real_size.csv`：Arnold `normalize=false` 与 V-Ray `units=1..4` 的 lab 标定、尺寸探针、real_cm 8 形状与新 `k`/`p`；既有常数在 `baseline.existing_constants` 保留并核对未变。
- `p1_geometry.json` / `p1_geometry_measurements.csv`：9 个面积模式在合成 40×40 cm 灰卡上的面积（1/4/16 cm²）、距离（4/8/16 cm）、入射角（0/30/60/75°）扫描与逐条件比值。
- 原始 run 在忽略的 `outputs/p1_dome_illumination_256/`、`outputs/p1_dome_orientation_256/`、`outputs/p1_dome_probe_rs/`、`outputs/p1_area_modes/`、`outputs/p1_geometry/`；HDRI 资产不提交，公开摘要只记录文件名、大小、SHA-256、分辨率/通道/色彩空间。

## 3. 重新生成

```powershell
python scripts/run_experiment.py --phase calibration --out-dir outputs/calibration_primary --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir outputs/validation_primary --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir outputs/calibration_redshift_normalized --overwrite
python scripts/run_experiment.py --phase real_size --out-dir outputs/real_size_primary --overwrite
python scripts/analyze_real_size.py --run-dir outputs/real_size_primary --out-dir data
python scripts/run_lookdev_test.py --run-dir outputs/lookdev_scene_test_final
python scripts/build_curated_data.py --calibration-run outputs/calibration_primary --validation-run outputs/validation_primary --redshift-normalized-run outputs/calibration_redshift_normalized --real-size-run outputs/real_size_primary --lookdev-run outputs/lookdev_scene_test_final --out-dir data
```

注意：`generate_validation_cases.py` 会用当时的 `data/mapping.json` 重写 `data/validation_cases.json`；已提交的验证 case 是用当前已发布主常数生成的固定集合。若只重跑验证而不改变常数，直接执行 validation run 与 `build_curated_data.py` 即可。`build_curated_data.py` 的默认 run 路径分别为 `outputs/calibration_primary`、`outputs/validation_primary`、`outputs/calibration_redshift_normalized`、`outputs/real_size_primary`、`outputs/lookdev_scene_test_final`。真实尺寸汇总 `real_size_validation.json` / `real_size_measurements.csv` 由 `analyze_real_size.py` 写出，lookDev 测试汇总由 `run_lookdev_test.py` 写出。

P1（2026-12-23）新增实验脚本与精炼数据（命令详见 [P1 标定](p1-calibration/README_zh.md)）：

```powershell
python scripts/generate_dome_cases.py
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --hdr <path-to-hdr> --out-dir outputs/p1_dome_illumination_256 --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json --hdr <path-to-hdr> --out-dir outputs/p1_dome_orientation_256 --width 256 --height 256 --overwrite
python scripts/analyze_dome_calibration.py --illumination-run outputs/p1_dome_illumination_256 --orientation-run outputs/p1_dome_orientation_256 --out-dir data
python scripts/generate_p1_area_cases.py
python scripts/analyze_p1_area_modes.py
python scripts/generate_p1_geometry_cases.py
python scripts/analyze_p1_geometry.py
```

`run_experiment.py` 在 P1 扩展支持 `--phase custom --cases-json`、`--arnold-normalize true/false`、`--redshift-units 0..4`、`--vray-units 0..4` 和 `--scene-profile geometry`；HDRI 路径一律通过 `--hdr`/`<path-to-hdr>` 传入，不在脚本或数据中硬编码本机路径。原始输出仍只写入忽略的 `outputs/`。
