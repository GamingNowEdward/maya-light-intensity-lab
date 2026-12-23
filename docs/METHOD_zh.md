# 实验方法与拟合口径

[English](METHOD.md)

## 1. 问题与假设

目标：在 Maya 中让同一盏面光在 V-Ray、Redshift、Arnold 下产生相同的场景线性亮度，求三渲染器灯光强度参数之间的映射。

待验证假设：

1. **线性**：固定几何与材质，接收面线性亮度 `Y` 与灯的有效强度成正比。
2. **两参数端合成一个自由度**：
   - Arnold：`J_A = intensity_A × 2^exposure_A`
   - Redshift：`J_R = intensity_R × 2^exposure_R`
   - V-Ray：`J_V = intensity_V`（Maya 属性 `intensityMult`）
   Arnold/Redshift 的 `intensity` 与 `exposure` 只通过乘积 `intensity × 2^exposure` 影响亮度；V-Ray 只有 `intensity`。
3. **Redshift 的 `normalize` 开关决定亮度标尺**：新建 `RedshiftPhysicalLight` 的 `normalize=False` 是实际默认模式，也是**主标定/验证**使用的模式；显式 `normalize=True` 作为**次要对照**单独标定。主结论的跨渲染器关系（含面积项）为：
   `S = J_A = arnold_per_redshift × area_cm2 × J_R = arnold_per_vray × area_cm2 × J_V`（`Redshift normalize=False`，`area_cm2=1` 即 1×1 参考灯）；
   `normalize=True` 时有另一组常数 `S = arnold_per_redshift_normalized × J_R`（面积无关）。
4. **灯尺寸/面积语义**：V-Ray `units=0` 和 Redshift 默认 `normalize=False` 都更接近固定辐亮度（亮度随灯面积缩放）；Arnold 默认 `normalize=True` 近似保持总功率（亮度近似不随面积变）；Redshift `normalize=True` 也近似不随面积变。面积公式 `area_cm2` 先由 0.5×/1×/2× 探针推断，再通过真实尺寸 24 帧实验（面积 6.25–400 cm²、长宽比 1:1/4:1/1:4）与 lookDev 场景 50×50 cm 灯派生测试直接验证。

## 2. 受控变量

- **固定**：接收面几何与材质反照率、相机位置/正交宽度/分辨率、面光位置/朝向/尺寸（参考 1×1）、灯色白色、色彩空间（ACEScg）、输出格式（32-bit float 线性 EXR）、仅直接光、采样与降噪/钳制/色调映射设置、关键帧之外的场景内容。
- **变化**：只变灯光的 `intensity`/`exposure`（Arnold、Redshift）、`intensityMult`（V-Ray），以及尺寸探针中的面光统一缩放 `light_scale`。
- **不用于标定拟合**：给定 `lookDev_v01_1_ARN.mb` / `lookDev_v01_1_VRAY.mb` 原场景（带贴图颜色、dome light、不同面积/角色，且两边灯光数值不是等亮度配对）；`lookDev_v01_1_ARN.mb` 仅在去除贴图/dome、统一纯漫反射灰材质后的派生副本中用于最终真实场景验证（见 §5.1）。
- **Redshift 逐帧进程**：本机实测 Redshift 2027.1.0 连续批渲染 11 帧到第 9 帧时发生 OptiX RT reset、后续帧灯光状态异常；因此 Redshift 每个 case 单独启动一次 `Render.exe -s k -e k`，避免帧间状态污染。Arnold/V-Ray 使用单进程动画批渲染。
- **Redshift 输出上限**：实测 Redshift 在高亮度下会在约 `21.1` 处截断（fp16/内部上限；单帧 `I=400,E=2,normalize=False` 预测亮度 23.12，实测平均 20.17、最大像素 21.11）。因此主标定 Redshift 网格上限选在 `J_R=640`（最大像素 14.42），保证所有数据在线性非饱和区间。

## 3. 测量口径

- 对每一帧原始线性 EXR（经 `oiiotool` 转 PFM），计算全画面平均场景线性亮度：
  `Y = mean_pixels(0.2126 R + 0.7152 G + 0.0722 B)`。
- 同时记录全画面 `mean_r/g/b`、中心三分之一 `mean_luma`、`min/max` 像素值、5×5 分区亮度均值及分区相对标准差；白灯灰面下 RGB 三通道实测相等。
- 所有统计用 float64 累加；不接受 NaN/Inf 像素、不接受非正平均亮度。

## 4. 标定（calibration）拟合

主标定集（`data/calibration_cases.json`，`light_scale=1.0`，Redshift 保持新建默认 `normalize=False`）：

| 渲染器 | 参数网格 | 有效强度范围 | 帧数 |
|---|---|---|---:|
| Arnold | `intensity ∈ {32, 128, 512}` × `exposure ∈ {-2, 0, +2}` | `J_A = 8 … 2048`（8 个 2 倍档） | 9 |
| Redshift（`normalize=False`） | `intensity ∈ {10, 40, 160}` × `exposure ∈ {-2, 0, +2}` | `J_R = 2.5 … 640`（8 个 2 倍档，避开 ~21.1 饱和） | 9 |
| V-Ray | `intensityMult ∈ {2.5, 5, 10, 20, 40, 80, 160, 320}` | `J_V = 2.5 … 320` | 8 |

### 4.1 真实尺寸验证（real_size，24 帧）

在 `real_cm` 场景（10×10 cm 纯漫反射卡片、正交相机宽度 10 cm、灯位于 `(-16, 12, 28)`，距离约 34.4 cm）中渲染 8 个矩形形状 × 3 渲染器：

- 形状：`2.5×2.5`, `5×5`, `10×10`, `20×20`, `10×2.5`, `2.5×10`, `20×5`, `5×20` cm；面积 `6.25 … 400 cm²`，长宽比 `1:1 / 4:1 / 1:4`。
- 固定原生参数（使 5×5 cm 面积 25 cm² 处理论亮度一致）：Arnold `intensity=1, exposure=7.6439911896`（`J_A=200.0187`）；Redshift 默认 `intensity=1, exposure=1`（`J_R=2`）；V-Ray `intensityMult=1.9967379377`。
- 对每个形状比较单位有效强度亮度 `f_r = Y_r / J_r` 的跨渲染器比值与面积模型预测：`f_R/f_A = k_AR × area_cm2`、`f_V/f_A = k_AV × area_cm2`、`f_R/f_V = k_RV`；并对 `ln(f_R/f_A)`、`ln(f_V/f_A)` 关于 `ln(area_cm2)` 做线性拟合，期望面积指数 1.0。
- 结果：面积指数 `0.99993`（R/A）与 `1.00009`（V/A）；跨渲染器比值相对模型最大误差 `0.018%`（R/A）、`0.150%`（V/A）、`0.247%`（R/V）；5×5 cm 三渲染器实测亮度相对均值偏差 `+0.028% / +0.029% / -0.057%`（离散度 `0.0857%`）。详见 `data/real_size_validation.json`。

### 4.2 次要变体（Redshift `normalize=True`，9 个网格帧）

次要对照标定（`--redshift-normalized-run <redshift-normalized-run-dir>`，`data/redshift_normalized_cases.json`）：Redshift 显式 `normalize=True`，使用与主标定相同的网格 `intensity {10,40,160} × exposure {-2,0,+2}`，`J_R = 2.5 … 640`（最大亮度 2.31，远低于饱和上限；9 帧 + 2 尺寸探针）。

分析（`light_lab/analysis.py`）：

1. **自由幂律检验**（逐渲染器 OLS，对数域）：
   - Arnold / Redshift：`ln Y = c0 + a ln(intensity) + b × exposure`，期望 `a = 1`、`b = ln 2 ≈ 0.693147`（曝光底数 `exp(b) ≈ 2`）。
   - V-Ray：`ln Y = c0 + a ln(intensity)`，期望 `a = 1`。
2. **过原点线性拟合**：`Y = g_r × J_r`，`g_r = Σ(J_r Y_r) / Σ(J_r²)`；报告最大/平均/RMS 相对残差。
3. **跨渲染器常数（主，Redshift normalize=False）**：
   - `arnold_per_redshift = g_R / g_A`（1 个 Redshift 有效强度单位 = 多少个 Arnold 有效强度单位）
   - `arnold_per_vray = g_V / g_A`
   - `redshift_per_vray = g_V / g_R`
   - 及反向常数；要求 `arnold_per_redshift × redshift_per_vray = arnold_per_vray`。
4. **次要变体常数（Redshift normalize=True）**：
   - `arnold_per_redshift_normalized = g_R_norm / g_A`
   - `redshift_normalized_per_vray = g_V / g_R_norm`
   - 及反向常数；闭合 `k_AR_norm × k_R_norm,V = k_AV`。

## 5. 验证（validation）

1. 从主标定常数与模型生成独立验证参数（`data/validation_cases.json`，`scripts/generate_validation_cases.py` 生成后固定，不随之后重拟合改变）。
2. 选取 4 个不在标定网格上的 Arnold 等效亮度 `S ∈ {12, 48, 192, 768}`（等比 4 倍，位于标定范围内、亮度 0.043 … 2.77）。
3. 每个 `S` 渲染 5 帧：
   - Arnold：标准拆分（`intensity=1, exposure=log2(S)`）与固定 `intensity=4` 的替代拆分；
   - Redshift（默认 `normalize=False`）：标准拆分（`intensity=1, exposure=log2(S / 4.000374…)`）与固定 `intensity=4` 的替代拆分；
   - V-Ray：`intensityMult = S / 4.006909…`。
4. 验证指标：每个 case 实测 `Y_meas` 与模型预测 `Y_pred = g_A × S` 的相对误差百分比；同一 `S` 组内跨渲染器/跨拆分的亮度离散度 `(max−min)/mean`。所有验证帧不参与常数拟合。
5. 离线测试：`python -m unittest discover -s tests` 覆盖 PFM 统计、拟合与闭合、六方向往返、两参数拆分模式、主/次要常数、面积感知换算、真实尺寸验证数据阈值及由 `measurements.csv` 重算常数。

### 5.1 lookDev 场景派生测试（3 帧）

`scripts/run_lookdev_test.py` 只读打开 `--source-scene` 指定的 `lookDev_v01_1_ARN.mb`，在 `<lookdev-run-dir>/` 生成三个派生 `.mb` 并各渲染 1 帧（`500×400`，原始线性 EXR，仅直接光）：

- 断开 3 盏面光颜色贴图、设白色 `(1,1,1)`；删除 dome 灯、dome HDR 与灯光贴图节点；3 个 mesh 统一替换为纯漫反射灰材质（albedo 0.5，各渲染器原生 shader）。
- 保留原三盏面光 `lgt_fill / lgt_key / lgt_rim` 的实际 transform（`50×50 cm`，`area_cm2=2500`，世界位置/旋转/缩放不变）。
- Arnold 源参数：保持 `intensity=1, normalize=True`，曝光各降 2 档（`14.0 / 15.5 / 19.0`）避开 Redshift 约 21.1 饱和上限；Redshift 默认与 V-Ray 目标灯用面积感知模型逐灯换算并创建原生灯（记录请求值/回读）。
- 指标：全画面线性亮度 `Y` 与 5×5 分区均值跨渲染器离散度。结果：Arnold / Redshift 默认 / V-Ray 的 mean luma 分别为 `0.1673823 / 0.1674318 / 0.1670977`，离散度 `0.200%`；5×5 分区最大相对离散度 `0.432%`（平均 `0.246%`）。

## 6. 灯尺寸探针

主标定 run 中额外渲染 6 帧（每渲染器 2 帧，`role=size_probe`）：固定中间亮度参数（Arnold `I=128,E=0`、Redshift 默认 `I=100,E=0`、V-Ray `I=30`），把灯变换统一缩放 `light_scale ∈ {0.5, 2.0}`（面积变化 0.25× 与 4×）。定义：

- `ratio(scale) = Y_meas(scale) / (g_r × J_r)`，即相对 1×1 参考尺寸标定预测的亮度比；
- 等效面积指数 `p = ln(ratio(s2)/ratio(s1)) / ln(s2/s1)`（`p=0` 亮度不随面积变，`p≈2` 与面积近似成正比）。

次要对照 run 对 Redshift `normalize=True` 做同样 2 帧尺寸探针。此探针用于界定单参数常数在“不同灯尺寸”下的适用范围，不参与主常数拟合。

## 7. 容差与边界

- 主拟合与验证不依赖人为放宽阈值：报告直接给出未舍入的残差、相对误差和离散度；离线测试只检查数学与数据一致性。
- 常数适用条件：同款面光节点、Arnold `normalize=True`、Redshift `normalize=False, unitsType=0`（主）/ `normalize=True`（次要变体）、V-Ray `units=0` 矩形灯、纯漫反射中性接收面、仅直接光、原始线性输出，且 Redshift 输出处于非饱和区（亮度 < ~21.1）。1×1 参考常数即 `area_cm2=1`；矩形灯面积项 `area_cm2 = width_cm × height_cm` 已由 6.25–400 cm²（8 形状）与 lookDev 三盏 50×50 cm 灯（`area_cm2=2500`）验证。面积远大于 400 cm² 的受控单灯扫描、非矩形形状、极端距离/视角未系统覆盖。
- 超出此范围的解释见 `docs/FINDINGS_zh.md` 的“限制与未覆盖”。实景场景的补充验证属于后续研究，方法控制见 §8，结果与边界见 [FINDINGS_zh.md](FINDINGS_zh.md) §9；它不修改 §1–§7 的标定口径与常数。

## 8. 实景场景验证方法（`light_conversion_reference.ma` 副本，后续研究）

本节记录同步自外部 `lightConvert` 项目的渲染验证研究（原始记录日期 2026-12-22）的实景 QA 方法控制；不参与本仓主标定/验证拟合，也不修改 §1–§7 的常数、数据或代码。完整表格、图表与原始记录索引见 [实景验证说明（中文）](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)，精炼数据见 [`data/real_scene_validation.json`](../data/real_scene_validation.json)，结论与边界见 [FINDINGS_zh.md](FINDINGS_zh.md) §9。

### 8.1 场景、转换核对与材质控制

- 场景与版本：Maya 2024（隔离进程、`executeScriptNodes=False`）；Arnold 7.4.5.2 / MtoA 5.5.6.2，Redshift 2027.1.0（`redshift-core 2026.12`，GPU RTX 5080），V-Ray for Maya 7.40.02（core 7.40.01，CPU 24 线程）。只读打开 `light_conversion_reference.ma` 并在副本上工作（原文件 SHA-256 未变；第 1 帧、`CAM_render` 50 mm、`filmFit=1`、960×540 与 320×180 初筛、16:9）；三套重叠几何组每次只显示一套，无贴图/环境灯/HDRI。
- 真实转换核对：使用真实 `LightConverter` 转换三盏 Arnold 面光 Key/Fill/Rim（面积 12.96 / 17.64 / 3.24 cm²；Arnold `normalize=True`、Redshift 显式 `normalize=True` 变体、V-Ray `units=0` 含面积项），核对 3/3 converted、0 `WARN`/`ERROR`、命名/父子关系、`:defaultLightSet`、`lightList1` 与 Hypershade 注册、关键参数与矩阵回读；原灯与材质分配未被改动。按本仓面积模型 `S = J × k × A^p`、`J_target = S / (k_target × A_target^p_target)` 核对目标参数：Arnold `normalize=true`（k=1, p=0）、Redshift `unitsType=0, normalize=true`（k=1.000093578058513, p=0）、V-Ray `units=0`（k=4.0069097111599605, p=1）；Redshift Exposure 约低 0.000135 EV（约 −0.0094% 强度），V-Ray 回读误差 <3×10⁻⁸（记录为标定输入差异，不是新标定）。
- 材质分层：主对照为 Maya `lambert1`（`color=(0.5,0.5,0.5)`、`diffuse=1.0`，无反射/高光，三引擎直接渲染未经 `materialConvert`）；`qa_rs` 原 PBR 为参数对应的 `aiOpenPBRSurface`/`RedshiftOpenPBRMaterial`；`qa_vray` 原材质经 `materialConvert` 转为 `VRayMtl`（不与 Arnold/Redshift 作等值比较）；`qa_vray_precision` 另换纯漫反射 `VRayMtl`（`color=0.5`、`diffuseColorAmount=1.0`、`reflectionColor=0`、关闭反射/折射追踪）排除材质因素。Lambert 结论不外推到 PBR。

### 8.2 数据、指标口径与分母

- 数据：`qa_rs`（原 PBR/Lambert 各 2 张 960×540）、`qa_vray`（原材质/Lambert 各 1 张，16-bit half）、`qa_gi`（18 张 A–F 主渲染，32-bit float）、`qa_vray_precision`（GI 关控制 90 张新 EXR）、`qa_vray_geometry`（62 张 256×256 几何实验）。全部显式线性、无降噪/色调映射/imager/HDR 后处理、不套显示变换；画面统计取自未裁剪线性 EXR，图片仅作目视。
- 全图/区域/逐像素指标：对原始线性 RGB 套 Rec.709 权重 `Y = 0.2126 R + 0.7152 G + 0.0722 B` 后取全图 518,400 像素平均或区域平均；场景工作空间为 ACEScg，该 `Y` 只是可复现比较代理，**不是 ACEScg 物理亮度/色度学亮度**。相对差 `Δ=(B−A)/A×100%`，跨引擎匹配比较以 Arnold 同条件 `mean Y` 为分母；引擎内 GI 增益 `E−D` 用 D、`F−E` 用 E、`F−D` 用 D；V-Ray 逐像素 `r = D−(A+B+C)`，`vs sum%` 以 A+B+C 为分母、`vs D%` 以 D 为分母；与 Arnold 的差以 Arnold D 为分母。不同条件或不同分母的百分比不直接相减分配原因。
- 统计层次：全图 `mean Y`；逐像素残差（有符号均值、平均绝对、RMSE、最大绝对、`|r|>10⁻⁴` 像素数/占比）；区域掩膜（由 Arnold 纯直接光 A/B/C/D 独立固定，套用到全部 18 张主渲染）；暗区掩膜（Arnold D 最低 20%/10%，门槛 `Y≤0.114455` / `Y≤0.094005`）；直接光亮度五分位 Q1–Q5；5×5 区域网格；通道一致性（R/G/B 相对差）与通道极差。掩膜与分母先固定，不由被比较引擎的渲染决定。

### 8.3 GI 反弹、可加性与遮挡几何控制

- `qa_gi` A–F：A/B/C 为仅 Key/Fill/Rim、GI 关；D 三灯、GI 关；E 三灯、1 次漫反射反弹；F 三灯、4 次反弹。引擎设置：Arnold `GIDiffuseDepth=0/1/4`（`AASamples=6`、`lightSamples=8`、`GIDiffuseSamples=4`）；Redshift 关 GI `GIEnabled=False`（`numGIBounces` 最小值为 1），E/F `GIEnabled=True, numGIBounces=1/4`、BF/BF（128–512 自适应、BF 1024 rays）；V-Ray 关 GI `giOn=False`，E/F `giOn=True, primaryEngine=secondaryEngine=2`（BF/BF）、`dmc_depth=1/4`（CPU `fixedSubdivs=10`）。160×90 的 bounce 语义探针单独核对 0/1/2/4 次反弹；V-Ray 默认 BF + Light Cache、`dmc_depth=3` 只作为平台近似另行记录，不与 4 次 BF 等同；GI 条件与结果分开报告，不跨条件/分母相减。
- **可加性测试须保持遮挡几何**：GI 关下 Arnold/Redshift 专用灯可直接比较单灯 A/B/C 与其和 `A+B+C` 及三灯 D；V-Ray 单灯场景中只保留一盏可见灯矩形，其它灯矩形被隐藏已改变遮挡条件，`D−(A+B+C)` 不是同条件测试。诊断只在场景副本内进行：关闭全部阴影（`globopt_light_doShadows=False` 或三灯 `shadows=False`）或临时设置 `Rim.invisible=True` / 全部灯 `invisible=True`，并与同组单灯 A/B/C 对照；检查灯是否仍发光（图像差异、像素数）并记录副作用。
- 控制与排除（`qa_vray_precision`，GI 关、`GI rays: 0`）：`cutoffThreshold=0`/`0.1`、`fixedSubdivs` 10/14/16（320 下 14）、原生纯漫反射 `VRayMtl`、概率灯光/一致光照元素开关、默认/隐藏灯、GI 插值、`shadowBias=0`、输出 clamp、`useMIS`/`occludeLights`/`primaryVisibility`/`castsShadows`/`receiveShadows`/`ignoreSelfShadowing` 等；隔离进程用 V-Ray core 内部环境变量 `VRAY_DIRECT_EVAL_LIGHT_TREE=0` 排除 light tree（不是 Maya 属性，`vraySettings` 无对应开关，仅诊断，不用于产品代码）。320×180 初筛与 960×540 复核分开报告；`invisible=True` 会隐藏相机可见灯矩形（只作诊断控制，不是产品方案，也不据此改标定）；`primaryVisibility=False` 不消除遮挡。精度调查仅覆盖 GI 关直接光，V-Ray GI 开（E/F）仍为默认灯几何下的观察值，未用无遮挡设置复测，因此不套用遮挡修正或拆分直接/间接原因。

### 8.4 单灯几何单变量实验（`qa_vray_geometry`）

- 独立合成场景：40×40 cm 平面（`lambert1` 语义 `color=0.5, diffuse=1.0`）、正交相机（主实验 0.5 cm 视场，遮挡/宽视场对照 3 cm）、256×256、第 1 帧、32-bit float 线性 EXR、GI 关、无降噪/色调映射；另有原生纯漫反射材质对（Arnold `aiStandardSurface` / V-Ray `VRayMtl`）与高采样对照。
- 配对控制：每个条件同时调整 Arnold 源灯并调用真实 `LightConverter` 生成 V-Ray 目标灯，`intensityMult` 与公式相对误差 ≤2.70×10⁻⁸；V-Ray 目标统一设 `invisible=True`，仅用于避免大尺寸灯（6×6/8×8 cm）进入相机画面时默认 `invisible=False` 产生全黑边界（64×64 探针恢复非零，均值 0.0346396 对 Arnold 0.03462；基准覆写前后同为 +0.2871%），不改变强度、颜色、几何或矩阵；该处理只用于本合成对照。
- 单变量轴：距离（2×2 cm 灯、0°，4/6/8/12/16 cm，5 点）、灯尺寸/面积（8 cm、0°，边长 0.5/1/2/4/8 cm，面积 0.25→64 cm²，5 点）、入射角（8 cm、2×2 cm 灯固定、旋转接收面，0/15/30/45/60/75°，6 点）、色彩（暖 Key / 冷 Rim）、简单遮挡/曲面（平面 vs 接触 0.5 cm 半径 Lambert 球）、原生材质对照、高采样对照（Arnold AA6/light8→AA8/light16、V-Ray `fixedSubdivs` 10→14）与平面三灯叠加（合并减单灯之和）；每轴同时记录 log–log 斜率/角响应、通道极差与 RMSE 等。各轴仅 5–6 个单变量点，不是连续曲线或二维交互网格；角度轴固定灯方向仅旋转接收面；不覆盖真实复杂几何逐像素法线/遮挡、高光/反射/折射/SSS/贴图材质、Dome/非矩形灯、环境光、景深/运动模糊/多帧、多随机种子或更高采样极限；只给出方向与量级，不支持逐灯唯一归因或像素级/0.1% 级等价。

### 8.5 证据与范围

实景验证的完整数值、全图/区域/像素指标、GI 0/1/4 与遮挡/几何对照结果及未测项见 [FINDINGS_zh.md](FINDINGS_zh.md) §9 与 [实景验证说明（中文）](real-scene-validation/README_zh.md) / [English](real-scene-validation/README.md)；精炼数据见 [`data/real_scene_validation.json`](../data/real_scene_validation.json)。该研究只限定实景多灯/GI 下的精度边界，不修改本仓标定常数与代码。

### 8.6 Dome、面光模式与几何补充实验方法（2026-12-23）

- **Dome**：256×256 lab 灰卡（albedo 0.5、正交、GI 关、直接光）；白色/彩色常量与指定 8k HDRI 分开构建场景；每个渲染器的 Maya `file` 节点统一 `Linear Rec.709 (sRGB)`、`colorManagementEnabled=true`、OCIO `ACEScg`，HDRI Dome Transform 按 `yaw_degrees` 基准对齐。Arnold/Redshift 用 4 帧 `intensity×exposure` 网格并分别测试 `normalize` true/false；V-Ray 用 4 个 `intensityMult`。过原点与自由幂律拟合按渲染器/模式/材质分组；HDRI 的 Redshift Shader 模式另以静态 `exposure0=±1` 探针确认曝光是否生效。方向用 256×256 背景透视相机（焦距 8mm）在世界 yaw 0°/30° 与 V-Ray 参考逐像素比较（Pearson 相关、平均/最大绝对通道差、L1 相对差、同引擎旋转前后相关）。
- **Area**：lab 1×1 参考网格（Arnold `normalize=false` 9+2 帧；V-Ray units 1..4 各 4+2 帧）拟合 `g`/线性；
  real_cm 8 形状（16 帧 Arnold/每 V-Ray mode 8 帧）与 `--real-baseline-run <real-size-run-dir>` 的 Arnold 基线比较得到面积指数和最大误差。几何：40×40 cm 灰卡、3 cm 正交视图、256×256，按模型调节原生参数保持 `S_ref=48`，每 mode 8 帧（参考 2×2 cm、8 cm、0°；距离 4/16 cm；面积 side 1/4 cm；入射 30/60/75°）。结果与完整边界见 [Dome、面光模式与几何标定](dome-area-calibration/README_zh.md)。
