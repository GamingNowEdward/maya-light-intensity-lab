# 三渲染器面光原生属性（Maya 2024 实测）

[English](NATIVE_ATTRIBUTES.md)

本文记录新建灯光节点时的属性名、别名、默认值、枚举和本次实验写入的配置。数据来自验证 run 目录（`--validation-run`）的 `json/build_report_*.json`（汇总于 `data/native_defaults.json`）及保存后的 `.ma` 场景中的 `attributeAlias` 记录。

## 1. 总览

| 渲染器 | 灯光 shape 节点类型 | 强度属性 | 曝光属性 | 归一化/单位 | 有效亮度（本实验实测） |
|---|---|---|---|---|---|
| Arnold | `aiAreaLight` | `intensity`（默认 `1.0`） | `exposure`（默认 `0.0`，与 `aiExposure` 互为别名） | `normalize` 默认 `True`（别名 `aiNormalize`） | `J_A = intensity × 2^exposure` |
| Redshift | `RedshiftPhysicalLight` | `intensity`（默认 `100.0`） | `exposure`（默认 `0.0`） | `normalize` 新建默认 `False`（主实验保持默认）；显式 `normalize=True` 为次要对照；`unitsType=0`（Image） | `J_R = intensity × 2^exposure`（主结论 `normalize=False, unitsType=0`；`normalize=True` 的常数见报告） |
| V-Ray | `VRayLightRectShape` | `intensityMult`（默认 `30.0`；Maya 属性别名 `intensity`，两者 niceName 均为 `Intensity`） | 无 | `units=0`（Default/image）；无 `normalize` 属性 | `J_V = intensityMult`（即界面 Intensity） |

关键点：

- Arnold 与 Redshift 的 `exposure` 都是 EV 档位：固定 `intensity` 时，`+1 exposure` 使线性亮度翻倍（实测见下）。因此一个灯有两个可写参数但只有一个亮度自由度：`intensity` 与 `2^exposure` 只以乘积出现。
- V-Ray 的 `VRayLightRectShape` **没有 exposure 属性**。Maya 中界面显示的 “Intensity” 对应规范属性 `intensityMult`（保存的 `.ma` 中存在 `attributeAlias {"lightColor","color","intensityMult","intensity"}`；`cmds.objExists("shape.intensity")` 为 True，但应写入/读取 `intensityMult`，两者是同一标量的别名）。
- **Redshift 的 `normalize` 是主结果的关键开关**：新建 `RedshiftPhysicalLight` 的 `normalize` 默认是 `False`，本仓库主标定/验证使用该默认；此时亮度对灯面积敏感（与 V-Ray `units=0` 类似），在 1×1 参考尺寸下 1 个 `intensity × 2^exposure` 单位约等于 4.000374 个 Arnold 有效单位。显式设 `normalize=True` 后行为与 Arnold `normalize=True` 几乎一致（近场几何重分布下近似不随灯面积变），在 1×1 下约等于 1.000094 个 Arnold 有效单位；该模式作为次要对照单独标定，详见 `docs/FINDINGS_zh.md` 与 `data/mapping.json` 的 `variants.redshift_normalize_true`。
- 给定 lookDev 场景 `lookDev_v01_1_ARN.mb` 中的三盏面光全部是 `intensity=1.0`、只调 `exposure`（16 / 17.5 / 21），说明美术习惯在 Arnold 侧把亮度放进 exposure；V-Ray 场景 `lookDev_v01_1_VRAY.mb` 的三盏 `VRayLightRectShape` 使用 `intensityMult` 7.5 / 80 / 25（`units=0`），且带贴图灯光颜色，不是等亮度配对，因此本实验不直接用它们拟合。

## 2. Arnold `aiAreaLight`

新建节点默认值（Maya 2024 / MtoA 5.5.6.2）：

| 属性 | 默认值 | 说明 |
|---|---:|---|
| `intensity` | `1.0` | 线性强度乘数，niceName `Intensity` |
| `exposure` / `aiExposure` | `0.0` | EV 档位；niceName 均为 `Ai Exposure`；保存场景中的 `attributeAlias` 为 `{"exposure","aiExposure","normalize","aiNormalize"}`；读写 `exposure` 与 `aiExposure` 回读一致（构建脚本逐帧校验） |
| `normalize` / `aiNormalize` | `True` | 面光归一化开关（默认开）；niceName `Ai Normalize` |
| `color` | `(1,1,1)` | 灯色 |
| `aiSamples` | `1` | 灯光采样数；实验设为 `4` |
| `aiSpread` | `1.0` | 发光半球张角比例 |
| `decayRate` | `2` | 平方反比衰减 |
| `aiDiffuse` / `aiSpecular` | `1.0` / `1.0` | 漫反射/高光贡献 |

实验写入：`color=(1,1,1)`, `normalize=True`, `aiSamples=4`, `aiSpread=1`, `decayRate=2`, `aiDiffuse=1`, `aiSpecular=1`；逐帧动画 `intensity` 与 `exposure`。

## 3. Redshift `RedshiftPhysicalLight`

新建节点默认值（Maya 2024 / Redshift 2027.1.0）：

| 属性 | 默认值 | 枚举 / 说明 |
|---|---:|---|
| `intensity` | `100.0` | niceName `Intensity` |
| `exposure` | `0.0` | niceName `Exposure`，EV 档位 |
| `normalize` | `False` | niceName `Normalize`；**新建默认为关**，主标定/验证保持默认 `False`；显式 `normalize=True` 作为次要对照 |
| `unitsType` | `0` | `Image:Luminous Power (lm):Luminance (cd/m^2):Radiant Power (W):Radiance (W/sr/m^2)` |
| `areaShape` | `0` | `Rectangle:Disc:Sphere:Cylinder:Mesh` |
| `areaSamples` | `16` | 面光采样数 |
| `areaSpread` | `1.0` | 发光张角 |
| `areaVisibleInRender` | `False` | 灯体是否在渲染中可见 |
| `colorMode` | `0` | `Color:Temperature:Temperature And Color` |
| `temperature` | `6500.0` | 色温 |
| `decayType` | `0` | `Inverse-square:None:Linear` |
| `legacyNonAreaLightIntensity` | `True` | 旧行为标志（只读记录） |
| `enableLegacyNonAreaLightIntensity` | `False` | 实验保持默认 |

实验写入（主标定/验证）：保持新建默认 `normalize=False`；`unitsType=0`, `areaShape=0`（Rectangle）, `areaSamples=16`, `areaSpread=1`, `areaVisibleInRender=False`, `colorMode=0`, `temperature=6500`, `decayType=0`, `on=True`；逐帧动画 `intensity` 与 `exposure`。次要对照 run 显式设 `normalize=True`。

归一化注意：**新建默认 `normalize=False` 与显式 `normalize=True` 语义差别很大**。

- `normalize=False`（新建默认，主结论）：亮度对灯面积敏感（辐亮度式语义，与 V-Ray `units=0` 几乎相同）。尺寸探针把面光变换缩放 0.5×/2× 时，亮度变为参考尺寸预测的 `0.25895×` 与 `3.51808×`（等效面积指数约 `1.88`，受近场几何影响略低于 2）。在 1×1 参考尺寸下，1 个 `intensity × 2^exposure` 单位 ≈ **4.000374** 个 Arnold 有效单位。
- `normalize=True`（次要对照）：与 Arnold `normalize=True` 几乎一致，近场几何重分布下亮度近似不随灯面积变（0.5× → `1.03581×`，2× → `0.87950×`，等效指数约 `-0.11800`，对应 Arnold 的 `1.03576 / 0.87959 / -0.11790`）；在 1×1 参考尺寸下 ≈ **1.000094** 个 Arnold 有效单位。

若目标插件要转换不同尺寸的 Redshift 默认灯，需要注意面积/近场几何效应；如果两边都显式统一到 `normalize=True`，则可用次要常数（详见 `docs/FINDINGS_zh.md` 与 `data/mapping.json` 的 `variants.redshift_normalize_true`）。

真实尺寸验证（`data/real_size_validation.json`，矩形灯面积 6.25–400 cm²、长宽比 1:1/4:1/1:4）确认：Redshift 默认 `normalize=False` 的单位有效强度亮度与 Arnold 之比严格按 `4.000374317 × area_cm2` 缩放（最大误差 0.018%，面积指数 0.99993）；`data/lookdev_scene_test.json` 中三盏 `50×50 cm`（`area_cm2=2500`）面光转换后 Redshift 默认与 Arnold/V-Ray 亮度一致（全画面离散度 0.200%）。因此离线模型/CLI 使用 `area_cm2 = width_cm × height_cm`（矩形灯，Maya 默认单位 cm）。

## 4. V-Ray `VRayLightRectShape`

新建节点默认值（Maya 2024 / V-Ray 7，插件报告版本 `7`，日志 7.40.02 / core 7.40.01）：

| 属性 | 默认值 | 枚举 / 说明 |
|---|---:|---|
| `intensityMult` | `30.0` | Maya 规范属性，别名 `intensity`，niceName `Intensity`；**没有 exposure** |
| `uSize` / `vSize` | `1.0` / `1.0` | 矩形发光面 U/V 尺寸 |
| `units` | `0` | `default:Lumens:lm/m/m/sr:Watts:w/m/m/sr` |
| `shapeType` | `0` | `Rectangle:Disc` |
| `colorMode` | `0` | `Color:Temperature` |
| `color` / `lightColor` | `(1,1,1)` | `color` 为实际灯色；`lightColor` 供视口显示（保存场景 `attributeAlias {"lightColor","color"}`） |
| `invisible` | `False` | 面向相机隐藏；给定 lookDev V-Ray 场景中为 True，实验设为 `True`（灯体本来也在相机画面外） |
| `useRectTex` | `False` | 矩形纹理开关（实验关闭） |
| `decayRate` | `2` | 平方反比衰减 |
| `noDecay` | `False` | 不衰减开关（关） |
| `subdivs` | `8` | 灯光采样细分（只读记录） |

实验写入：`units=0`, `shapeType=0`（Rectangle）, `colorMode=0`, `uSize=1`, `vSize=1`, `invisible=True`, `decayRate=2`, `noDecay=False`, `useRectTex=False`, `enabled=True`, `shadows=True`, `color=(1,1,1)`；逐帧动画 `intensityMult`。

V-Ray 的 `units=0` 是默认 “Default (image)” 模式，实测更接近“固定辐亮度”语义：把灯变换放大到 2×（面积 4×）时亮度约变为 `3.5175×`，缩小到 0.5×（面积 0.25×）时约 `0.2589×`，与 Redshift 默认 `normalize=False` 的 `3.5181× / 0.25895×` 几乎一致。它没有 Arnold/Redshift 那样的 `normalize` 属性。

2026-12-23 补测了 `units=1..4`（`Lumens / lm/m/m/sr / Watts / w/m/m/sr`）：均为强度线性（自由指数 `1±1×10⁻⁴`），`units=1/3` 为 `p=0` 面积不敏感（相对 Arnold `k=6.377634195707588 / 4355.871291817964`，尺寸探针呈归一化族几何响应），`units=2/4` 为 `p=1` 面积敏感（`k=0.008014286109283243 / 5.473848845179782`）；real_cm 5×5 cm 最大误差 `0.156%–0.157%`。详见 `data/area_modes.json` 与 [Dome、面光模式与几何标定](dome-area-calibration/README_zh.md)。

Redshift Dome 追加实测（2026-12-23）：`mapSource=Shader` 时 `exposure0` 不影响发光（静态 `intensity=1, exposure0=±1` 均 `0.2164143`），`mapSource=Texture` 时生效（`0.1082326 → 0.4329289`，4×）；常量颜色也应用 `exposure0`。`RedshiftDomeLight.normalize` true/false 在常量与 HDRI 亮度上差异 ≤0.002%。

真实尺寸验证（矩形灯 6.25–400 cm²、长宽比 1:1/4:1/1:4，`data/real_size_validation.json`）确认 V-Ray `units=0` 的亮度同样按面积缩放，`V-Ray/Arnold` 比值与 `4.006909711 × area_cm2` 最大误差 0.150%（面积指数 1.00009）；`VRayLightRectShape` 的 `uSize/vSize` 保持 1，面积由 transform `scaleX × scaleY`（cm²）给出。在 lookDev 场景 `50×50 cm` 灯测试（`area_cm2=2500`）中 V-Ray 与 Arnold/Redshift 亮度离散度 0.200%。
