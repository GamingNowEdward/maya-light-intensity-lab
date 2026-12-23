# 渲染器配置与接入说明

[English](RENDERERS.md)

仓库通过配置统一查询渲染器知识，并把实测标定数据与配置分离。核心模块在实验生成、场景构建、渲染调度、基础分析及面积强度换算中不再按渲染器名称分支。

## 1. 架构

三类概念保持分离：

| 概念 | 位置 | 示例 |
|---|---|---|
| 渲染器 | `config/renderers.json` + `config/renderers/<id>.json` | `arnold`、`redshift`、`vray` 或新渲染器 |
| 灯型 | 渲染器配置中的 `lights` | `area`、`dome`（可只支持其中一种） |
| 工作模式 | 渲染器配置中的 `modes` | 归一化开关、单位模式、旧版换算变体 |

职责划分：

- [`config/renderers.json`](../config/renderers.json)：索引各渲染器配置、声明换算 token、共享场景 profile、Area 真实尺寸形状及 Dome 实验材料/方向角度。
- `config/renderers/<id>.json`：描述节点类型、属性、插件与渲染调度标记、强度模型、面积行为、实验网格、渲染器设置和能力。
- [`light_lab/registry.py`](../light_lab/registry.py)：统一只读查询层；校验配置、解析 token/模式、回答能力与校准状态、提供有效强度语义并加载实测标定数据。
- `light_lab/adapters/<id>.py`：用五个函数接口隔离少量渲染器专属 Maya 操作。
- `data/`：仍是实测常数的唯一存放位置。`data/mapping.json` 为历史实测格式；新渲染器可在配置中引用独立的标定数据文件。

可将 `LIGHT_LAB_RENDERERS_CONFIG` 设为另一个 manifest 路径（或包含 `renderers.json` 的目录），以加载仓库外配置树或测试夹具。

## 2. 配置参考

### 2.1 Manifest（`config/renderers.json`）

schema 必须为 `maya_light_lab_renderers_v1`。

- `renderers`：有序 `{renderer_id: 相对配置路径}`；`registry.renderer_ids()` 与历史 case 生成保持该顺序。渲染器 ID 必须是规范的小写标识符，匹配 `^[a-z][a-z0-9_-]*$`（以小写字母开头；拒绝路径分隔符、点、空白、shell 标点及其它危险字符），且各渲染器配置的 `id` 必须与 manifest 键一致。三款内置 ID 与虚拟测试 ID 保持有效。
- `tokens`：有序 `{token: {"renderer": id, "mode": mode}}`；原有 `arnold`、`redshift`、`vray`、`redshift_normalized` 保持不变。只有具备换算能力并有标定数据来源的模式才在此注册 token。
- `scene_profiles`：合成场景共用的几何参数（`receiver_size`、`camera_position`、`orthographic_width`、`light_position`、裁剪面）。
- `area_experiment.real_size_shapes`：真实尺寸 Area 实验共用的 label/宽/高形状列表。
- `dome_experiment`：共用 `default_hdr_color_space`、材料/颜色列表、方向 yaw 与方向相机参数。

### 2.2 渲染器配置（`config/renderers/<id>.json`）

schema 必须为 `maya_light_lab_renderer_v1`。

| 字段 | 含义 |
|---|---|
| `id`, `display_name` | 渲染器标识与显示名 |
| `adapter` | 实现适配器接口的 Python 模块路径 |
| `plugin.name` | 加载渲染器时使用的 Maya 插件名 |
| `plugin.render_command` | 传给 `Render.exe -r` 的 token（默认等于渲染器 id） |
| `plugin.render_one_frame_per_process` | 是否每帧独立进程渲染（Redshift 使用） |
| `capabilities` | 按能力列出灯型：`lights`、`experiment`、`analysis`、`conversion`。`lights` 必须是非空、无重复且与 `lights.<kind>` 键完全一致的列表；`experiment`、`analysis`、`conversion` 中列出的每个灯型都必须属于这些受支持灯型。 |
| `default_mode` | 未显式指定模式时使用的模式 |
| `modes.<name>` | `options`、`area_behavior`（`type`：`normalized`/`scaled`/`unknown`；`area_power`：`0`/`1`/`null`）、`capabilities`（`experiment`、`conversion`）及可选 `calibration_key` |
| `lights.<kind>` | `node_type`、`creation`（`shading_node` 或 `transform_node`）、命名字段、`attributes`、`intensity_model`、`configure` 的静态/选项/必需属性与回读列表；Dome 另有 `yaw_baseline_degrees`、颜色通道与方向回读属性 |
| `receiver_material` | 接收材质节点类型、创建方式、必需/可选参数（`"albedo"` 占位符）与输出属性 |
| `renderer_settings` | 实验用渲染器选项节点/设置（由适配器使用） |
| `build_cli` | 可选：规范选项到旧构建 CLI 参数的映射（`arg -> type`） |
| `experiment.area` / `experiment.dome` | 每个渲染器的实验网格、探针点、ID 模板、真实尺寸输入、归一化模式与方向模板 |
| `calibration` | 数据来源说明：`format`（`mapping_v2` 或 `scales_v1`）与相对项目/配置根目录的 `file` 路径 |

强度模型同时描述原生有效强度公式与 Maya 属性名：

```json
{
  "intensity_model": {
    "type": "intensity_exposure",
    "intensity_attr": "gainAttr",
    "exposure_attr": "expAttr",
    "exposure_base": 2.0,
    "supports_split": true
  }
}
```

`type` 为 `intensity_exposure` 或 `intensity_only`；`exposure_ignored_when` 可描述上下文例外（用于 Redshift Dome HDRI Shader 模式）。Area 模式通过 `area_behavior` 声明亮度是否随灯面积缩放；本文件不写实测比例系数。

### 2.3 实测标定数据

历史渲染继续通过 `mapping_v2` 格式读取 [`data/mapping.json`](../data/mapping.json)，兼容键包括 `redshift_default`、`vray_default`、`redshift_normalize_true`、`arnold_normalized`。`data/mapping.json` 中的历史数据未改写。

新渲染器无需改代码即可加入实测数据：

```json
{
  "schema": "maya_light_lab_calibration_scales_v1",
  "scales": {
    "default": {"arnold_per_effective": 2.5}
  }
}
```

在渲染器配置中写 `"calibration": {"format": "scales_v1", "file": "data/calibration_<id>.json"}`，并在可换算模式上设置 `calibration_key`。面积幂次来自模式的 `area_behavior`，系数来自该数据文件。

### 2.4 未校准渲染器

只要配置与适配器可加载，即使标定数据文件不存在或模式 `capabilities.conversion: false`，渲染器仍可用于实验：

- case 生成、场景构建、渲染调度和基础分析使用配置的模式/强度模型；
- `light_lab.model` 面积换算会依次检查能力、模式换算能力、标定来源与数据；缺失时抛出带 “not calibrated for conversion” 原因的 `ValueError`，不会猜测常数。

### 2.5 只支持一种灯

渲染器可以只定义 `lights.area` 或只定义 `lights.dome`，并在 `capabilities.lights` 中只列出该灯型。构建器与生成器通过 `registry.supports_light()` 判断：对缺失灯型的显式查询/生成会清晰报错，默认 case 生成只选取支持该灯型的渲染器。

## 3. 适配器接口

每个适配器模块提供五个可调用对象：

```python
def create_light(cmds, renderer_cfg, kind): ...
def configure_light(cmds, renderer_cfg, kind, transform, shape,
                    options=None, color=None): ...
def create_receiver_material(cmds, renderer_cfg, receiver,
                             albedo=0.5, name="receiver_mat"): ...
def wire_dome_hdri(cmds, renderer_cfg, transform, shape,
                   hdr_path, color_space, options=None): ...
def configure_renderer(cmds, renderer_cfg, width, height, frame_count): ...
```

内置 [`light_lab/adapters/arnold.py`](../light_lab/adapters/arnold.py)、[`redshift.py`](../light_lab/adapters/redshift.py)、[`vray.py`](../light_lab/adapters/vray.py) 都很薄：节点创建、属性赋值、材质创建与回读主要由 [`light_lab/maya_util.py`](../light_lab/maya_util.py) 的配置驱动公共助手完成；真正特殊的 Maya 操作（渲染器选项节点创建、HDRI 连线、少见属性差异）留在适配器中。

## 4. Registry 查询 API

常用查询：

```python
registry.renderer_ids()                 # 已注册渲染器（可传 kind="area"）
registry.token_names()                  # 换算 token（保留旧名称）
registry.resolve_token("redshift_normalized")
registry.supports_light("vray", "area")
registry.supports("vray", "conversion", "area")
registry.mode_config("vray", "units_2")
registry.area_behavior("redshift", "default")
registry.intensity_model("arnold", "dome")
registry.light_config("redshift", "dome")
registry.capabilities("vray")
registry.adapter("vray")
registry.plugin("vray")["name"]
registry.render_command("vray")
registry.render_one_frame_per_process("redshift")
registry.effective_intensity("redshift", 1.0, 1.0, kind="area")
registry.calibration_status("redshift")
registry.is_calibrated("new_renderer")
```

`python -m light_lab renderers [--json]` 输出当前配置摘要；旧 CLI 命令 `convert`、`constants`、`effective` 保持兼容。

## 5. 通用流程

- **实验生成**：[`light_lab/experiments.py`](../light_lab/experiments.py) 提供 `area_pilot_cases`、`area_calibration_cases`、`area_real_size_cases`、`dome_illumination_cases`、`dome_orientation_cases`。`light_lab.cases` 保留旧 phase 名（`pilot`、`calibration`、`real_size` 与固定 `validation_cases.json`），并让通用 Area case 由配置驱动。`scripts/generate_dome_cases.py` 由配置驱动，支持可选 `--renderers` 子集。
- **场景构建**：[`maya_build.py`](../light_lab/maya_build.py) 与 [`dome_build.py`](../light_lab/dome_build.py) 通过 registry 获取渲染器 id、节点/属性名、强度模型、场景 profile 与模式选项，再调用已加载适配器；新增渲染器无需修改构建器。
- **渲染调度**：[`light_lab/dispatch.py`](../light_lab/dispatch.py) 按 registry/插件标记（`render_command`、`render_one_frame_per_process`）生成场景构建命令与渲染计划；`scripts/run_experiment.py` 与 `scripts/run_dome_experiment.py` 使用它。两者的默认 `--renderers` 只选取同时具备对应实验能力（Area 或 Dome）且在所选 case 列表中至少有一个 case 的渲染器：`probe_redshift_default` 与 `calibration_redshift_normalized` 因此默认仅 `redshift`，只含一个渲染器的 Dome case 列表也默认仅该渲染器。显式列出的渲染器若缺少该能力或没有匹配 case，会在写入任何运行输出前报错。[`light_lab/maya_tools.py`](../light_lab/maya_tools.py) 严格按 `--maya-version 2024|2027`（默认 `2024`）解析 Windows 工具，支持显式 `--mayapy`/`--render-exe`/`--maya-env`/`--oiio` 覆盖且不做跨版本回退。三个无头运行器（`run_experiment.py`、`run_dome_experiment.py`、`run_lookdev_test.py`）在创建或覆盖运行目录前完成全部前置检查（参数、按目标版本解析工具、完整 case 读取与有效性（含安全 ID 与有限数值字段）、渲染器匹配、工具与构建脚本存在性、在隔离临时 profile 中探测实际 `mayapy` 版本、Dome HDRI 存在性与检查（缺失/不可读文件及非零、超时或执行失败的 `oiiotool --info` 均在覆盖前失败）及覆盖/输入检查）：`--overwrite` 只删除带标记的 `.light_lab_run` 运行目录，拒绝非运行目录，也拒绝 case JSON、HDR 输入或 lookDev 源场景位于待删除目录内的情况。manifest 记录请求/实际 Maya 版本及解析出的工具；`run_experiment.py --extract-only` 原地读取已有运行目录，不做渲染前置检查、Maya 探测或删除。与独立 `light_lab.extract` 相同，未指定 `--maya-version` 时沿用 manifest 记录版本（无版本旧 manifest 默认 2024），显式版本与 manifest 冲突时在任何输出写入前失败，并仍接受 `--oiio` 覆盖工具路径。
- **提取与基础分析**：[`extract.py`](../light_lab/extract.py) 与 [`analysis.py`](../light_lab/analysis.py) 从配置的强度模型推导原生有效强度与两参数行为；`fit_through_origin`、`fit_free_law`、`calibration_report` 可用于已注册渲染器。`calibration_report` 在测量列表为空、过滤后无有效记录（要求 `role == "calibration"` 且 `light_scale == 1.0`）、显式 `renderers` 选择为空或所选渲染器无有效记录时抛出 `ValueError`；单一及子集选择保留原有常数与数值。
- **Area 强度换算**：[`light_lab/model.py`](../light_lab/model.py) 通过 registry 解析 token、校验拆分支持/`area_behavior` 并从标定数据读取系数；保留全部旧接口与精度（`redshift_normalized`、`load_mapping`、`convert`、`split_effective`、`params_for_arnold_equivalent`、`--area-cm2`）。

## 6. 接入新渲染器

1. 新增 `config/renderers/<id>.json`，并在 `config/renderers.json` 中登记。
2. 新建 `light_lab/adapters/<id>.py`，实现上述五个函数（尽量复用 `light_lab.maya_util`）。
3. 声明支持的灯型、模式与 `area_behavior`；只列出实际支持的模式。
4. 若要参与实验，在 `experiment.area` 和/或 `experiment.dome` 中填写网格/模板，必要时补充共享 manifest 段；不要写入实测常数。
5. 只有具备换算能力且有实测标定数据的模式才注册换算 token；未校准模式可仅用于实验，或让 `calibration_status` 在数据就绪前返回未校准。
6. 离线验证：
   - `python -m unittest tests.test_renderer_registry` 通过临时虚拟渲染器（仅 Area 与仅 Dome）覆盖 registry 查询、实验生成、场景构建助手、渲染计划、基础分析、面积换算，以及未校准拒绝换算和加入 `scales_v1` 数据后生效的路径。
   - `python -m light_lab renderers` 可查看新渲染器/模式。
   - `python -m unittest discover -s tests` 运行全部兼容回归。

真实渲染时可用通用实验助手生成 case，或利用现有 `--phase custom --cases-json`，再按 [RENDERING_zh.md](RENDERING_zh.md) 的无头流程执行。lookDev、几何与 Dome 专项分析脚本仍面向三款原始渲染器及其历史数据格式；通用扩展不要求改动它们。

## 7. 兼容性与剩余边界

- `data/mapping.json`、`data/native_defaults.json`、验证/测量文件及全部历史结果数据未改动。
- 旧 token、CLI 参数、模块常量（`RENDERERS`、`RENDERER_TOKENS`、`TWO_PARAM_TOKENS`、`MAPPING_PATH`、`SPLIT_MODES`）与历史函数签名保持可用。
- `build_cli` 为原始渲染器保留旧构建参数（`--arnold-normalize`、`--redshift-normalize`、`--redshift-units`、`--vray-units`）；新渲染器默认使用其默认模式选项，除非配置旧参数映射。
- lookDev 派生构建与专项分析脚本（`lookdev_build.py`、`build_curated_data.py`、`analyze_real_size.py`、`analyze_area_*.py`、`analyze_dome_calibration.py`、`run_lookdev_test.py`）保留原有三渲染器研究与输出格式分支；`run_lookdev_test.py` 另复用共享的按版本工具解析与版本前置检查。这是为历史研究可复现性有意保留，不属于通用扩展路径。
- `mapping_v2` 兼容键只存在于标定数据提取层；新渲染器应使用 `scales_v1` 数据文件。不引入外部转换器运行时依赖。
