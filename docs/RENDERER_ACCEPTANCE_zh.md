# 新渲染器接入与验收指南

[English](RENDERER_ACCEPTANCE.md) · 范围：向本仓库新增渲染器、灯型/模式或标定/验证能力的强制流程。本指南基于 RenderMan 28.0 / Maya 2027 接入及其尺寸对齐闭环的真实经验整理；另见 [渲染器配置与接入说明](RENDERERS_zh.md)、[RenderMan 支持](renderman/README_zh.md) 与 [数据说明](DATA_zh.md)。除用户书面明确另行规定外，均适用本指南。

## 1. 目的、自动交付边界与强制闸门

代码能编译、离线测试通过、存在数值模型或首次渲染接近，均**不算交付**。执行代理自动推进：授权范围 -> 配置/适配器/CLI -> 独立标定与留出验证 -> 正式参数端到端实渲 -> 共享数据整理 -> 回归测试 -> 双语文档/索引/链接 -> 自审。只有遇到第 15 节列出的真正阻塞才停止。

- **完成闸门：** 执行者完成第 14 节清单后，必须由**主代理独立验收**（审查、独立离线复测和/或证据核查、反馈复验）。只有通过独立验收后才能宣布任务完成；执行者报告"可供独立验收"，绝不自称"主代理已验收"。
- **不得替代证据：** 推导预测、数值 kernel 结果、外推或离线单元测试**不能**替代要求的实测，必须在数据和文档中标注为推导；"未测量"必须保持可见。
- **不无故重复渲染：** 能用已有 EXR/PFM/日志离线回答的问题不重渲；只为真正缺口补测，不因方便重复已有渲染集。授权只针对一个渲染器时，绝不启动其他渲染器。
- **不自动扩范围：** 补一个缺口不授权无关材质、GI、GPU、其他版本、重渲冻结引擎或新研究问题。确需扩范围先询问；否则自动继续。
- **用户禁止渲染时：** 完成所有授权离线/代码/文档工作，并在数据/文档/验收报告将每个缺口标为 `render_forbidden_unmeasured`，不得伪造通过，并按阻塞升级验收标准。

## 2. 范围、授权与渲染预算

渲染前先在任务本地临时工作目录（由 Git 忽略，不写入正式文档）写明确范围说明，包含：

1. 目标渲染器、插件、Maya/渲染器版本、平台、CPU/GPU 模式及范围内灯型/模式。
2. 授权动作：仅离线、标定渲染、指定缺口补测、异常修复复测、或禁止渲染。
3. 明确排除在本轮之外的冻结引擎/数据（如 Arnold/Redshift/V-Ray 基线）。
4. 可复用已有运行目录/EXR/PFM 及哈希；缺口清单与计划新增帧数。
5. 预期验收证据（共享数据字段、文档、测试、日志）。

不得重渲冻结引擎或重复已完成帧。超出计划缺口清单新增的每帧渲染都需记录具体失败/不确定原因。

## 3. 版本、隔离、CPU 上限与启动前/运行中核验

每次 CPU 渲染测试（探测、标定、预览、验证、验收）必须：

- 在构建报告与运行 manifest 固定准确的 Maya/渲染器/插件版本；写入运行输出前拒绝不支持的 Maya/渲染器版本；记录实际 `mayapy`/渲染可执行版本；
- 使用隔离 `MAYA_APP_DIR`/临时 profile 目录；绝不写用户偏好、源场景或只读参考场景；渲染前后校验源场景 SHA-256 不变；
- 限制 **单任务 20 线程**，**同机并发合计不超过 20 线程**；渲染任务顺序执行；
- **启动前核验：** 将线程限制写入隔离场景/进程（RenderMan：渲染前钩子追加 `-numThreads 20`），然后在启动渲染前从构建报告回读钩子/设置；
- **运行中核验：** 监控每条渲染日志并核实实际渲染器线程行（RenderMan：`Rendering with ... 20 render threads`）；观测超过 20 立即终止进程树；缺少该行则运行失败。逐帧记录观测值；
- 若启动前或运行中无法确认线程限制，**暂停所有新渲染并反馈阻塞**；不得依赖默认值或假设设置生效。

示例证据：构建报告 `renderer_settings.thread_limit=20` 与渲染前钩子回读；逐帧 `observed_render_threads`；审计对象 `all_logs_20_render_threads`、`thread_preflight_verified`（见 `data/provenance.json#renderers.renderman.supplementary_renders`）。

## 4. 基线冻结与历史对照

- 除明确纳入范围外，已有公共渲染器数据/系数视为冻结。生成新数据前记录冻结文件与历史输入哈希快照。
- 共享数据变更必须为新渲染器追加命名空间节；使用 `git show HEAD:<file>` 离线核对共享文件与配置中的全部历史键/值/系数未变（见第 10 节）。
- 旧结果以显式历史对照保留（`historical_before_*`、`previous_status`），不得静默改写；提供修正前后表格对照历史回归/替换。
- `AGENTS.md` 是唯一中文单文件规则，必须保留用户已有改动，并作为本指南的强制入口。

## 5. 灯光属性、默认值、实际发光尺寸与面积语义

换算参数前必须测量/回读新节点默认值与真实几何行为：

1. 记录新建节点属性与枚举/默认值（intensity/exposure/normalize/areaNormalize/units/color；是否存在 width/height；由 transform 还是 shape 控制）。
2. 从成对实验室几何/数值 kernel/测量确定**物理发光矩形**约定，不能只看 transform scale。RenderMan 案例：Arnold `aiAreaLight` 物理边长 = `2 × transform scale`；`PxrRectLight` 物理边长 = `1 × transform scale`；因此同 scale 换算需 `xy = 2 × 源 scale`、`z` 不变（或明确等价物理映射）。
3. 区分**参考面积**（源/Arnold transform scale 名义面积 `width_cm × height_cm`，`area_cm2=1` 参考灯）与**物理面积**（`reference_area × (multiplier_x × multiplier_y)`；RenderMan 因子 4）。将映射写入渲染器配置/数据（`scale_multiplier`、`reference_area_to_physical_area_factor`）。
4. 绝不重复补偿：几何只应用一次尺寸映射，曝光/强度只应用一次面积因子；CLI 若接受 `--physical-area-cm2`，只用逆映射转回一次并拒绝同时提供参考面积和物理面积。测试中使用 `model.convert` 与 `model.to_arnold_equivalent` 往返核对。
5. 明确面积幂 `p`（`1` 面积敏感/辐亮度族 vs `0` 归一化）与 `area_basis`；从构建场景回读实际 `scale`、`areaNormalize`、`exposure`、`intensity`，与请求 case 及物理/参考面积元数据比较。
6. 不得假设物理归一化模式已验证物理缩放/default 模式：各模式公式与面积因子必须分别推导并实测。

## 6. 适配器、注册、配置、CLI 与旧命令兼容

- 增加渲染器配置（`config/renderers/<id>.json`）并由 registry 校验；声明能力、灯型、节点/属性映射、强度模型、模式、面积行为、标定来源、渲染器设置、线程保护和 `plugin.maya_versions`。不应被旧命令默认选中的新/实验渲染器声明 `experiment_opt_in: true`。
- 实现五个适配器可调用对象（`create_light`、`configure_light`、`create_receiver_material`、`wire_dome_hdri`、`configure_renderer`）；特殊运行时钩子放入小型共享支持模块。
- 仅具备换算能力和标定证据才注册换算 token；模式状态（`measured_validated` / `derived_unverified` / `not_measured`）与 `previous_status` 必须能通过 registry `calibration_status`、`mode_config`、`renderers --json` 与数据看到。
- CLI：保留旧参数与语义；必要时新增显式互斥面积参数；JSON 输出包含元数据/状态；歧义组合返回非零退出；绝不改旧 token 值（`arnold`、`redshift`、`vray`、`redshift_normalized`）。
- 旧命令兼容：默认实验/case 选择排除 `experiment_opt_in` 渲染器；必须显式 `--renderers <id>`；不匹配的 Maya 版本在写入输出前失败；旧脚本再生成共享文件不覆盖其他渲染器命名空间；测试必须证明。
- 每个生成的 case 列表必须校验，覆盖/删除运行目录前拒绝非运行目录及位于待删目录内的输入。

## 7. 独立标定与留出验证

- 独立标定原生强度/曝光规律与各模式面积行为（实验室参考几何，如 1×1 cm 灯/漫反射接收面、仅直接光、固定采样、无色调映射线性 EXR）。报告过原点与自由幂律残差、指数、曝光底数、尺寸探针。
- 跨渲染器常数只能由实测锚点值 + 明确几何约定推导；保留推导标注（如数值 Lambert kernel 比 `C_R/C_A`）；绝不在没有面积/参考映射和直接验证的情况下把归一化模式常数复制到 default/非归一化模式。
- 留出验证档位/拆分**不得落在标定网格上**；case 输入发布后冻结。历史同尺度验证与尺寸对齐换算验证分开记录（RenderMan `scope_status=historical_same_transform_scale_1x1_lab_validation`）。
- 正式参数必须实际渲染测试（见第 8 节）：验证正式曝光常数，而不仅是源曝光预测；预测与实测列分开保留。

## 8. 正式参数端到端实渲

能力被接受前必须用**正式换算路径**在真实场景端到端执行：

- 用正式映射构建场景（不手工打补丁例外）：scale 回读满足 `xy = 2×reference`、`z=1`、`areaNormalize` 正确、换算曝光与 `model.convert` 一致；通过回读与源场景哈希核实。
- Area 灯按能力矩阵验证：至少多面积/长宽比（参考与物理元数据）、距离与入射角扫描；两模式都提供时分别验证归一化与 default；实景单灯与全灯合灯（可加性/隔离）。有效旧帧可复用；只补缺失缺口。
- 声明能力时 Dome 验证常量颜色、指定 HDRI 亮度/曝光线性与方向基线。
- 原始 EXR/PFM/日志保留在忽略运行目录；将哈希、观测均值、相对误差、空间 Pearson/缩放残差、可加性/隔离及逐运行审计写入共享数据。绝不提交原始渲染输出。
- 出现异常不得接受或隐藏：按第 13 节定位、修复并复测受影响最小集合。

## 9. 能力矩阵与适用性

每项能力记录为 `measured`、`derived`、`not measured`、`not applicable` 或 `render_forbidden_unmeasured` 并说明范围限制：

| 能力 | 声明时最低证据 | RenderMan 示例状态 |
|---|---|---|
| 原生强度/曝光与默认值 | 实验室 1×1 标定、拟合、探针、新建节点回读 | 实测（历史同尺度实验室） |
| 归一化模式尺寸对齐换算 | 留出正式曝光 + 真实尺寸/几何/实景 | 实测验证 |
| default/非归一化模式 | 多面积真实尺寸 + 几何/尺寸映射，独立因子/状态 | 实测验证（未做实景 A–D default 渲染） |
| 几何面积/距离/入射角 | 两模式修正后完整扫描 | 实测验证（16 帧） |
| 实景单灯/全灯与隔离 | A–D 条件、可加性、intensity-zero vs hide | 实测验证（formal A–D 4 帧；受控 16 帧复用） |
| Dome 常量/HDRI/方向 | 常量/彩色/HDRI 拟合、偏航基线对比 | 实测（若声明能力） |
| GI/PBR/贴图/遮挡/动画/多相机/GPU/XPU | 另行授权专项研究 | 未测量 / 不适用 |

若某项对当前渲染器/灯型不适用或未授权，明确标注；不得强行宣称未测结论或从文档悄悄省略。

## 10. 共享数据、可复现再生成与历史兼容

- 新渲染器数据以命名空间追加到现有公共文件（如 `mapping.json#renderers.<id>`、`calibration_fit.json#per_renderer.<id>`、`validation.json#renderers.<id>`、`area_geometry.json#renderers.<id>`、`area_modes.json#renderers.<id>`、`dome_calibration.json#renderers.<id>`、`real_size_validation.json#renderers.<id>`、`real_scene_validation.json#renderers.<id>`、`provenance.json#renderers.<id>`）；case 列表可追加或存于命名空间 `cases`。优先不保留渲染器独立数据 JSON；仅确实独有的研究证据可作为有记录的例外独立文件。
- 每个生成/分析脚本再运行时必须保留未知渲染器命名空间与 case 条目（使用共享合并助手）；必须有测试。历史字段/数值/系数/语义保持逐值兼容；用离线 Git HEAD 子集检查核验：
  ```powershell
  git show HEAD:data/mapping.json
  # 递归检查：HEAD 中每个 dict/list/leaf 仍存在且未变；仅追加新键
  ```
- provenance 记录数据来源、冻结输入哈希、运行数量、线程/回读审计、复现脚本与命令、验证范围。正式数据/文档不含临时/输出目录路径或本机绝对路径；使用稳定相对链接或占位符。
- 提供从共享数据/配置再生成 case（如 `scripts/renderman_supplement_cases.py --out-dir <case-dir>`）与带占位符的离线整理命令；不依赖预先存在的临时文件。

## 11. 实测与推导区分标注

- `measured_validated`：存在直接渲染证据并通过验收指标（包含运行数量、回读、日志、修正前后）。
- `derived_unverified`：仅有计算/推导（数值模型、外推、由另一模式预测）且无直接对应渲染；可作为过渡标注，但不得表述为实测，只有授权测量才能关闭。
- `not_measured` / `not_applicable`：在验证范围明确记录；含禁止渲染缺口（`render_forbidden_unmeasured`）。
- 状态由推导转为实测时保留 `previous_status`/历史节；同步更新 `validation_scope`、全语言文档与测试。离线测试/单元测试只验证代码/数据一致性，绝不能替代渲染。

## 12. 误差口径与可判定验收标准

默认口径：无色调映射浮点 EXR（或未裁剪/色调映射转出的 PFM）全画面线性平均亮度 `0.2126 R + 0.7152 G + 0.0722 B`；报告全画面均值、相对差 `(测试/参考 − 1)×100%`、逐通道、空间 Pearson、缩放平均绝对残差、可加性 `D−(A+B+C)` 与隔离。明确分辨率、采样数、直接光/GI 状态与分母。

基准验收阈值（只有在实测证据下才可收紧；偏差需明确依据与限制）：
- 标定拟合最大相对残差 ≤ `0.01%`（尽力更低；RenderMan `1.7e-7`）；自由幂律指数在记录的拟合误差内接近期望；
- 各模式尺寸对齐相对冻结参考的平均亮度误差在能力范围内 ≤ `0.05%`（RenderMan 正式真实尺寸最大 `0.0332%`、正式实景最大 `0.0262%`），空间 Pearson ≥ `0.999`（RenderMan ≥ `0.9997`），缩放平均绝对残差 ≤ `0.02`（RenderMan ≤ `0.011`）；
- 修正几何扫描最大绝对误差 ≤ `0.02%`（RenderMan ≤ `0.00665%`）并记录实测减数值模型残差；
- 回读/审计布尔量全真：预检线程限制、20 线程日志、`z=1`/`xy=2×reference`（或配置映射）scale 一致、areaNormalize 匹配、曝光匹配、单一映射无重复补偿、源场景不变；
- 可加性平均绝对残差符合采样量级；隔离不超过声明噪声阈值；通道一致无残余色彩管理差异。
- 阈值依据必须由噪声/模型残差与观测数据解释；每个失败都要定位与记录；不得仅为通过而放宽阈值。

## 13. 异常定位、修复与复测闭环

标准顺序：检查场景/构建报告回读与原始 manifest -> 核对 scale 映射/areaNormalize/exposure/intensity 与单一映射 -> 分解尺寸/曝光/几何因素（控制运行）-> 对比数值 Lambert kernel/解析期望 -> 检查 PFM/EXR 统计与日志 -> 定位代码/数据/文档/测试原因 -> 修复 -> 只重渲最小受影响集合（需授权并保持 20 线程保护）-> 重新整理共享数据 -> 重跑离线测试/审计 -> 更新双语文档与 provenance。案例：RenderMan 旧单一 `k=1.0358569` 吸收了 2× vs 1× 物理边长差；通过尺寸对齐修正 + 补测 default/几何/正式曝光渲染闭环。记录失败 case、根因、修复、复测数值与剩余限制；未解决异常是阻塞，不是通过。

## 14. 独立验收清单与证据模板

执行者自检（交主代理前必须全部完成）：

- [ ] 已记录范围/授权/预算；未触碰冻结引擎或重复渲染；禁止渲染缺口已标记。
- [ ] 版本/隔离/20 线程启动前与运行中日志核实；源场景哈希不变；无并发超线程。
- [ ] 新建默认值、物理尺寸约定、参考 vs 物理面积、尺寸映射与 CLI 互斥测试；无重复补偿；回读匹配。
- [ ] 适配器/注册/CLI/opt-in/旧命令兼容与共享数据再生成保留其他渲染器；Git HEAD 历史子集检查通过。
- [ ] 两模式独立标定并在留出/正式渲染验证；推导 vs 实测标注正确；共享命名空间含哈希/审计证据。
- [ ] 按适用性完成全部修正能力矩阵；单灯/全灯/可加性/隔离与 Dome（若适用）闭环；异常修复复测。
- [ ] 双语文档/索引/链接/AGENTS 入口更新；无临时路径/标识；`python -m unittest discover -s tests` 通过；未要求不提交。
- [ ] 向主代理提交可供验收报告：准确命令、数值、日志/证据相对路径、误差、限制、剩余独有文件清单。

证据模板（写入任务输出，不写入正式文档）：

```json
{
  "renderer": "<id>", "versions": {"maya": "<version>", "renderer": "<version>"},
  "scope": {"authorized": "offline|calibration|supplementary|none", "frozen": ["arnold", "redshift", "vray"], "gaps_closed": []},
  "thread_audit": {"limit": 20, "preflight_readback": true, "logs_20_threads": true, "observed": [20], "run_count": 0},
  "size_semantics": {"physical_edge_multiplier": 1.0, "reference_to_physical_area": 4.0, "scale_readback_ok": true, "no_double_compensation": true},
  "calibration": {"mode_status": {"default": "measured_validated|derived_unverified|render_forbidden_unmeasured", "normalized": ""}, "fit_max_rel_pct": 0.0},
  "measurements": {"before_max_abs_pct": 0.0, "after_max_abs_pct": 0.0, "geometry_max_abs_pct": 0.0, "real_scene_A_to_D_pct": {}, "spatial_pearson_min": 0.0},
  "regeneration": {"scripts": [], "shared_data_paths": [], "git_head_legacy_check": true},
  "tests": {"command": "python -m unittest discover -s tests", "result": "OK", "count": 0},
  "limits_and_blocks": [], "ready_for_independent_acceptance": true
}
```

随后主代理独立验收：审查源码差异，独立重跑离线测试/Git HEAD 检查/数据审计，检查渲染证据/日志，接受或给出具体反馈清单要求复验。

## 15. 阻塞升级与不适用项

仅以下真正阻塞才升级：无法在启动前/运行中核实线程限制；许可/场景/工具不匹配；缺少渲染授权或禁止渲染；异常定位需要扩大范围或额外未授权渲染；冻结参考损坏/缺失；在约定范围内无法满足验收标准。升级时提供阻塞项、已尝试证据、最小所需决策。不得为写脚本/测试/文档或执行已授权顺序渲染等常规步骤逐项等待用户推动。能力矩阵项若不适用须写 `not applicable` 及理由（如渲染器无 Dome 灯），不得静默省略；只有禁止渲染时才写 `render_forbidden_unmeasured`。

## 16. 可运行示例与卫生检查

```powershell
# 离线检查（不渲染）
python -m unittest discover -s tests
python -m light_lab renderers --json
python scripts/renderman_supplement_cases.py --out-dir <rm-supplement-cases-dir>
# RenderMan 正式闭环示例（顺序执行、显式 opt-in、20 线程预检/日志保护）
python scripts/run_experiment.py --phase custom --cases-json <rm-supplement-cases-dir>/real_size_size_aligned_default.json --renderers renderman --renderman-area-normalize false --maya-version 2027 --scene-profile real_cm --out-dir <rm-real-size-default-aligned-run> --width 256 --height 256 --overwrite --build-timeout 300 --render-timeout 300
python scripts/run_renderman_real_scene.py --source-scene <path-to-light_conversion_reference.ma> --out-dir <rm-real-scene-formal-run> --historical-arnold-renders <path-to-historical-arnold-exr-dir> --overwrite
# 交付前必需审计
python scripts/analyze_renderman.py --help
```

交付前核实：每份正式文档有英文/中文配对且链接/标题/结构/数值一致；正式目录无临时路径、本机绝对路径或临时任务/阶段标识；共享数据通过 Git HEAD 历史子集检查；全部测试套件通过；未启动未经授权的新渲染。
