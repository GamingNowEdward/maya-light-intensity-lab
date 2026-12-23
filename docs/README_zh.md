# Maya Light Intensity Lab 中文入口

[English](README.md)

本仓库是独立的三渲染器 Maya 面光亮度映射实测研究仓，覆盖：

- Arnold `aiAreaLight`：`intensity` × `2^exposure`（默认 `normalize=True`）
- Redshift `RedshiftPhysicalLight`：`intensity` × `2^exposure`（**新建节点默认 `normalize=False`** 为主基准；显式 `normalize=True` 为单独变体）
- V-Ray `VRayLightRectShape`：`intensityMult`（界面显示 Intensity；没有 exposure；默认 `units=0`）

1×1 参考灯下的主测量映射（`data/mapping.json`）：

```text
J_A = 4.000374317 × J_R = 4.006909711 × J_V    （Redshift normalize=False，新建默认）
J_A = 1.000093578 × J_R_norm                    （Redshift normalize=True 变体）
```

对于发光面积为 `area_cm2` 的矩形灯（Maya cm²，`width_cm × height_cm`，相对 1×1 cm 参考灯；默认 `1.0`）：

```text
S = J_A = 4.000374317 × area_cm2 × J_R = 4.006909711 × area_cm2 × J_V
```

`area_cm2` 因子只作用于面积敏感渲染器（`Redshift normalize=False`、`V-Ray units=0`）；Arnold `normalize=True` 与 Redshift `normalize=True` 为面积归一化，不使用该项。V-Ray `intensityMult` 与 Redshift 默认有效强度几乎 1:1（`1.00163`）；Arnold 归一化有效强度在 1×1 cm 下约为它们的 1/4。Redshift `normalize=True` 与 Arnold 约 1:1（`1.00009`）。

本仓库是独立研究仓，不修改给定 lookDev 场景、`light_conversion_reference.ma`、`materialConvert` 或任何其它产品仓库，也不是它们的运行时依赖。主标定/验证与真实尺寸几何由脚本合成生成（另在用户指定的忽略运行目录下生成给定 lookDev 场景的派生副本）；后续实景验证只操作忽略目录下 `light_conversion_reference.ma` 的副本。每次渲染均使用无头 `mayapy` + `Render.exe` 在隔离 Maya profile 中完成，不驱动前台 Maya 客户端。

## 文档导航

- [项目中文总览 (README_zh.md)](../README_zh.md) / [English overview (README.md)](../README.md)
- [主要发现 (FINDINGS_zh.md)](FINDINGS_zh.md) / [English](FINDINGS.md)：结论、六方向换算公式、面积验证、两参数拆分规则、边界
- [实验方法 (METHOD_zh.md)](METHOD_zh.md) / [English](METHOD.md)：假设、拟合、误差口径、尺寸探针、真实尺寸/lookDev 场景测试、标定/验证划分
- [原生灯光属性 (NATIVE_ATTRIBUTES_zh.md)](NATIVE_ATTRIBUTES_zh.md) / [English](NATIVE_ATTRIBUTES.md)：三个灯光节点的属性名、默认值、枚举与实验配置
- [渲染与复现 (RENDERING_zh.md)](RENDERING_zh.md) / [English](RENDERING.md)：Maya 2024（默认）/Maya 2027 无头 `mayapy` + `Render.exe` 流程、按版本工具解析与覆盖、提取版本继承、Maya 版本校验、场景设置、质量门禁、复现命令
- [数据说明 (DATA_zh.md)](DATA_zh.md) / [English](DATA.md)：`data/` 文件与字段、原始数据与 curated 数据、重新生成方式
- [实景验证（中英）](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)：`light_conversion_reference.ma` 只读副本后续验证（三灯、Lambert/PBR、GI 0/1/4 次反弹、V-Ray 遮挡、区域/像素指标、几何对照）；精炼数据 `data/real_scene_validation.json`
- [Dome、面光模式与几何标定（中英）](dome-area-calibration/README_zh.md) / [English](dome-area-calibration/README.md)：2026-12-23 Dome 常量/HDRI/方向、Arnold `normalize=false`、V-Ray `units=1..4` 与面积/距离/入射角适用范围；精炼数据 `data/dome_calibration.json`、`data/area_modes.json`、`data/area_geometry.json`
- [渲染器配置与接入说明（中英）](RENDERERS_zh.md) / [English](RENDERERS.md)：`config/renderers.json` 与各渲染器配置、`light_lab/registry.py` 统一查询、轻量 Maya 适配器、通用 Area/Dome 实验生成/场景构建/渲染调度/基础分析/面积换算、未校准仅实验规则与虚拟渲染器扩展路径

## 核心结果

- **测量范围**：26 帧标定 + 20 帧独立验证。线性规律残差：过原点拟合最大相对残差 ≤ 0.0234%，自由幂律拟合最大相对残差 ≤ 0.011%；验证最大相对误差 **0.01705%**，平均 **0.00358%**。
- **Redshift 必须区分 `normalize`**：新建默认 `normalize=False` 时 1 个原生单位（1×1 cm 参考灯）对应 `4.000374317` 个 Arnold 单位；显式 `normalize=True` 时对应 `1.000093578`（保存在 `variants.redshift_normalize_true`；CLI token 为 `redshift_normalized`）。
- **真实尺寸面积验证**：10×10 cm 漫反射卡片场景、灯距约 34.4 cm，8 个矩形形状（2.5×2.5 到 20×20 cm；面积 6.25–400 cm²；长宽比 1:1 / 4:1 / 1:4）。跨渲染器单位有效强度比值与面积感知常数的最大误差：**0.018%**（Redshift/Arnold）、**0.150%**（V-Ray/Arnold）、**0.247%**（Redshift/V-Ray）；对数-对数面积指数 `0.99993` / `1.00009`；5×5 cm 三渲染器匹配亮度离散度 **0.0857%**。
- **给定 lookDev 场景测试**（`lookDev_v01_1_ARN.mb` 派生副本；灯光贴图断开并设为白色、移除 dome、替换为纯漫反射灰材质、保留原三盏 50×50 cm 面光变换）：Arnold / Redshift 默认 / V-Ray 的全画面平均线性亮度离散度 **0.200%**（5×5 分区最大离散度 **0.432%**）。
- **灯尺寸行为（0.5×/1×/2× 探针）**：Redshift 默认与 V-Ray `units=0` 行为几乎一致（相对单位尺寸预测：0.5× → `0.259×`，2× → `3.518×`）；Arnold `normalize=True` 与 Redshift `normalize=True` 保持在单位尺寸附近（`1.036×` / `0.880×`，近场几何重分布）。离线模型/CLI 已通过 `--area-cm2` 支持矩形灯面积感知换算；超出已测范围、非矩形形状和极端距离尚未验证。
- **Redshift 边界**：输出在约 `21.1` 亮度以上会饱和，因此标定点都控制在饱和区以下；Redshift 采用每帧独立 `Render.exe` 进程渲染，避免多帧 OptiX RT reset 导致的灯光状态异常。
- **Dome、面光模式与几何标定（2026-12-23）**：Dome 白/彩色常量相对 Arnold 差 ≤0.037%、指定 8k HDRI 差 ≤0.313%，全部使用 `factor=1.0` 原始有效强度 profile；Redshift Shader 模式忽略 `exposure0`，Texture 模式应用它（曝光 ±1 时比值 4×）。Arnold `normalize=false` 测得 `k=4.0, p=1`；V-Ray `units=1..4` 测得 `k=6.377634…/0.008014286…/4355.871…/5.473849…`、`p=0/1/0/1`，5×5 cm real_cm 最大误差 ≤0.157%。几何扫描（1–16 cm²、4–16 cm、0–75°）给出 Redshift 相对 Arnold ≤0.012 pp、V-Ray 角度残差最大约 1.07 pp；近场绝对响应仍随尺寸/距离/角度变化。详见 [Dome、面光模式与几何标定](dome-area-calibration/README_zh.md)。

## 快速开始

在仓库根目录执行（Windows PowerShell 或 POSIX shell 均可）：

```powershell
python -m unittest discover -s tests
python -m light_lab --help
python -m light_lab renderers --json
python -m light_lab constants
python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold
python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold --area-cm2 25
python -m light_lab convert --from vray --intensity 30 --to redshift
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
```

- `unittest` 离线运行，不需要 Maya、渲染器或网络。
- `python -m light_lab convert` 是使用 `data/mapping.json` 中实测常数的离线参考计算器；渲染器 token `redshift` 表示新建默认 `normalize=False`，`redshift_normalized` 表示显式 `normalize=True`；`--area-cm2` 默认 `1.0`（1×1 cm 参考灯），真实灯光应设为实际矩形灯面积（`width_cm × height_cm`）。渲染器/模式/属性/插件知识由 `light_lab/registry.py` 从 `config/renderers.json` 与各渲染器配置查询；实测常数仍保存在 `data/`。
尖括号占位符由用户替换为选定的目录/文件路径；所选运行目录由 `.gitignore` 忽略。`run_lookdev_test.py` 需要显式提供 `--source-scene` 与 `--run-dir`，`build_curated_data.py` 的各个运行目录参数必须指向前述命令生成的对应 run 目录。

- `scripts/run_experiment.py` 负责构建、渲染并提取真实 Maya 场景；渲染只写入指定运行目录。Redshift 采用每帧独立进程渲染，避免多帧 RT 状态异常。`scripts/run_lookdev_test.py` 在指定运行目录下生成给定 lookDev 场景的派生副本；源场景不会被修改。详见 [RENDERING_zh.md](RENDERING_zh.md)。

## 最小目录结构

```text
light_lab/        离线模型/CLI、registry、experiments、dispatch、按版本 Maya 工具解析、PFM 统计、拟合、无头 Maya 场景构建/提取、light_lab/adapters 适配器
config/           渲染器 manifest 与各渲染器配置（节点、属性、插件、强度模型、模式、实验参数、能力）
scripts/          run_experiment.py、run_lookdev_test.py、analyze_real_size.py、数据构建脚本
data/             curated 映射常数/变体、原生默认值、case、测量、验证、真实尺寸/lookDev 数据、provenance
docs/            中英文研究文档（含 `dome-area-calibration/` 与 `real-scene-validation/` 双语专题）
tests/            离线标准库 unittest 套件（含虚拟渲染器 registry/扩展测试）
```
