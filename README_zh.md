# Maya Light Intensity Lab

[English](README.md)

独立实测研究仓，测量 **Maya 矩形面光在 Arnold、Redshift 与 V-Ray 之间的亮度关系**，并提供以渲染器命名空间并入公共数据文件的 **RenderMan 28.0 / Maya 2027** 标定与验证数据：

- Arnold `aiAreaLight`：`intensity` × `2^exposure`（默认 `normalize=True`）
- Redshift `RedshiftPhysicalLight`：`intensity` × `2^exposure`（**新建节点默认 `normalize=False`** 为主基准；显式 `normalize=True` 为单独变体）
- V-Ray `VRayLightRectShape`：`intensityMult`（界面显示 “Intensity”；没有 exposure；默认 `units=0`）
- RenderMan `PxrRectLight`（仅 Maya 2027，显式 opt-in）：`intensity` × `2^exposure`；尺寸对齐归一化 `areaNormalize=True`（`p=0`）使用 `C_R/C_A = 1.0000717286853` 与 xy scale ×2；新建默认 `areaNormalize=False`（`p=1`）每 1 cm² 参考面积使用 `4.0002869147412`；两模式现均实测/验证（default 保留 `previous_status=derived_unverified`，历史同尺度 `k = 1.0358568736784475` 仅保留对照）

1×1 参考灯下的主测量映射（`data/mapping.json`）：

```text
J_A = 4.000374317 × J_R = 4.006909711 × J_V    (Redshift normalize=False, fresh default)
J_A = 1.000093578 × J_R_norm                    (Redshift normalize=True variant)
```

对于发光面积为 `area_cm2` 的矩形灯（Maya cm²，`width_cm × height_cm`，相对 1×1 cm 参考灯；默认 `1.0`）：

```text
S = J_A = 4.000374317 × area_cm2 × J_R = 4.006909711 × area_cm2 × J_V
```

`area_cm2` 因子只作用于面积敏感渲染器（`Redshift normalize=False`、`V-Ray units=0`）；Arnold `normalize=True` 与 Redshift `normalize=True` 为面积归一化，不使用该项。V-Ray `intensityMult` 与 Redshift 默认有效强度几乎 1:1（`1.00163`）；Arnold 归一化有效强度在 1×1 cm 下约为它们的 1/4。Redshift `normalize=True` 与 Arnold 约 1:1（`1.00009`）。

本仓库是独立研究仓，不修改给定 lookDev 场景、`light_conversion_reference.ma`、`materialConvert` 或任何其它产品仓库，也不是它们的运行时依赖。主标定/验证与真实尺寸几何均由脚本合成生成（另在用户指定的忽略运行目录下生成给定 lookDev 场景的派生副本）；后续实景验证只操作忽略目录下 `light_conversion_reference.ma` 的副本。历史记录保持不变。每次渲染均使用无头 `mayapy` + `Render.exe` 在隔离 Maya profile 中完成，不驱动前台 Maya 客户端。

## 文档

- [文档索引 — English (docs/README.md)](docs/README.md) / [中文文档索引 (docs/README_zh.md)](docs/README_zh.md)
- [主要发现 — English (docs/FINDINGS.md)](docs/FINDINGS.md) / [中文 (docs/FINDINGS_zh.md)](docs/FINDINGS_zh.md)：结论、六方向换算公式、面积感知验证、拆分规则、边界
- [实验方法 — English (docs/METHOD.md)](docs/METHOD.md) / [中文 (docs/METHOD_zh.md)](docs/METHOD_zh.md)：假设、拟合、误差口径、尺寸探针、真实尺寸/lookDev 测试、标定/验证划分
- [原生灯光属性 — English (docs/NATIVE_ATTRIBUTES.md)](docs/NATIVE_ATTRIBUTES.md) / [中文 (docs/NATIVE_ATTRIBUTES_zh.md)](docs/NATIVE_ATTRIBUTES_zh.md)：原生灯光属性名、默认值、枚举与实验配置
- [渲染与复现 — English (docs/RENDERING.md)](docs/RENDERING.md) / [中文 (docs/RENDERING_zh.md)](docs/RENDERING_zh.md)：Maya 2024（默认）/Maya 2027 的无头 `mayapy` + `Render.exe` 流程、按版本工具解析与显式覆盖、提取版本继承、Maya 版本校验、场景设置、质量门禁、复现命令
- [数据说明 — English (docs/DATA.md)](docs/DATA.md) / [中文 (docs/DATA_zh.md)](docs/DATA_zh.md)：`data/` 文件与字段、原始数据与 curated 数据、重新生成方式
- [实景验证 — English (docs/real-scene-validation/README.md)](docs/real-scene-validation/README.md) / [中文 (docs/real-scene-validation/README_zh.md)](docs/real-scene-validation/README_zh.md)：在 `light_conversion_reference.ma` 只读副本上的后续验证（三灯、Lambert/PBR、GI 0/1/4 次反弹、V-Ray 遮挡、区域/像素指标、几何对照）；精炼数据见 [data/real_scene_validation.json](data/real_scene_validation.json)
- [Dome、面光模式与几何标定 — English (docs/dome-area-calibration/README.md)](docs/dome-area-calibration/README.md) / [中文 (docs/dome-area-calibration/README_zh.md)](docs/dome-area-calibration/README_zh.md)：2026-12-23 Dome 常量/HDRI/方向、Arnold `normalize=false`、V-Ray `units=1..4` 与面积/距离/入射角适用范围；精炼数据见 `data/dome_calibration.json`、`data/area_modes.json`、`data/area_geometry.json`
- [新渲染器接入与验收指南（中英）](docs/RENDERER_ACCEPTANCE_zh.md) / [English](docs/RENDERER_ACCEPTANCE.md)：强制接入/验收流程——授权与渲染预算、版本/隔离/20 线程启动前与运行中核验、基线冻结、默认值/物理尺寸/面积语义、适配器/注册/CLI/旧命令兼容、独立标定与留出验证、正式参数端到端实渲、能力矩阵、共享数据/再生成、实测与推导状态、误差标准、异常复测、独立验收清单/证据模板、阻塞升级与不适用范围
- [渲染器配置与接入说明 — English (docs/RENDERERS.md)](docs/RENDERERS.md) / [中文 (docs/RENDERERS_zh.md)](docs/RENDERERS_zh.md)：`config/renderers.json` 与各渲染器配置、`light_lab/registry.py` 查询、轻量 Maya 适配器、通用 Area/Dome 实验生成/场景构建/渲染调度/基础分析/面积换算、未校准仅实验渲染器与虚拟渲染器扩展路径
- [RenderMan 28.0 / Maya 2027 支持 — English (docs/renderman/README.md)](docs/renderman/README.md) / [中文 (docs/renderman/README_zh.md)](docs/renderman/README_zh.md)：环境/许可/线性 EXR、20 线程 CPU 保护、PxrRectLight 强度/曝光/areaNormalize 标定与验证、真实尺寸与几何边界、Dome 常量/HDRI/方向检查、尺寸约定修正（Arnold 物理边长 2× vs PxrRectLight 1×；参考面积 vs 物理面积；防止重复补偿）、真实尺寸与实景 A–D 修正前后实测对照、保留历史字段的 `data/` 嵌套命名空间、复现命令与验证范围

## 核心结果

- **测量范围**：26 帧标定 + 20 帧独立验证。线性规律残差：过原点拟合最大相对残差 ≤ 0.0234%，自由幂律拟合最大相对残差 ≤ 0.011%；验证最大相对误差 **0.01705%**，平均 **0.00358%**。
- **Redshift 必须区分 `normalize`**：新建默认 `normalize=False` 时 1 个原生单位（1×1 cm 参考灯）对应 `4.000374317` 个 Arnold 单位；显式 `normalize=True` 时对应 `1.000093578`（保存在 `variants.redshift_normalize_true`；CLI token 为 `redshift_normalized`）。
- **真实尺寸面积验证**：10×10 cm 漫反射卡片场景、灯距约 34.4 cm，8 个矩形形状（2.5×2.5 到 20×20 cm；面积 6.25–400 cm²；长宽比 1:1 / 4:1 / 1:4）。跨渲染器单位有效强度比值与面积感知常数的最大误差：**0.018%**（Redshift/Arnold）、**0.150%**（V-Ray/Arnold）、**0.247%**（Redshift/V-Ray）；对数-对数面积指数 `0.99993` / `1.00009`；5×5 cm 三渲染器匹配亮度离散度 **0.0857%**。
- **给定 lookDev 场景测试**（`lookDev_v01_1_ARN.mb` 派生副本；灯光贴图断开并设为白色、移除 dome、替换为纯漫反射灰材质、保留原三盏 50×50 cm 面光变换）：Arnold / Redshift 默认 / V-Ray 的全画面平均线性亮度离散度 **0.200%**（5×5 分区最大离散度 **0.432%**）。
- **灯尺寸行为（0.5×/1×/2× 探针）**：Redshift 默认与 V-Ray `units=0` 行为几乎一致（相对单位尺寸预测：0.5× → `0.259×`，2× → `3.518×`）；Arnold `normalize=True` 与 Redshift `normalize=True` 保持在单位尺寸附近（`1.036×` / `0.880×`，近场几何重分布）。离线模型/CLI 已通过 `--area-cm2` 支持矩形灯面积感知换算；超出已测范围、非矩形形状和极端距离尚未验证。
- **Redshift 边界**：输出在约 `21.1` 亮度以上会饱和，因此标定点都控制在饱和区以下；Redshift 采用每帧独立 `Render.exe` 进程渲染，避免多帧 OptiX RT reset 导致的灯光状态异常。
- **Dome、面光模式与几何标定（2026-12-23）**：Dome 白/彩色常量相对 Arnold 差 ≤0.037%、指定 8k HDRI 差 ≤0.313%，全部使用 `factor=1.0` 原始有效强度 profile；Redshift Shader 模式忽略 `exposure0`，Texture 模式应用它（曝光 ±1 时比值 4×）。Arnold `normalize=false` 测得 `k=4.0, p=1`；V-Ray `units=1..4` 测得 `k=6.377634…/0.008014286…/4355.871…/5.473849…`、`p=0/1/0/1`，5×5 cm real_cm 最大误差 ≤0.157%。几何扫描（1–16 cm²、4–16 cm、0–75°）给出 Redshift 相对 Arnold ≤0.012 pp、V-Ray 角度残差最大约 1.07 pp；近场绝对响应仍随尺寸/距离/角度变化。详见 [Dome、面光模式与几何标定](docs/dome-area-calibration/README_zh.md)。
- **RenderMan 28.0 / Maya 2027（2026-12-24，合并命名空间 + 补测闭环）**：所有运行强制 20 CPU 线程（启动前回读 + 每帧日志 `20 render threads` 核实），仅在 Maya 2027 下使用 32 位浮点线性 EXR。相同 transform scale 下历史 Arnold `aiAreaLight` 物理边长为 `PxrRectLight` 的 2 倍；旧 `k=1.0358568736784475` 吸收了该几何差（`C_R/C_A=1.0000717286853`）。修正归一化换算使用 xy scale ×2、z 不变、`areaNormalize=True`、`exposure=source−log2(C_R/C_A)`。已有 40 次研究渲染离线重分析显示真实尺寸最大误差 `+24.9863%` -> 受控 `−0.0261%`、实景 A–D `+44.2503%` -> 受控 `0.0190%`；补测闭环新增 36 帧（未重复原 40 帧）：真实尺寸 formal 归一化与 default `areaNormalize=False` 多面积各自实测最大绝对 **`0.0332%`**（default 与 normalized 差 `0.0%`），修正几何扫描两模式最大绝对 **`0.00665%`/`0.00664%`**（16 帧），正式实景 A–D 最大绝对 **`0.0262%`**，空间 Pearson `0.99974–0.99995`，单一映射审计全真。两模式现均 `measured_validated`（default `previous_status=derived_unverified`）；几何核实 XY×2/Z=1、预检/20 线程/回读核查全真。Dome 常量相对 Arnold 差 ≤`0.0004%`、HDRI 差 `0.2702%`、基线 `-90°`。数据并入共享 `data/` 命名空间并保留历史字段；RenderMan 实验仍显式 opt-in（`--renderers renderman`）。详见 [RenderMan 支持](docs/renderman/README_zh.md)。

## 实景验证（`light_conversion_reference.ma` 副本的后续研究）

后续研究（2026-12-22 记录）在 `light_conversion_reference.ma` 的只读副本中检验换算常数：三盏真实转换的矩形面光（Key/Fill/Rim）、中性 Lambert 材质（`color=0.5`、`diffuse=1.0`）、GI 关/1/4 次反弹及几何对照。历史 QA 数据未改动，标定常数与代码未改动；完整表格、对照、图表与原始记录索引见 [docs/real-scene-validation/README.md](docs/real-scene-validation/README.md) / [README_zh.md](docs/real-scene-validation/README_zh.md)，精炼指标见 [data/real_scene_validation.json](data/real_scene_validation.json)。要点：

- **指标与转换核对。** 副本使用 Arnold `normalize=True`、显式 Redshift `normalize=True` 变体和 V-Ray `units=0`（含面积因子）。`mean Y` 是从原始线性 EXR 像素计算的比较代理 `0.2126 R + 0.7152 G + 0.0722 B`（不是 ACEScg 物理亮度）；全画面、区域掩膜和逐像素残差均明确分母（`vs sum` 与 `vs Arnold D` 不同）。渲染分辨率为 960×540（另有 320×180 初筛）、第 1 帧、原始线性浮点，无降噪或色调映射。真实 `LightConverter` 转换 3/3 通过，无 `WARN`/`ERROR`；标定导致的强度变化约为 −0.0094%（Redshift Exposure −0.000135 EV）和 ≤3×10⁻⁸（V-Ray 回读），远小于渲染差异。
- **历史 QA 语境与 GI 反弹预算。** 在中性 Lambert 上，原 +3.64% Redshift 与 +3.06% V-Ray 全图差异主要来自 GI 反弹不匹配（Arnold 1 次、Redshift 4 次、V-Ray 默认 Brute Force + Light Cache `dmc_depth=3` 接近 4 次反弹平台）。匹配 GI 后，Redshift 与 Arnold 差在 0.02% 以内（1 次反弹 −0.0126%，4 次反弹 −0.0119%）；V-Ray 原差异主要来自 GI 深度。匹配 4 次 BF/BF 的 V-Ray 在默认灯光可见性下仍观察到 −0.6120% 的全图差（1 次反弹为 −0.7930%）；由于未在无遮挡设置下复测 GI 开条件，不能通过减去 GI 关的 −0.3141% 跨条件拆分原因。默认 V-Ray BF+LC `dmc_depth=3`（相对 GI 关 +26.021%）只近似 4 次 BF/BF（+25.961%；全图 `mean Y` 差 +0.047%），并非等价复现。原 PBR Redshift +6.91% 差异未定位根因，不能外推到 Lambert。
- **可加性需要匹配遮挡几何；V-Ray `invisible` 有副作用。** GI 关时 Arnold 逐像素精确可加（`D` 对 `A+B+C`），Redshift 相对 Arnold（`D`）为 −0.0177%，而 V-Ray 基线相对 Arnold（`D`）为 −0.3141%、相对单灯之和为 −0.3513%。根因是 `VRayLightRectShape.invisible=False` 默认值：Rim 灯矩形遮挡了部分 Key/Fill 阴影射线。单灯场景隐藏了其它灯矩形，因此 `D−(A+B+C)` 不是同条件可加性测试。仅 `Rim.invisible=True` 或全部灯 `invisible=True` 时，`D=A+B+C` 在 960×540 下恢复到浮点精度（99.998% 像素；8 个轮廓像素残差 ≤0.00701；最暗 20% 最大残差 0），D 相对 Arnold 从 −0.3141% 变为 +0.0373%；关闭全部阴影同样消除 320×180 初筛中的残差。`invisible=True` 还会隐藏相机可见的灯矩形（960×540：3 个像素，最大 5.1×10⁻⁴；320×180：2 个像素），所以只是诊断对照，不是产品修复；`primaryVisibility=False` 不消除遮挡。Cutoff、提高采样、纯漫反射 `VRayMtl`、概率灯光/一致光照元素开关、默认/隐藏灯、GI 插值、`shadowBias` 和输出 clamp 都不改变残差；内部诊断 `VRAY_DIRECT_EVAL_LIGHT_TREE=0`（非 Maya 属性）排除了 V-Ray light tree。
- **消除遮挡后的残差；距离、面积与入射角。** 消除互遮挡后，最暗 20% 仍相对 Arnold 差 −1.2091%（最暗 10%：−2.0709%），逐像素空间差仍在（平均绝对 0.002347、RMSE 0.004901），因此只修正了全局均值偏差。独立合成平面上，V-Ray−Arnold 残差随距离保持为正（4 cm +0.5811% → 16 cm +0.0645%）且随灯边长保持为正（0.5 cm +0.2952% → 8 cm +0.0465%；面积归一化主体正确，`intensityMult×A` 恒定），入射角是唯一变号轴：0° +0.2871% → 75° −0.8836%，约在 43–45° 过零（跨度约 1.17 pp）。颜色、原生纯漫反射材质对和高采样均不消除残差；简单遮挡球会增加局部残差（+0.015 pp）但不翻转符号。平面上三灯可加到数值精度（Arnold +1.1×10⁻⁹%、V-Ray +2.5×10⁻⁸%），与场景遮挡几何依赖一致。几何趋势是不同单灯符号的候选机制，不是逐灯唯一归因；不声称像素级或 0.1% 级等价（高采样下掠射/近场残差约 0.89%）。
- **区域/像素指标与边界。** GI 增益（Arnold / Redshift / V-Ray）：`E−D` 为 +21.9% / +21.9% / +21.3%，`F−E` 为 +3.65% / +3.66% / +3.84%，`F−D` 为 +26.3% / +26.3% / +26.0%；Fill 主导区最大（约 +133%），最暗 20% 为 +116%–+123%，Rim 主导区最小（约 +8.7%）。匹配 4 次反弹的 Redshift−Arnold 在直接光亮度五分位为 −0.041%..+0.013%，每个 5×5 网格为 −0.03%..+0.02%；V-Ray 有 21/25 个网格在 ±1.0% 内（最差右下暗部格 −11.35%），Q1 为 −6.98%（D）/ −3.99%（F），Q5 为 +0.27%（D）/ −0.05%（F）。V-Ray 的 D 残差集中在 Key/Fill/背景，Rim 主导区相对 Arnold 为 +0.016%；GI 开且匹配反弹的 V-Ray 结果是默认灯光可见性下的全图观察值，未拆分直接/间接原因。证据仅限 Maya 2024 与所列插件版本、CPU V-Ray、单相机/单帧、静态矩形灯、Lambert 与一种纯漫反射 `VRayMtl`、GI 关遮挡证据，以及合成 40×40 cm 平面（每轴 5–6 个点，不是连续曲线或二维网格）；复杂法线/遮挡、高光/反射/折射/SSS/贴图材质、Dome/非矩形灯、环境、DoF/运动模糊、动画、GPU 及其他设置未测。PBR +6.91% 和剩余暗区单灯差异未完全分解。这些结果限定真实多灯/GI 场景的精度边界，不修改标定常数。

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
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman_normalized
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman --reference-area-cm2 25
python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to renderman --reference-area-cm2 25
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration --renderers renderman --maya-version 2027 --out-dir <renderman-calibration-run-dir> --overwrite
python scripts/run_renderman_real_scene.py --source-scene <path-to-light_conversion_reference.ma> --out-dir <renderman-real-scene-run-dir> --overwrite
# 目标 Maya 2027（默认仍为 2024）；支持显式 --mayapy/--render-exe/--maya-env/--oiio 覆盖
python scripts/run_experiment.py --phase pilot --renderers arnold --maya-version 2027 --out-dir <maya2027-run-dir> --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
```

- `unittest` 离线运行，不需要 Maya、渲染器或网络。
- `python -m light_lab convert` 是离线参考计算器，使用共享 `data/mapping.json` 中的实测常数（历史常数与 `renderers.renderman.scales`）；渲染器 token `redshift` 表示新建默认 `normalize=False`，`redshift_normalized` 表示显式 `normalize=True`，`renderman`/`renderman_normalized` 表示 RenderMan 实测/验证 default `areaNormalize=False`/归一化 `areaNormalize=True`。`--area-cm2`（或 `--reference-area-cm2`）是相对 1×1 cm 参考灯的参考/名义面积（默认 `1.0`）；`--physical-area-cm2` 提供带尺寸映射渲染器的实际发光面积（RenderMan 参考面积映射为物理面积 ×4）。两种形式互斥，不会重复乘 ×4。渲染器/模式/属性/插件知识由 `light_lab/registry.py` 从 `config/renderers.json` 与各渲染器配置查询；实测常数仍保存在 `data/`。RenderMan 实验必须显式 `--renderers renderman`；旧默认命令不会选择 opt-in 的 RenderMan。
- 无头运行器默认 Maya 2024，支持 `--maya-version 2027` 以及显式 `--mayapy`、`--render-exe`、`--maya-env`、`--oiio` 覆盖。`light_lab/maya_tools.py` 按版本解析 Windows 工具且不做跨版本回退，覆盖运行目录前会探测 `mayapy` 的实际 Maya 版本，运行 manifest 记录请求/实际版本及解析出的工具路径。`python -m light_lab.extract` 与 `run_experiment.py --extract-only` 在未指定 `--maya-version` 时沿用已有运行 manifest 记录的版本（无版本记录的旧 manifest 默认 2024）；显式冲突版本会在写入提取输出前失败，而 `--oiio`（`--oiiotool` 别名）仍可覆盖工具路径。新建运行仍默认 Maya 2024。路径规则、覆盖优先级与 Maya 2027 冒烟范围见 [docs/RENDERING_zh.md](docs/RENDERING_zh.md)。
尖括号占位符由用户替换为选定的目录/文件路径；所选运行目录由 `.gitignore` 忽略。`run_lookdev_test.py` 需要显式提供 `--source-scene` 与 `--run-dir`，`build_curated_data.py` 的各个运行目录参数必须指向前述命令生成的对应 run 目录。

- `scripts/run_experiment.py` 负责构建、渲染并提取真实 Maya 场景；渲染只写入指定运行目录。Redshift 采用每帧独立进程渲染，避免多帧 RT 状态异常。`scripts/run_lookdev_test.py` 在指定运行目录下生成给定 lookDev 场景的派生副本；源场景不会被修改。详见 [docs/RENDERING.md](docs/RENDERING.md) / [中文](docs/RENDERING_zh.md)。

## 最小目录结构

```text
light_lab/        离线模型/CLI、registry、experiments、dispatch、按版本 Maya 工具解析、PFM 统计、拟合、无头 Maya 场景构建/提取、light_lab/adapters 适配器
config/           渲染器 manifest 与各渲染器配置（节点、属性、插件、强度模型、模式、实验参数、能力）
scripts/          run_experiment.py、run_lookdev_test.py、analyze_real_size.py、数据构建脚本
data/             curated 映射常数/变体、原生默认值、case、测量、验证、真实尺寸/lookDev 与实景验证数据、provenance
docs/            中英文研究文档（含 `dome-area-calibration/`、`real-scene-validation/` 与 `renderman/` 双语专题）
tests/            离线标准库 unittest 套件（含虚拟渲染器 registry/扩展测试）
```
