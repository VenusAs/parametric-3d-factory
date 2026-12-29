# Parametric 3D Factory（一句话 3D 打印件工厂）产品需求文档（PRD）

- **文档版本**：v1.1（增加草图确认与参考图）
- **项目目录**：`parametric-3d-factory`
- **产品形态**：Web 端全栈参数化 CAD 生成、DFM 可制造性校验与双格式（Binary STL + B-Rep STEP）交付工作台
- **适用范围**：产品经理、全栈研发、几何内核工程师、Prompt 工程师、QA 测试与运维团队

---

## 1. 产品定位与用户画像

### 1.1 产品愿景与核心价值主张

**Parametric 3D Factory（一句话 3D 打印件工厂）** 致力于打通“自然语言工程描述 → 可调参 CadQuery 代码 → 真实 OCCT 几何内核编译 → 制造级 DFM 质检与静力分析 → 毫米级精确 STEP 与水密二进制 STL 交付”的端到端工业级闭环。

在当前的 AI 3D 生成领域，行业普遍面临两大断层：
1. **娱乐级 Mesh 生成模型无法用于工程制造**：基于扩散模型或多视图重建的 Text-to-3D 工具生成的是拓扑混乱的多边形网格，普遍存在非水密破洞、法线反转、三角面自交、尺寸无物理量纲、孔位椭圆畸变等缺陷，既无法直接导入切片软件打印，也无法导出 B-Rep 实体进行公差配合修改。
2. **专业参数化 CAD 软件学习门槛极高**：SolidWorks、Fusion 360 或手写 CadQuery / OpenSCAD 需要深厚的机械制图与空间几何编程功底。制作一个带走线槽、装配间隙与防滑挡唇的桌沿耳机挂钩或分度圆法兰盘，往往耗费数十分钟至数小时。

**Parametric 3D Factory 的核心突破**：
- **100% 真实几何内核驱动，零内置假零件、零硬编码降级**：三栏深色 CAD 工作台支持模型生成或用户直接编写的受限 Python（CadQuery 2.8）源码。断网的 Open CASCADE Technology（OCCT）几何内核负责构建精确 B-Rep 实体。
- **双轨交付（STL + STEP + Python + JSON）**：同时交付可直接进入 PrusaSlicer / Bambu Studio / CuraEngine 切片的毫米制水密二进制 `.stl`、支持工业 CAD 二次编辑的 `ISO-10303-21` 精确 `.step`、经沙盒验证的参数化 `.py` 脚本以及包含零基三角面索引与 SHA-256 摘要的 `.json` 制造报告。
- **AI 生成与毫秒/秒级免模型调参无缝衔接**：首次自然语言生成提取独立 `PARAMS` 控件字典；后续拖动参数滑块或修改代码直接触发隔离内核重编译（0 次 LLM 调用、0 Token 消耗），实现确定性工程微调。

### 1.2 核心痛点与解决方案对照

| 传统痛点维度 | 现有方案局限（传统 CAD / 娱乐级 Text-to-3D） | Parametric 3D Factory 生产级解决方案 |
| --- | --- | --- |
| **尺寸精度与装配公差** | 网格生成模型无毫米概念，孔径与夹口无法装配 | 强制毫米制（mm）与 Z 轴向上约定，默认提取 0.3 mm 装配公差（`tolerance_mm`），`units.py` 自动核对原文显式单位换算（cm / m / inch / ° / kg）与特征计数 |
| **网格可打印性（切片门禁）** | 常见破面、悬空孤立块、零面积退化面、内部自交面 | 严苛六重门禁：单实体正体积校验、STEP 独立回读比对、水密性与一致绕序、半边顶点流形邻域（排除领结形非流形点）、CGAL 自交检测、Manifold 3D 独立核验 |
| **制造缺陷前置发现（DFM）** | 导出切片后才发现薄壁断裂、大面积悬垂或超出热床 | 内置法向射线采样壁厚分析（< 1.2 mm 告警）、非贴床 > 45° 悬垂面识别、256 × 256 mm 热床边界校核、功能尺寸射线复测，支持一键「AI 加厚 / 倒角加固」 |
| **迭代修改成本** | 每次改尺寸重新抽卡会导致整体形状漂移 | 扁平 `PARAMS` 参数字典驱动，滑块 300 ms 防抖直接重编译同一份脚本，严格保持拓扑结构一致，支持随时切入 CodeMirror 6 手改 Python 源码 |
| **执行安全性与离线隐私** | 直接执行 LLM 生成的 Python 极易引发命令注入与密钥泄露 | `api` 进程永不导入 CadQuery；`kernel` 容器 `network_mode: none`，双层 fork 一次性子进程 + 清空环境变量/文件描述符 + `libseccomp` 默认拒绝策略 + AST 白名单 |

### 1.3 核心用户画像

| 用户画像 | 典型业务场景 | 核心痛点 | 核心功能诉求 | 高频使用路径 |
| --- | --- | --- | --- | --- |
| **桌面 3D 打印创客 / 硬件极客** | 为书桌、机箱、洞洞板定制耳机挂钩、理线夹、手机支架、传感器外壳 | 会操作切片软件与打印机，但不会三维建模；网上开源模型尺寸与自家桌厚/线径不匹配 | 一句话生成带公差的结构件；拖动滑块改成自家桌面厚度立即导出二进制 STL | 输入需求/改写预设 → AI 生成 → 滑块微调桌厚与壁厚 → 检查悬垂热力图 → 导出 `.stl` 切片打印 |
| **结构研发 / 工业设计工程师** | 快速制作非标法兰盘、垫圈、测试治具、电机安装过渡板并导入主流 CAD 装配体 | 简单标准件/过渡件重复画草图耗时；需要精确 B-Rep 曲面而非三角网格，且需要初步受力评估 | 精确孔径与分度圆位置度、导出无损 STEP、查看并微调 CadQuery 脚本、快速线弹性静力估算 | 自然语言或粘贴 CQ-editor 脚本 → 核对功能尺寸实测值 → 运行 Gmsh + scikit-fem 静力热力图 → 导出 `.step` 与 `.py` |
| **高校工程实训 / 创客实验室师生** | 机械设计与增材制造课程实训、机器人竞赛快速结构迭代、参数化编程教学 | 学生初学参数化建模易遇到布尔失败、圆角崩溃、非流形报错且不知如何排查 | 直观对照自然语言、参数控件、Python 源码、编译 Traceback 与 DFM 体检报告 | 提交设计描述 → 观察 4 阶段流水线与自动修复日志 → 在线修改 Python 验证几何变化 → 导出完整 `.json` 报告 |
| **小批量柔性制造 / 维修技术员** | 产线工装夹具替换件、破损塑料件快速参数化复刻、共享标准件库按需改尺寸 | 现场无专业 CAD 工作站授权；同一母版零件需按不同工位尺寸高频派生子版本 | 管理员发布已验证共享母版，操作员无需配置或消耗大模型额度即可调参导出新规格打印件 | 打开工作台加载共享母版 → 免模型调整参数滑块（0 Token） → 校核 256 × 256 mm 热床适配 → 导出 `.stl` |

---

## 2. 端到端业务流程图

以下流程图完整刻画了从需求输入、AI 双阶段生成、双层沙盒编译、几何与功能尺寸门禁、3 轮自动自愈、AI 结构加固、免模型滑块/代码重编译到多格式交付的真实业务闭环：

```mermaid
flowchart TD
    Start(["用户进入 Parametric 3D Factory 工作台"]) --> Boot["GET /api/bootstrap 初始化签名会话与内核状态"]
    Boot --> EntryChoice{"选择输入方式"}

    EntryChoice -->|"输入自然语言或改写预设场景"| CheckLLM{"llm_configured 是否就绪"}
    CheckLLM -->|"未配置密钥"| PromptConfig["打开工作台与引擎，选择双模型接入方式"]
    CheckLLM -->|"已配置真实模型"| Stage1["阶段 1: 工程参数解析 (SPEC_PROMPT + JSON Mode)"]

    Stage1 --> Reconcile["units.py 显式单位换算与特征计数核对 (生成 spec.corrections)"]
    Reconcile --> RoutePrompt{"orthogonal_fit 直角夹具判定"}
    RoutePrompt -->|"正交直棱柱桌夹且无角度参数"| Stage2Prism["阶段 2: 生成直棱柱 CadQuery 脚本 (PRISM_PROMPT)"]
    RoutePrompt -->|"常规曲面/回转/阵列零件"| Stage2Code["阶段 2: 生成通用 CadQuery 2.8 脚本 (CODE_PROMPT)"]

    Stage2Prism --> StreamDelta["流式剥离 think 标签并实时推送 tokens 与 code_delta"]
    Stage2Code --> StreamDelta
    StreamDelta --> LoopCheck{"是否截断或 4 段重复死循环"}
    LoopCheck -->|"触发 IncompleteProgram"| RepairGate

    EntryChoice -->|"拖动工程参数滑块 (300ms 防抖)"| ModeTune["tune 模式: 跳过阶段 1 与阶段 2 (LLM 调用 = 0)"]
    EntryChoice -->|"CodeMirror 编辑器手改/粘贴代码"| ModeCode["code 模式: 跳过阶段 1 与阶段 2 (LLM 调用 = 0)"]

    LoopCheck -->|"完整脚本输出"| Stage3["阶段 3: 实体建模与编译 (独立无网 kernel 容器)"]
    ModeTune --> Stage3
    ModeCode --> Stage3

    Stage3 --> SandboxExec["双层 fork 一次性子进程 + libseccomp + AST 白名单与 audit.py 参数可达性检查"]
    SandboxExec --> BRepCheck{"OCCT 单一有效正体积 Solid 且面数 <= 8000"}
    BRepCheck -->|"语法/AST/OCCT 异常"| RepairGate{"是否为 AI 模式且修复轮次 < 3"}

    BRepCheck -->|"B-Rep 构建通过"| Stage4["阶段 4: 居中贴床 (XY 归零, Zmin=0) 并导出毫米制 STEP 与二进制 STL"]
    Stage4 --> GateValidation{"六重几何门禁 + inspection.py 功能尺寸射线复测"}
    GateValidation -->|"非水密/自交/STEP 回读超差/功能尺寸不符"| RepairGate

    RepairGate -->|"是 (第 1~3 轮自愈)"| EmitRepair["推送 SSE repair 事件 + 注入真实行号 Traceback 与 correction_hint"]
    EmitRepair --> Stage2Code
    RepairGate -->|"否 (非 AI 模式或已耗尽 3 轮)"| FailRollback["推送 SSE failure 事件 · 拒绝落盘并保留上一通过版本"]

    GateValidation -->|"全部几何门禁通过"| DFMCompute["计算 DFM 报告: 采样壁厚(<1.2mm) · 悬垂(>45°) · 256x256mm 热床 · PLA 克重与时长"]
    DFMCompute --> AtomicSave["store.py 计算 SHA-256 + SQLite WAL 事务与原子目录重命名保存"]
    AtomicSave --> PushComplete["推送 SSE complete 事件 · WebGL2 视口校核 SHA-256 并渲染新网格"]

    PushComplete --> PostActions{"用户后续操作"}
    PostActions -->|"拖动滑块或切换布尔开关"| ModeTune
    PostActions -->|"打开编辑器修改源码"| ModeCode
    PostActions -->|"存在薄壁或悬垂 >= 5% 点击 AI 加固"| ModeReinforce["reinforce 模式: 携带原规格/源码/DFM 缺陷重新执行阶段 1~4"]
    ModeReinforce --> Stage1
    PostActions -->|"切换热力图 -> 受力分析"| StressFEA["POST /api/parts/{id}/stress: Gmsh 四面体网格 + scikit-fem 静力求解渲染"]
    PostActions -->|"点击导出交付物"| ExportFiles(["下载毫米制 .stl / .step / .py / .json"])
```

---

## 3. 核心 AI 流水线与模型路由策略

### 3.1 四阶段流水线与四种构建模式分工

`backend/app/pipeline.py` 编排四个阶段。新设计与加强先经 `POST /api/plan` 完成阶段 1，交给用户核对草图、来源和尺寸。只有确认当前版本后，`POST /api/build` 才执行阶段 2 至 4。手动编译与已有模型的参数调整保持原流程。界面按真实事件更新。

| 阶段序号 | 阶段名称 | `generate`（自然语言生成） | `reinforce`（AI 结构加固） | `tune`（滑块参数微调） | `code`（代码编辑器编译） |
| --- | --- | --- | --- | --- | --- |
| **Stage 1** | **工程参数解析** | 调用模型提取 `EngineeringSpec` JSON，并经 `units.reconcile` 核对显式单位、数量与夹口选项 | 注入父版本 `spec`、`code` 与 `dfm` 缺陷指标，生成加厚壁厚或降低悬垂的新规格 JSON | `skipped`（沿用父版本工程规格） | `skipped`（沿用匹配规格或重置为“自定义零件”） |
| **Stage 2** | **CadQuery 代码生成** | 按 `orthogonal_fit` 路由 `PRISM_PROMPT` 或 `CODE_PROMPT` 流式生成脚本；失败共享 3 轮自愈预算 | 基于原代码与修订后规格重写加固版 CadQuery 脚本（带 45° 倒角/加强筋）；共享 3 轮自愈预算 | `skipped`（在 AST 层仅替换字面量 `PARAMS` 字典值） | `skipped`（直接使用编辑器提交的 Python 源码并兼容末尾单变量 `show_object` 转换） |
| **Stage 3** | **实体建模与编译** | 通过 Unix Socket 发往无网 `kernel`，在 seccomp 沙盒内执行 AST 检查、参数可达性核对与 OCCT B-Rep 求解 | 与 `generate` 相同，强制要求 `PARAMS` 与新 `spec.params` 键集合精确一致 | 在隔离沙盒中使用新参数重算 B-Rep，0 次模型调用 | 在隔离沙盒中编译用户脚本并反解字面量 `PARAMS` 生成左侧滑块控件，0 次模型调用 |
| **Stage 4** | **DFM 可制造性校验** | 居中贴床、导出并回读校验 STEP 与 Binary STL、水密/自交/Manifold 检查、功能尺寸射线复测、壁厚与悬垂计算、原子落盘 | 与 `generate` 相同，生成独立新版本 ID 供用户与加固前版本对比 | 完整重跑 STEP/STL 导出与几何门禁（若父版本启用 `intent_checks` 则继续复测功能尺寸） | 完整重跑通用几何门禁与 DFM 指标计算（不强制自然语言意图射线复测，尊重手写代码几何） |

### 3.2 模型配置变量与 Planner / Worker 路由架构

#### 3.2.1 代码库真实环境变量映射（参见 `config.py` 与 `provider.py`）

新会话若未配置模型且几何内核在线，空热床先突出「立即配置模型」，下方保留可跳过 AI 的脚本入口。配置生效后第二步高亮，光标移到「设计需求」。已有配置或私有历史的会话可以继续设计。

「工作台与引擎」始终提供 AiHubMix、OpenRouter、官方直连及自定义聚合网关。官方直连分别输入 OpenAI 与 Anthropic 密钥，另三种共用一把具备双模型权限的密钥。规划与编码模型 ID、JSON Mode 和输出上限可在「高级模型设置」调整。测试两端成功后保存，也可直接保存并标记未测试。失败不替换已有配置。清除个人配置后恢复以下服务器默认值，包括原有单模型模式。详见[模型接入](../README.md#2-双模型接入与模型分工)。

| 环境变量名 | `config.py` 字段 | 类型与约束 | 默认值 | 流水线作用说明 |
| --- | --- | --- | --- | --- |
| `LLM_ROUTING` | `llm_routing` | aihubmix / direct / gateway / single | aihubmix | AiHubMix、官方直连、其他网关或单模型 |
| `PLANNER_MODEL` | `planner_model` | str | `gpt-6.3-astra` | Step 1 空间规划、装配公差及规格纠错 |
| `WORKER_MODEL` | `worker_model` | str | `claude-opus-5-6` | Step 2 CadQuery 编写与全部自动修复 |
| `AIHUBMIX_API_KEY` | `aihubmix_api_key` | SecretStr | 空 | 服务器默认密钥，个人会话可通过工作台单独配置 |
| `OPENAI_API_KEY` | `openai_api_key` | SecretStr | 空 | 仅用于 OpenAI 官方地址 |
| `ANTHROPIC_API_KEY` | `anthropic_api_key` | SecretStr | 空 | 仅用于 Anthropic 官方地址 |
| `CLAUDE_MAX_TOKENS` | `claude_max_tokens` | int | 16384 | AiHubMix 和官方接入时 Opus 输出上限 |
| `LLM_BASE_URL` | `llm_base_url` | str | `https://api.openai.com/v1` | 仅用于兼容模式 |
| `LLM_API_KEY` | `llm_api_key` | SecretStr | 空 | 仅用于兼容模式 |
| `LLM_MODEL` | `llm_model` | str | `gpt-4.1` | 仅用于显式 single 模式 |
| `LLM_TIMEOUT` | `llm_timeout` | `int` (`10..3600`) | `360` | 单次 LLM 请求总超时秒数（连接超时固定 20s）；本机 CPU 推理可调至 `1200` |
| `LLM_STREAM` | `llm_stream` | `bool` | `true` | 控制增量输出。AiHubMix 规划和数值修复读取完整 JSON，编写脚本可流式输出。前端阶段进度仍由 SSE 提供 |
| `LLM_JSON_MODE` | `llm_json_mode` | `bool` | `true` | Stage 1 提取参数时是否携带 `response_format: {"type": "json_object"}`；不支持该字段的网关（如 Claude 兼容层）设为 `false` |
| `LLM_TEMPERATURE` | `llm_temperature` | `float` (`-1..2`) | `-1` | 采样温度；`< 0`（默认 `-1`）表示请求体省略该字段，使用网关或推理模型默认最优温度 |
| `LLM_MAX_TOKENS` | `llm_max_tokens` | `int` (`0..65536`) | `0` | 单次输出 Token 上限；`0` 表示省略该字段；需要显式上限的服务（如 Claude 或小显存 Ollama）按需设置 |
| `LLM_TOKEN_FIELD` | `llm_token_field` | `str` | `max_tokens` | 输出上限字段名，支持 `max_tokens` 或 `max_completion_tokens`（适配推理模型契约） |
| `LLM_CONCURRENCY` | `llm_concurrency` | `int` (`1..12`) | `2` | `api` 进程全局 LLM 并发信号量上限，超出时自动进入排队并向前端推送“等待模型服务空闲”状态 |

#### 3.2.2 Planner / Worker 逻辑分工路由与降级策略

在 AI 流水线架构上，系统在逻辑上将模型职责解耦为 **Planner（工程规格规划器）** 与 **Worker（CadQuery 几何编码与自愈执行器）** 两类角色：

1. **Planner 角色（对应 Stage 1 `extract()`，企业网关路由架构映射 `PLANNER_MODEL`）**：
   - **输入**：用户自然语言 `prompt` + `units.py` 预解析的显式单位字典（`explicit_units`）、显式特征数量（`required_params`）、桌夹配合参数（`assembly_dimensions_and_options`）及领域结构化提示（分度圆 `hole_pattern` / 敞口容器 `independent_dimensions` / 桌夹 `fit`）；若为 `reinforce` 模式，额外附带 `previous_spec` 与 `dfm` 薄壁/悬垂实测数据。
   - **职责**：输出满足 `EngineeringSpec` Pydantic 强校验的最小独立控制参数集 `params`、同键中文 `labels`、`tolerance_mm`、`constraints` 与 `load_kg`。
   - **确定性纠偏与容错降级**：
     - 若模型输出被截断（`finish_reason` 为 `length` / `max_tokens`），自动追加精简约束（不超过 8 个独立参数）重试 1 次；
     - 若返回 JSON 格式损坏或未通过 Pydantic 校验，携带校验错误原因自动执行 1 次 JSON 校正（鉴权/网络/超时错误绝不盲目重试）；
     - 模型返回后由 `units.reconcile()` 进行确定性后处理：自动补齐遗漏的 `_mm` / `_deg` 单位后缀，将混入 `params` 的 `load_kg` / `tolerance_mm` 剥离至顶层规格，对照原文唯一匹配数值修正单位换算偏差（如 `2.5 cm` 被模型误写为 `2.5` 时自动修正为 `25`），并在 `spec.corrections` 中完整留痕。

2. **Worker 角色（对应 Stage 2 代码生成与 3 轮自愈循环，企业网关路由架构映射 `WORKER_MODEL`）**：
   - **输入**：已锁定的 `PARAMS = {...}` 字面量头部、工程约束与公差说明、`guidance()` 动态注入的几何构造启发规则；自愈轮次额外注入 `kernel` 返回的真实 Traceback（末尾 3,400 字符）、精确出错行代码片段以及 `correction_hint()` 匹配的针对性修复指令。
   - **双系统提示词动态路由**：
     - 当 `orthogonal_fit(prompt)` 判定为纯直角正交桌夹且无任何角度参数（非 `reinforce` 模式）时，路由至专用 **`PRISM_PROMPT`**，强制基于统一坐标系六边界坐标原语 `def block(x0,x1,y0,y1,z0,z1)` 搭积木，彻底消除相对坐标偏移与悬空错误；
     - 其余所有回转体、螺旋扭转、法兰孔阵、圆角与加固场景路由至通用 **`CODE_PROMPT`**。
   - **解码死循环熔断与降级**：流式接收期间每 120 ms 执行 `repeating_tail()` 滑动窗口检测（最近 8 KiB 内出现连续 4 段完全相同的代码周期立即抛出 `IncompleteProgram` 中止连接），并在下一轮修复提示中强制要求改用 `for` 循环重写、控制在 35 行以内；若同一错误连续重复出现（`repeated=True`），自动从上下文中剔除上一轮错误代码，要求从原始规格重新编写，防止模型陷入局部错误泥潭。
   - **模型分工**　默认由 GPT-6.3 Astra 规划，Claude Opus 5.6 承担代码与最多三轮自愈。每次网络重试保持原角色。几何内核不接收厂商密钥。

---

## 4. 分模块功能需求明细表

| 需求编号 | 功能模块 | 功能名称 | 优先级(P0/P1) | 交互细节与业务规则 | 核心字段说明 | 量化验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| **REQ-01** | 自然语言工作台 | 需求输入与预设场景填充 | P0 | 新会话没有可用版本时，左栏输入框为空，占位文字提示用途、关键尺寸、开口方向、装配间隙和承重目标，并给出垫圈示例。同一会话刷新可恢复最近的可用版本。左栏提供多行文本框（上限 2,000 字符，实时显示字数统计）、「清空」按钮与 4 个预设场景按钮（耳机挂钩、螺旋笔筒、手机支架、理线夹）。点击预设仅将文本填入输入框并聚焦，绝不直接加载预置静态模型；按 `Ctrl/⌘ + Enter` 打开预览，任务运行时可点「停止当前任务」。 | `prompt` (`max_length=2000`), `mode="generate"` | 字符计数与输入严格同步；空白输入时预览按钮禁用。点击任一预设不提交需求。用户确认前不调用编程模型。 |
| **REQ-01a** | 参考图 | 多视角输入 | P0 | 新设计支持选择、拖入或粘贴 1 至 3 张图片，允许标记视角。预览时发送压缩图和文字。 | `images[].view`, `images[].data` | 不选图也能预览。选择文件时无上传，工作台不持久化图片。 |
| **REQ-01b** | 人工复核 | 先看草图再生成 | P0 | 核对可旋转草图、尺寸来源和歧义。修改参数后先重算草图，修改需求后重新预览。 | `spec.concept`, `mesh`, `approval` | 无需模型即可重算待确认草图。确认之前不新增历史或导出文件。拒绝过期、跨会话和重复确认。 |
| **REQ-02** | AI 规划流水线 | 工程规格解析与显式单位核对 | P0 | 调用模型提取中文标题、最小独立扁平参数字典 `params`、同键中文标签 `labels`、装配间隙 `tolerance_mm`（默认 0.3 mm）、功能约束数组 `constraints` 与目标载荷 `load_kg`。`units.py` 自动识别原文 `mm/cm/m/inch/°/g/kg` 与中文数量词（如“双”、“十八道”），唯一匹配但数值不符或遗漏桌厚/可关闭走线槽开关时自动校正并写入 `corrections`。 | `title`, `params` (`1..32` 项), `labels`, `tolerance_mm` (`0..10`), `constraints`, `load_kg` (`0..5000` 或 `null`), `corrections` | `1.5 英寸` 准确换算为 `38.1 mm`；`2.5 cm` 准确换算为 `25 mm`；模糊区间（如“30mm 到 55mm”）绝不强行覆盖；点击「工程规格」弹窗可查看完整 JSON。 |
| **REQ-03** | AI 编码流水线 | CadQuery 代码流式生成与实时预览 | P0 | 依据规格生成仅依赖 `cadquery as cq` 与 `math` 的脚本。流式模式下服务端自动剥离 `<think>...</think>` 思考块及 Markdown 围栏，识别代码起始声明后推送 `code_delta`，右栏代码预览区实时高亮滚动追加并统计接收字符数；检测连续 4 段重复尾巴立即熔断。 | `SSE: tokens` (`index`, `chars`, `call`), `SSE: code_delta` (`text`), `SSE: source` (`code`) | 预览区绝不出现 `<think>` 标签或 ``` 围栏符号；4 段重复块在 8 KiB 窗口内 100% 触发 `IncompleteProgram` 中止。 |
| **REQ-04** | 安全隔离内核 | 受限 AST 审计与双层沙盒 B-Rep 编译 | P0 | `api` 通过 Unix Socket 将脚本发给无网 `kernel`。`program.py` 校验首条赋值为字面量 `PARAMS`、`audit.py` 校验所有参数均可达 `result` 且无 `math.radians` 误传给角度接口；`sandbox.py` 在双层 fork 子进程内关闭多余 FD、清空环境变量、开启 `libseccomp` 白名单与 CPU/内存/SIGALRM 限额后执行 OCCT 建模，居中 XY 并置于 `Z=0`。 | `MAX_SOURCE=32768`, `MAX_PARAMS=32`, `MAX_BREP=36MiB`, B-Rep 面上限 `8000` | 任意未允许导入、下划线私有属性、文件/网络系统调用、未使用参数或输出 `!= 1` 个正体积 Solid 均 100% 拦截报错，绝不污染宿主进程。 |
| **REQ-05** | 几何质检门禁 | 双格式导出回读与六重拓扑校验 | P0 | 导出毫米制 STEP（`unit="MM"`）并独立回读，校验单一有效 Solid、体积相对误差 ≤ 0.02%、包围盒绝对误差 ≤ 0.015 mm；导出二进制 STL（线性偏差 0.025 mm，角度偏差 0.115 rad，剔除零面积退化面后重读原始字节），校验水密性、一致绕序、顶点半边单连通邻域、CGAL 零自交、Manifold 3D 状态正常，以及与 OCCT 尺寸偏差 ≤ 0.06 mm、体积相对偏差 ≤ 1.2%。 | `watertight`, `manifold`, `consistent_winding`, `vertex_links`, `self_intersections`, `step_valid`, `triangles` (`<=350000`) | 任何一项门禁失败均抛出 `GeometryFailure`，禁止落盘或覆盖旧零件；下载文件的字节长度严格等于 `84 + 50 * triangles`。 |
| **REQ-06** | 功能尺寸质检 | 成品 STL 特征射线自动复测 | P0 | 当自然语言与参数名共同明确可测特征时，`inspection.py` 直接对最终二进制 STL 发射射线复核：敞口容器总高/平底厚度/圆柱内腔直径、平行桌夹开放间隙与进入朝向、直角夹具双爪共享咬合深度、分离挂臂数量/宽度/净距/末端挡唇上翘高度、上爪自由边走线槽布尔差集体积与位置、圆盘中心通孔与分度圆均布通孔数量/孔径/等分角误差。 | `dfm.inspection` (`floor_mm`, `bore_mm`, `gap_mm`, `bite_depth_mm`, `arm_count`, `lip_rise_mm`, `slot_removed_mm3`, `through_holes` 等) | 敞口容器底被切穿、内部封闭空腔冒充开放夹口、整宽削短冒充局部走线槽、孔未钻穿或不等分等缺陷 100% 检出并触发自愈。 |
| **REQ-07** | AI 自愈闭环 | 编译报错与几何缺陷 3 轮自动修复 | P0 | 在 `generate` 与 `reinforce` 模式下，Stage 2 截断/死循环、Stage 3 语法/AST/OCCT 报错、Stage 4 几何与功能尺寸复测失败共享最多 3 轮自动修复预算。服务端提取 `part.py` 报错行源码、多实体实际坐标范围与针对性 `correction_hint` 送回模型重写，并推送 `repair` 事件供前端「编译日志」展开查看每轮 Traceback。 | `repairs` (`round: 1..3`, `stage`, `trace`), `max_repairs=3` | 单次请求最多触发 3 轮修复；若第 3 轮仍失败，返回明确 `failure` 事件且保留工作台上一个有效版本。 |
| **REQ-08** | 参数化控制器 | 动态滑块/数值框/开关与 300ms 防抖重编译 | P0 | 左栏「工程参数」根据 `spec.params` 自动渲染数值滑块+精确数字输入框（自动推导合理 min/max/step 与 `mm`/`°` 单位）及布尔拨动开关。修改停止 300 ms 后合并变更提交 `mode="tune"`，若在飞请求未完成又发生新改动则自动 `AbortController.abort()` 旧流；「重置」一键恢复该设计 `defaults` 初始值。 | `mode="tune"`, `parent_id`, `params`, `defaults` | 连续快速按键 3 次仅发出 1 次 `/api/build` 请求；`llm_calls == 0`；常规零件服务端重编译耗时 < 3 秒。 |
| **REQ-09** | 在线代码开发 | CodeMirror 6 编辑器与 CQ-editor 兼容编译 | P0 | 右栏点击「CadQuery 代码」或「打开编辑器编译 Python」打开暗色主题 CodeMirror 6 弹窗（支持 Python 语法高亮、行号、`Ctrl/⌘ + Enter` 提交、「还原」按钮与 `.py` 源码下载）。无需配置 LLM 密钥即可独立编译；自动将脚本末尾独立单变量 `show_object(part)` 安全归一化为 `result = part`。 | `mode="code"`, `code` (`max_length=32768`), `parent_id` | 编译通过后自动解析新 `PARAMS` 更新左栏滑块并关闭弹窗；编译失败在编辑器底部展示精确 Traceback 且不关闭弹窗、不丢失草稿。 |
| **REQ-10** | DFM 体检与加固 | 壁厚/悬垂/热床体检报告与一键 AI 加固 | P0 | 右栏展示体积（`cm³`）、PLA 预估耗材（`g`）、预估打印时长、包围盒尺寸、水密流形状态、采样最小壁厚（< 1.2 mm 标黄告警）、> 45° 悬垂面积占比（≥ 5% 严重告警）、256 × 256 mm 热床越界及贴床面积不足警告。当 `wall.thin` 或 `overhang.severe` 为真时出现「AI 加厚 / 倒角加固」按钮，点击触发 `mode="reinforce"` 生成新版本。 | `dfm.wall`, `dfm.overhang`, `dfm.fits_bed`, `dfm.bed_contact_mm2`, `dfm.needs_attention` | 点击悬垂面积直接联动 3D 视口切入悬垂热力图；完整报告弹窗展示 STL/STEP 双尺寸、CGAL 自交结果与功能尺寸实测明细，支持下载 `.json`。 |
| **REQ-11** | WebGL2 3D 视口 | 正交 CAD 视口、四材质、线框与尺寸投影标注 | P0 | 中栏基于 React Three Fiber 正交相机渲染真实下载的二进制 STL（浏览器端使用 Web Crypto 校验 `stl_bytes` 与 `sha256.stl`，仅做刚体坐标基旋转不缩放）。提供 256 × 256 mm 自适应抗锯齿 Shader 热床网格、4 种打印材质（工程橙带 0.2 mm 层纹衰减着色器、丝绸银、哑光炭黑、半透明树脂）、实体/线框/热力图切换（快捷键 `1/2/3`）、SVG 动态避让三维尺寸标注（`D`）、热床开关（`G`）、适应视口（`F`/双击）、六向坐标轴 Gizmo 与沉浸全宽模式（`Esc` 退出）。 | `ViewMode` (`solid` / `wire` / `heat`), `MaterialName` (`orange` / `silver` / `carbon` / `resin`) | 拖动旋转时出现连续 3 帧慢帧（> 21 ms）自动降 DPR 保流畅，松手后 1.1s 内恢复 100% 原始分辨率重绘；三个尺寸标签旋转时不与右侧工具栏重叠。 |
| **REQ-12** | 物理仿真视图 | 悬垂仰视检查与有限元（FEM）静力热力图 | P1 | 热力图模式支持「悬垂分析」与「受力分析」双子模式：悬垂分析按 `dfm.overhang.faces` 零基索引将 > 45° 非贴床三角面标红，并提供「仰视」相机快捷按钮；受力分析允许设置载荷（`0.01..5000 kg`）、固定端与力方向（`±X/±Y/±Z`），调用 `POST /api/parts/{id}/stress` 用 Gmsh 对 STEP 划分一阶四面体、scikit-fem 求解 PLA（`E=3000 MPa, ν=0.35`）线弹性静力学，提取水密外表面节点应力插值着色（色带上限取表面 P99），展示单元峰值 von Mises 应力与最大位移。 | `load_kg`, `fixed`, `direction`, `peak_mpa`, `scale_mpa`, `displacement_mm`, `surface` (`vertices_mm`, `indices`, `node_mpa`) | 载荷加倍时 `peak_mpa` 与 `displacement_mm` 严格成 2 倍线性关系（相对误差 < 0.1%）；切回实体或悬垂模式立即恢复原始 STL 网格。 |
| **REQ-13** | 多格式交付导出 | 二进制 STL / STEP / Python / JSON 完整性导出 | P0 | 顶栏常驻「导出 STEP」与「导出 STL」主次操作按钮（构建/防抖期间自动禁用防误下旧件），编辑器与报告弹窗分别提供已验证 `.py` 与完整 `.json` 下载。所有下载响应携带 `Cache-Control: private,no-store`、`X-Content-Type-Options: nosniff` 与附件文件名 `part-{id[:8]}.{ext}`。 | `GET /api/parts/{id}/file/{kind}` (`stl` / `step` / `py` / `json`), `sha256` | 下载的 `.stl` 与 `.step` 计算 SHA-256 与 `metadata.json` 中 `sha256` 100% 一致；PrusaSlicer CLI 对双格式均能 100% 比例无报错切出有效挤出 G-code。 |
| **REQ-14** | 会话与版本管理 | 签名会话隔离、私有历史、共享母版与配额淘汰 | P0 | 采用 HMAC-SHA256 签名的 `factory_session` HttpOnly Cookie 隔离各浏览器私有历史（无需注册账号；若配置 `FACTORY_PASSWORD` 则需先通过登录弹窗校验）。每次成功构建均为不可变版本，每会话保留最近 `MAX_REVISIONS`（默认 40）个私有版本与 `RETENTION_DAYS`（默认 14 天），总配额 `STORAGE_LIMIT_MB`（默认 3000 MiB）。支持管理员通过 CLI `python -m app.store <id>` 发布只读共享母版。 | `COOKIE="factory_session"`, `published` (`0` 或 `1`), `RETENTION_DAYS`, `MAX_REVISIONS`, `STORAGE_LIMIT_MB` | 会话 A 访问或删除会话 B 的私有零件 ID 返回 `404`；私有版本支持二次确认删除，已发布共享版本禁止通过 HTTP 删除。 |
| **REQ-15** | 移动端与响应式 | 桌面三栏与窄屏底部四标签自适应工作台 | P1 | 桌面端（宽屏）呈现左参数栏、中 3D 视口、右编译与体检栏三栏网格布局（顶栏 65px、底栏状态条 31px）；窄屏/移动端（如 390 × 844）自动切换为单主视图 + 底部「设计 / 3D 视口 / 编译与体检 / 引擎」四标签导航栏，无横向滚动溢出。 | `mobile` (`design` / `viewport` / `report`), `wide` (`focus-mode`) | 在 `390 × 844` 视口下 `document.documentElement.scrollWidth === 390`，三面板切换、生成与预览均无遮挡和水平溢出。 |
| **REQ-16** | 系统可观测性 | 底部引擎状态栏与系统诊断弹窗 | P1 | 底部状态栏实时显示几何引擎在线指示灯、CadQuery 版本号、双模型配置状态、热床规格 `256 × 256 mm`、当前零件三角面数、层高 `0.2 mm` 与上次构建总耗时。点击打开「工作台与引擎」弹窗展示 CadQuery/OCCT、trimesh 版本、快捷键速查与打印前核查清单。 | `GET /api/health`, `boot.kernel` (`ready`, `cadquery`, `trimesh`), `boot.model` | `kernel` 进程不可达时 `/api/health` 返回 HTTP `503`，前端状态栏亮红灯“引擎离线”并禁用生成与编译按钮。 |
| **REQ-17** | 防护与限流 | 同源 JSON 门卫、并发槽位与滑动窗口限流 | P0 | `Guard` 中间件拒绝任何 > 150,000 字节或缺失 `Content-Length` 的写请求（413），拒绝 `sec-fetch-site: cross-site` 与非 `application/json` 的 POST（403），不开放 CORS。按会话或客户端执行内存滑动窗口限流：登录 12 次/分钟、AI 生成/加固默认 30 次/小时、直接编译默认 45 次/分钟、静力分析 12 次/分钟；全局活跃构建流上限 12 个、CAD 并发信号量 2 个。 | `MAX_GENERATIONS_PER_HOUR`, `MAX_COMPILATIONS_PER_MINUTE`, `LLM_CONCURRENCY` | 超出速率限制返回 HTTP `429` 并携带精确 `Retry-After` 秒数响应头；跨域 POST 请求 100% 返回 HTTP `403`。 |
| **REQ-18** | CLI 与自动化验收 | 命令行生成、严格复编译、三引擎切片与截面计量工具集 | P1 | `tools/` 目录内置独立工程验收工具：`generate.py`（HTTP/Unix Socket 命令行生成并下载四件套）、`verify_recompile.py`（零 LLM 复编译与 `--strict-stl` 逐字节一致性校验）、`verify_slice.py`（独立无网 PrusaSlicer 容器 STL/STEP 双格式切片校验）、`verify_desktop.py`（本机 Bambu Studio / CuraEngine 刀路核验）、`measure_sections.py`（`fluted` / `bores` / `orthogonal` 独立网格截面几何计量）。 | `tools/*.py`, `ops/Slicer.Dockerfile` | 四件套交付包通过 `verify_recompile.py --strict-stl` 与 `verify_slice.py` 全自动断言且退出码为 `0`。 |

---

## 5. AI 特有异常与边缘兜底（Edge Cases）

针对大模型幻觉、OCCT 几何奇异性及物理制造边界，系统构建了 10 类端到端硬性兜底机制，**严禁任何场景下静默返回预置假零件或损坏网格**：

| 编号 | 异常 / 边缘场景 | 触发根因示例 | 系统硬拦截与兜底恢复策略 | 用户端交互表现 |
| --- | --- | --- | --- | --- |
| **EC-01** | **OCCT 布尔运算或倒角/圆角崩溃** | 模型在薄壁边缘调用过大半径 `.fillet(r)` 引发 `StdFail_NotDone` / `BRep_API: command not done`，或差集刀具未接触母体 | `kernel` 子进程捕获完整 Traceback，结合 `correction_hint()` 注入“按最小相邻厚度限制半径、先倒角后布尔或在二维草图导斜角”规则，在全新隔离进程触发最多 3 轮 AI 自愈；若 3 轮均败则拒绝落盘 | 流水线显示「自动修复 n / 3」，日志可展开查看每轮真实异常；若最终失败弹出红色错误横幅，3D 视口完整保留上一有效零件 |
| **EC-02** | **零件分离成多个孤立实体或仅边/点接触** | 模型添加挂臂挡唇或支脚时仅有一条边重合（零体积接触），产生 `len(solids) > 1` 或领结形非流形顶点 | `program.py` 在报错前调用 `describe_solids()` 计算前 10 个分离实体的脚本坐标包围盒 `X[xmin,xmax] Y[...] Z[...]` 拼入报错信息，指导模型让组件产生有限体积重叠后再 `.union()`；`geometry.py` 额外用 `check_vertex_links()` 与 CGAL 自交检测兜底 | 自动触发自愈直至融合为单一流形 Solid；手写代码模式下编辑器直接打印各分离块的精确毫米坐标区间辅助定位 |
| **EC-03** | **零件 XY 尺寸超出 256 × 256 mm 热床或悬空无贴床面** | 用户要求生成 320 mm 长条支架，或底部为球面导致距最低点 0.025 mm 内贴床面积为 0 | 几何仍为合法实体（允许在大型工业机或切片器内旋转摆放，故不阻断导出），但 `geometry.measure()` 将 `fits_bed=false` 或 `bed_contact_mm2=0` 置入报告并标记 `needs_attention=true` | 右栏 DFM 报告徽章变为橙色「需关注」，并醒目显示红色告警条“当前朝向超出 256 mm 热床”或“与热床接触不足，请调整朝向” |
| **EC-04** | **缺少模型密钥时的本地运行模式** | 全新部署未填密钥，或企业内网纯离线 CAD 工作站环境 | 服务正常启动通过健康检查（`ready=true, llm_configured=false`），空卷初始化为空热床（绝不塞入假模型）；点击 AI 生成提示需连接模型，而右栏 CodeMirror 编辑器编译、参数滑块微调、静力分析与双格式导出 100% 可用 | 底部状态栏显示“双模型 · 待配置”，左栏出现黄色配置引导；用户点击「打开编辑器编译 Python」可正常编写并导出 STL/STEP |
| **EC-05** | **危险 Python 导入、私有属性反射或沙盒逃逸尝试** | 恶意输入或幻觉代码包含 `import os`、`open('/etc/passwd')`、`__subclasses__`、`socket`、`while True` | 第一层 `program.py` AST 白名单拒绝除 `cadquery as cq` / `math` 外的任何导入、拒绝 `while`/`try`/`class`/下划线开头标识符及非白名单方法；第二层 `sandbox.py` 清空环境变量与 FD，加载 `libseccomp` 默认 `EPERM` 过滤器（内核级阻断 `openat`/`socket`/`execve`/`fork`）并施加 25s CPU / 40s 墙钟 / +1GiB 虚拟内存硬限 | 恶意代码在毫秒级被 AST 拒绝或被 seccomp/SIGALRM 终止（如 `OCCT evaluator exited (-14)`），API 容器与宿主机零受影响 |
| **EC-06** | **上游 LLM 超时、429 限流或重复解码死循环** | 本地小模型在 CPU 上陷入无限重复 `result = result.union(...)` 或云端网关返回 401/429/超时 | `repeating_tail()` 在流式输出中实时扫描末尾 8 KiB，发现 4 连重复周期立即中断当前 HTTP 流并转入精简重写自愈；HTTP 400/401/403/404/429 及超时映射为清晰的中文诊断（绝不对鉴权/配额失败做无效重试） | 重复循环自动自愈；网关错误立即终止流并在横幅展示具体原因（如 `LLM HTTP 429 · 模型服务限流或额度不足`） |
| **EC-07** | **单位混用、模糊范围尺寸或极端物理不可行输入** | 用户输入“夹在 2.5 cm 桌沿、高 1.5 英寸”，或“宽 30 到 55 mm”，或输入 `< 0.05 mm` / `> 2000 mm` 的极端尺寸 | `units.py` 将明确的 `cm`、`inch`、`g` 精确换算为 `mm`、`kg` 并修正模型偏差，但遇到 `30 到 55 mm` / `12 或 18 mm` 等范围歧义词时严格保持保守、绝不瞎猜覆盖；`geometry.get_solid()` 硬拦截任意轴 `< 0.05 mm` 或 `> 2000 mm` 的非物理尺寸 | 唯一单位换算在 `spec.corrections` 中透明记录；极端非物理尺寸被内核拒绝并返回“Model a physical part in millimetres”提示 |
| **EC-08** | **流式任务中途手动取消与高频滑块竞态** | 用户在模型推理半途点击「停止当前任务」，或快速连续拖动多个参数滑块 | 前端 `useFactory` 维护唯一 `AbortController`，取消或新滑块触发时立即 abort 旧连接并回滚草稿状态；Next.js 同源代理将 `request.signal` 透传至上游 Unix Socket；FastAPI `events()` 在 `finally` 中立即 `producer.cancel()` 释放信号量槽位 | 界面无闪烁回退到上一稳定版本并提示“已取消本次构建”，过期旧响应绝不会覆盖最新滑块参数结果 |
| **EC-09** | **粘贴桌面端 CQ-editor 脚本携带 `show_object(...)`** | 工程师从桌面版 CQ-editor 复制脚本，末尾带有 `show_object(result)` 或 `show_object(part)` | `program.py` 的 `normalize_output()` 在 AST 审计前专门识别末尾顶格、单变量无额外参数的 `show_object(x)`：若为 `result` 则安全剥离该行，若为其他已赋值变量且无 `result` 冲突则重写为 `result = x`；多处调用、含表达式或带关键字参数的调用仍严格拒绝 | 常用 CQ-editor 脚本零修改一键编译通过，且导出归档的 `.py` 源码已自动清理为纯净标准格式 |
| **EC-10** | **磁盘配额耗尽或静力网格奇异无法求解** | 成品总容量达到 `STORAGE_LIMIT_MB`，或零件含极细碎缝隙导致 Gmsh 四面体单元 > 240,000 / 体积偏差 > 12% | `store.save()` 先在临时目录写入并 `fsync` 三个文件，再在 SQLite `BEGIN IMMEDIATE` 事务内执行配额核算与目录原子 `rename`，超限时完整回滚事务且绝不误删已有旧版本；`stress.py` 校验节点数（`<=11000`）、单元数（`<=240000`）、体积误差与求解残差，不收敛则返回 HTTP 422 | 存储满时提示清理旧版本且当前历史毫发无损；静力求解失败仅在静力浮层内局部提示切换固定方向或简化小特征，不影响零件下载 |

---

## 6. 非功能性需求（NFR）

### 6.1 性能与响应延迟指标
- **健康检查与会话启动**：`GET /api/health`（含真实 Unix Socket `ping` CAD 内核）P95 响应时间 ≤ **50 ms**；`GET /api/bootstrap` 首屏元数据加载 P95 ≤ **120 ms**。
- **免模型几何重编译（`tune` / `code` 模式）**：
  - 常规机械件（如桌夹挂钩、垫块、安装法兰盘，三角面 < 5,000）服务端编译 + 双格式回读 + DFM 全链路耗时 P50 ≤ **600 ms**，P95 ≤ **1,500 ms**；
  - 复杂扭转扫掠曲面（如 18 道棱纹 65° 螺旋笔筒，三角面 ~10,000）服务端重编译耗时 P95 ≤ **3,500 ms**；
  - 单次脚本沙盒硬超时上限：子进程 CPU 时间 **25 s**、墙钟时间 **40 s**；外层请求处理器 CPU **65 s**、墙钟 **85 s**、Unix Socket 读超时 **100 s**。
- **SSE 流式实时性**：模型流式输出阶段 `tokens` / `code_delta` 节流推送间隔为 **120 ms**；连接静默每 **10 s** 自动发送 `: keep-alive` 心跳防止网关断连。
- **WebGL2 3D 视口渲染性能（Orbit Performance）**：
  - 采用 `frameloop="demand"` 按需渲染，静止状态下 GPU/CPU 占用趋近于 **0%**（松开指针后 500 ms 内停止冗余重绘）；
  - 在配备硬件加速显卡的桌面浏览器上，10,000 三角面以内零件轨道旋转保持 **60 FPS**（`dpr` 自适应 `[1, 1.8]`）；
  - 在无独显或软件光栅化（如 SwiftShader）慢速环境下，连续 3 帧耗时 > 21 ms 自动按帧率比例将渲染 DPR 一次性下调至 `0.38x ~ 0.82x` 防止卡死或震荡，松手静止后 **220 ~ 1,050 ms** 自动恢复 100% 原始分辨率重绘一帧清晰画面。

### 6.2 零外链、零内置假数据与隐私合规原则
- **100% 零外部运行时依赖**：字体（`@fontsource-variable/inter`、`jetbrains-mono`、`noto-sans-sc`）与 PBR 环境贴图（`/public/studio_small_08_1k.hdr`，CC0 协议）全部本地打包自托管；生产响应头强制下发严格 `Content-Security-Policy`（`default-src 'self'`，禁止任何第三方脚本、字体或远程连接）。
- **零内置假零件红线**：代码库与镜像内不包含任何预置 `.stl`/`.step` 兜底模型。空数据卷首次打开必为空热床；模型未配置或编译失败必明确报错，绝不伪造成功假象。
- **日志脱敏保护**：服务端 `uvicorn.error.factory` 日志仅输出 `job_id`、`mode`、`step`、`status`、`elapsed_ms`、`repairs` 与 `calls` 计数器，不向后台标准输出打印用户私有提示词、生成的专有 CAD 源码或业务几何 Traceback。

### 6.3 五层纵深安全隔离架构
1. **网络边界层**：仅 `web` 容器绑定宿主机 `127.0.0.1:3210`；`web ↔ api` 与 `api ↔ kernel` 均通过受权限保护的专用 Unix Domain Socket 通信；`kernel` 容器强制 `network_mode: none` 完全断网，且不挂载成品卷与 `.env` 密钥。
2. **容器基线层**：三大容器统一启用 `read_only: true` 只读根文件系统、`cap_drop: [ALL]`、`security_opt: ["no-new-privileges:true"]`、`pids_limit: 128`、非特权用户 `factory`（UID `10001`）与 `noexec,nosuid,nodev` 内存临时盘（`tmpfs`）。
3. **进程与内核系统调用层**：每次编译在 `kernel` 内执行双层 `fork()`，一次性评估子进程设置父进程死亡信号 `SIGKILL`、清空 `os.environ`、关闭除单向写管道外的全部文件描述符、设置增量内存上限 `1024 MiB`，并通过 `libseccomp` 加载仅含 32 个基础内存/计时/退出系统调用的白名单（若 seccomp 加载失败立即拒绝执行）。
4. **语言子集 AST 层**：禁用 Python 动态导入钩子，AST 节点数上限 6,000，仅开放 21 个安全内置函数、32 个 `math`/`cq` 命名空间对象与受审计的几何方法白名单，禁止一切私有属性访问与容器原地篡改。
5. **Web 应用会话层**：禁用 CORS，强制同源 `application/json` 写入校验，会话采用 `HttpOnly; SameSite=Strict` 的 HMAC-SHA256 签名 Cookie，文件下载强制 `nosniff` 与 `attachment`。

### 6.4 客户端与宿主机运行要求
- **客户端浏览器**：支持 **WebGL 2** 与 ES2022 的现代桌面或移动浏览器（Chromium / Chrome 116+、Edge 116+、Firefox 118+、Safari 17+），建议开启硬件图形加速；推荐桌面分辨率 ≥ `1280 × 800`（移动端自适应支持 ≥ `375 × 667`）。
- **服务端宿主机**：Linux x86-64（内核支持 seccomp-bpf，如 Debian 12 / Ubuntu 22.04+），Docker Engine 24+ 与 Docker Compose v2；最低 **4 核 CPU、8 GiB 可用内存、12 GiB 磁盘空间**（若宿主机同时运行 Ollama 本地模型，需按模型量化规模额外预留 4 ~ 16 GiB 内存或显存）。

---

## 7. 核心 KPI 与版本演进路线

### 7.1 北极星指标与工程质量量化指标

| 指标类别 | 指标名称 | 统计口径与计算公式 | v1.0 上线基线目标 |
| --- | --- | --- | --- |
| **北极星指标** | **一次对话可切片交付率（Prompt-to-Sliceable Pass Rate）** | 自然语言提交（含自动最多 3 轮自愈）最终产出通过六重几何门禁且被 PrusaSlicer 零报错切片的零件占比 | 主流旗舰编码模型 ≥ **88%**；本地 4B/7B 轻量模型 ≥ **60%** |
| **几何可靠性** | **交付文件流形与双格式一致率** | 已发布零件中 Binary STL 水密流形无自交、STEP 独立回读单实体有效且 SHA-256 校验一致的比例 | **100%**（硬门禁一票否决，0 容忍缺陷文件落盘） |
| **参数化质量** | **参数滑块有效解耦率** | 已生成零件中每个 `PARAMS` 控件均参与 `result` 构建且单参数微调重编译成功率 | AST 静态可达率 **100%**；滑块常规范围内微调编译成功率 ≥ **95%** |
| **交互性能** | **免模型参数微调端到端延迟（Tune Latency）** | 从滑块防抖结束发起 `POST /api/build (mode="tune")` 到返回 `complete` 事件的服务端耗时 | 常规件 P50 ≤ **600 ms**，P95 ≤ **1.5 s** |
| **安全红线** | **沙盒逃逸与跨会话越权拦截率** | 安全测试集中恶意导入、文件读写、网络外连、进程派生、跨 Cookie 访问私有零件的阻断比例 | **100%** |

### 7.2 产品版本演进路线图（Roadmap）

| 版本阶段 | 核心主题 | 关键特性交付清单 | 架构与体验目标 |
| --- | --- | --- | --- |
| **v1.0（当前基线）** | **单件参数化闭环与制造级几何门禁** | ① 自然语言双阶段生成（`SPEC_PROMPT` + `CODE_PROMPT`/`PRISM_PROMPT`）与 `units.py` 单位数量核对；② 无网 `kernel` 双层 fork + `libseccomp` 沙盒 + OCCT 精确建模；③ 六重 STL/STEP 几何门禁 + 7 类典型结构功能尺寸射线复测 + 3 轮自动自愈；④ 300 ms 防抖免模型滑块调参 + CodeMirror 6 在线编辑器 + DFM 体检与 AI 加固；⑤ WebGL2 正交 CAD 视口 + 悬垂仰视热力图 + Gmsh/scikit-fem 静力热力图 + CLI 三切片器验收工具链 | 实现从一句话到真实 3D 打印机可直接切片打印的毫米级单实体闭环，零假数据、高安全隔离 |
| **v1.5（近期演进）** | **多模型物理路由、智能摆放与高级特征库** | ① 在现有双模型独立路由基础上细分每阶段超参配置；② 自动最优打印朝向搜索（Auto-Orientation）：在导出前搜索最小化 > 45° 悬垂面积并最大化贴床面积的旋转姿态；③ 扩展标准工程特征原语提示库：ISO 公制螺纹（M2~M12）、沉头/沉孔标准件尺寸表、卡扣悬臂梁与圆角安全预检；④ 3MF 格式导出支持（附带切片工艺元数据如推荐层高、壁数与支撑开关） | 降低单次生成 Token 成本 35%+，显著减少需开启支撑的打印场景，覆盖 90% 常用机械标准连接特征 |
| **v2.0（中长期演进）** | **多零件装配体与干涉运动学** | ① 多零件协同装配建模（盒体 + 卡扣盖、铰链、滑轨、齿轮副），自动注入配合公差并分别导出各子件 STL 与总装 STEP；② 装配体三维爆炸视图（Exploded View）、截面剖切滑块（Section Plane）与布尔干涉碰撞检测；③ 对接局域网打印机集群协议（Moonraker / Klipper / Bambu Connect），支持工作台内调用容器化切片引擎一键预览刀路并下发打印 | 从“单零件生成器”升级为“桌面级智能参数化产品结构工作站” |
