# 主要发现：Arnold / Redshift / V-Ray 面光强度映射

[English](FINDINGS.md)

本文汇总独立实验仓库的核心结论。主体实测来自自建的合成单面光场景与无头 Maya 2024 渲染；§9 补充后续在只读 `light_conversion_reference.ma` 副本上的实景多灯验证（同步自外部 `lightConvert` 项目的渲染验证研究），标定常数与代码未改变。产品仓库与用户给定 lookDev 场景均未修改。方法细节见 [METHOD_zh.md](METHOD_zh.md)，原生属性见 [NATIVE_ATTRIBUTES_zh.md](NATIVE_ATTRIBUTES_zh.md)，渲染流程见 [RENDERING_zh.md](RENDERING_zh.md)，数据字段见 [DATA_zh.md](DATA_zh.md)；实景验证专题（[中文](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)）与精炼数据 [`../data/real_scene_validation.json`](../data/real_scene_validation.json) 收录完整表格、对照与原始记录索引。

## 1. 结论速览

三个渲染器的有效光强定义为：

```text
Arnold:    J_A = intensity_A × 2^exposure_A        （aiAreaLight，normalize=True 默认）
Redshift:  J_R = intensity_R × 2^exposure_R        （RedshiftPhysicalLight，normalize=False 新建默认）
V-Ray:     J_V = intensity_V                        （VRayLightRectShape.intensityMult，无 exposure，units=0）
```

在 1×1 cm 白色矩形面光、相同几何/相机/纯漫反射接收面下，主结论（**Redshift 保持新建默认 `normalize=False`**）为：

```text
J_A = 4.000374317 × J_R = 4.006909711 × J_V
```

对任意矩形灯，记 `area_cm2 = width_cm × height_cm`（Maya cm²，相对 1×1 cm 参考灯，默认 `1.0`），面积感知主公式为：

```text
S = J_A = 4.000374317 × area_cm2 × J_R = 4.006909711 × area_cm2 × J_V
```

（`area_cm2` 适用于 Redshift 默认 `normalize=False` 与 V-Ray `units=0`；Arnold `normalize=True` 与 Redshift `normalize=True` 为面积归一化，不使用该项。）

实测常数（来自 `data/mapping.json`）：

### 主结论（Redshift `normalize=False`，新建默认）

| 常数名 | 数值 | 含义 |
|---|---:|---|
| `arnold_per_redshift` | `4.000374316520818` | 1 个 Redshift 默认有效强度单位 = 4.000374317 个 Arnold 有效强度单位 |
| `arnold_per_vray` | `4.0069097111599605` | 1 个 V-Ray `intensityMult` 单位 = 4.006909711 个 Arnold 有效强度单位 |
| `redshift_per_vray` | `1.0016336957799554` | 1 个 V-Ray `intensityMult` 单位 = 1.001633696 个 Redshift 默认有效强度单位 |
| `redshift_per_arnold` | `0.2499766074065074` | 1 个 Arnold 有效强度单位 = 0.249976607 个 Redshift 默认有效强度单位 |
| `vray_per_arnold` | `0.24956888776775307` | 1 个 Arnold 有效强度单位 = 0.249568888 个 V-Ray `intensityMult` |
| `vray_per_redshift` | `0.998368968828786` | 1 个 Redshift 默认有效强度单位 = 0.998368969 个 V-Ray `intensityMult` |

### 次要变体（Redshift 显式 `normalize=True`）

| 常数名 | 数值 | 含义 |
|---|---:|---|
| `arnold_per_redshift_normalized` | `1.000093578058513` | 1 个 Redshift `normalize=True` 有效强度单位 = 1.000093578 个 Arnold 有效强度单位 |
| `redshift_normalized_per_arnold` | `0.9999064306975208` | 1 个 Arnold 有效强度单位 = 0.999906431 个 Redshift `normalize=True` 单位 |
| `redshift_normalized_per_vray` | `4.00653478741319` | 1 个 V-Ray `intensityMult` 单位 = 4.006534787 个 Redshift `normalize=True` 单位 |
| `vray_per_redshift_normalized` | `0.2495922419397356` | 1 个 Redshift `normalize=True` 单位 = 0.249592242 个 V-Ray `intensityMult` |

**核心结论：**

- **Redshift 默认（`normalize=False`）与 V-Ray `units=0` 几乎 1:1**：`1` 个 V-Ray `intensityMult` ≈ `1.00163` 个 Redshift 默认有效强度单位；两者相对 Arnold 都约为 `4×`（Redshift 4.0004、V-Ray 4.0069，差 0.16%）。
- **Arnold 默认 `normalize=True` 的有效强度单位约为上述两者的 1/4**：1 个 Arnold 有效单位 ≈ `0.25` V-Ray `intensityMult` ≈ `0.24998` Redshift 默认有效单位。
- **这正好解释了实际操作中的现象**：在 1×1 参考灯下，Redshift 默认 `intensity=1, exposure=1` 的等效 Arnold 亮度是 `J_A ≈ 8.00075`，而 Arnold `intensity=1, exposure=1` 只有 `J_A = 2`，Redshift 默认亮约 **4 倍**；更关键的是 Redshift 默认与 V-Ray 的亮度会随灯面积增大而近似按面积增长，而 Arnold `normalize=True` 近似保持不随面积变，所以真实场景中灯放大后（如 lookDev 的 50×/100× 缩放）两者差距会进一步急剧放大，表现为 Redshift `1,1` 很亮而 Arnold `1,1` 基本不亮。
- **只有显式把 Redshift 设为 `normalize=True`** 时，它才与 Arnold 几乎 1:1（`1.00009`），但这是非默认模式，不能把旧结论套到新建 Redshift 灯上；该模式单列为副表与 `variants.redshift_normalize_true`。
- 若换算目标是 **V-Ray ↔ Redshift 默认**，可直接近似 1:1（差 0.16%，面积项抵消）；若目标是 **Arnold ↔ V-Ray / Redshift 默认**，除 1×1 常数外还需要乘以/除以灯面积 `area_cm2`（见 §7/§8 的面积验证）。

## 2. 口径与边界

- **亮度口径**：未做色调映射的 32-bit float 线性 EXR，全画面平均场景线性亮度 `Y = mean(0.2126R + 0.7152G + 0.0722B)`；白灯灰面下三通道实测相等。
- **测试场景**：`lab` 场景为 1×1 单位白色矩形面光 + 4×4 纯漫反射平面（线性反照率 0.5）+ 正交相机；`real_cm` 场景为 10×10 cm 纯漫反射卡片 + 正交相机（宽 10 cm，距离 35 cm）+ 距离约 34.4 cm 的面光（尺寸 2.5–20 cm、长宽比 1:1/4:1/1:4）。两者均黑色环境、仅直接光、无降噪/钳制/自动曝光、ACEScg、原始 32-bit float 线性 EXR、`256×256`，每帧只改变灯光强度/尺寸参数。
- **归一化基准**：Arnold `normalize=True`（新建默认）；Redshift 主结论保持 `normalize=False`（新建默认）、`unitsType=0`（Image）；次要变体单独 run 显式 `normalize=True`；V-Ray `units=0`（Default/image）、`shapeType=0`（Rectangle）、`uSize=vSize=1`。
- **测量范围（主）**：Arnold `J_A ∈ [8, 2048]`、Redshift 默认 `J_R ∈ [2.5, 640]`、V-Ray `J_V ∈ [2.5, 320]`（均覆盖 8 个 2 倍档）；Redshift 上限受约 `21.1` 输出饱和限制（见 §11）。次要 Redshift `normalize=True`：`J_R ∈ [2.5, 640]`（最大亮度 2.31）。验证 `S ∈ {12, 48, 192, 768}`。真实尺寸验证：矩形面积 `6.25 … 400 cm²`、长宽比 `1:1 / 4:1 / 1:4`；lookDev 派生场景：3 盏 `50×50 cm`（`2500 cm²`）面光。
- **关键差异**：Redshift `normalize=False` 与 `normalize=True` 语义不同（前者辐亮度式、面积敏感；后者功率归一化、近面积不敏感），必须分开标定。

## 3. 三个渲染器的亮度参数语义

| 渲染器 | 节点类型 | 强度属性（实测默认值） | 曝光属性（默认值） | 实验中的有效强度公式 |
|---|---|---|---|---|
| Arnold | `aiAreaLight` | `intensity` = `1.0` | `exposure` = `0.0`（`aiExposure` 同值别名；按 EV 档位） | `J_A = intensity × 2^exposure` |
| Redshift | `RedshiftPhysicalLight` | `intensity` = `100.0` | `exposure` = `0.0`（按 EV 档位） | `J_R = intensity × 2^exposure`（主：`normalize=False, unitsType=0`；变体：`normalize=True`） |
| V-Ray | `VRayLightRectShape` | `intensityMult` = `30.0`（Maya 别名 `intensity`，UI 显示 Intensity） | **无 exposure 属性** | `J_V = intensityMult`（`units=0`） |

要点：

- Arnold 的 `exposure`/`aiExposure` 与 `normalize`/`aiNormalize` 在保存的场景 `.ma` 中记录为 `attributeAlias`；实验逐帧回读两者数值一致。V-Ray 的 `intensity` 是 `intensityMult` 的属性别名（`attributeAlias {"intensityMult","intensity"}`），转换插件应写入 `intensityMult`。
- Arnold 与 Redshift 的 `exposure` 不是独立亮度项，只通过 `2^exposure` 缩放 `intensity`；两个参数只有 1 个亮度自由度。V-Ray 只有一个标量 `intensityMult`。
- 完整默认值/枚举见 [NATIVE_ATTRIBUTES_zh.md](NATIVE_ATTRIBUTES_zh.md) 与 `data/native_defaults.json`。

## 4. 标定结果

### 4.1 主标定（26 个网格帧，Redshift `normalize=False`）

- Arnold：`intensity {32,128,512} × exposure {-2,0,+2}`（9 帧）
- Redshift 默认：`intensity {10,40,160} × exposure {-2,0,+2}`（9 帧，`J_R 2.5 … 640`，避开约 21.1 饱和）
- V-Ray：`intensityMult {2.5,5,10,20,40,80,160,320}`（8 帧）

| 渲染器 | 帧数 | 自由幂律拟合：intensity 指数 `a`（标准误） | 曝光系数 `b`（标准误） | 等价曝光底数 `exp(b)` | 过原点拟合 `g_r`（`Y = g_r J_r`） | 自由拟合最大相对残差 | 过原点最大相对残差 |
|---|---:|---|---|---|---:|---:|---:|
| Arnold | 9 | `0.999997728` (`3.51e-6`) | `0.693144286` (`2.43e-6`) | `1.99999421` | `0.003612305813` | `0.00132%` | `0.00322%` |
| Redshift 默认 | 9 | `0.999989245` (`1.03e-5`) | `0.693142110` (`7.13e-6`) | `1.99998986` | `0.014450575398` | `0.00595%` | `0.00662%` |
| V-Ray | 8 | `0.999968297` (`1.50e-5`) | —（无曝光） | — | `0.014474183242` | `0.01102%` | `0.02338%` |

- 期望值 `a = 1`、`b = ln 2 = 0.693147181`；三者均与期望在标准误量级内吻合；自由拟合最大相对残差 ≤ 0.011%，过原点单参数模型最大相对残差 ≤ 0.0234%。
- 跨渲染器常数：`k_AR = g_R/g_A = 4.000374317`，`k_AV = g_V/g_A = 4.006909711`，`redshift_per_vray = g_V/g_R = 1.001633696`；闭合 `k_AR × redshift_per_vray = k_AV`（相对误差 < 1e-15）。详见 `data/calibration_fit.json`。

### 4.2 次要变体（Redshift `normalize=True`，9 个网格帧）

次要 run 使用相同网格 `intensity {10,40,160} × exposure {-2,0,+2}`（`J_R 2.5 … 640`，最大亮度 2.31），逐帧独立进程渲染。详见 `data/redshift_normalize_true.json` 与 `data/mapping.json`。

| 渲染器 | 帧数 | intensity 指数 `a`（标准误） | 曝光系数 `b`（标准误） | 曝光底数 `exp(b)` | `g_r` | 自由最大相对残差 | 过原点最大相对残差 |
|---|---:|---|---|---|---:|---:|---:|
| Redshift `normalize=True` | 9 | `0.999984438` (`1.22e-5`) | `0.693138776` (`8.48e-6`) | `1.99998319` | `0.003612643846` | `0.00706%` | `0.01062%` |

- `arnold_per_redshift_normalized = g_R_norm/g_A = 1.000093578`；`redshift_normalized_per_vray = g_V/g_R_norm = 4.006534787`。
- 注意 `arnold_per_redshift / arnold_per_redshift_normalized ≈ 4.0000`：`normalize=True` 模式恰好把默认模式的标尺缩小约 4 倍（并且消除了面积缩放项）；两者不可混用。

### 4.3 真实尺寸面积验证（`real_size`，24 帧）

在 `real_cm` 场景中渲染 8 个矩形形状（`2.5×2.5`, `5×5`, `10×10`, `20×20`, `10×2.5`, `2.5×10`, `20×5`, `5×20` cm；面积 `6.25 … 400 cm²`，长宽比 `1:1 / 4:1 / 1:4`），每形状三渲染器固定原生参数：Arnold `I=1, E=7.6439911896`（`J_A=200.0187`）、Redshift 默认 `I=1, E=1`（`J_R=2`）、V-Ray `intensityMult=1.9967379377`。这三个参数在 5×5 cm（25 cm²）下按面积模型应等亮；对其它形状固定参数用于验证跨渲染器单位亮度比值随面积的缩放。

| 指标 | 实测 | 对比面积感知模型 |
|---|---:|---:|
| 面积对数-对数斜率 `d ln(f_R/f_A)/d ln(area)` | `0.9999305` | 期望 `1.0` |
| 面积对数-对数斜率 `d ln(f_V/f_A)/d ln(area)` | `1.0000937` | 期望 `1.0` |
| `f_R/f_A` 相对 `k_AR × area_cm2` 最大误差（8 形状） | — | `0.0180%` |
| `f_V/f_A` 相对 `k_AV × area_cm2` 最大误差（8 形状） | — | `0.1499%` |
| `f_R/f_V` 相对 `k_RV` 最大误差（8 形状） | — | `0.2467%` |
| 5×5 cm 三渲染器实测 mean luma（A / R / V） | `0.0210469 / 0.0210472 / 0.0210292` | 离散度 `0.0857%` |

- 全图像素有限、无饱和（全 24 帧最大像素 `0.313`，远低于 Redshift 约 `21.1` 上限）；各形状的长宽比不改变 `area_cm2` 标度律（同面积 25 cm² 的 5×5、10×2.5、2.5×10 三形状 `R/A` 误差分别 `+0.0015% / -0.0018% / -0.0050%`）。
- 证据：`data/real_size_validation.json`、`data/real_size_measurements.csv`（原始运行目录见实验命令参数 `--run-dir <real-size-run-dir>`）。离线模型/CLI 通过 `--area-cm2`（默认 `1.0`）提供同一公式。

## 5. 换算公式与两参数拆分

记主常数 `k_AR = arnold_per_redshift = 4.000374317`，`k_AV = arnold_per_vray = 4.006909711`，`k_RV = redshift_per_vray = 1.001633696`（Redshift 默认 `normalize=False`）。

六方向等价亮度关系（主）：

```text
Arnold    → Redshift :  intensity_R × 2^exposure_R = (intensity_A × 2^exposure_A) / k_AR
Redshift  → Arnold   :  intensity_A × 2^exposure_A = k_AR × (intensity_R × 2^exposure_R)
Arnold    → V-Ray    :  intensity_V = (intensity_A × 2^exposure_A) / k_AV
V-Ray     → Arnold   :  intensity_A × 2^exposure_A = k_AV × intensity_V
Redshift  → V-Ray    :  intensity_V = (intensity_R × 2^exposure_R) / k_RV
V-Ray     → Redshift :  intensity_R × 2^exposure_R = k_RV × intensity_V
```

若 Redshift 目标/源显式使用 `normalize=True`，请用变体常数：`k_AR_norm = 1.000093578`、`k_R_norm,V = 4.006534787`（`S = k_AR_norm × J_R_norm`，`J_R_norm = k_R_norm,V × J_V`）。离线模型用渲染器 token `redshift_normalized` 表示该模式；`redshift` 表示默认 `normalize=False`。

**两参数端（Arnold/Redshift）的拆分规则**：换算目标只有一个亮度自由度，必须选一个约定把目标有效强度 `J_target` 拆成 `intensity` 与 `exposure`：

1. **默认（推荐）**：`intensity = 1.0`，`exposure = log2(J_target)`（与给定 Arnold 场景的美术习惯一致）。
2. **全部放入 intensity**：`exposure = 0.0`，`intensity = J_target`。
3. **保留目标已有 exposure**：给定 `E_0`，`exposure = E_0`，`intensity = J_target / 2^E_0`。
4. **保留目标已有 intensity**：给定 `I_0`，`intensity = I_0`，`exposure = log2(J_target / I_0)`。

V-Ray 目标只能设 `intensityMult = J_V`。

示例（默认拆分 `intensity=1`；可用 `python -m light_lab convert ...` 复算）：

| 源渲染器参数 | 目标 Arnold（`I=1`） | 目标 Redshift 默认（`normalize=False, I=1`） | 目标 V-Ray `intensityMult` | 目标 Redshift `normalize=True`（`I=1`） |
|---|---|---:|---:|---:|
| Redshift 默认 `I=1, E=1` | `E = 3.000135` | `E = 1.000000` | `1.996738` | `E = 3.000000` |
| Redshift 默认 `I=1, E=0` | `E = 2.000135` | `E = 0.000000` | `0.998369` | `E = 2.000000` |
| Redshift 默认 `I=100, E=0` | `E = 8.643991` | `E = 6.643856` | `99.836897` | `E = 8.643856` |
| Arnold `I=1, E=0` | `E = 0.000000` | `E = -2.000135` | `0.249569` | `E = -0.000135` |
| Arnold `I=1, E=8` | `E = 8.000000` | `E = 5.999865` | `63.889635` | `E = 7.999865` |
| Arnold `I=1, E=17.5`（给定场景 key 灯量级） | `E = 17.500000` | `E = 15.499865` | `46261.0374` | `E = 17.499865` |
| V-Ray `intensityMult=1` | `E = 2.002490` | `E = 0.002355` | `1.000000` | `E = 2.002355` |
| V-Ray `intensityMult=30`（默认） | `E = 6.909381` | `E = 4.909246` | `30.000000` | `E = 6.909246` |
| V-Ray `intensityMult=100` | `E = 8.646346` | `E = 6.646211` | `100.000000` | `E = 8.646211` |

保留其它参数的示例：V-Ray `30` → Arnold 且保留 `intensity=4`：`exposure=4.909381`；V-Ray `30` → Redshift 默认且保留 `exposure=4`：`intensity=1.878063`（可用 CLI `--mode fixed_intensity --fixed 4` / `--mode fixed_exposure --fixed 4` 复算）。注意：**上表所有数值都是 1×1 参考灯尺寸（`area_cm2=1`）下的映射**。

面积换算示例（`area_cm2=25`，即 5×5 cm 灯）：

- Redshift 默认 `I=1, E=1` → Arnold `I=1, E=7.643991`；→ V-Ray `intensityMult=1.996738`（V-Ray 与 Redshift 同面积语义，面积项抵消）。
- Arnold `I=1, E=10` → V-Ray `intensityMult=10.222342`；→ Redshift 默认 `I=1, E=3.356009`。
- 通用公式：`I_V = (I_A × 2^E_A) / (4.006909711 × area_cm2)`；Arnold 目标 `I=1` 时 `E_A = log2(arnold_per_redshift × area_cm2 × I_R × 2^E_R)`。CLI 加 `--area-cm2 <cm²>` 即可，例如 `python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold --area-cm2 25`。

## 6. 独立验证（20 帧，不参与拟合）

从主标定常数生成 4 个独立亮度档 `S ∈ {12, 48, 192, 768}`，每档渲染 Arnold/Redshift 默认（标准 `I=1` 拆分、固定 `I=4` 替代拆分）与 V-Ray 单一 intensity，共 5 帧 × 4 档 = 20 帧。模型预测 `Y_pred = g_A × S`，`g_A = 0.003612305813`。

| 验证组 | 目标 `S` | 组内实测平均亮度 | 全部 5 帧离散度 `(max−min)/mean` | 仅标准拆分 3 渲染器离散度 | 组内最大相对误差 |
|---|---:|---:|---:|---:|---:|
| v012 | 12 | `0.0433491` | `0.00556%` | `0.00556%` | `0.00662%` |
| v048 | 48 | `0.173398` | `0.02055%` | `0.01661%` | `0.01705%` |
| v192 | 192 | `0.693577` | `0.00692%` | `0.00547%` | `0.00639%` |
| v768 | 768 | `2.77431` | `0.00786%` | `0.00510%` | `0.00563%` |

20 个验证 case 的逐 case 相对误差（相对模型预测 `Y = g_A × S`，单位 `%`）：

| 组 | Arnold `I=1` 拆分 | Arnold `I=4` 拆分 | Redshift 默认 `I=1` 拆分 | Redshift 默认 `I=4` 拆分 | V-Ray 单一 intensity |
|---|---:|---:|---:|---:|---:|
| v012 | `+0.00106` | `+0.00267` | `+0.00662` | `+0.00281` | `+0.00379` |
| v048 | `+0.00043` | `+0.00323` | `+0.00305` | `-0.00350` | `+0.01705` |
| v192 | `+0.00256` | `+0.00106` | `+0.00092` | `-0.00053` | `+0.00639` |
| v768 | `+0.00052` | `+0.00198` | `+0.00563` | `-0.00224` | `+0.00555` |

- 全部 20 帧最大绝对相对误差 **0.0170%**，平均 **0.00358%**；标准拆分下同一 `S` 的跨渲染器亮度离散度 ≤ **0.0166%**。
- 两种不同参数拆分（`I=1` 与 `I=4`）在同一 `S` 下结果一致，验证了 `J_A/J_R = intensity × 2^exposure` 的两参数合并关系及离线换算模型。逐行结果见 `data/validation.csv`、`data/validation.json`。

## 7. 灯尺寸/面积探针（归一化语义与单常数的边界）

主标定 run 与次要 run 中各自额外渲染 2 帧：固定中间亮度参数（Arnold `I=128,E=0`、Redshift `I=100,E=0`、V-Ray `I=30`），把面光变换统一缩放 0.5× 与 2.0×（面积 0.25× 与 4×）。`ratio` = 实测亮度 /（单位尺寸标定斜率 × 当前有效强度）；`p` = 等效面积指数 `d ln Y / d ln scale`（`p=0` 不随尺寸变，`p≈2` 随面积近似成正比）。

| 渲染器/模式 | `ratio @ scale=0.5` | `ratio @ scale=2.0` | 等效指数 `p` | 解读 |
|---|---:|---:|---:|---|
| Arnold `normalize=True`（默认） | `1.03576` | `0.87959` | `-0.11790` | 近似不随面积变；近场大灯边缘立体角/余弦重分布导致 +3.6% / −12.0% |
| Redshift `normalize=False`（默认，主） | `0.25895` | `3.51808` | `1.88201` | 近似随面积增长（0.25× 与 4× 理论面积缩放，受近场几何影响略偏） |
| V-Ray `units=0`（默认） | `0.25892` | `3.51753` | `1.88200` | 与 Redshift 默认几乎完全一致 |
| Redshift `normalize=True`（次要变体） | `1.03581` | `0.87950` | `-0.11800` | 与 Arnold `normalize=True` 几乎完全一致 |

这说明三类/两族行为非常对称：

- **归一化族**（Arnold `normalize=True`、Redshift `normalize=True`）：1×1 下有效强度标尺相同（约 1:1），尺寸变化行为几乎相同（±3.6%/−12% 几何效应）。
- **默认/辐亮度族**（Redshift `normalize=False`、V-Ray `units=0`）：1×1 下有效强度标尺彼此几乎 1:1（差 0.16%），尺寸变化行为几乎相同（0.5×→约 0.259×，2×→约 3.518×）。
- **两族之间在 1×1 下相差约 4 倍**，且面积缩放行为相反（随灯尺度 vs 近似不变）。

**对插件的含义**：

- 1×1 常数即 `area_cm2=1` 的特例；真实灯必须读取实际矩形发光面积 `area_cm2 = width_cm × height_cm`，代入 `S = J_A = k_AR × area_cm2 × J_R = k_AV × area_cm2 × I_V`（Redshift 默认 / V-Ray）或面积无关的归一化族（Arnold / Redshift `normalize=True`）。
- **V-Ray ↔ Redshift 默认** 面积项抵消，约 `1.00163` 不随面积/形状变化（实测 `f_R/f_V` 最大误差 0.247%）；**Arnold ↔ V-Ray / Redshift 默认** 必须乘/除 `area_cm2`（否则灯放大 50× 时会差约 `2500×`）。
- 面积感知换算已写入 `light_lab.model` 与 CLI（`--area-cm2`），并在 6.25–400 cm² 矩形（8 形状）以及 lookDev 三盏 50×50 cm（`2500 cm²`）灯上直接验证；更大面积、非矩形形状与极端距离/视角尚未系统覆盖。
- 若插件希望避免面积项，可在目标 Redshift 上显式设 `normalize=True` 用 `redshift_normalized` 常数与 Arnold 约 1:1 映射；但 V-Ray `units=0` 仍属面积敏感族，`units=1..4` 未验证。

## 8. 给定 lookDev 场景的派生测试与只读检查

原场景只读检查（未保存、未改写）：

- `lookDev_v01_1_ARN.mb`（只读）：渲染器 `arnold`；3 盏 `aiAreaLight`（`lgt_fill`、`lgt_key`、`lgt_rim`）全部 `intensity=1.0`，`exposure` 分别为 `16.0 / 17.5 / 21.0`，`normalize=True`，`color` 由 `file_lgt_fill/key/rim` 贴图连接；另有 `aiSkyDomeLight`（`intensity=1.0, aiExposure=-1.0`，颜色接贴图）；3 盏面光 transform 缩放均为 `50×50 cm`（`area_cm2=2500`）。
- `lookDev_v01_1_VRAY.mb`（只读）：渲染器 `vray`；对应的 3 盏 `VRayLightRectShape` 使用 `intensityMult` 为 `7.5 / 80.0 / 25.0`（`units=0`），颜色接 `file_lgt_*` 贴图，变换缩放约 `100/50/50`；另有 `VRayLightDomeShape`。

这两个原场景是不同灯光角色、带纹理颜色、不同面积/缩放且包含 dome 灯的美术 look 场景，Arnold 与 V-Ray 两侧的强度比值随灯变化（不是等亮度配对），因此不直接拿原场景做标定。

**派生副本真实场景测试**（`scripts/run_lookdev_test.py`，`data/lookdev_scene_test.json`）：只读打开 `--source-scene` 指定的 `lookDev_v01_1_ARN.mb`，在 `<lookdev-run-dir>/` 生成三个派生 `.mb`（不写回源场景）：

- 断开 3 盏面光颜色贴图并设为白色；删除 dome 灯、dome HDR 与灯光贴图节点；3 个 mesh 替换为纯漫反射灰材质（albedo 0.5，各渲染器原生 shader）；保留 3 盏面光原始世界 transform（位置/旋转/`50×50 cm` 缩放，`area_cm2=2500`）。
- Arnold 源灯：`intensity=1, normalize=True`，曝光较原场景统一降 2 档为 `14.0 / 15.5 / 19.0`（避开 Redshift 约 21.1 饱和）；Redshift 默认目标灯用面积感知模型换算为 `I=1, E≈0.712153 / 2.212153 / 5.712153`；V-Ray 目标灯换算为 `intensityMult≈1.635575 / 4.626104 / 52.338389`（均在相同世界位置/缩放创建并回读）。
- 渲染 `500×400` 原始线性 EXR、仅直接光、无降噪/色调映射/钳制；同一相机 `cameraShape1`。结果：

| 渲染器 | 全画面 mean luma | 相对均值 |
|---|---:|---:|
| Arnold | `0.1673823` | `+0.047%` |
| Redshift 默认 | `0.1674318` | `+0.076%` |
| V-Ray | `0.1670977` | `-0.123%` |

三渲染器 mean luma 离散度 **0.200%**；5×5 分区相对离散度最大 **0.432%**（平均 `0.246%`）。这直接验证了面积感知模型在真实 `50×50 cm` 面光（`2500 cm²`，比 `real_size` 网格上限 `400 cm²` 大 6.25 倍）与真实 lookDev 几何/三灯叠加下的跨渲染器一致性（残余 0.2% 与材质/BRDF 差异量级一致）。

## 9. 实景验证补充（后续研究：`light_conversion_reference.ma` 三灯、GI 与精度边界）

> 本节同步自外部 `lightConvert` 项目的实景 QA 研究（原始记录日期 2026-12-22），提炼与本仓标定相关的结论；完整报告、全部对照、图表和原始记录索引见 [实景验证说明（中文）](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)，机器可读精炼数据见 [`data/real_scene_validation.json`](../data/real_scene_validation.json)。本节没有修改本仓任何标定常数、数据或代码。

### 9.1 场景、口径与历史语境

- 场景与模式：Maya 2024 中只读打开 `light_conversion_reference.ma` 的渲染副本（原文件 SHA-256 未变；第 1 帧、相机 `CAM_render` 50 mm、`filmFit=1`、960×540，另有 320×180 同构图初筛）；三套重叠几何组每次只显示一套，无贴图、环境灯或 HDRI。副本使用 Arnold `normalize=True`、Redshift 目标显式 `normalize=True` 变体（`k_AR_norm=1.000093578`）与 V-Ray `units=0`（含面积项）。真实 `LightConverter` 转换三盏 Arnold 面光 Key/Fill/Rim（面积 12.96 / 17.64 / 3.24 cm²）3/3 成功、0 `WARN`/`ERROR`，新灯注册/集合/回读通过。主对照材质为中性 Lambert `lambert1`（`color=0.5, diffuse=1.0`，无反射/高光）；另有原 PBR、`VRayMtl` 原材质转换版和纯漫反射 `VRayMtl` 精度对照。转换自身带来的强度差约 −0.0094%（Redshift Exposure 约 −0.000135 EV）和 ≤3×10⁻⁸（V-Ray 回写），远小于渲染差。
- 指标口径：原始线性 EXR、不降噪/不套色调映射/不做后处理（`qa_gi`、`qa_rs`、精度调查为 32-bit float；`qa_vray` 原图为 16-bit half）。全图/区域/逐像素亮度统一用 Rec.709 权重比较代理 `Y = 0.2126 R + 0.7152 G + 0.0722 B`；场景工作空间为 ACEScg，因此 `Y` **不是 ACEScg 物理亮度或色度学亮度**，仅用于同口径相对比较。相对差 `Δ = (B−A)/A × 100%`，分母明确区分（见 9.3、9.5）；不同条件或不同分母的百分比不能直接相减来分配原因。
- 历史语境：早先 QA 在同一中性 Lambert 版本测得 Redshift 相对 Arnold +3.64%、V-Ray +3.06%，原 PBR 版本 Redshift +6.91%（`qa_rs` 中 Arnold 0.145283、Redshift 0.155324）；`qa_vray` 原材质版改为 `VRayMtl`（mean 0.16026），不是等值比较。后续 `qa_gi` 表明 Lambert 的 +3.64% 主要来自 GI 反弹预算不同（Arnold 1 次、Redshift 4 次），V-Ray 的 +3.06% 主要来自“准 4 次平台 vs Arnold 1 次”的 GI 深度差，均非转换器标定错误；**PBR +6.91% 根因未隔离**，不能把 Lambert 的 GI/遮挡结论外推到 PBR。早期对 V-Ray 多灯残差的不确定解释也已由后续精度调查更正为灯矩形遮挡（9.3）。这些实景发现限定了标定常数的精度边界，不改变 §4–§8 的标定/验证结论。

### 9.2 原始 QA 差异复核与 GI 反弹

| 条件 | GI/反弹 | Arnold `mean Y` | Redshift（相对 Arnold） | V-Ray（相对 Arnold） |
|---|---:|---:|---:|---:|
| D | 关 / 0 | 0.297969 | 0.297916（−0.0177%） | 0.297033（−0.3141%） |
| E | 开 / 1 | 0.363161 | 0.363115（−0.0126%） | 0.360281（−0.7930%） |
| F | 开 / 4 | 0.376431 | 0.376387（−0.0119%） | 0.374128（−0.6120%） |

- 原始 QA 对账：`qa_rs` Lambert Arnold 0.363185 ≈ `arnold_E` 0.363161（−0.0067%），Redshift 0.376392 ≈ `redshift_F` 0.376387（−0.0014%）；原差 +3.6363% 复现为 +3.6418%。`qa_vray` Lambert V-Ray 0.374316 ≈ `vray_F` 0.374128（−0.0502%）；原差 +3.0646% 复现为 +3.0198%。匹配反弹后 Redshift 与 Arnold 差在 0.02% 以内（D/E/F 为 −0.0177% / −0.0126% / −0.0119%）。引擎内 GI 增益（`E−D` 占 D、`F−E` 占 E、`F−D` 占 D）：`E−D` +21.879% / +21.885% / +21.293%，`F−E` **+3.654% / +3.655% / +3.843%**，`F−D` +26.333% / +26.340% / +25.955%（Arnold / Redshift / V-Ray）；160×90 探针确认反弹语义，Redshift/V-Ray 的反弹值 1 已是第 1 次间接反弹（关 GI 分别用 `GIEnabled=False` / `giOn=False`）。
- V-Ray 默认 BF + Light Cache、`dmc_depth=3` 相对关 GI 增益 +26.021%，BF/BF 4 次为 +25.961%（全图 `mean Y` 0.374412 对 0.374236，差 +0.047%），只是平台近似，不等价于 4 次 BF。V-Ray 的 E/F 使用默认 `invisible=False` 灯几何，精度调查只覆盖 GI 关，**未在无遮挡设置下重测 GI**；−0.6120%（或 −0.7930%）是默认灯可见性下匹配反弹的整图观察值，不能与关 GI 的 −0.3141% 跨条件/分母相减拆分直接/间接原因。

### 9.3 直接光可加性、V-Ray 灯矩形遮挡与 `invisible` 副作用

GI 关下全图 `mean Y`（A/B/C 为单灯，D 为三灯）：

| 条件 | 灯 | Arnold | Redshift（相对 Arnold） | V-Ray（相对 Arnold） |
|---|---|---:|---:|---:|
| A | 仅 Key | 0.148814 | 0.148788（−0.0176%） | 0.1486405（−0.1167%） |
| B | 仅 Fill | 0.028394 | 0.028390（−0.0131%） | 0.0283271（−0.2350%） |
| C | 仅 Rim | 0.120760 | 0.120736（−0.0199%） | 0.1211122（+0.2913%） |
| A+B+C | 三张单灯之和 | 0.297969 | 0.297914 | 0.2980798 |
| D | 三灯合并 | 0.297969 | 0.297916（−0.0177%） | 0.2970327（**−0.3141%**） |

- **可加性需保持遮挡几何**：Arnold `D−(A+B+C)` 逐像素精确可加（有符号 +2.5×10⁻⁸%，平均绝对 4.1×10⁻⁸）；Redshift 为零均值噪声量级（有符号 +0.00039%，平均绝对 3.35×10⁻⁴，占求和 0.1125%），D 相对 Arnold −0.0177%。V-Ray 基线 `D−(A+B+C)` 为 −1.0471×10⁻³，`vs sum` **−0.3513%**（若以 D 为分母 −0.3525%），平均绝对 1.047×10⁻³、最大绝对 0.05491；82,466 个像素（15.91%）低于求和超过 10⁻⁴ 且全部为负，其余 84.09% 满足 `|r|≤10⁻⁴`，残差集中在右上背景（Rim 单灯贡献为 0 处）。
- **根因**：`VRayLightRectShape.invisible` 默认 `False`，灯矩形本身参与其它灯阴影射线的遮挡求交；后方 Rim 矩形 `(3.2, 4.8, −3.6)` 挡住部分本应到达 Key/Fill 可见点的阴影射线。单灯 A/B/C 场景只保留一盏可见灯矩形，隐藏其它矩形改变了遮挡条件，因此 `D vs A+B+C` 不是同条件线性测试，不能当作固定渲染器偏置或转换强度错误。
- **控制与恢复**：960×540 下仅 `Rim.invisible=True` 或全部灯 `invisible=True` 时 `D = 0.2980798 = A+B+C`，`(D−sum)/sum` 为 `−0.0000%`（有符号均值约 −1.6×10⁻⁸），99.998% 像素在浮点精度内可加，仅 8 个轮廓边缘像素 `|r|>10⁻⁴`（最大 0.00701），暗 20% 内最大残差 0；D 相对 Arnold 由 −0.3141% 变为 **+0.0373%**（等于 `A+B+C` 相对 Arnold D 的净偏移 +0.0373%），多灯额外偏差消除。灯仍正常发光：A/B 图像不变（最大差 ≤9×10⁻⁸），C 仅 3 个像素差 ≤5.1×10⁻⁴。320×180 初筛同样只有 Rim/全部 `invisible=True` 或关闭全部阴影能恢复可加性；关闭全部阴影时 D=0.371062、残差归零（`vs sum` −0.00001%），证明来源是多灯阴影射线遮挡，不是直接光求和或 BRDF 本身。
- **排除项**：cutoff（`cutoffThreshold=0` 不变；0.1 会改变图像）、提高采样（`fixedSubdivs` 10/14/16 稳定）、纯漫反射原生 `VRayMtl`、概率灯光/一致光照元素开关、默认/隐藏灯、GI 插值（关 GI 时 `GI rays: 0`）、`shadowBias=0`（D 变 −0.2407% 但残差仍 −0.3510%）、输出 clamp、多种可见性开关（`useMIS`/`occludeLights`/`primaryVisibility`/`castsShadows`/`receiveShadows`/`ignoreSelfShadowing` 等）均不消除残差；隔离进程中内部环境变量 `VRAY_DIRECT_EVAL_LIGHT_TREE=0` 关闭 light tree 后残差仍 −0.3540%（平均绝对残差 2.065×10⁻³、负像素 52.05%），**排除 light tree**（该变量不是 Maya 属性，`vraySettings` 无对应开关，仅诊断，不用于产品代码）。
- **`invisible=True` 的副作用**：它同时把灯矩形从相机可见性中隐藏。320×180 的 C 图有 2 个位于顶边的相机可见灯矩形像素；960×540 仅 3 个像素差、最大 5.1×10⁻⁴。`primaryVisibility=False` 既不消除遮挡也不改变基线 D（最大差 2.1×10⁻⁷）。因此 `invisible=True` 只是场景副本中的诊断控制，不是已交付产品方案；生产使用需单独评估相机可见灯几何与产品语义，也不得据此修改标定。
- **消除互遮挡后的残余（观察事实）**：暗 20% 区（Arnold D 最低 20%，103,680 px，`Y≤0.114455`）相对 Arnold 仍 −1.2091%（暗 10% 区 −2.0709%）；该区单灯相对 Arnold 为 A −0.901%、B −0.657%、C −12.017%（C 区均值仅 0.00296，绝对差约 0.00036）。这些单灯差在 `invisible`、纯 `VRayMtl`、`cutoff=0`、高采样下基本保留，属于 V-Ray 与 Arnold 在面积灯/阴影/几何求值上的独立实现差，**未完全分解**；全图消除遮挡后虽有符号均值修正为 +0.0373%，逐像素空间差仍在（平均绝对 0.002347、RMSE 0.004901，显著大于平均有符号差 +1.11×10⁻⁴），只纠正了全局均值偏差，不能声称像素级或 0.1% 级等价。

### 9.4 单灯几何依赖：距离、面积、入射角

`qa_vray_geometry` 在独立合成场景（40×40 cm 平面，`lambert1` 语义 `color=0.5, diffuse=1.0`，正交相机，256×256，第 1 帧，32-bit float 线性 EXR，GI 关，无降噪/色调映射）做单变量实渲：每个条件同时调整 Arnold 源灯并用真实 `LightConverter` 生成配对 V-Ray 目标灯；V-Ray 目标统一设 `invisible=True`，仅用于避免 6×6/8×8 cm 大灯在默认 `invisible=False` 下进入相机画面造成全黑（64×64 探针恢复 0.0346396 对 Arnold 0.03462，基准覆写前后同为 +0.2871%），不改变强度、颜色、几何或矩阵。该实验给出方向与量级，不是 `light_conversion_reference.ma` 实景的逐灯反演。

| 轴 | 条件与实测（V-Ray 相对 Arnold） | 结论 |
|---|---|---|
| 距离 | 2×2 cm 灯、0°；d=4/6/8/12/16 cm：**+0.5811% / +0.4064% / +0.2871% / +0.1430% / +0.0645%**；log–log 斜率 Arnold −1.81437、V-Ray −1.81811（差 −0.00374） | 近场 V-Ray 略亮、远场趋近 0 的亚百分点传递差；距离衰减主体几乎相同，不是固定倍率错误，单独不足以翻转符号 |
| 灯尺寸/面积 | 距离 8 cm、0°；边长 0.5/1/2/4/8 cm（面积 0.25→64 cm²，256×）：**+0.2952% / +0.3102% / +0.2871% / +0.2010% / +0.0465%**；`intensityMult × A = 7.98620` 恒定；面积 log 斜率 Arnold −0.13806、V-Ray −0.13850（差 −0.000437） | 面积/归一化主体正确；残差随尺寸增大向 0 靠近约 0.26 pp，等效面积指数残差很小，不是数量级归一化错误 |
| 入射角 | 距离 8 cm、2×2 cm 灯固定、旋转接收面；0/15/30/45/60/75°：**+0.2871% / +0.2548% / +0.1586% / −0.0114% / −0.2892% / −0.8836%**，约 43–45° 过零；归一化 V/A 角响应比 1.00000→0.98824，`ln` 斜率 +0.00863 | **唯一变号的几何轴**；V-Ray 角响应更陡（近法线略亮、掠射偏暗），0–75° 跨度约 1.17 pp，量级覆盖实景单灯 0.12–0.29% 的差 |

- 其他对照：暖/冷色 R/G/B 相对差逐位相同（极差 ≤1.1×10⁻⁵ pp）；原生纯漫反射材质对（Arnold `aiStandardSurface` / V-Ray `VRayMtl`）与 Lambert 相同（差 0.000000 pp）；高采样对照（Arnold AA6/light8→AA8/light16、V-Ray `fixedSubdivs` 10→14）变化 ≤0.0063 pp，方向量级保持，不是采样不足；加 0.5 cm 接触 Lambert 球仅 +0.015 pp（RMSE 2.03×10⁻⁴→4.10×10⁻⁴），不翻转符号。平面三灯叠加相对单灯之和残差 Arnold +1.095×10⁻⁹%、V-Ray +2.543×10⁻⁸%（无 `|Δ|>10⁻⁴` 像素），简单几何可加到数值精度；平面三灯的 −0.0689% 是三单灯 +0.2676% / +0.0600% / −0.3277% 的权重组合，不能外推为“任意三灯必然不可加/总可加”，实景可加性取决于是否保持灯矩形遮挡几何。
- 与实景单灯空间分箱方向一致（只读参考）：Key/Fill 暗区 Q1 相对差 −1.125% / −1.288%、最亮 Q5 +0.045% / +0.052%；Rim 亮区 Q4/Q5 +0.757% / +0.230%、暗区 Q1 −0.490%（42.94% 像素 Arnold 为 0，V-Ray 均值仅 +1.5×10⁻⁶）。这是候选几何机制，**不能把 Key/Fill/Rim 唯一归为某个入射角/距离/尺寸**；实景还叠加曲面法线、阴影边界、遮挡、像素权重与采样分布，不声称像素级/0.1% 级等价（高采样下掠射/近场残差最高约 0.89%）。每轴仅 5–6 个单变量点，不是连续曲线或二维交互网格；角度轴固定灯方向仅旋转接收面。

### 9.5 区域/像素指标与实景适用边界

区域掩膜由 Arnold 纯直接光 A/B/C/D 固定定义并套用到全部 18 张主渲染（`qa_gi` 默认灯可见性）。F−D 的 GI 增益与匹配 4 次反弹的跨引擎差：

| 区域（直接光主导） | 像素占比 | Arnold D `mean Y` | F−D 增益 Arnold / Redshift / V-Ray | V-Ray−Arnold（D / F） | Redshift−Arnold F |
|---|---:|---:|---|---:|---:|
| Key（Key ≥ 60%） | 50.50% | 0.22846 | +37.816% / +37.830% / +37.691% | −0.895% / −0.984% | −0.013% |
| Fill（Fill ≥ 50%） | 6.70% | 0.09262 | **+132.985% / +133.154% / +133.509%** | −2.138% / −1.918% | −0.010% |
| Rim（Rim ≥ 50%） | 20.24% | 0.59399 | +8.678% / +8.673% / +8.244% | +0.016% / −0.384% | −0.011% |
| Mixed | 22.57% | 0.24894 | +28.758% / +28.771% / +28.347% | +0.375% / +0.055% | −0.012% |

- 五分位（按 Arnold D 直接光亮度）：最暗 Q1 的 F−D 增益 +116.288% / +116.398% / +123.236%，V-Ray−Arnold（D / F）−6.976% / −3.988%；最亮 Q5 增益 +4.938% / +4.929% / +4.602%，V-Ray−Arnold（D / F）+0.273% / −0.048%；Redshift−Arnold F 在 Q1–Q5 为 −0.041%～+0.013%。5×5 网格中 Redshift 每格 −0.03%～+0.02%；V-Ray 21/25 格在 ±1.0% 内，最差右下暗部格 −11.35%。GI 增益最大在 Fill 主导区（约 +133%）与最暗 20%（约 +116%～+123%），最小在 Rim 主导区（约 +8.7%），解释了原始差异集中于阴影、地面和间接光区。V-Ray 的 D 残差及暗区/右上背景集中包含灯矩形遮挡：Rim 主导区直接残差几乎为零（+0.016%）；匹配 GI 的 −0.6120%（F）是默认灯设置下整图观察值，不进一步拆分直接/间接因果。
- **适用边界**：实景证据仅覆盖 Maya 2024 + 上述插件版本、CPU V-Ray、第 1 帧单相机、960×540/320×180 同构图、静态 Arnold 矩形三灯、Lambert 与一个纯漫反射 `VRayMtl`；遮挡诊断只覆盖 GI 关。几何实验仅 40×40 cm 合成平面（主 0.5 cm 正交视场、遮挡/宽视场对照 3 cm）、256×256、单帧、GI 关、5–6 个单变量点/轴；未测真实复杂几何逐像素法线/遮挡、高光/反射/折射/SSS/贴图材质、Dome/非矩形灯、环境光、景深/运动模糊/多帧/动画、GPU、其他相机/设置/随机种子或更高采样极限，更高采样/滤波仍可能有 <0.01 pp 级修正。V-Ray 大灯进入相机画面时默认 `invisible=False` 的全黑现象属于相机–灯交互边界，不是强度/面积换算问题。PBR +6.91% 与暗区单灯残余未完全分解；`VRAY_DIRECT_EVAL_LIGHT_TREE` 为非公开诊断变量仅用于隔离控制；浮点边缘（8 个轮廓像素）不声称逐比特恒等。以上限定的都是实景多灯/GI 下的精度边界，不修改 §4–§8 的标定常数与合成场景结论。

## 10. 限制与未覆盖

- **实测量程（主）**：Arnold `J_A ∈ [8, 2048]`、Redshift 默认 `J_R ∈ [2.5, 640]`、V-Ray `J_V ∈ [2.5, 320]`；验证 `S ∈ {12, 48, 192, 768}`；真实尺寸 8 形状面积 `6.25–400 cm²`（长宽比 1:1/4:1/1:4）；lookDev 派生场景 3 盏 `50×50 cm`（`2500 cm²`）灯、曝光降 2 档后 `14.0/15.5/19.0`。Redshift 输出在约 `21.1` 以上会截断/饱和（fp16/内部上限；单帧探针：`normalize=False, I=400, E=2, J=1600` 预测平均亮度 23.12，实测 20.17、最大像素 21.11），因此未把线性拟合/验证放入饱和区。该范围外的极端曝光/极高 HDR 未验证。
- **材质与光照**：只测试纯漫反射中性灰（反照率 0.5）、仅直接光、无 GI/反射/折射/高光。实测常数包含纯漫反射 BRDF 与各渲染器实现间的微小差异（`k_AV` 比 4 高约 0.17%，`k_AR` 比 4 高约 0.009%，`k_AR_norm` 比 1 高约 0.009%）；换用其它材质/间接光时亮度关系可能略有差异。
- **灯光类型/形状**：测试了无纹理白色矩形面光：`real_size` 覆盖 6.25–400 cm²、长宽比 1:1/4:1/1:4（单灯、10×10 cm 卡片场景），lookDev 派生测试覆盖三盏 50×50 cm（2500 cm²）灯叠加；面积公式对矩形灯有效。未测 Disc、Sphere、Cylinder、Mesh 等非矩形形状、IES/点光/聚光、灯色/色温、发光纹理；>400 cm² 的受控单灯尺寸矩阵与不同距离/视角的系统扫描未做，不能把面积规律未经检验地外推到任意形状/极端几何。矩形面积由 transform `scaleX×scaleY` 改变，V-Ray 的 `uSize/vSize != 1` 与 transform 缩放组合未单独验证（建议插件统一按世界发光面积 `width_cm×height_cm` 计算并做回归）。
- **归一化与单位模式**：主结论覆盖 Arnold `normalize=True`（默认）、Redshift `normalize=False, unitsType=0`（默认）、V-Ray `units=0`（默认）；变体覆盖 Redshift `normalize=True, unitsType=0`。未测 Arnold `normalize=False`、Redshift `unitsType=1..4`、V-Ray `units=1..4`、`shapeType=1`（Disc）、`subdivs`/采样变化。（注：2026-12-23 补充实验已增测 Arnold `normalize=false`、V-Ray `units=1..4` 与 Redshift Dome 曝光行为，见 §11。）
- **Redshift 渲染稳定性**：本机上 Redshift 连续批渲染 11 帧在第 9 帧出现 OptiX RT reset、随后帧灯光状态异常；已改为 Redshift 每帧单独进程渲染（`raw.0001.exr` … 独立生成），因此结果不依赖多帧批处理状态。该问题是否符合其它版本/机器未知，复现时建议同样逐帧渲染 Redshift。
- **版本与平台**：仅 Windows 10 + Maya 2024（API 20240200）+ Arnold 7.4.5.2 / MtoA 5.5.6.2 + Redshift 2027.1.0 + V-Ray 7（日志 7.40.02 / core 7.40.01）；不同版本/驱动/CPU-GPU 实现可能改变常数的小数位。未验证 Arnold 水印/许可异常路径（本次日志扫描 `watermark`/`license failure` 均无命中，用户确认环境可正常授权）。
- **lookDev 派生测试边界**：为进行跨渲染器亮度对比，派生副本将原场景 3 个 mesh 的材质统一替换为纯漫反射灰、移除 dome 与缺失 HDR、断开灯光贴图并统一白色、Arnold 曝光整体降 2 档；因此该测试验证的是灯光几何/面积/多灯位置与换算的一致性，不覆盖原 lookDev 的贴图灯光颜色、dome 补光、复杂 PBR 材质或间接光。
- **非插件**：本仓库只测量与提供离线换算模型/常数，不实现灯光转换插件、不修改 `materialConvert` 或其它产品代码。

## 11. Dome、面光模式与几何标定（2026-12-23）

该组独立实验完整报告、方法、表格和复现命令见 [Dome、面光模式与几何标定（中文）](dome-area-calibration/README_zh.md) / [English](dome-area-calibration/README.md)，精炼数据在 `data/dome_calibration.json`、`data/area_modes.json`、`data/area_geometry.json`。既有面积常数未改动。

- **Dome**：只读 `brown_photostudio_07_8k_adj.hdr`（8192×4096，SHA-256 `473b16b4…137bb9`，`Linear Rec.709 (sRGB)` → ACEScg）与白/彩色常量，在 256×256 灰卡直接光场景覆盖强度/曝光与 normalize true/false。相对 Arnold 默认，常量差 ≤0.037%、HDRI 差 ≤0.313%；过原点线性残差 ≤0.041%。标定 profile 用 `factor=1.0, power=0` 保留原始 `J`，不用固定倍率补偿过滤/采样。Redshift `mapSource=Shader` 忽略 `exposure0`（曝光 ±1 平均亮度均 `0.2164143`），`mapSource=Texture` 生效（`0.1082326/0.4329289`，4×）；配置 `exposure_condition={"mapSource":0}`。HDRI 背景在 yaw 0°/30° 与 V-Ray 亮度相关 `0.995083–0.998825`（对数亮度 `0.996010–0.997079`），旋转 30° 后同引擎相关降到 `0.108–0.115`（对数亮度 `0.192–0.202`）。
- **Area 新模式的系数**：Arnold `normalize=false`：`k=4.0,p=1`（lab 自由强度指数 0.999998，real_cm 面积斜率 1.000000，最大误差 0.000024%）。V-Ray `units=1..4`：`k=6.377634195707588 / 0.008014286109283243 / 4355.871291817964 / 5.473848845179782`（见数据文件与报告），`p=0 / 1 / 0 / 1`；lab 线性残差 ≤0.0224%，real_cm 5×5 cm 误差 ≤0.157%。Redshift `unitsType=1..4` 未测，不猜测。
- **几何适用范围**：40×40 cm 灰卡、3 cm 正交视图、关 GI 的单变量扫描（面积 1–16 cm²、距离 4–16 cm、入射 0–75°）。Redshift 默认/归一化相对 Arnold 各轴变化 ≤0.012 pp；Arnold true/false 与 Redshift true/false 成对模式相对几何一致（<0.001%）。V-Ray `units=0..4` 相对 Arnold 的未归一化偏差：参考 `+0.265%..+0.273%`（`+0.273%` 为 `units=0` 示例），75° `−0.812%..−0.803%`（`−0.803%` 为 `units=0` 示例）；同条件五种模式原始比值极差最大 `0.008901 pp`，各模式除以自身参考点后的归一化响应差最大 `0.001787 pp`（`≤0.004 pp` 指此口径）。`units=0` 示例的 30°/60° 为 `+0.157%/−0.298%`，距离相对变化 `−0.20..+0.25 pp`，面积 `−0.075..+0.02 pp`，角度从 0° 到 75° 约 `−1.07 pp`（唯一变号轴）。归一化族绝对响应仍随近场几何变化（side 1/4 cm：0.825–1.056；d 4/16 cm：3.054/0.273；30/60/75°：0.882/0.526/0.275），模型不声称像素级或 0.1% 级等价，也不应用固定倍率补偿。

## 12. 复现与证据

```powershell
python -m unittest discover -s tests
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
```

- 离线模型/CLI：`python -m light_lab convert --from redshift --intensity 1 --exposure 1 --to arnold`（1×1 输出 `exposure=3.000135`）；加 `--area-cm2 25` 输出 5×5 cm 灯的 `exposure=7.643991`；`python -m light_lab convert --from vray --intensity 30 --to redshift`（1×1 默认拆分 `exposure=4.909246`）；`python -m light_lab constants` 同时打印主常数与 `normalize=True` 变体常数。
- 原始证据：各实验运行目录（`<calibration-run-dir>`、`<validation-run-dir>`、`<redshift-normalized-run-dir>`、`<real-size-run-dir>`、`<lookdev-run-dir>`；含 EXR/PFM/场景/日志/build_report/render_manifest，运行目录由 `.gitignore` 忽略）；精炼数据在 `data/`（含 `real_size_validation.json`、`real_size_measurements.csv`、`lookdev_scene_test.json`、`lookdev_scene_measurements.csv`）。§9 实景验证的精炼数据另见 [`data/real_scene_validation.json`](../data/real_scene_validation.json)，完整表格、图表与原始记录索引见 [实景验证说明（中文）](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)。
- 环境与哈希：`data/provenance.json`（Maya/插件/OCIO 版本、场景 sha256、进程耗时、水印许可命中为空记录、Redshift 逐帧进程记录、real_size 与 lookDev 测试进程记录）。
- 测试：59 个离线 unittest 全部通过（PFM 统计、拟合与闭合、模型换算与拆分、主/次要常数校验、面积感知换算、真实尺寸数据阈值、由 `measurements.csv` 重算常数与验证阈值、Dome/面积模式/几何精炼数据语义 ID 与输入目录无关性回归、渲染器 registry 与虚拟渲染器扩展测试）。
