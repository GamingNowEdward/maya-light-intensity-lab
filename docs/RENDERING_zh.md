# 渲染实验与复现（无头 Maya 2024）

[English](RENDERING.md)

本实验全程使用 **无头 `mayapy` + 无头批处理 `Render.exe`** 运行，不启动、不读取、不操作用户正在使用的 Maya 前台客户端，也不修改用户已有场景、用户偏好或任何产品仓库。所有中间产物只写入用户指定的实验运行目录。

## 1. 执行流程

`python scripts/run_experiment.py --phase <pilot|calibration|validation> --out-dir <run-dir>` 依次执行（渲染器校验、场景节点/属性/强度模型和每帧/批渲染策略由 `config/renderers.json`、各渲染器配置及 `light_lab/registry.py` 决定，实际 Maya 操作在 `light_lab/adapters/`；接入新渲染器见 [渲染器配置与接入说明](RENDERERS_zh.md)）：

1. **准备隔离 profile**：在本次 run 目录下建立 `app_build/2024/Maya.env`、`app_render/2024/Maya.env`，复制本机 `~/Documents/maya/2024/Maya.env`（用于提供 Redshift 插件路径等环境变量）；把 `MAYA_APP_DIR`、`TEMP`、`TMP`、`TMPDIR` 指向本次 run 的隔离目录。
2. **构建场景**：对每个渲染器调用
   `mayapy -B light_lab/maya_build.py --renderer <r> --cases <cases_r.json> --scene-out scenes/<r>.ma --report-out json/build_report_<r>.json`。
   构建报告包含 Maya/插件/OCIO 版本、灯光节点新建时的原生默认值与枚举、实验写入后的回读、每个关键帧的参数回读、颜色管理与渲染器设置回读。
3. **无头批渲染**：在确认没有其它 `Render.exe`/`mayabatch.exe` 在运行后调用
   `Render.exe -r <r> -cam <camShape> -s 1 -e <N> -im renders/<r>/raw scenes/<r>.ma`。
   Maya 动画帧输出为 `raw.0001.exr` … `raw.NNNN.exr`，第 k 帧严格对应第 k 个 case。
   **Redshift 例外**：本机实测 Redshift 2027.1.0 在 11 帧连续批处理到第 9 帧时出现 OptiX RT reset，随后帧的灯光状态错误；因此 Redshift 逐帧单独启动 `Render.exe -s k -e k`（每帧独立进程、独立日志），输出重命名后仍为 `raw.0001.exr` … `raw.NNNN.exr`。这样也保证每帧不受其它帧的 GPU 缓存状态影响。
4. **验证日志**：扫描渲染日志中的 watermark / license 失败标记（本次全部为空）；要求返回码为 0 且所有帧 EXR 齐全。
5. **提取统计**：`light_lab/extract.py` 调用 `oiiotool <frame>.exr -o <frame>.pfm` 转成 32 位浮点 PFM，然后用纯标准库读取并计算全画面、中心三分之一和 5×5 分区的线性亮度统计；写出 `json/measurements_raw.json`。

## 2. 测试场景（三个渲染器完全同一套几何与相机）

仓库使用两个场景 profile：

- `lab`（默认）：`1×1` 参考灯，接收面 4×4 单位，正交相机宽度 1.6，灯在 `(-2.8, 2.8, 3.5)`（距离约 5.3 单位）——用于主标定/验证/0.5×/1×/2× 尺寸探针。
- `real_cm`：`10×10 cm` 接收卡片，正交相机在 `(0,0,35)`、宽度 `10 cm`，灯在 `(-16, 12, 28)`（距离约 34.4 cm）——用于真实尺寸面积验证（灯尺寸 2.5–20 cm、矩形长宽比 4:1/1:4）。

以下为 `lab` 参考场景的公共设置；`real_cm` 只替换接收面/相机/灯位置尺寸，渲染器设置、纯漫反射灰材质（albedo 0.5）、ACEScg、原始 32-bit float 线性 EXR、仅直接光、256×256 等完全相同。

| 项目 | 设置 |
|---|---|
| 接收面 | 4×4 单位平面，位于 `z=0`，法线朝 `+Z`；纯漫反射，线性反照率 `0.5`（无高光/反射/折射/自发光） |
| 接收面材质 | Arnold `aiStandardSurface`（`base=1, baseColor=0.5, specular=0, transmission=0, subsurface=0, sheen=0, coat=0, emission=0`）；Redshift `RedshiftMaterial`（`diffuse_weight=1, diffuse_color=0.5, diffuse_indirect=0, refl/refr/transl/sheen/coat/emission weight=0`）；V-Ray `VRayMtl`（`color=0.5, diffuseColorAmount=1, reflectionColor=0, refractionColor=0`） |
| 相机 | 正交相机，位置 `(0,0,6)`，朝向 `-Z`，`orthographicWidth=1.6`（画面只覆盖接收面中心 1.6×1.6 区域） |
| 面光 | 1×1 单位矩形面光（参考尺寸），纯白 `(1,1,1)`，位置 `(-2.8, 2.8, 3.5)`，本地 `-Z` 轴对准原点；灯体在正交相机画面之外 |
| 环境 | 无天空穹顶、无其它灯光、无纹理、无贴图、无运动模糊、无景深 |
| 分辨率 | `256×256`，像素宽高比 1 |
| 工作色彩空间 | OCIO `ACEScg`（`cmEnabled=True, renderingSpaceName=ACEScg`），OCIO 配置文件名 `cg-config-v2.1.0_aces-v1.3_ocio-v2.2.ocio` |
| 输出 | 32-bit float 线性 EXR，不做色调映射/色彩管理转换/自动曝光/输出钳制 |

### 每个渲染器的关键设置

- **Arnold**：`defaultArnoldDriver.aiTranslator='exr'`, `halfPrecision=False`, `colorManagement=0`, `exrTiled=False`；`defaultArnoldRenderOptions`：`AASamples=5`, `enableAdaptiveSampling=False`, `lightSamples=4`, 所有 GI 深度与采样数为 0（仅直接光），`ignoreImagers=True`，denoise 关闭，`use_sample_clamp=False`，`abortOnLicenseFail=True`；灯光 `aiSamples=4`, `normalize=True`, `aiSpread=1`, `decayRate=2`。
- **Redshift**：`redshiftOptions`：`imageFormat=1`（EXR）、`exrBits=32`、`exrCompression=4`、关闭 denoise/tonemap/post effects/color management，`GIEnabled=False`，`unifiedMinSamples=16`, `unifiedMaxSamples=16`，`abortOnLicenseFail=True`；灯光主实验使用**新建节点默认** `normalize=False`（`--redshift-normalize false`，默认），次要对照 `normalize=True` 用 `--redshift-normalize true` 单独 run；其余 `unitsType=0`（Image）, `areaShape=0`（Rectangle）, `areaSamples=16`, `areaSpread=1`, `decayType=0`（Inverse-square）, `colorMode=0`。主标定网格上限选在 Redshift 输出饱和阈值以下（实测输出亮度上限约 `21.1`，接近 fp16 上界；例如 `normalize=False, I=400, E=2` 预测亮度 23.1 时会被截到约 21.1）。
- **V-Ray**：`vraySettings`：`imageFormatStr='exr'`, `imgOpt_exr_bitsPerChannel=32`, `imgOpt_exr_compression=3`, `cmap_type=0`, `cmap_gamma=1`, 输出钳制/自动曝光/景深/运动模糊关闭，`giOn=False`, `globopt_ray_maxIntens_on=False`, `useFixedSampler=True`, `fixedSubdivs=4`, `adaptiveSampling=False`, `samplerType=4`, `rtv_denoise=False`, `sRGBOn=False`；灯光 `intensityMult` 可动画、`uSize=1`, `vSize=1`, `units=0`（default/image）, `shapeType=0`（Rectangle）, `invisible=True`, `decayRate=2`, `noDecay=False`, `useRectTex=False`。

## 3. Case 与帧的对应

每个 case 只改变面光的强度参数与（仅尺寸探针）面光变换的统一缩放 `scaleX=scaleY=scaleZ`：

- Arnold：关键帧 `areaLightShape.intensity`、`areaLightShape.exposure`；另记录 `aiExposure` 回读（与 `exposure` 一致）。
- Redshift：关键帧 `areaLightShape.intensity`、`areaLightShape.exposure`。
- V-Ray：关键帧 `areaLightShape.intensityMult`（Maya 中 VRayLightRectShape 的 “Intensity” 标量属性）。
- 所有渲染器：关键帧 `areaLight.scaleX/Y/Z`（参考 case 为 1.0，尺寸探针为 0.5 / 2.0）。

构建脚本在建立全部关键帧后逐帧 `currentTime` 回读，并与请求值做数值校验（强度与曝光误差 < 1e-6 相对/绝对、缩放误差 < 1e-6），校验失败即中止构建。

## 4. 测量指标与质量门禁

- 指标：全画面 `mean_luma`（scene-linear RGB 按 Rec.709 权重 `0.2126 R + 0.7152 G + 0.0722 B` 求逐像素亮度后取全画面均值），同时保存 `mean_r/g/b`、中心三分之一均值、最小/最大像素值、5×5 分区亮度均值及分区相对标准差。
- 质量门禁：构建回读通过；渲染返回码 0；日志无水印/许可失败标记；EXR 帧齐全且能一一映射到 case；PFM 分辨率 256×256；全部像素有限（出现 NaN/Inf 直接报错）；全画面平均亮度 > 0。
- 失败/被拒绝的渲染不会进入拟合或验证数据。

## 5. 复现命令

```powershell
python -m unittest discover -s tests
python scripts/run_experiment.py --phase calibration --out-dir <calibration-run-dir> --overwrite
# 由标定常数生成固定的验证 case 文件 data/validation_cases.json（已随仓库提交）
python scripts/generate_validation_cases.py
python scripts/run_experiment.py --phase validation --out-dir <validation-run-dir> --overwrite
# 次要对照：Redshift 显式 normalize=True
python scripts/run_experiment.py --phase calibration_redshift_normalized --renderers redshift --redshift-normalize true --out-dir <redshift-normalized-run-dir> --overwrite
# 真实尺寸面积验证（自动使用 real_cm 场景，24 帧：8 形状 × 3 渲染器）
python scripts/run_experiment.py --phase real_size --out-dir <real-size-run-dir> --overwrite
python scripts/analyze_real_size.py --run-dir <real-size-run-dir> --out-dir data
# 给定 lookDev 场景派生副本测试（--source-scene <path-to-lookdev-scene> 只读，派生副本写入 <lookdev-run-dir>）
python scripts/run_lookdev_test.py --source-scene <path-to-lookdev-scene> --run-dir <lookdev-run-dir>
python scripts/build_curated_data.py --calibration-run <calibration-run-dir> --validation-run <validation-run-dir> --redshift-normalized-run <redshift-normalized-run-dir> --real-size-run <real-size-run-dir> --lookdev-run <lookdev-run-dir> --out-dir data
# Dome、面光模式与几何扫描（2026-12-23）；占位符由用户替换为实际路径，HDRI 路径一律通过 CLI 传入
python scripts/generate_dome_cases.py
python scripts/run_dome_experiment.py --cases data/dome_illumination_cases.json --hdr <path-to-hdr> --out-dir <dome-illumination-run-dir> --width 256 --height 256 --overwrite
python scripts/run_dome_experiment.py --cases data/dome_orientation_cases.json --hdr <path-to-hdr> --out-dir <dome-orientation-run-dir> --width 256 --height 256 --overwrite
# 曝光探针根目录必须包含 run_shader_em1/、run_shader_e1/、run_texture_em1/、run_texture_e1/
python scripts/analyze_dome_calibration.py --illumination-run <dome-illumination-run-dir> --orientation-run <dome-orientation-run-dir> --redshift-exposure-probe <redshift-exposure-probe-root> --out-dir data
python scripts/generate_area_mode_cases.py --out-dir <area-mode-case-dir>
# 用 run_experiment.py --phase custom 运行 <area-mode-case-dir> 下各 *_lab.json（lab）与 *_real.json（real_cm）；
# 输出子目录必须为 <area-modes-run-root>/<mode>_lab 与 <area-modes-run-root>/<mode>_real，
# <mode> 取 arnold_unnorm、vray_u1、vray_u2、vray_u3、vray_u4；Arnold 加 --arnold-normalize false，
# V-Ray 加 --vray-units <1..4>；--real-baseline-run 指向 real_size phase 生成的运行目录
python scripts/analyze_area_modes.py --run-root <area-modes-run-root> --real-baseline-run <real-size-run-dir> --out-dir data
python scripts/generate_area_geometry_cases.py --out-dir <area-geometry-case-dir>
# 用 run_experiment.py --phase custom --scene-profile geometry 运行各 geometry_<mode>.json；
# 输出子目录必须为 <area-geometry-run-root>/geometry_<mode>（9 个 mode 键）
python scripts/analyze_area_geometry.py --run-root <area-geometry-run-root> --out-dir data
```

`run_experiment.py` 现已支持 `--phase custom --cases-json`、`--arnold-normalize true/false`、`--redshift-units 0..4`、`--vray-units 0..4` 与 `--scene-profile geometry`。上述原始 run 位于用户指定的运行目录（不提交，由 `.gitignore` 忽略）；完整结果和方法见 [Dome、面光模式与几何标定](dome-area-calibration/README_zh.md)。

### lookDev 场景派生测试说明

`scripts/run_lookdev_test.py` 只读打开 `--source-scene` 指定的 `lookDev_v01_1_ARN.mb`，在 `<lookdev-run-dir>/scenes/` 下生成三个派生 `.mb`（不写回源场景）：

- 断开 3 盏面光的颜色贴图连接，设为纯白 `(1,1,1)`；删除 dome 灯及缺失的 dome HDR/贴图节点；将 3 个 mesh 的材质统一替换为纯漫反射灰（albedo 0.5，各渲染器原生材质）。
- 保留原 3 盏面光（`lgt_fill / lgt_key / lgt_rim`）的实际 transform：世界位置、旋转与 `50×50 cm` 缩放（`area_cm2=2500`）。
- Arnold 源参数：曝光相对场景原值统一 `-2` 档（`14.0 / 15.5 / 19.0`，`intensity=1`，`normalize=True`）以避开 Redshift 约 `21.1` 输出饱和；Redshift/V-Ray 目标灯用面积感知模型逐灯换算参数（`Redshift default I=1, E≈0.712/2.212/5.712`；`V-Ray intensityMult≈1.636/4.626/52.338`）并在同位置创建原生灯。
- 渲染分辨率 `500×400`，原始 32-bit float 线性 EXR，仅直接光，无降噪/色调映射/钳制；同一相机 `cameraShape1`。比较三渲染器全画面 mean luma 与 5×5 分区均值。

- 用户指定的运行目录已在 `.gitignore` 中忽略；生成结果只写运行目录，`data/` 仅由 `build_curated_data.py` 显式写入。
- 本机路径（`mayapy.exe`、`Render.exe`、`oiiotool.exe`）在 `scripts/run_experiment.py` 与 `light_lab/extract.py` 顶部定义；它们不存在时脚本直接报错，不会自动查找或安装。
- 实际测量的运行环境：Maya 2024（API 20240200），Windows 10.0.26300，Arnold 7.4.5.2 / MtoA 5.5.6.2，Redshift 2027.1.0，V-Ray 7（日志 7.40.02 / core 7.40.01）。
