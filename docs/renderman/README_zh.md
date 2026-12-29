# RenderMan 支持：Maya 2027 标定、尺寸对齐、几何、Dome 与实景验证

[English](README.md) · 2026-12-24 · 范围：本仓库内独立的 **RenderMan for Maya 28.0 / Maya 2027** 实测。共享 `data/` 文件中历史 Arnold、Redshift 与 V-Ray 的字段、数值、系数与语义冻结且未重渲；RenderMan 结果以渲染器命名空间追加。尺寸对齐首轮后续复用了已有 40 次隔离研究渲染（24 帧合成 `real_cm` + 16 帧实景）离线分析；随后补测闭环新增 36 次隔离 Maya 2027 / RenderMan 28 RIS 渲染（未重复原 40 次）：8 帧真实尺寸 formal 归一化常量曝光、8 帧真实尺寸尺寸对齐 default 非归一化多面积、16 帧修正后几何扫描（8 归一化 + 8 default）、4 帧实景 formal A–D。所有新运行顺序执行，启动前回读 `thread_limit=20`，每帧日志核实 `20 render threads`。

## 1. 环境、许可、线性输出与 CPU 限制

- **渲染器栈：** Maya 2027（API `20270300`）、Maya 2027 `mayapy` + 无头 `Render.exe`、RenderMan for Maya 28.0（构建 `28.0 @ 2437931`）、RenderMan Pro Server 28.0。插件仅在忽略运行目录下的隔离 `MAYA_APP_DIR` profile 中加载。测量期间已安装 RenderMan 许可报告有效，所有渲染日志均无水印、授权失败或许可检出失败命中。
- **渲染器描述文件定位：** 无头 `Render.exe -r renderman` 需要 `MAYA_RENDER_DESC_PATH` 包含 RenderMan 渲染器描述 XML。`light_lab.renderman_support.renderer_process_environment` 从 `RMANTREE`（或标准 Pixar 安装根目录）解析 `RenderManForMaya-* / etc` 同级目录，且仅添加到隔离渲染进程环境。
- **线性 EXR：** 每个实测帧均为 32 位浮点、无色调映射、线性 OpenEXR（`d_openexr` 驱动：`exrpixeltype=float`、`storage=scanline`、`compression=zips`、`asrgba=true`），元数据 `oiio:ColorSpace: Linear`。渲染使用 RIS CPU（`renderVariant=ris`、`PxrPathTracer`、`maxIndirectBounces=0`，固定 `hider_minSamples=hider_maxSamples=64`、`ri_pixelVariance=0`、`numLightSamples=2`），接收面为纯漫反射 `PxrDiffuse`（`diffuseColor=0.5`），工作色空间 ACEScg；不做色调映射、降噪或 clamp。
- **每个进程一个精确输出文件：** RenderMan for Maya 按 `-im` 的精确图像路径写出（不自动追加帧后缀），按每帧一个 `Render.exe` 进程调度（`exact_image_file=true`、`render_one_frame_per_process=true`）。每帧完成并校验后才开始下一帧。
- **20 线程 CPU 限制：** 适配器在隔离场景中设置渲染前钩子（`defaultRenderGlobals.preRenderMel`/`preMel`），包装 `rfm2.render.rman_cmd` 并在该 Render.exe 进程的 render 命令后追加 `-numThreads 20`。每个构建报告记录预检回读（`thread_limit=20` 与渲染前钩子回读）；每条渲染日志均检查 `Rendering with RIS ... 20 render threads`；运行中的日志监控器若发现观测线程数超过 20 会终止进程树，缺少证据则运行失败。全部 40 条复用研究日志与 36 条补测日志均观测到 `20 render threads`；每次补测均有 `thread_limit=20` 预检回读、钩子回读、XY×2/Z=1 scale 回读及曝光请求/回读核对，汇总于 `data/provenance.json#renderers.renderman.supplementary_renders`（各实验另有 `supplementary_audit`；历史 40 次审计保留在 `offline_audit`）。
- **正交相机光圈对齐：** RenderMan for Maya 根据 Maya 胶片光圈推导正交 screen window。适配器将可渲染的**正交**相机胶片光圈设为 `2.0 × 2.0`，使 screen window 等于 `orthographicWidth` 且保持宽高比；不改动透视相机。

## 2. 尺寸约定与修正换算映射

### 2.1 实测物理尺寸约定

在相同的 Maya transform scale 数值（位置、旋转、缩放）下，历史 Arnold `aiAreaLight` 的物理发光矩形**边长是 transform scale 的 2 倍**，而 RenderMan `PxrRectLight` 的物理发光矩形**边长是 transform scale 的 1 倍**（面积比 4）。两种节点类型都不暴露 width/height 属性；发光矩形由 transform 与各插件的单位四边形约定决定。只有配对约定“Arnold 物理边长 = 2 × scale”和“RenderMan 物理边长 = 1 × scale”才能同时复现两引擎的实验室探针、全部 8 个 `real_cm` 形状、全部 8 个几何扫描条件与实景 A–D 渲染。

历史 1×1 cm 实验室因子 `k = 1.0358568736784475`（实测 `g_R/g_A`）把物理尺寸错配与真实归一化单位差混在了一起：

- `C_R = g_R / K_avg(RenderMan 1×1 physical) = 0.1591549409745`
- `C_A = g_A / K_avg(Arnold 2×2 physical) = 0.1591435258186`
- `C_R/C_A = 1.0000717286853`（0.0072%）— 真实归一化常数差
- 历史 `k = (C_R/C_A) × K_avg(1×1)/K_avg(2×2) = 1.0000717 × 1.035783 = 1.0358569`；分解残差 `0.0%`

因此旧曝光偏移 `−log2(k) ≈ −0.0508 EV`（线性 `1/k ≈ 0.9654`，约 `−3.462%` 亮度）是几何假象；物理尺寸对齐后不得再施加。归一化尺寸对齐换算为：

- `PxrRectLight` transform scale：`xy = 2 × source aiAreaLight scale`，`z` 不变；
- `areaNormalize = True`；
- `target intensity = 1`，`target exposure = source exposure − log2(C_R/C_A)`（源强度为 1 时偏移 `−0.0001035 EV`），等价于 `J_R = J_A / 1.0000717`。

### 2.2 参考面积与物理面积（避免重复补偿）

- **参考面积 `area_cm2`** 是源/Arnold transform scale 约定下的名义矩形面积（`width_cm × height_cm`，相对 1×1 cm 参考灯；默认 `1.0`）。对转换后的 RenderMan 灯，它等于源灯面积。
- **物理面积 `physical_area_cm2`** 是经过尺寸映射后 `PxrRectLight` 实际发光矩形面积：`reference_area_cm2 × 4`（`scale_multiplier.x × scale_multiplier.y = 2 × 2`）。5×5 cm 参考灯对应物理面积 100 cm²（10×10 cm `PxrRectLight`）。
- CLI 接受 `--area-cm2`（旧别名）或 `--reference-area-cm2` 表示参考面积，接受 `--physical-area-cm2` 表示实际发光面积。两种形式互斥；提供 `physical_area_cm2` 时只除以 4 一次转回参考约定，绝不再乘一次 ×4 尺寸因子。同时提供两者会报错以防止重复补偿。`--physical-area-cm2 100` 与 `--reference-area-cm2 25` 得到相同换算结果。

### 2.3 模式、标定与状态（实测 vs 推导）

`PxrRectLight` 暴露 `intensity`、`exposure`（底数 2）、`areaNormalize`（新建节点默认 `False`）、`lightColor`、`diffuse`、`specular`。实验室 1×1 cm 标定（白灯、4×4 cm 漫反射卡片、256×256、仅直接光）在两模式下均测得 `g_renderman = 0.003741831806222641`（单位面积时两模式相同）：

| 模式 / token | `areaNormalize` | 面积行为 | `arnold_per_effective`（除注明外为参考面积语义） | 测量状态 |
|---|---|---|---|---|
| `normalized` / `renderman_normalized` | `True` | `p = 0`（面积归一化） | `1.0000717286853`（尺寸对齐归一化常数 `C_R/C_A`） | **实测 + 验证**：受控源曝光、真实尺寸 8 形状 formal 常量曝光、几何扫描 8 条件与实景 A–D 实测验证（`measurement_status=measured_validated`、`directly_validated=true`） |
| `default` / `renderman` | `False`（新建默认） | `p = 1`（亮度随物理面积缩放） | 每个 1 cm² 参考面积 `4.0002869147412 = 4 × C_R/C_A` | **补测后实测 + 验证**：8 个真实尺寸面积（参考 `6.25–400 cm²`、物理 `25–1600 cm²`）与 8 个几何扫描条件在 `areaNormalize=False` 下实测（`measurement_status=measured_validated`、`directly_validated=true`；原 `derived_unverified` 保留于 `previous_status`） |

- 归一化常数**没有**直接套用到 default 模式：default 标度包含实测参考面积到物理面积因子 4，并在多面积与几何条件下独立实测验证。两模式现均在 `data/mapping.json#renderers.renderman.scales`、registry `calibration_status`、`data/area_modes.json#renderers.renderman` 与 `python -m light_lab renderers --json` 中报告 `measurement_status=measured_validated`、`directly_validated=true`；原 `derived_unverified` 状态作为 `previous_status` 保留对照。
- 两模式过原点标定最大相对误差均为 `1.6976e-7`；自由幂律强度指数 `0.999999980`，曝光系数 `0.693147167`（隐含底数 `1.999999974`，最大相对残差 `8.57e-8`）。
- 0.5×/2× transform scale 尺寸探针：归一化预测相对单位期望 `K_avg` 比值为 `1.009050` / `0.965453`（实测 `1.009050` / `0.965453`）；default 含面积预测（`scale² × avg ratio`）为 `0.252262` / `3.861813`（实测 `0.252262` / `3.861814`）；历史 Arnold（物理 2×scale）预测 `1.035783` / `0.879495`，实测 `1.035759` / `0.879587`（残差 `−0.0023%` / `+0.0104%`）。
- 历史 12 帧同 1×1 transform scale 实验室验证（`case_count=12`，相对 `g_arnold × target` 最大绝对误差 `1.0569e-5%`）保留于 `data/validation.json#renderers.renderman`，带 `scope_status=historical_same_transform_scale_1x1_lab_validation`；它验证历史参考尺度下的原生强度/曝光线性，不是尺寸对齐换算的证明。
- `data/calibration_fit.json#per_renderer.renderman` 包含完整实验室原始记录、拟合、探针、数值 kernel 推导、`size_alignment`、合并映射标度及历史 `historical_published_summary`。

CLI 示例（离线，不渲染）：

```powershell
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman_normalized
# 实测/验证归一化模式：exposure ≈ -0.00010348，与面积无关，需配合 xy scale ×2 映射
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman --reference-area-cm2 25
# 实测/验证 default 模式：参考面积 25 cm² -> 物理面积 100 cm²，exposure ≈ -6.6439597
python -m light_lab convert --from arnold --intensity 1 --exposure 0 --to renderman --physical-area-cm2 100
# 结果相同，不会再次乘 ×4
python -m light_lab renderers --json
```

## 3. 真实尺寸 `real_cm` 修正：修正前后实测对照

场景：10×10 cm 漫反射卡片，灯距约 34.4 cm，256×256，仅直接光，8 个矩形形状（参考边长 `2.5–20 cm`；参考面积 `6.25–400 cm²`，修正后物理面积 `25–1600 cm²`，长宽比 1:1/4:1/1:4）。所有行均将 RenderMan 平均亮度与冻结历史 Arnold（`data/real_size_validation.json` 顶层 legacy 字段）比较。四次受控运行复用 24 帧研究渲染：正式同尺度 legacy 基线、仅去掉曝光修正（`scale 1×`、源曝光）、仅修正尺寸（`scale 2×`、正式曝光）、联合（`scale 2×`、源曝光）。补测闭环新增 16 帧（不重复原 24 帧）：8 帧归一化 formal 常量曝光与 8 帧尺寸对齐 default `areaNormalize=False` 多面积，均为 xy scale ×2、z 不变，参考面积到物理面积 ×4 只应用一次。

| 形状 | 参考面积 cm² | 物理面积 cm² | 修正前 legacy normalized | 仅曝光（1×，源曝光） | 仅尺寸（2×，正式曝光） | 联合实测（2×，源曝光） | 补测前正式预测（推导） | 空间 Pearson（联合） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| sq2p5 | 6.25 | 25 | −2.9745% | +0.5046% | −3.4754% | −0.0143% | −0.0215% | 0.999870 |
| sq5 | 25 | 100 | −1.4853% | +2.0471% | −3.4766% | −0.0155% | −0.0227% | 0.999900 |
| sq10 | 100 | 400 | +4.2915% | +8.0310% | −3.4823% | −0.0215% | −0.0287% | 0.999868 |
| sq20 | 400 | 1600 | **+24.9863%** | +29.4680% | −3.4867% | **−0.0261%** | −0.0332% | 0.999688 |
| rect10×2p5 | 25 | 100 | +0.6742% | +4.2840% | −3.4755% | −0.0144% | −0.0216% | 0.999911 |
| rect2p5×10 | 25 | 100 | +0.6157% | +4.2234% | −3.4813% | −0.0204% | −0.0276% | 0.999843 |
| rect20×5 | 100 | 400 | +11.5858% | +15.5869% | −3.4831% | −0.0223% | −0.0295% | 0.999756 |
| rect5×20 | 100 | 400 | +11.4413% | +15.4372% | −3.4851% | −0.0244% | −0.0316% | 0.999792 |

补测直接 formal 曝光与 default 模式闭环（16 新帧；xy scale ×2、z=1 回读、`areaNormalize` true/false 回读核实）：

| 形状 | 归一化 formal 曝光实测 | default `areaNormalize=False` 多面积实测 | default 与 normalized 差 | 空间 Pearson（归一化） |
|---|---:|---:|---:|---:|
| sq2p5 | −0.02148% | −0.02148% | 0.0% | 0.999870 |
| sq5 | −0.02271% | −0.02271% | 0.0% | 0.999900 |
| sq10 | −0.02869% | −0.02869% | 0.0% | 0.999868 |
| sq20 | **−0.03324%** | **−0.03324%** | 0.0% | 0.999688 |
| rect10×2p5 | −0.02162% | −0.02162% | 0.0% | 0.999911 |
| rect2p5×10 | −0.02758% | −0.02758% | 0.0% | 0.999843 |
| rect20×5 | −0.02950% | −0.02950% | 0.0% | 0.999756 |
| rect5×20 | −0.03157% | −0.03157% | 0.0% | 0.999792 |

- 修正前：legacy 同尺度最大绝对误差 `24.9863%`（`sq20`）。修正后受控联合实测：最大绝对 meanY 误差 `0.0261%`（`sq20`），平均 `0.0199%`，空间 Pearson `0.999688–0.999911`，缩放平均绝对亮度残差 `0.028%–0.122%`。补测前正式预测（推导）最大 `0.0332%`；补测 formal 归一化与 default 直接渲染独立实测最大绝对 **`0.0332%`**（sq20 为 `0.033236%`，平均 `0.0270%`），空间 Pearson `0.999688–0.999911`，全部形状 default 与 normalized 平均亮度差 `0.0%`。
- 正式归一化与 default case 核实参考面积 `6.25–400 cm²` -> 物理面积 `25–1600 cm²`；全部 scale 回读 `z=1`、`xy=2×reference`，最大曝光回读误差 `1.91e-7`（归一化）/ `4.97e-8`（default）；`supplementary_audit` 标志全真（16 渲染、每次运行 8 条日志、观测 20 线程、预检通过）。
- 因子分解：所有形状曝光因子 `1.0358569`（去掉被吸收的 `k`），尺寸因子随形状 `0.772191–0.994837`；乘积闭合残差 ≤ `1.77e-9`。
- 数值 Lambert kernel 交叉核对（参考物理参数：legacy RM `w×h` vs Arnold `2w×2h`；修正 RM `2w×2h`）：legacy 数值预测残差 `−0.0215%` 至 `−0.0333%`，与全部 8 个形状的正式常数预测一致；同尺度运行的实验室/real_cm 绝对模型残差为 `−0.2196%` 至 `−0.2202%`（RM）与 `−0.1865%` 至 `−0.1985%`（Arnold），在交叉比值中大部分抵消。
- 数据：`data/real_size_validation.json#renderers.renderman`（`before_formal_normalized`、`controls`、`factors`、`corrected_formal_mapping_prediction`、`normalized_formal_exposure_measured`、`default_size_aligned_measured`、`numeric_geometry`、`offline_audit`、`supplementary_audit`、`historical_before_size_correction`、`cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`、`derived_size_aligned_cases`）。`areaNormalize` 模式内部缩放精确一致（legacy 节中 `default per-effective / normalized per-effective = physical area`，最大相对误差 `6.2e-6%`）。

## 4. 几何推导与适用范围边界

均匀辐射矩形 `L` 对 Lambert 接收点 `P` 的直接漫反射 kernel 为 `K(P) = ∫_A cosθ_L cosθ_R / r² dA`。24×32 Gauss–Legendre 积分与 32×48 相对差 `<1e-12`；平均 kernel `K_avg = K/A` 乘归一化常数得到 `Y/J`。实验室 `C_R/C_A` 由实测 `g_R`/`g_A` 与 kernel 推导（`0.023510623/0.022698415 = 1.035783` 几何比乘 `1.0000717` = 历史 `1.0358569`）。

对已有同尺度几何扫描（40×40 cm 卡片、3 cm 正交视野、仅直接光、8 个条件：参考 2×2 cm 位于 8 cm 0°、距离 4/16 cm、面积 1/16 cm²、入射角 0°/30°/60°/75°），实测 legacy 相对 Arnold 比值可由 `(C_R/C_A) × K_avg(RM side) / (K_avg(ARN 2×side) × k_legacy)` 预测，最大绝对残差 **`0.0073%`**（形状归一化残差最大 `0.0056%`）：

| 条件 | 实测 legacy 相对 Arnold 比值 | 数值 legacy 比值 | 数值残差 | 修正后归一化实测 | 修正后 default 实测 |
|---|---:|---:|---:|---:|---:|
| ref_side2_d8_a0 | 1.01947621 | 1.01949968 | −0.0023% | −0.00214% | −0.00213% |
| side2_d4_a0 | 1.13287719 | 1.13295967 | −0.0073% | −0.00665% | −0.00664% |
| side2_d16_a0 | 0.98013573 | 0.98010347 | +0.0033% | +0.00332% | +0.00333% |
| side1_d8_a0 | 0.97918710 | 0.97915906 | +0.0029% | +0.00287% | +0.00289% |
| side4_d8_a0 | 1.16998532 | 1.17006509 | −0.0068% | −0.00629% | −0.00629% |
| side2_d8_a30 | 1.02186654 | 1.02189254 | −0.0025% | −0.00242% | −0.00242% |
| side2_d8_a60 | 1.02734797 | 1.02738862 | −0.0040% | −0.00388% | −0.00387% |
| side2_d8_a75 | 1.02966763 | 1.02967547 | −0.0008% | −0.00067% | −0.00067% |

修正映射后（`RM physical side = 2×side`、`J_R = J_A/(C_R/C_A)`），归一化数值预测为 `1.0`；原推导表现在已由 16 帧新修正扫描实测确认（8 归一化 + 8 default，xy×2，z=1 回读，`areaNormalize` true/false）。相对冻结 Arnold 实测最大绝对误差：归一化 `0.00665%`、default `0.00664%`；平均 `0.00353%`；归一化与 default 最大差 `1.59e-5%`；实测减数值模型残差最大 `0.00064%`（两模式）。default 模式曝光按参考面积正确变化（`4 cm²` -> `1.584859`、`1 cm²` -> `3.584859`、`16 cm²` -> `−0.415141`），面积因子只应用一次。未重复原同尺度扫描；状态 `measured_validated_both_modes`。原同尺度轴变化（面积 `−3.951%..+14.763%`、距离 `−3.859%..+11.123%`、角度 `+0.234%..+1.000%`）仍完全由尺寸约定解释。数据：`data/area_geometry.json#renderers.renderman`（`modes`、`size_correction`、`size_aligned_correction_sweep`、`summary`、`cases.default/normalized/size_aligned_normalized_formal/size_aligned_default`）。

## 5. 实景 A–D 修正：修正前后实测对照

`light_conversion_reference.ma` 的只读派生副本（外部源场景 SHA-256 `b880ddf464b845c6eab966526099de3025dc7f999a24c1a0718324630f337c6a`，运行前后不变），仅保留 `|GEO|lambert`（6 个 mesh），中性 `lambert1`（`color=0.5`、`diffuse=1.0`、incandescence/ambient 为 0），`|CAMERAS|CAM_renderShape`，960×540 第 1 帧，仅直接光（GI 关），三盏 Key/Fill/Rim 灯（参考面积 12.96/17.64/3.24 cm²；修正后 RenderMan 物理面积 51.84/70.56/12.96 cm²；源曝光 7.8/5.35/8.5；颜色不变）。修正前：同尺度 legacy 换算 `k=1.0358569`。修正后受控：xy scale ×2 + 源曝光，`areaNormalize=True`；补测前正式常数预测在联合均值上除以 `C_R/C_A`（推导）。补测闭环用 `scripts/run_renderman_real_scene.py`/`scripts/renderman_real_scene_build.py` 新增 4 帧实际 formal 渲染：xy×2、z=1 不变、`areaNormalize=True`、曝光 = 源曝光 − log2(C_R/C_A)。

| 条件 | 修正前正式发布 | 仅曝光（1×，源曝光） | 仅尺寸（2×，正式曝光） | 联合实测（2×，源曝光） | 正式预测（补测前） | 正式实测（补测） | 空间 Pearson（正式实测） |
|---|---:|---:|---:|---:|---:|---:|---:|
| A Key | +11.3652% | +15.3584% | −3.4799% | **−0.0190%** | −0.0262% | **−0.0262%** | 0.999946 |
| B Fill | **+44.2503%** | +49.4226% | −3.4742% | **−0.0130%** | −0.0202% | **−0.0202%** | 0.999900 |
| C Rim | −5.4048% | −2.0129% | −3.4704% | **−0.0091%** | −0.0163% | **−0.0163%** | 0.999923 |
| D Key+Fill+Rim | +7.7024% | +11.5680% | −3.4769% | **−0.0158%** | −0.0230% | **−0.0239%** | 0.999739 |

- 修正前最大绝对 meanY 差 `44.2503%`（B Fill）。修正后受控最大绝对 `0.0190%`（A），平均 `0.0142%`，空间 Pearson `0.999739–0.999946`，缩放平均绝对亮度残差 `0.28%–1.06%`。补测正式渲染实测最大绝对 `0.0262%`（A；B −0.0202%、C −0.0163%、D −0.0239%），平均 `0.0217%`，空间 Pearson `0.999739–0.999946`，缩放平均绝对亮度残差 `0.28%–1.06%`；D 相对补测前推导预测的 0.0009 个百分点差异来自新的独立 64 spp 采样序列。正式审计核实换算因子 `1.0000717`、源场景 SHA 不变、全部灯应用 xy×2/z=1、`areaNormalize=True`、正式曝光精确、单一映射无重复补偿、20 线程日志（`supplementary_audit`，4 帧）。default 模式未做实景 A–D（由真实尺寸多面积与几何扫描验证）。
- 因子分解：1× 曝光因子 `1.0358569–1.0358913`（D 各通道略异，因各灯尺寸因子不同），尺寸因子 `0.866699/0.669155/1.020449/0.896201`（A/B/C/D），乘积闭合残差 ≤ `3.2e-5%`。Fill B 的 transform scale 最大（4.2）且距离最短（6.99 cm），相同名义 scale 下误差最大（`+44.25%`）；尺寸对齐后各条件共享一致残差。
- 均值层面可加性 `D−(A+B+C)`：修正前平均绝对 `0.00261`；修正后联合 `0.00328`（64 spp 采样纹理）。隔离 `intensity_zero` vs `hide_others`：A/B/C 均值相对差 `0%/1.2e-6%/1.3e-6%`，缩放平均绝对亮度残差 `0/1.6e-8/2.4e-8`；D 均值差 `+0.0027%`，缩放平均绝对亮度残差 `0.58%`（灯光顺序重采样），确认非活动 `intensity=0` 灯无任何可测贡献。
- 研究运行说明：受控研究运行将灯 transform 的 x/y/z 缩放都乘了 2（z 也为 2）；`PxrRectLight` 从局部 XY 平面发光，z 缩放不改变发光矩形。正式映射保持 z 不变；因此受控运行验证的是 xy 尺寸修正。现有正式构建脚本 `scripts/renderman_real_scene_build.py` 应用 xy×2、z 不变、`areaNormalize=True`、`exposure = source exposure − log2(C_R/C_A)`。
- 数据：`data/real_scene_validation.json#renderers.renderman`（`conditions` 含 `formal_exposure_measured`、`conversion.measured_validation_status`、`size_mapping`、`reference_vs_physical_area`、`additivity` 含 formal 运行、`isolation_intensity_zero_vs_hide_others`、`summary.after_formal_exposure_measured`、`run_artifacts`、`offline_audit`、`supplementary_audit`、`historical_before_size_correction`）。

## 6. Dome 灯（不变：无尺寸映射问题）

- **接线与亮度：** `PxrDomeLight` 使用 `intensity` × `2^exposure` 与 `lightColor`（无 `normalize` 开关）。常量与 HDRI 测量均用 256×256 实验室漫反射卡片、仅直接光。指定 8k HDR 使用原生 `PxrDomeLight.lightColorMap` 等距柱状路径与 `colorMapGamma=(1,1,1)`。
- **常量 Dome：** 白色 h-luma `0.500001871`（相对历史 Arnold `0.5` `+0.000374%`）；彩色 `(0.8, 0.35, 0.15)` h-luma `0.215615807`（相对 Arnold `0.215614975` `+0.000386%`），按通道归一化后的单通道 h ≈ `0.5000019`；线性残差 `<1e-9`。
- **HDRI（`brown_photostudio_07_8k_adj.hdr`，8192×4096，SHA-256 `473b16b4…69137bb9`，色空间标签 `Linear Rec.709 (sRGB)`）：** h-luma `0.216311352`，相对历史 Arnold `0.215728375` 为 `+0.2702%`，相对历史 V-Ray `0.216359686` 为 `−0.0223%`。
- **HDRI 方向：** `PxrDomeLight` 旋转基线 `−90.0°`；世界偏航 `0°`/`30°` 时相对冻结历史 V-Ray PFM 的亮度 Pearson `0.997845`/`0.994958`，L1 相对差 `2.71%`/`1.87%`；`0°→30°` 旋转后同引擎亮度 Pearson 降至 `0.1079`（历史 Arnold `0.1081`）。数据：`data/dome_calibration.json#renderers.renderman`；合并 dome case 在 `data/dome_illumination_cases.json`（72 = 60 legacy + 12 RenderMan）与 `data/dome_orientation_cases.json`（8 = 6 legacy + 2 RenderMan）；`data/area_modes.json#renderers.renderman` 将 RenderMan 模式与历史面光模式并列记录。

## 7. 合并数据结构、脚本与兼容性

原 15 个 RenderMan 平行 JSON 已按实验类型并入共享公共 `data/` 文件下的命名空间节；与 Git HEAD 离线对比确认全部历史 Arnold/Redshift/V-Ray 字段、数值、系数与语义保留，迁移后的冗余平行副本已删除：

| 原 RenderMan 文件 | 合并到共享公共数据的位置 |
|---|---|
| `calibration_renderman.json` | [`../../data/mapping.json`](../../data/mapping.json) `renderers.renderman`（`size_mapping`、`scales.default/normalized`、状态、历史因子） |
| `renderman_calibration.json` | [`../../data/calibration_fit.json`](../../data/calibration_fit.json) `per_renderer.renderman`（实验室原始记录、拟合、探针、`size_alignment`、`summary`、历史摘要、便捷 `free_law`/`through_origin`） |
| `renderman_validation.json` + cases | [`../../data/validation.json`](../../data/validation.json) `renderers.renderman`；[`../../data/validation_cases.json`](../../data/validation_cases.json) 在 20 条 legacy 后追加 12 条 RenderMan case（RenderMan 标定 case 亦由通用生成器追加到 [`../../data/calibration_cases.json`](../../data/calibration_cases.json)） |
| `renderman_real_size_validation.json` + default/normalized cases | [`../../data/real_size_validation.json`](../../data/real_size_validation.json) `renderers.renderman`（修正前后形状、对照、因子、推导预测、`cases.default/normalized`、`derived_size_aligned_cases`、`historical_before_size_correction`、`offline_audit`） |
| `renderman_geometry.json` + default/normalized cases | [`../../data/area_geometry.json`](../../data/area_geometry.json) `renderers.renderman`（同尺度实测 `modes`、`size_correction` 数值推导、`summary`、`cases`，legacy `modes` 未动） |
| `renderman_dome.json` + illumination/orientation cases | [`../../data/dome_calibration.json`](../../data/dome_calibration.json) `renderers.renderman`；case 追加到 [`../../data/dome_illumination_cases.json`](../../data/dome_illumination_cases.json) 与 [`../../data/dome_orientation_cases.json`](../../data/dome_orientation_cases.json) |
| `renderman_real_scene_validation.json` | [`../../data/real_scene_validation.json`](../../data/real_scene_validation.json) `renderers.renderman`（修正前后 A–D、换算、可加性、隔离、工件、`offline_audit`、`historical_before_size_correction`） |
| `renderman_provenance.json` | [`../../data/provenance.json`](../../data/provenance.json) `renderers.renderman`（运行时、冻结输入、输出、验证范围、复现） |
| `area_modes` RenderMan 视图 | [`../../data/area_modes.json`](../../data/area_modes.json) `renderers.renderman`（模式行为/状态、参考到物理面积因子、真实尺寸摘要） |

- **配置与适配器：** `config/renderers/renderman.json` 声明 `experiment_opt_in: true`、`calibration: {format: mapping_v2, file: data/mapping.json}`，键 `renderman_default`/`renderman_normalized`，`PxrRectLight` `size_mapping`（`scale_multiplier x/y/z = 2/2/1`、参考到物理面积因子 4），`PxrDomeLight`、`PxrDiffuse`、RIS 直接光设置、20 线程保护、`exact_image_file`、`maya_versions: ["2027"]`；`light_lab/adapters/renderman.py`、`light_lab/renderman_runtime.py`、`light_lab/renderman_support.py`、`light_lab/renderman_size.py`（共享合并助手 `light_lab/curated_store.py` 与渲染器无关）。`config/renderers.json` 保留 token `renderman`/`renderman_normalized`。
- **旧命令绝不隐式选择 RenderMan：** 声明 `experiment_opt_in` 的渲染器被排除在默认实验选择以及 `run_experiment.py`/`run_dome_experiment.py` 默认渲染器列表之外；运行 RenderMan 实验必须显式 `--renderers renderman`。默认 `cases` 生成、`generate_validation_cases.py` 与 `generate_dome_cases.py` 写共享 case 文件时保留其他渲染器条目。`scripts/analyze_renderman.py` 只写 RenderMan 命名空间；历史整理/构建脚本（`build_curated_data.py`、`analyze_real_size.py`、`analyze_area_modes.py`、`analyze_area_geometry.py`、`analyze_dome_calibration.py`）再生成共享文件时保留已有 `renderers`/`per_renderer.renderman` 命名空间。
- **剩余 RenderMan 独有文件：** 配置 `config/renderers/renderman.json`；Python 模块 `light_lab/adapters/renderman.py`、`light_lab/renderman_runtime.py`、`light_lab/renderman_support.py`、`light_lab/renderman_size.py`；脚本 `scripts/analyze_renderman.py`、`scripts/renderman_supplement_cases.py`、`scripts/renderman_real_scene_build.py`、`scripts/run_renderman_real_scene.py`；测试 `tests/test_renderman.py`；文档 `docs/renderman/README.md`/`README_zh.md`。不再保留 RenderMan 独有数据 JSON。
- **离线测试：** `tests/test_renderman.py` 覆盖 registry/配置/状态、CLI 参考面积 vs 物理面积与重复补偿拒绝、数值常数推导、合并数据历史字段保留、尺寸修正前后数值与 provenance 卫生；`python -m unittest discover -s tests` 离线通过 117 项。

复现方法（离线，不渲染；将 `<...>` 占位符替换为保留的运行目录）：

```powershell
# 从共享数据/配置生成补测 case JSON 到用户指定目录（不渲染）
python scripts/renderman_supplement_cases.py --out-dir <rm-supplement-cases-dir>

# 本次补测闭环实际使用的命令（顺序执行、显式 opt-in、Maya 2027、20 线程预检/日志保护；
# 将占位符替换为选定的忽略运行目录，绝不并行执行）
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_normalized_formal.json --renderers renderman --renderman-area-normalize true --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-normalized-formal-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/geometry_size_aligned_normalized_formal.json --renderers renderman --renderman-area-normalize true --maya-version 2027 --scene-profile geometry --out-dir <rm-geometry-normalized-formal-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/geometry_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile geometry --out-dir <rm-geometry-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_renderman_real_scene.py --source-scene <path-to-light_conversion_reference.ma> --out-dir <rm-real-scene-formal-run> --historical-arnold-renders <path-to-historical-arnold-exr-dir> --overwrite

# 从保留的隔离运行目录重新整理全部 RenderMan 共享命名空间（不渲染）
python scripts/analyze_renderman.py --calibration-default <rm-cal-default-run> --calibration-normalized <rm-cal-normalized-run> --validation-run <rm-validation-run> --real-size-default <rm-real-size-before-default-run> --real-size-normalized <rm-real-size-before-normalized-run> --real-size-only-size <rm-real-size-scale2x-formal-exp-run> --real-size-only-exposure <rm-real-size-scale1-source-exp-run> --real-size-joint <rm-real-size-scale2x-source-exp-run> --real-size-normalized-formal <rm-real-size-normalized-formal-run> --real-size-default-aligned <rm-real-size-default-aligned-run> --real-size-arnold-pfm-dir <frozen-arnold-real-size-pfm-dir> --geometry-default <rm-geometry-default-run> --geometry-normalized <rm-geometry-normalized-run> --geometry-normalized-formal <rm-geometry-normalized-formal-run> --geometry-default-aligned <rm-geometry-default-aligned-run> --real-scene-run <rm-real-scene-before-run> --real-scene-only-size <rm-real-scene-scale2x-formal-exp-run> --real-scene-only-exposure <rm-real-scene-scale1-source-exp-run> --real-scene-joint <rm-real-scene-scale2x-source-exp-run> --real-scene-hide <rm-real-scene-scale2x-source-exp-hide-run> --real-scene-formal <rm-real-scene-formal-run> --historical-real-scene-arnold-pfm-dir <frozen-arnold-real-scene-pfm-dir> --dome-illumination <rm-dome-illumination-run> --dome-orientation <rm-dome-orientation-run> --historical-orientation-pfm-dir <frozen-vray-orientation-pfm-dir> --out-dir data

# 其它将来重渲（本次交付不需要），仍为显式 opt-in
python scripts/run_experiment.py --phase calibration --renderers renderman --maya-version 2027 --out-dir <rm-cal-run> --width 256 --height 256 --overwrite
python scripts/run_experiment.py --phase validation --renderers renderman --maya-version 2027 --out-dir <rm-validation-run> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --renderers renderman --maya-version 2027 --out-dir <rm-dome-run> --width 256 --height 256 --hdr <path-to-hdr> --hdr-color-space "Linear Rec.709 (sRGB)" --overwrite
```

`custom` 阶段 case 输入保留在合并数据中：`data/calibration_cases.json`（`renderer=renderman` 条目）、`data/validation_cases.json`（`renderer=renderman` 条目）、`data/real_size_validation.json#renderers.renderman.cases.default/normalized` 与 `derived_size_aligned_cases`、`data/area_geometry.json#renderers.renderman.cases.default/normalized`、`data/dome_illumination_cases.json` 与 `data/dome_orientation_cases.json`（`renderer=renderman` 条目）。重跑时显式使用 `--renderers renderman` 与 `--renderman-area-normalize true/false`；任何旧默认命令都不会选择 RenderMan。

## 8. 验证范围与限制

- **直接实测（隔离 Maya 2027 / RenderMan 28 RIS，顺序执行，启动前回读 + 日志 20 线程）：**
  - 复用研究：实验室 1×1 标定/尺寸探针；12 帧同尺度历史线性验证；真实尺寸 24 帧 xy×2 源曝光因子分解；实景 16 帧因子分解与隔离；历史同尺度几何扫描；Dome 常量/HDRI/方向。
  - 补测闭环（36 新帧，未重复原 40 帧）：8 帧真实尺寸 formal 归一化常量曝光（xy×2、z=1、`areaNormalize=True`，最大绝对 `0.0332%`）；8 帧真实尺寸 default `areaNormalize=False` 多面积（参考 `6.25–400 cm²` -> 物理 `25–1600 cm²`，最大绝对 `0.0332%`，default vs normalized `0.0%`）；16 帧修正几何扫描两模式（8 归一化 + 8 default，最大绝对 `0.00665%`/`0.00664%`，模式差 `≤1.59e-5%`）；4 帧正式实景 A–D（xy×2、z=1，最大绝对 `0.0262%`，空间 Pearson `0.999739–0.999946`，源场景不变、单一映射、无重复补偿）。全部 36 条新日志观测 20 渲染线程并通过预检/回读核查。
- **推导（不能替代实测）：** 由实测实验室 `g_R/g_A` 与数值 Lambert kernel 比值推导 `C_R/C_A`（作为常数锚点，随后由正式渲染直接验证）；历史同尺度修正前几何扫描比值与旧 `k` 摘要（数值解释并保留历史对照）。当前模式与修正扫描均不再标记 `derived_unverified`；default 实景 A–D 未渲染（default 换算已在真实尺寸多面积与几何扫描直接实测）。
- **未测量：** 间接光/GI、PBR/镜面/贴图/半透明材质、阴影/遮挡场景、动画、多相机、非矩形灯形、室外/HDRI 交互、GPU/XPU、其它 Maya/RenderMan 版本、非 Windows 平台，以及任何 Arnold/Redshift/V-Ray 重渲（其数据与系数保持冻结）。剩余均值残差受控 `−0.009%` 至 `−0.026%` / 正式 `−0.016%` 至 `−0.033%` 处于采样噪声加 `0.0072%` 常数偏移量级；64 spp 逐像素差异为采样/积分纹理，不声称逐像素完全相等；几何残差 ≤`0.00665%` 与数值 kernel 模型残差差 ≤`0.00064%`。
