# 矩形面光标定的真实场景验证：模式、GI、遮挡与几何边界

[English report](README.md) · [项目中文入口](../README_zh.md) · [精炼数据](../../data/real_scene_validation.json)

日期：2026-12-22。范围：对同级 `lightConvert` 项目的上游渲染验证报告及 `qa_rs`、`qa_vray`、`qa_gi`、`qa_vray_precision`、`qa_vray_geometry` 实测证据的研究性综合。本仓库保持独立：本报告无运行时依赖，不修改 `lightConvert` 或其标定，也不附带 `light_conversion_reference.ma` 场景或渲染 EXR。历史数据与测试保持不变。

## 摘要

- **标定模型约束的是特定模式下的灯光参数，而非一般意义上的图像等价。** `light_conversion_reference.ma` 转换使用 Arnold `normalize=True`、显式 Redshift `normalize=True` 变体和 V-Ray `units=0`。真实 `LightConverter` 回读与模型吻合到约 `10^-4` 或更小，而渲染残差可达百分点级。
- **原始 Lambert 全图差异主要来自 GI 反弹预算不匹配。** 原对比是 1 次反弹的 Arnold 对 4 次反弹的 Redshift；V-Ray 默认 BF + Light Cache、`dmc_depth = 3` 位于 4 次反弹平台附近。匹配反弹后，本场景 Redshift 与 Arnold 差在 `0.02%` 以内；V-Ray 在 4 次（`F`）和 1 次（`E`）仍分别差 `-0.6120%` 和 `-0.7930%`，且这些 GI 开条件没有在无遮挡设置下复测。
- **V-Ray 关 GI 直接光残差已定位到灯矩形互遮挡。** 默认 `VRayLightRectShape.invisible = False` 时，后方 Rim 灯矩形挡住三灯 `D` 中 Key/Fill 的部分阴影射线；单灯场景改变了这一遮挡条件。仅设 `Rim.invisible = True`（或三灯全部）可使实测结果近似满足 `D ≈ A + B + C`，并使三灯相对 Arnold 的差由 `-0.3141%` 变为 `+0.0373%`。`invisible=True` 同时会隐藏相机可见的灯矩形，因此只是诊断控制，不是产品修复。
- **可加性有前提。** Arnold 在浮点精度内可加，Redshift 为零均值采样噪声，V-Ray 在无互遮挡的合成平面上可加；当单灯场景隐藏其它灯矩形时，实景 `D - (A+B+C)` 不是同条件的线性检验。
- **几何是候选机制，不是逐灯分解。** 独立合成平面上，距离和灯尺寸残差保持为正，入射角是唯一变号轴（`0°` 的 `+0.2871%` 到 `75°` 的 `-0.8836%`）；提高采样不消除残差。原 PBR 的 `+6.91%` 未定位根因，不能把 Lambert 结果外推到 PBR。

## 1. 度量口径、分母与证据

- **原始 RGB 的 Rec.709 加权代理，不是物理 `Y`。** 对每个原始线性 EXR 像素，本报告直接在编码线性 RGB 上计算 `Y = 0.2126 R + 0.7152 G + 0.0722 B` 再取全图平均：960×540 为 518,400 像素，256×256 合成平面为 65,536 像素。场景工作空间为 ACEScg，因此该值是可复现的加权比较代理，不是 ACEScg 物理亮度或色度学测量；统计时不套显示变换。
- **相对差。** `Δ = (B - A) / A × 100%`。跨引擎匹配比较以同条件 Arnold `mean Y` 为分母。引擎内 GI 增益：`E - D` 用 `D`（关 GI）为分母，`F - E` 用 `E`（1 次反弹）为分母，`F - D` 用 `D` 为分母。
- **V-Ray 直接光残差。** 逐像素 `r = D - (A + B + C)`。`vs sum%` 以 `A + B + C` 均值为分母；`vs D%` 以 `D` 均值为分母；相对 Arnold 的差以 Arnold `D` 为分母。`V-Ray D - Arnold D` 的分解也统一以 Arnold `D` 为分母。不同分母或不同条件的百分比不直接相减来分配因果。
- **图片仅作目视辅助。** `images/` 下六张图是显示/派生结果（可能存在示意性裁剪、曝光和非 OCIO 显示转换）；定量以表格和 [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) 为准。原始线性 EXR 统计和运行场景保留在上游 QA 证据目录，不在本说明包内。

## 2. 标定模型：模式及在本场景的适用性

矩形灯的 light-intensity-lab 模型定义原生有效强度 `J_A = intensity_A × 2^exposure_A`、`J_R = intensity_R × 2^exposure_R`、`J_V = intensityMult_V`。

```text
主模式（Redshift normalize=False，新建默认；V-Ray units=0）：
  S = J_A = k_AR × A × J_R = k_AV × A × J_V
  k_AR = 4.000374317，k_AV = 4.006909711，k_RV = 1.001633696
  J_R = k_RV × J_V（面积因子抵消）

Redshift normalize=True 变体（面积归一化；非新建节点默认）：
  S = J_A = k_AR_norm × J_R_norm，k_AR_norm = 1.000093578
  J_R_norm = k_R_norm,V × A × J_V，k_R_norm,V = 4.006534787
```

其中 `A = width_cm × height_cm` 是矩形发光面积相对于 `1×1 cm` 参考灯的数值（`A = 1` 即单位常数）。

- **两族模式不可混用。** Redshift 新建默认 `normalize=False, unitsType=0` 与 V-Ray `units=0` 对面积敏感；Arnold `normalize=True` 与显式 Redshift `normalize=True` 为面积归一化。默认 Redshift 标尺与归一化变体约差 `4×`；把 `k_AR` 套到 `normalize=True` 目标是模式错误。
- **标定证据。** 在白色矩形灯、中性漫反射平面、仅直接光条件下，26 帧标定加 20 帧验证的最大验证相对误差为 `0.01705%`（平均 `0.00358%`）。受控真实尺寸矩形覆盖 `6.25–400 cm²`（模型最大误差：Redshift/Arnold `0.018%`、V-Ray/Arnold `0.150%`、Redshift/V-Ray `0.247%`）；派生 lookDev 测试的三盏 `50×50 cm` 灯（`A = 2500 cm²`）全图离散度 `0.200%`。这些均属直接光、中性漫反射标定条件。
- **本场景混用两族模式。** Arnold 源灯为 `normalize=True`；Redshift 目标显式使用 `normalize=True` 变体；V-Ray 目标使用 `units=0`，故需要面积因子。真实转换 3/3 成功，0 `WARN`/`ERROR`。

| 灯 | 源颜色 / Arnold 曝光（`intensity=1`，`normalize=True`） | 面积 `A`（cm²） | Redshift 目标 `normalize=True` 曝光 | V-Ray 目标 `intensityMult` |
|---|---|---:|---:|---:|
| Key | `(1.00, 0.86, 0.72)` / `7.80` | `3.6×3.6 = 12.96` | `7.79986525` | `4.2916021347` |
| Fill | `(0.74, 0.86, 1.00)` / `5.35` | `4.2×4.2 = 17.64` | `5.34986496` | `0.5770351887` |
| Rim | `(0.78, 0.88, 1.00)` / `8.50` | `1.8×1.8 = 3.24` | `8.49986458` | `27.8869094849` |

- Redshift 曝光仅因 `k_AR_norm` 低约 `0.000135 EV`（有效强度约 `-0.0094%`）；V-Ray `intensityMult` 与 `2^exposure / (k_AV × A)` 吻合到 `3×10^-8` 以内，且 `uSize = vSize = 1`、保留源变换缩放。标定差异在 `10^-4` 量级或更小，不能解释百分点级的渲染残差。
- **模型局限。** 该模型预测标定材质/几何范围内的直接光等亮，不预测引入 GI、多灯阴影遮挡、曲面和不同渲染器传输实现后的最终图像等价；后文实测这些偏离。

## 3. 三灯 A–F 矩阵、GI 差异与复现

条件：`A/B/C` 为仅 Key/Fill/Rim、关 GI；`D` 为三灯、关 GI；`E` 为三灯、1 次漫反射 GI 反弹；`F` 为三灯、4 次漫反射反弹。18 张主图均为 960×540、32-bit float 线性 EXR、无降噪/色调映射、中性 Lambert（`color=0.5`、`diffuse=1.0`）。数值为全图 `mean Y`；括号内为同条件相对 Arnold 差。

| 条件 | GI / 漫反射反弹 | Arnold | Redshift（相对 Arnold） | V-Ray（相对 Arnold） |
|---|---|---:|---:|---:|
| A（仅 Key） | 关 / 0 | 0.148814 | 0.148788 (-0.0176%) | 0.1486405 (-0.1167%) |
| B（仅 Fill） | 关 / 0 | 0.028394 | 0.028390 (-0.0131%) | 0.0283271 (-0.2350%) |
| C（仅 Rim） | 关 / 0 | 0.120760 | 0.120736 (-0.0199%) | 0.1211122 (+0.2913%) |
| D（三灯） | 关 / 0 | 0.297969 | 0.297916 (-0.0177%) | 0.2970327 (-0.3141%) |
| E（三灯） | 开 / 1 | 0.363161 | 0.363115 (-0.0126%) | 0.360281 (-0.7930%) |
| F（三灯） | 开 / 4 | 0.376431 | 0.376387 (-0.0119%) | 0.374128 (-0.6120%) |

![关 GI 直接光 A/B/C 与 D 对照](images/direct_lighting.png)

*图 1：关 GI 直接光单灯 A/B/C 与三灯 D 对照。仅作目视；数值以表格和精炼 JSON 为准。*

**引擎内 GI 增益**（分母见列标题）：

| 引擎 | `E - D` 占 `D` | `F - E` 占 `E` | `F - D` 占 `D` |
|---|---:|---:|---:|
| Arnold | +21.879% | +3.654% | +26.333% |
| Redshift | +21.885% | +3.655% | +26.340% |
| V-Ray | +21.293% | +3.843% | +25.955% |

- 160×90 探针独立核对了反弹语义：`1 对 0` 增益为 `+21.959% / +21.905% / +21.302%`，`2 对 1` 为 `+2.683% / +2.718% / +2.908%`，`4 对 2` 为 `+0.891% / +0.909% / +0.907%`（Arnold / Redshift / V-Ray）。Redshift 与 V-Ray 的反弹值 `1` 已是第 1 次间接反弹；关 GI 必须用 `GIEnabled=False`（Redshift）或 `giOn=False`（V-Ray）。
- V-Ray 默认 BF + Light Cache、`dmc_depth=3` 相对关 GI 增益 `+26.021%`，4 次 BF/BF 为 `+25.961%`，全图 `mean Y` 差 `+0.047%`（`0.374412` 对 `0.374236`）。默认配置只是 4 次反弹平台附近的近似，不等价于 4 次 BF/BF。

**原始 Lambert QA 差及其复现**（代理以 4 次 `F` 对应 Redshift；V-Ray `F` 近似其默认准 4 次配置）：

| 项目 | 原始 QA | `qa_gi` 对应值 | 差 |
|---|---:|---:|---:|
| Arnold Lambert 基准 | 0.363185 | `arnold_E` 0.363161 | -0.0067% |
| Redshift Lambert | 0.376392 | `redshift_F` 0.376387 | -0.0014% |
| V-Ray Lambert | 0.374316 | `vray_F` 0.374128 | -0.0502% |
| Redshift 相对 Arnold | +3.6363% | `(RS_F - Arnold_E) / Arnold_E = +3.6418%` | +0.0055 pp |
| V-Ray 相对 Arnold | +3.0646% | `(Vray_F - Arnold_E) / Arnold_E = +3.0198%` | -0.0448 pp |

- 原始 Redshift Lambert `+3.64%` 可由“4 次反弹 Redshift 对 1 次反弹 Arnold”在全图均值层面复现；匹配反弹后 Redshift 相对 Arnold 在 `E` 为 `-0.0126%`、在 `F` 为 `-0.0119%`。这支持本场景中反弹预算不匹配是主要解释。
- V-Ray 原始 `+3.06%` 主要来自准 4 次对 1 次的不匹配，但匹配反弹后仍有残差：`E` 为 `-0.7930%`、`F` 为 `-0.6120%`。这些 V-Ray GI 开渲染使用默认 `invisible=False`；由于 GI 开 1/4 次未在无遮挡设置下重测，不能把 `-0.6120%` 与关 GI 的 `-0.3141%` 跨条件、跨分母相减来拆分原因，也不能假定关 GI 遮挡诊断会原样迁移到 GI 开。
- **PBR 单独处理。** 原材质 Redshift 渲染差 `+6.91%`（Arnold `0.145283`、Redshift `0.155324`），根因未隔离；V-Ray 原材质版转为 `VRayMtl`，不作等值比较。不能把 Lambert 的 GI 或遮挡结论外推到 PBR。

![漫反射 GI 反弹 D/E/F 对照](images/gi_bounce_comparison.png)

*图 2：D（关 GI）、E（1 次漫反射反弹）、F（4 次漫反射反弹）对照。仅作目视。*

### 3.1 全图与局部、区域统计

区域掩膜由 Arnold 直接光 A/B/C/D 一次性固定，原样套用到全部 18 张图。下表的 `F - D` 增益以 `D` 为分母；`F` 的跨引擎差以 Arnold `F` 为分母。

| 直接光主导区 | 像素占比 | Arnold D `mean Y` | `F - D` 增益（Arnold / Redshift / V-Ray） | V-Ray `F` 相对 Arnold | Redshift `F` 相对 Arnold |
|---|---:|---:|---|---:|---:|
| Key（Key ≥ 60%） | 50.50% | 0.22846 | +37.816% / +37.830% / +37.691% | -0.984% | -0.013% |
| Fill（Fill ≥ 50%） | 6.70% | 0.09262 | +132.985% / +133.154% / +133.509% | -1.918% | -0.010% |
| Rim（Rim ≥ 50%） | 20.24% | 0.59399 | +8.678% / +8.673% / +8.244% | -0.384% | -0.011% |
| Mixed | 22.57% | 0.24894 | +28.758% / +28.771% / +28.347% | +0.055% | -0.012% |

- 按 Arnold `D` 直接光亮度五分位，最暗 Q1 的 `F - D` 增益为 `+116.288% / +116.398% / +123.236%`，最亮 Q5 为 `+4.938% / +4.929% / +4.602%`。Q1 中 V-Ray 相对 Arnold 在 `D` 为 `-6.976%`、在 `F` 为 `-3.988%`；Q5 则为 `+0.273%`（`D`）和 `-0.048%`（`F`）。
- Redshift `F` 在四个区域为 `-0.013%`～`-0.010%`，在 Q1–Q5 为 `-0.041%`～`+0.013%`。5×5 屏幕网格中 Redshift 每格在 `-0.03%`～`+0.02%`；V-Ray 有 21/25 格在 `±1.0%` 内，最差为右下暗部格 `-11.35%`。
- 因此全图一致不等于局部等价。Redshift 的匹配反弹一致性在空间和区域层面都成立；V-Ray 的全图残差集中在 Key/Fill 暗弱受光区，而 GI 增益恰在直接光较弱处最大（Fill 主导区和最暗五分位）。

![GI 贡献热图：F−D 绝对增量](images/gi_contribution_heatmap.png)

*图 3：`F - D` 绝对 GI 增量 `ΔY = Y_F - Y_D`，共用显示色标（超出显示范围者裁剪）。仅作目视。*

![匹配 D/E/F 的跨引擎带符号差热图](images/lighting_error_heatmap.png)

*图 4：匹配 D/E/F 下 Redshift 与 V-Ray 相对 Arnold 的带符号差 `ΔY = Y_engine - Y_Arnold`，共用显示色标；蓝偏暗、红偏亮，仅作目视。*

## 4. V-Ray Rim 遮挡：实证、副作用与剩余残差

960×540、关 GI 时，基线 `D = 0.2970327` 对 `A + B + C = 0.2980798`：平均 `r = -1.0471×10^-3`，`vs sum% = -0.3513%`（`vs D% = -0.3525%`），平均绝对残差 `1.047×10^-3`，最大绝对残差 `0.05491`。82,466 个像素（`15.91%`）低于求和超过 `10^-4` 且全为负；`84.09%` 像素满足 `|r| ≤ 10^-4`。残差在空间上集中于右上背景（负残差包围盒 `x=193..959`、`y=253..539`）；右上 10% 块 `D = 0.054312` 对求和 `0.091199`（`-40.45%`）。像素 `(959, 536)` 处 `A = 0.069899`、`B = 0.016606`、`C = 0`，求和 `= 0.086505`，基线 `D = 0.034231`（仅为求和的 39.6%）。

- **已证控制（960×540）。** `VRayLightRectShape.invisible` 默认 `False`。仅设 `Rim.invisible = True` 或全部激活灯 `invisible = True` 时，实测 `D ≈ A + B + C`（按报告精度均为 `0.2980798`）：`vs sum% = -0.0000%`（平均有符号约 `-1.59×10^-8`，平均绝对约 `4.68×10^-8`）。`99.998%` 的像素满足 `|r| ≤ 10^-4`，仅 8 个轮廓边缘像素 `|r| > 10^-4`（最大 `0.00701`）。暗 20% 区平均残差 `+1.0×10^-10`（`vs sum% ≈ +1.2×10^-7%`），按报告精度约为零；最大绝对残差约 `4.2×10^-8`，并非精确为零。相对 Arnold 的差由 `-0.3141%` 变为 `+0.0373%`，正等于 `A + B + C` 相对 Arnold `D` 的净偏移。A/B 图像不变，C 仅 3 个像素差 `≤ 5.1×10^-4`，说明灯发光本身未被关闭。
- **320×180 初筛（与 960 分开报告）。** 只有 `Rim.invisible = True`、全部 `invisible = True` 或关闭全部阴影能消除残差；仅 `Key`、`Fill` 或 `Key+Fill` invisible 不改变结果（残差仍 `-0.35196%`）。全部阴影关闭时 `D mean = 0.371062`、残差归零（`vs sum% ≈ -0.00001%`），说明来源是多灯阴影射线遮挡，而非直接光求和或 BRDF。320 的 C 图有 2 个位于顶边的相机可见灯矩形像素（均值约 `0.190`）；用基线 A/B/C 会得到 `-0.00157%` 的表观残差，改用同样 `invisible` 设置渲染的 C 对照后为 `+2.6×10^-10`，故 320 与 960 证据不合并。
- **960 上已排除的替代解释（除非另注）。** `cutoffThreshold=0`；`fixedSubdivs=16`（320 为 `14`）；原生纯漫反射 `VRayMtl`；概率灯光与一致光照元素开关；cutoff、clamp、默认/隐藏灯标志、GI 插值（关 GI，`GI rays: 0`）；`useMIS`、`occludeLights`、`primaryVisibility`、`castsShadows` 及相关开关。`shadowBias=0`（320×180 初筛）会改变均值，但残差仍在（`-0.3510%`）。用未公开的 V-Ray core 环境变量 `VRAY_DIRECT_EVAL_LIGHT_TREE=0` 关闭 light tree 后，light tree 日志消失，但残差仍为 `-0.3540%`（平均绝对 `2.065×10^-3`，负像素 `52.05%`）；该变量仅作隔离诊断，不是 Maya 暴露的受支持属性，也不能成为产品依赖。
- **`invisible=True` 的副作用。** 它还会把灯矩形从相机可见性中隐藏：320 的 C 有 2 个顶边像素；960 有 3 个像素，最大变化 `5.1×10^-4`。`primaryVisibility=False` 既不改变基线 `D`，也不消除遮挡。因此 `invisible=True` 只是副本上的诊断控制，不是已交付的产品方案；相机可见发光体的语义需单独评估。
- **分解（分母为 Arnold `D`）。** 总差 `V-Ray D - Arnold D = -0.3141%` 由 `V-Ray D - V-Ray (A+B+C) = -0.3514%` 与 `V-Ray (A+B+C) - Arnold D = +0.0373%` 组成。这里 `-0.3514%` 以 Arnold `D` 为分母，区别于上文的 `vs sum% = -0.3513%`。
- **消除互遮挡后的剩余残差。** 暗 20% 区（103,680 px，Arnold `D` 阈值 `Y ≤ 0.114455`）相对 Arnold 仍为 `-1.2091%`；暗 10% 区（51,840 px，`Y ≤ 0.094005`）为 `-2.0709%`。暗 20% 内单灯相对 Arnold 为 A `-0.901%`、B `-0.657%`、C `-12.017%`（C 区均值仅 `0.00296`，绝对差约 `0.00036`）。这些单灯差在 `invisible=True`、纯 `VRayMtl`、`cutoff=0` 和高采样下基本保留。消除遮挡后全图有符号均值变为 `+0.0373%`，但相对 Arnold 的逐像素平均绝对差（`0.002347`）和 RMSE（`0.004901`）仍在，说明只纠正了全局均值偏差，未达到像素级等价。

与全部控制和空间分布最一致的解释是：默认可见的 V-Ray 矩形灯参与其它灯的阴影射线求交，`invisible=True` 移除该求交但保留发光。该内部解释是由渲染控制得到的推断，未检查 V-Ray 源码；剩余单灯/阴影/实现差未完全分解。

![V-Ray 遮挡照片与残差热图](images/vray_occlusion.png)

*图 5：上排为 Arnold D、V-Ray 基线（`invisible=False`）和三灯 `invisible=True` 对照；下排为残差 `r = D - (A+B+C)` 热图，共用显示色标，蓝为负、白为零、红为正。仅作目视。*

## 5. 可加性的前提

理论可加性公式为 `D = A + B + C`；在这些实验中，它只在单灯与多灯共享相同光学与采样条件时成立：

1. **同一渲染器设置与灯光隔离。** 只有目标渲染器的目标灯可激活；非活动灯必须隐藏和/或从活动灯集断开；采样、GI 状态、钳制与线性输出须一致。
2. **同一灯几何可见性规则。** 在 V-Ray 中，单灯场景隐藏了其它灯矩形，从而消除了灯间阴影射线遮挡。因此基线实景 `D - (A+B+C)` 不是固定的渲染器偏置或转换器错误。Arnold `D - (A+B+C)` 逐像素精确可加（有符号 `+2.5×10^-8%`，平均绝对 `4.1×10^-8`）；Redshift 为零均值采样噪声（有符号 `+0.00039%`，平均绝对 `3.35×10^-4`，约为求和值的 `0.11%`）。
3. **同一线性 GI 传输。** 比较引擎前须匹配反弹预算：0/1/4 次漫反射反弹相差数十个百分点，V-Ray 默认 BF + Light Cache depth 3 不等价于 BF/BF depth 4。直接光图像可加并不说明跨引擎 GI 相等。
4. **无非线性后处理或饱和。** 所测 EXR 无降噪、色调映射、色彩变换或高光钳制；Redshift 数据也保持在其约 `21.1` 输出上限以下。
5. **合成平面对照。** 在独立合成平面上，三盏真实转换灯的“合并减单灯之和”残差为 Arnold `+1.095×10^-9%`、V-Ray `+2.543×10^-8%`，`|Δ| > 10^-4` 的像素为 `0%`。该平面 V-Ray 相对 Arnold 的总体 `-0.0689%` 是三单灯 `+0.2676% / +0.0600% / -0.3277%` 的加权组合，并非不可加。反过来，实景的 `-0.3513%` 也不能推广为所有三灯场景都不可加。

## 6. 几何敏感性与高采样

`qa_vray_geometry` 使用独立合成场景：40×40 cm 中性 Lambert 平面（`color=0.5`、`diffuse=1.0`）、正交相机、256×256、关 GI、32-bit float 线性 EXR、无降噪/色调映射。每个条件都重新调整 Arnold 矩形灯并经真实 `LightConverter` 配对生成 V-Ray 灯（`intensityMult` 与公式差 `≤ 2.70×10^-8`）。V-Ray 目标统一设 `invisible=True`，仅用于避免大灯（`6×6`/`8×8 cm`）进入相机画面成为可见几何而输出全黑；强度、颜色、面积和矩阵未改，基准在覆写前后均为 `+0.2871%`。相对差为 `(V - A) / A`；基准 `mean Y` 为 Arnold `0.07337216`、V-Ray `0.07358281`。

| 轴 | 条件 | V-Ray 减 Arnold | 解读 |
|---|---|---|---|
| 距离（`2×2 cm`，`0°`） | `d = 4 / 6 / 8 / 12 / 16 cm` | `+0.5811% / +0.4064% / +0.2871% / +0.1430% / +0.0645%` | 始终为正，向远场递减；log–log 斜率 Arnold `-1.81437`、V-Ray `-1.81811`（差 `-0.00374`）；单独不足以变号 |
| 灯尺寸（`d = 8 cm`，`0°`） | 边长 `0.5 / 1 / 2 / 4 / 8 cm`（面积 `0.25→64 cm²`） | `+0.2952% / +0.3102% / +0.2871% / +0.2010% / +0.0465%` | 始终为正；`intensityMult × A = 7.98620` 恒定；面积 log 斜率 `-0.13806` 与 `-0.13850`（差 `-0.000437`）；归一化主体正确 |
| 入射角（`d = 8 cm`、`2×2 cm` 灯、旋转接收面） | `0 / 15 / 30 / 45 / 60 / 75°` | `+0.2871% / +0.2548% / +0.1586% / -0.0114% / -0.2892% / -0.8836%` | **唯一变号轴**，约 `43–45°` 过零；归一化 V/A 角响应比 `1.00000→0.98824`，`ln` 斜率 `+0.00863`；跨度约 `1.17 pp` |

- **对照。** 白灯、Key 暖色 `(1,0.86,0.72)` 与 Rim 冷色 `(0.78,0.88,1.0)` 的 R/G/B 相对差逐位相同（极差 `≤ 1.1×10^-5 pp`），排除通道/gamma 因素。原生纯漫反射材质对（Arnold `aiStandardSurface`、V-Ray `VRayMtl`）在基准、`dist_4`、`size_8`、`angle_75` 与 Lambert 差 `0.000000 pp`，故不是 `lambert1` 翻译特例。在 3 cm 宽视场（`plane_wide`）中，加入接触的半径 `0.5 cm` Lambert 球使全图差由 `+0.2668%` 变为 `+0.2822%`（`+0.015 pp`），RMSE 由 `2.03×10^-4` 升至 `4.10×10^-4`：局部空间残差增加，但全图符号不翻转。
- **高采样对照。** Arnold `AA6/light8`、V-Ray `fixedSubdivs=10` 提高到 `AA8/light16`、`fixedSubdivs=14`：基准 `+0.28711% → +0.28684%`；距离 4 `+0.581108% → +0.581086%`；尺寸 8 `+0.046522% → +0.046101%`；角度 75 `-0.883584% → -0.889899%`；原生材质角度 75 相同。变化 `≤ 0.0063 pp`，方向和量级保持，说明残差不是采样不足假象。
- **与实景的联系。** 按 Arnold 直接光亮度对 `qa_gi` 单灯分箱，Key/Fill 在最暗 Q1 为 `-1.125% / -1.288%`，最亮 Q5 为 `+0.045% / +0.052%`；Rim 在 Q4/Q5 为 `+0.757% / +0.230%`，Q1 为 `-0.490%`（`42.94%` 像素 Arnold 为 0）。这与“近法线/明亮区略亮、掠射/暗弱区偏暗”的方向一致，但真实表面还叠加曲面法线、阴影边界、遮挡、像素权重和采样分布。角度趋势是候选几何机制，不能把每盏灯 `0.12–0.29%` 的全图均值唯一归因于某个角度、距离或尺寸，也不声称像素级或 `0.1%` 级等价（高采样下掠射/近场残差仍约 `0.89%`）。

![V-Ray 几何响应：距离、尺寸与入射角](images/vray_geometry_response.png)

*图 6：V-Ray 相对 Arnold 在距离、灯尺寸与入射角扫描中的响应。仅作目视；CSV/JSON 表为权威。*

## 7. 适用边界与因果谨慎

- **版本与场景：** Maya 2024；MtoA 5.5.6.2 / Arnold 7.4.5.2；Redshift 2027.1.0（`redshift-core 2026.12`，GPU RTX 5080）；V-Ray for Maya 7.40.02（core 7.40.01，CPU 24 线程）。`light_conversion_reference.ma` 副本使用第 1 帧、`CAM_render`（50 mm，`filmFit=1`）、960×540（另有 320×180 初筛）、ACEScg 工作空间，无贴图、环境灯或 HDRI。Lambert 副本直接使用 `lambert1`（`color=0.5`、`diffuse=1.0`）；PBR 与材质转换版本不在 Lambert 结论范围内。
- **标定模型覆盖：** 白色矩形灯、中性纯漫反射接收面、仅直接光；主模式 Arnold `normalize=True` / Redshift 默认 `normalize=False, unitsType=0` / V-Ray `units=0`；次要变体 Redshift `normalize=True`；受控面积 `6.25–400 cm²` 及派生三灯 `50×50 cm` 测试。未覆盖：Arnold `normalize=False`、Redshift `unitsType=1..4`、V-Ray `units=1..4`、非矩形灯（Disc/Sphere/Cylinder/Mesh）、IES/聚光/点光、纹理或色温发光、Dome/环境光、GI、高光/反射/折射/SSS 材质、极端尺寸/距离/视角组合，以及系统性的 `>400 cm²` 单灯扫描。Redshift 输出在约 `21.1` 以上会裁剪，不在有效线性范围内。
- **V-Ray 遮挡证据：** 仅关 GI、静态三灯、Lambert 与纯漫反射 `VRayMtl`、960×540 与 320×180、CPU、单相机单帧。GI 开 1/4 次未在控制遮挡后重测。`invisible=True` 仅作诊断；`VRAY_DIRECT_EVAL_LIGHT_TREE` 未公开，不能用于产品。剩余单灯与阴影实现残差未完全分解。
- **几何实验：** 每轴 5–6 个单变量点、单一正交合成平面，无连续响应曲线或二维交互网格；入射角通过旋转接收面、固定灯方向得到。高采样仍可能有 `<0.01 pp` 修正，未做多随机种子方差研究；支持方向与量级，不支持逐灯精确分解。
- **未解决的 PBR 差：** 原 PBR 材质下 Redshift `+6.91%` 仍未归因；V-Ray 原材质已转成 `VRayMtl`。二者都不应继承 Lambert 的 GI、遮挡或几何结论。
- **仓库边界：** 这些结果用于验证/界定标定模型，不修改标定常数。本说明包对 `lightConvert` 无运行时依赖；引用的是精炼数据与图片，不含源场景或渲染 EXR。

## 8. 复现实验步骤

1. **准备并隔离环境。** 使用上述锁定版本的 Maya 与渲染器，在可用许可和隔离 profile 中运行（不要操作前台 Maya 会话）。打开场景副本时传 `executeScriptNodes=False`；原始场景、参考图与上游 QA 输出保持只读。在 `light-intensity-lab` 根目录可用离线命令核对模型（不需要 Maya）：`python -m unittest discover -s tests` 与 `python -m light_lab constants`。
2. **运行上游证据流程。** 在同级 `lightConvert` 仓库中，按各 QA 报告记录的入口执行，以及 `qa_rs`、`qa_vray` 的原 QA 和 PBR 参考入口。只在各 QA 目录下构建派生副本；不修改产品代码或标定。
3. **复现模式与基线差异。** A–F 按 960×540 渲染 18 张 32-bit float 线性 EXR，无降噪、色调映射或后处理。使用 Arnold `GIDiffuseDepth=0/1/4`，Redshift 关 GI 用 `GIEnabled=False`、开 GI 用 `numGIBounces=1/4`，V-Ray 关 GI 用 `giOn=False`、开 GI 用 `primaryEngine=secondaryEngine=2`（BF/BF）与 `dmc_depth=1/4`；固定采样配置为 Arnold `AA6/light8/GI diffuse samples 4`、Redshift 统一 `128–512` 与 BF `1024` rays、V-Ray `fixedSubdivs=10`。另行运行 `160×90` 反弹探针与默认 BF + Light Cache depth 3 探针，并计算原差代理 `RS_F 对 Arnold_E`、`Vray_F 对 Arnold_E`。
4. **运行 Rim 遮挡控制。** 在关 GI 的场景副本中渲染 A–D 基线及变体：仅 `Rim.invisible=True`、全部灯 `invisible=True`、仅 `Key`/`Fill`/`Key+Fill` invisible、全部阴影关闭、`cutoffThreshold=0`、`fixedSubdivs=16`（960）/`14`（320）、原生纯漫反射 `VRayMtl`。先在 320×180（`fixedSubdivs=6`）初筛，再在 960×540（`fixedSubdivs=10`）复核，两个分辨率分开报告。分析前记录相机可见灯矩形像素；不要把 `invisible=True` 当作产品修复。
5. **运行合成几何矩阵。** 构建 40×40 cm Lambert 平面和正交相机（256×256）；每个成对条件都重新调用真实 `LightConverter`，并用面积感知公式核对 `intensityMult`。渲染 27 条件 × 2 引擎 = 54 张主 EXR，另加 8 张高采样极端帧（Arnold `AA8/light16`、V-Ray `fixedSubdivs=14`）。V-Ray 目标的 `invisible=True` 只用于相机可见性控制，并核对基准结果不受该控制影响。
6. **在原始线性 EXR 上计算指标。** 对未裁剪线性 RGB 套用 `Y = 0.2126R + 0.7152G + 0.0722B`；计算全图均值（960×540 为 518,400 像素；256×256 为 65,536 像素）、Arnold 固定区域掩膜（Key/Fill/Rim/Mixed、Q1–Q5、5×5 网格、暗 10%/20%）及第 1 节定义分母的残差。核对像素有限、非负，EXR 元数据为线性且无降噪/色调映射；不得用显示 PNG 或裁剪预览做数值结论。
7. **对账并提炼。** 检查转换回读、灯光隔离、脚本节点清理、源文件/参考图哈希，并分开 320/960 结果。将 [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) 与 `images/` 下六张图作为独立派生结果生成，再交叉核对每个百分比的分子/分母与条件。原始 QA 渲染和场景保留为外部证据；重生成输出保持忽略，运行时不需要它们。

## 9. 数据、图片与证据链接

- 精炼数值汇总：[`../../data/real_scene_validation.json`](../../data/real_scene_validation.json)。
- 六张图片（相对 `images/`，由独立绘图产出，仅作目视）：[`direct_lighting.png`](images/direct_lighting.png)、[`gi_bounce_comparison.png`](images/gi_bounce_comparison.png)、[`gi_contribution_heatmap.png`](images/gi_contribution_heatmap.png)、[`lighting_error_heatmap.png`](images/lighting_error_heatmap.png)、[`vray_occlusion.png`](images/vray_occlusion.png)、[`vray_geometry_response.png`](images/vray_geometry_response.png)。
- 上游报告与可复现证据入口位于外部 `lightConvert` 项目：其渲染验证报告及各 QA 目录 `qa_gi`、`qa_vray_precision`、`qa_vray_geometry`、`qa_rs`、`qa_vray`（工作记录为中文）。
