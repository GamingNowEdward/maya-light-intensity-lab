# Dome、面光模式与几何标定：归一化、单位模式与几何适用范围

中文 / [English](README.md) · 日期：2026-12-23 · 范围：`light-intensity-lab` 独立实验（Maya 2024，隔离无头 `mayapy` + `Render.exe`），既有面积常数未改动。精炼结果在 [`../../data/dome_calibration.json`](../../data/dome_calibration.json)、[`../../data/area_modes.json`](../../data/area_modes.json) 和 [`../../data/area_geometry.json`](../../data/area_geometry.json)。

## 1. Dome：白色/彩色常量、HDRI、方向

- **资产与口径**：只读使用 `brown_photostudio_07_8k_adj.hdr`（`8192×4096`，3 通道 float HDR，100,876,871 字节，SHA-256 `473b16b46eaf60807a3a26936d67fd415c9f7b658bdabe75742c4bba69137bb9`）。每个渲染器的 Maya `file` 节点显式设 `colorSpace = "Linear Rec.709 (sRGB)"`，场景工作空间 `ACEScg`，`colorManagementEnabled=true`。HDRI 的 Dome Transform 按实测 `yaw_degrees` 基准对齐到同一世界方向（Arnold `-90°`、Redshift `180°`、V-Ray Spherical `0°`）。全画面 `mean Y` 为原始线性 EXR 的 Rec.709 加权比较代理（非 ACEScg 物理亮度）。
- **照明场景**：256×256，lab 灰色纯漫反射卡片（反照率 0.5），正交相机，仅直接光（GI 关），无降噪/钳制/色调映射。每渲染器、每模式 4 帧：Arnold/Redshift `intensity {0.5,1,2} × exposure {-1,1}` 组合覆盖 `(1,-1),(1,1),(0.5,0),(2,0)`；V-Ray `intensityMult {0.5,1,2,4}`。Arnold `aiNormalize` 与 Redshift `normalize` 各测 `true/false`；V-Ray 无 normalize 属性。
- **亮度结果（`data/dome_calibration.json`）**：相对 Arnold `aiNormalize=true` 默认：

| 渲染器 / 模式 | 白色常量 | 彩色常量 `(0.8,0.35,0.15)` | HDRI | 强度指数（白/彩/HDRI 自由拟合） |
|---|---:|---:|---:|---:|
| Arnold `aiNormalize=true` | 1.000000 | 1.000000 | 1.000000 | 1.000000 / 1.000000 / 0.999991 |
| Arnold `aiNormalize=false` | 1.000000 | 1.000000 | 1.000007 | 1.000000 / 1.000000 / 1.000005 |
| Redshift `normalize=false` | 1.000368 | 1.000128 | 1.003091 | 1.000263 / 0.999956 / 0.999870 |
| Redshift `normalize=true` | 1.000370 | 1.000056 | 1.003128 | 1.000295 / 0.999981 / 1.000086 |
| V-Ray Dome | 1.000266 | 0.999709 | 1.002926 | 1.000086 / 0.999867 / 1.000097 |

  过原点最大相对残差 ≤0.041%，所有相对差 ≤0.313%；彩色常量逐通道在平均色归一后与白色一致。结论：Dome 原始有效强度 `J` 在三渲染器间近似 1:1（`factor=1.0, power=0`）；小残差来自过滤/采样，不用固定倍率补偿。

- **Redshift Shader 曝光行为**：静态探针（`intensity=1`，`exposure0=-1/+1`，64×64）在 `mapSource=Shader` 下平均亮度均为 `0.2164143`（曝光 0 被忽略）；在 `mapSource=Texture` 路径下为 `0.1082326` / `0.4329289`（比值 `4.0`，曝光生效）。常量颜色也应用曝光。`lightConvert` 配置通过 `exposure_condition: {"mapSource": 0}` 表达此行为：Shader 源忽略 `exposure0`；Shader 目标把有效强度并入 `multiplier` 并写 `exposure0=0`，常量/Texture 目标保持常规 `multiplier=1`、`exposure0=log2(J)` 拆分。
- **HDRI 贴图方向**：256×256 背景渲染，透视相机位于 Dome 内（`focalLength=8`），世界 yaw `0°` 与 `30°`；各渲染器按基准旋转（V-Ray `0°`、Arnold `-90°`、Redshift `180°` 加世界 yaw）。与同 yaw V-Ray 参考对比：

| 世界 yaw | 渲染器 | 亮度 Pearson | log 亮度 Pearson | 平均绝对通道差 | 最大绝对通道差 | L1 相对差 |
|---:|---|---:|---:|---:|---:|---:|
| 0° | Arnold | 0.997900 | 0.996314 | 0.01626 | 2.732 | 2.55% |
| 0° | Redshift | 0.998825 | 0.997079 | 0.01233 | 2.168 | 1.93% |
| 30° | Arnold | 0.995083 | 0.996010 | 0.00443 | 0.780 | 1.74% |
| 30° | Redshift | 0.997290 | 0.996920 | 0.00365 | 0.556 | 1.43% |

  旋转世界 yaw `0°→30°` 后，同引擎相关度降到 Arnold `0.1081`、Redshift `0.1095`、V-Ray `0.1151`（对数亮度 `0.1923–0.2024`），证明旋转生效且基准对齐了贴图方向。高对比背景细节受各渲染器贴图过滤/重采样影响仍有 1.4%–2.6% 的 L1 差，不声称逐像素一致。

## 2. Area：新增归一化与 V-Ray 单位模式

- **方法**：lab 1×1 参考场景 256×256（白色面光 + 4×4 灰卡、正交相机、GI 关）标定 `k` 与线性；real_cm 场景 8 个矩形形状（面积 6.25–400 cm²，长宽比 1:1/4:1/1:4，10×10 cm 卡片、灯距约 34.4 cm）验证面积指数与 5×5 cm 交叉误差，基线为通过 `--real-baseline-run <real-size-run-dir>` 传入的 Arnold `normalize=true` real_size 运行。
- **结果（`data/area_modes.json`）**：

| 模式 | 实测 `k`（相对 Arnold `normalize=true`） | `p` | lab 自由强度指数 | lab 过原点最大残差 | real_cm 面积斜率 | 5×5 cm 最大误差 |
|---|---:|---:|---:|---:|---:|---:|
| Arnold `normalize=false` | 4.0 | 1 | 0.999998 | 0.0032% | 1.000000 | 0.000024% |
| V-Ray `units=1` | 6.377634195707588 | 0 | 0.999991 | 0.0187% | 0.000095 | 0.1568% |
| V-Ray `units=2` | 0.008014286109283243 | 1 | 0.999984 | 0.0224% | 1.000093 | 0.1557% |
| V-Ray `units=3` | 4355.871291817964 | 0 | 1.000010 | 0.0064% | 0.000095 | 0.1555% |
| V-Ray `units=4` | 5.473848845179782 | 1 | 0.999993 | 0.0184% | 1.000093 | 0.1574% |

  既有 Arnold `normalize=true`、Redshift `unitsType=0, normalize=true/false` 与 V-Ray `units=0` 系数保持不变。V-Ray `units=1/3` 面积不敏感（流明/瓦特总功率模式，`p=0`），`units=2/4` 面积敏感（`p=1`）；`units=1/3` 的 lab 尺寸探针也呈与 Arnold 归一化族一致的近场几何响应（0.5×→1.0357、2×→0.8794）。Redshift `unitsType=1..4` 未测，配置不猜测。

## 3. 面积 / 距离 / 入射角适用范围

- **方法**：合成 40×40 cm 中性灰漫反射卡片（反照率 0.5），正交相机宽 3 cm（cam `(0,0,35)`），GI 关，256×256；参考条件 2×2 cm 灯、距离 8 cm、入射角 0°，用各自标定模型调节原生参数使 `S_ref=48`。距离轴 `4/8/16 cm`、面积轴 side `1/4 cm`（area `1/4/16 cm²`）、入射角轴 `0/30/60/75°`（灯位置绕原点按入射角放到距离 8 cm 处，2×2 cm 灯）。每个 mode 8 帧；9 个 mode：Arnold true/false、Redshift default/norm true、V-Ray units 0..4。
- **结果（`data/area_geometry.json`）**：

| mode / 轴 | 相对 Arnold 参考点比值 | 相对该比值的条件变化范围（pp） | 绝对响应范围（相对参考条件） |
|---|---:|---:|---:|
| Arnold norm true/false | 1.0000 | 所有轴 <0.001 | 面积 0.825–1.056；距离 0.273–3.054；角度 0.278–0.882 |
| Redshift default | +0.0011% | 面积 −0.0012..+0.0037；距离 −0.0087..+0.0028；角度 +0.0020..+0.0123 | 与 Arnold 相同量级（0.825–1.056 / 0.273–3.054 / 0.278–0.882） |
| Redshift norm true | +0.0011% | 面积 −0.0012..+0.0037；距离 −0.0087..+0.0028；角度 +0.0020..+0.0124 | 同上 |
| V-Ray units 0..4 | 参考 `+0.265%..+0.273%`（`units=0` 为 `+0.273%`） | 面积 `−0.075..+0.021`；距离 `−0.202..+0.253`；角度 `units=0` 为 `−1.075..−0.115`；按各自参考点归一化后模式间差 ≤`0.004 pp`（最大 `0.001787 pp`） | `0.825–1.056 / 0.272–3.062 / 0.275–0.881` |

  V-Ray 相对 Arnold 的未归一化偏差（`units=0..4`，由 `data/area_geometry_measurements.csv` 重算）：参考 0° 为 `+0.265%..+0.273%`（文中 `+0.273%` 为 `units=0` 示例），75° 为 `−0.812%..−0.803%`（`−0.803%` 为 `units=0` 示例）；`units=0` 的具体比值还包括 30° `+0.157%`、60° `−0.298%`、距离 4 cm `+0.526%`、16 cm `+0.071%`、面积 side 1 cm `+0.294%`、4 cm `+0.198%`。`units=0..4` 五种模式在同一条件下的原始比值极差最大 `0.008901 pp`（75°）；各模式先除以自身参考点后，归一化响应差最大 `0.001787 pp`（文中 `≤0.004 pp` 指此口径）。入射角是唯一变号轴，量级最大约 1.07 pp；距离和面积残差在 ±0.25 pp 内。Arnold 归一化/未归一化两 profile 的相对几何响应几乎完全一致（`factor=4,p=1` 关系），Redshift 归一化/默认两模式也一致，支持双 profile 的等价性。归一化族的绝对响应仍随灯尺寸/距离/角度明显变化（近场几何重分布），因此模型只应作为跨渲染器单位标定，不应用作绝对像素等价预测，也不添加固定倍率补偿 GI/遮挡差异。

## 4. 复现与原始证据

一次性 profile 与原始运行目录由用户选择并通过 CLI 占位符传入（由 `.gitignore` 忽略，不提交）。命令中以 `<path-to-hdr>` 传入只读 HDRI 路径；尖括号 token 均为需替换的占位符，不在仓库脚本或精炼数据中硬编码本机路径。

```powershell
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

- Dome 原始 run：`<dome-illumination-run-dir>/`（EXR/PFM、隔离 profile、build_report、render_manifest、logs）、`<dome-orientation-run-dir>/`、静态曝光探针 `<redshift-exposure-probe-root>/`（包含 `run_shader_em1/`、`run_shader_e1/`、`run_texture_em1/`、`run_texture_e1/`）。
- 面光原始 run：`<area-modes-run-root>/{arnold_unnorm,vray_u1..u4}_{lab,real}/`（每目录含 `json/measurements_raw.json`、EXR/PFM、build_report、manifest、logs）；基线 real_size 运行目录 `<real-size-run-dir>/`。
- 几何原始 run：`<area-geometry-run-root>/geometry_<mode>/`（9 个 mode × 8 帧，256×256）。
- 精炼数据：`data/dome_calibration.json`、`data/dome_measurements.csv`、`data/area_modes.json`、`data/area_modes_real_size.csv`、`data/area_geometry.json`、`data/area_geometry_measurements.csv`、`data/dome_illumination_cases.json`、`data/dome_orientation_cases.json`。原始输出不含于仓库，重跑时按上述命令生成。
- **schema v2 与溯源解耦**：三份精炼 JSON 从 v1（`maya_light_lab_dome_calibration_v1`、`maya_light_lab_area_modes_v1`、`maya_light_lab_area_geometry_v1`）升级为 `maya_light_lab_dome_calibration_v2`、`maya_light_lab_area_modes_v2`、`maya_light_lab_area_geometry_v2`。v1 的 `run_dir_rel` / `baseline_run_dir_rel` 已移除，替换为与输入目录路径无关的稳定实验语义 ID：`illumination.run_id = dome_illumination`、`orientation.run_id = dome_orientation`、`dome_exposure_probe_<shader|texture>_<neg1|pos1>`、`area_modes_<mode>_lab`、`area_modes_<mode>_real_size`、`real_size_arnold_normalize_true`（`baseline_run_id`）与 `area_geometry_<mode>`。这是对 v1 读取方的破坏性字段变更，应改读 `run_id` / `baseline_run_id`。原始运行目录仅通过分析脚本 CLI 参数传入，不写入精炼数据；`exr_relpath` 仍相对各自 run 目录，`exr_sha256`、HDR 资产 SHA-256 等真实指纹保持不变以保留可追溯性。字段说明见 [DATA_zh.md](../DATA_zh.md)。

## 5. 限制

- 版本限定 Maya 2024 / MtoA 5.5.6.2 / Arnold 7.4.5.2 / Redshift 2027.1.0 / V-Ray 7.40.02，Windows；其他版本/平台未验证。
- Dome 标定只覆盖中性/指定彩色常量（线性 RGB 颜色属性）与指定 HDRI、经纬投影、未翻转、无外部贴图修饰；未测其他 HDRI、渐变/程序纹理、Screen/地面投影、翻转、色温、动态贴图开关、GPU 或其他形状。
- HDRI 照明/背景比较用线性 EXR 的 `Y` 权重代理而非 ACEScg 物理亮度；黑场/极暗像素的相对误差可能放大；定向验证只覆盖两个世界 yaw 与一个透视相机/一个资产/256×256。
- 面光仍仅限白色矩形灯；V-Ray `units=1..4` 的流明/瓦特物理单位换算未用其它颜色或不同场景验证；面积/距离/角度扫描各轴仅 2–4 个单变量点（不是连续曲线或二维交互网格），未测非矩形/复杂遮挡/曲面、GI、GPU、动画、不同相机/材质/采样极限。几何残差不能外推到像素级或 0.1% 级等价。
- 不修改现有面积标定常数；Dome profile 只记录 `factor=1.0` 与 `exposure_condition` 模式行为，不补偿 GI、遮挡或过滤/重采样差异。
