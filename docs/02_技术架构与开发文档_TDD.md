# Parametric 3D Factory（一句话 3D 打印件工厂）技术架构与开发文档（TDD）

- **文档版本**：v1.1（图文规划、会话草图与分阶段生成）
- **项目目录**：`parametric-3d-factory`
- **技术栈概览**：Next.js 16.5 (App Router) · React 19.3 · Three.js 0.188 (`@react-three/fiber` / `drei`) · CodeMirror 6 · FastAPI 0.168 · Python 3.12 · CadQuery 2.8 (OCCT 7.9 / VTK 9.6) · trimesh 5.2 · libigl (CGAL) · Manifold3D 4.0 · Gmsh 5.0 · scikit-fem 13.0 · SQLite WAL · Docker Compose v2

---

## 1. 系统总体架构图

系统采用 **三服务进程级隔离架构（`web` + `api` + `kernel`）**。只有 `web` 容器绑定宿主机回环端口 `127.0.0.1:3210`；内部服务之间全部通过专用 Unix Domain Socket 通信；承担 Python 代码执行与几何运算的 `kernel` 容器处于 `network_mode: none` 纯断网状态，且不挂载任何 API 密钥或持久化成品卷。

```mermaid
flowchart TB
    subgraph Client["客户端浏览器 (Browser · WebGL 2)"]
        UI["三栏 CAD 工作台 (Next.js 16 / React 19 / Tailwind CSS 4)"]
        Viewport["正交 3D 视口 (Three.js 0.188 / R3F / Web Crypto SHA-256 校验)"]
        CMEditor["Python 源码编辑器 (CodeMirror 6 · One Dark)"]
        StateHook["状态机与流式调度 (useFactory.ts / api.ts / 300ms 防抖)"]
        UI --> Viewport
        UI --> CMEditor
        UI --> StateHook
    end

    subgraph WebContainer["容器 1: web (parametric3d-web · 仅暴露 127.0.0.1:3210:3000)"]
        NextProxy["同源流式反代路由 (src/app/api/[...path]/route.ts · 150KB 门禁)"]
        StaticAssets["本地静态资产 (自托管字体 + studio_small_08_1k.hdr + CSP 响应头)"]
    end

    subgraph ApiContainer["容器 2: api (parametric3d-api · 严禁导入 CadQuery · bridge/host 网络)"]
        FastAPIGuard["FastAPI 主服务与 Guard 中间件 (main.py · HMAC Cookie 鉴权 / 滑动窗口限流)"]
        PipelineMgr["4 阶段构建编排器与 3 轮自愈状态机 (pipeline.py)"]
        LLMClient["模型路由、规划与修复提示词 (provider.py / llm.py / units.py)"]
        ArtifactStore["原子存储引擎 (store.py · SQLite WAL + 原子目录重命名 + 配额淘汰)"]
        FastAPIGuard --> PipelineMgr
        PipelineMgr --> LLMClient
        PipelineMgr --> ArtifactStore
        FastAPIGuard --> ArtifactStore
    end

    subgraph KernelContainer["容器 3: kernel (parametric3d-kernel · network_mode: none · 无密钥无存储挂载)"]
        ForkServer["单线程预加载 OCCT Fork 服务 (kernel.py · UnixStreamServer max_children=4)"]
        ChildL1["第 1 层请求子进程 (geometry.py 六重门禁 / inspection.py 射线计量 / stress.py 有限元)"]
        ChildL2["第 2 层一次性沙盒评估子进程 (sandbox.py · libseccomp 默认 EPERM + 清空 FD/Env)"]
        ASTEvaluator["受限语言解析与建模 (program.py AST 白名单 + audit.py 参数可达性 + CadQuery 2.8)"]
        ForkServer -->|"fork 请求处理 (CPU 65s / Wall 85s)"| ChildL1
        ChildL1 -->|"fork + pipe 隔离执行 (CPU 25s / Wall 40s / +1GiB RAM)"| ChildL2
        ChildL2 --> ASTEvaluator
    end

    subgraph Volumes["Docker 独立命名卷 (Volumes)"]
        ApiSock[("api-socket (/run/factory/api.sock)")]
        CadSock[("cad-socket (/run/factory/cad.sock)")]
        ArtifactsVol[("artifacts (/store: factory.sqlite + parts/ + .session-key)")]
    end

    subgraph ExternalLLM["上游大模型服务 (Cloud API 或宿主机 Ollama)"]
        ChatEndpoint["Chat Completions 与 Anthropic 原生 Messages"]
    end

    StateHook -->|"同源 HTTP / SSE 流 / 二进制下载"| NextProxy
    Viewport -->|"GET /api/parts/{id}/file/stl"| NextProxy
    NextProxy -->|"Unix Socket 流式透传 (api-socket:ro)"| ApiSock
    ApiSock --> FastAPIGuard
    LLMClient -->|"按会话、阶段和接入方式选择模型与凭据"| ChatEndpoint
    ArtifactStore -->|"读写事务 + fsync"| ArtifactsVol
    PipelineMgr -->|"长度前缀帧协议 wire.py (cad-socket:ro)"| CadSock
    FastAPIGuard -->|"ping / stress 请求"| CadSock
    CadSock --> ForkServer
```

---

## 2. 完整 Monorepo 目录树与职责说明

### 2.1 真实仓库目录结构树

```text
parametric-3d-factory/
├── .env.example                       # 环境变量配置模板（含 LLM、网络端口、密码、配额与限流默认值）
├── .gitignore                         # Git 忽略规则（排除 .env、.venv、node_modules、.work 等）
├── README.md                          # 工作台实景、快速部署与 AI 建模入口
├── examples/
│   ├── impeller.py                    # 首页演示的参数化叶轮
│   └── washer.py                      # 同心平垫圈
├── docker-compose.yml                 # 三容器安全加固编排（kernel / api / web）与三组独立命名卷
├── docs/
│   ├── guide.md                       # 使用、模型配置、接口、开发、验收与排障手册
│   ├── verification.md                # 真实交付件推理、复编译、三引擎切片、截面测量与有限元实测报告
│   ├── 01_产品需求文档_PRD.md         # 产品定位、业务流程、功能矩阵与演进路线
│   ├── 02_技术架构与开发文档_TDD.md   # 系统架构、接口契约、数据结构与核心算法实现（本文档）
│   ├── 03_AI提示词与评测规范_PromptSpec.md # 完整生产 Prompt、幻觉防御、黄金测试集与打分卡
│   ├── 04_测试与项目验收文档_UAT.md   # 上线红线、端到端测试用例、CLI 切片/复编译验收与压测规范
│   └── 05_部署与运维手册_Ops.md       # 环境依赖、.env 详解、一键部署、Token 成本与线上排障手册
├── ops/
│   ├── compose.trial.yml              # 独立试用环境的镜像和卷
│   ├── Modelfile                      # 本机 Ollama 模型推理参数定义（基于 qwen3:4b-instruct-2507-q4_K_M）
│   └── Slicer.Dockerfile              # 独立离线验收专用 PrusaSlicer CLI 容器镜像构建文件（非运行时依赖）
├── tools/
│   ├── generate.py                    # 命令行提交自然语言生成并导出 json/py/stl/step 四件套
│   ├── measure_sections.py            # 独立 STL 网格截面计量工具（支持 fluted / bores / orthogonal 三类轮廓）
│   ├── verify_desktop.py              # 调用本机 Bambu Studio CLI 或 CuraEngine 进行真实刀路交叉验收
│   ├── verify_models.py               # AiHubMix 配置检查、本地编译和可选的真实推理
│   ├── verify_recompile.py            # 零模型复编译已导出零件包并校验 SHA-256 / 逐字节 STL 一致性
│   └── verify_slice.py                # 在无网容器中调用 PrusaSlicer 对 STL 与 STEP 双格式执行 G-code 切片验收
├── backend/
│   ├── Dockerfile                     # 多阶段构建镜像：base -> api（无 CAD 依赖）与 kernel（含 OCCT/CGAL/Gmsh/seccomp）
│   ├── .dockerignore                  # 后端镜像构建上下文排除规则
│   ├── pyproject.toml                 # Pytest 异步测试配置（含 live 标记）与 Ruff 代码规范（Python 3.12）
│   ├── api.in / api.txt               # api 容器最小锁定依赖（FastAPI、Uvicorn、httpx、Pydantic）
│   ├── requirements.in / requirements.txt # CAD 与科学计算锁定依赖（CadQuery 2.8、trimesh、manifold3d、gmsh、scikit-fem）
│   ├── kernel.txt                     # kernel 专属附加依赖（引入 libigl 2.6.3 CGAL 自交检测）
│   ├── dev.in / dev.txt               # 本地开发与测试完整依赖集（合并 api、kernel、pytest、ruff）
│   ├── app/
│   │   ├── __init__.py                # Python 包标识
│   │   ├── config.py                  # Pydantic BaseSettings 环境变量加载与 configured/protected 判定属性
│   │   ├── main.py                    # FastAPI 实例、Guard 中间件、HMAC Cookie 会话、滑动窗口限流与全部 HTTP/SSE 路由
│   │   ├── pipeline.py                # Build 请求校验、4 阶段异步事件流、流式代码提取、3 轮自愈循环与免模型重编译
│   │   ├── provider.py                # AiHubMix 等接口、SSE 完成性及模型身份校验
│   │   ├── session_keys.py            # 浏览器会话配置加密、版本检查及旧版 AiHubMix 密钥兼容
│   │   ├── gateway.py                 # 自定义网关地址校验、DNS 解析及目标地址绑定
│   │   ├── probe.py                   # 两个模型的短请求、结果核验与安全诊断
│   │   ├── llm.py                     # EngineeringSpec、SPEC/CODE/PRISM 提示词与错误诊断规则
│   │   ├── units.py                   # 原文显式物理单位换算（mm/cm/m/inch/deg/kg/g）、中文特征计数与规格对齐校正
│   │   ├── store.py                   # SQLite WAL 元数据索引、临时目录 fsync + 原子重命名存储、配额清理与共享发布 CLI
│   │   ├── wire.py                    # API 与 Kernel 之间的 Unix Socket 4 字节大端长度前缀 JSON/二进制帧协议
│   │   ├── kernel.py                  # 单线程预加载 OCCT 的 Forking Unix Socket 服务端（处理 ping / compile / stress）
│   │   ├── sandbox.py                 # 第二层一次性子进程隔离器：FD 清理、增量虚拟内存/CPU/SIGALRM 限制与 libseccomp 过滤器
│   │   ├── program.py                 # 受限 CadQuery Python AST 白名单检查器、PARAMS 字面量替换、show_object 归一化与执行器
│   │   ├── audit.py                   # AST 静态设计审计：PARAMS 向 result 的反向可达性图分析、未声明键与角度弧度误用检测
│   │   ├── geometry.py                # 可信几何门禁：居中贴床、STEP 回读校验、二进制 STL 六重流形/自交校验与 DFM 指标计算
│   │   ├── inspection.py              # 成品 STL 功能尺寸射线探针：底厚、内径、开放夹口、咬合深度、挂臂挡唇与分度圆孔阵复测
│   │   └── stress.py                  # Gmsh 一阶四面体网格划分、scikit-fem 线弹性静力学求解与外表面节点 von Mises 应力恢复
│   └── tests/
│       ├── conftest.py                # 真实启动带 seccomp 的 kernel 子进程与隔离临时存储的 Pytest 会话夹具
│       ├── test_geometry.py           # 物理文件导出回读、参数微调、悬垂面索引一致性、坏网格拒绝与静力载荷线性度测试
│       ├── test_inspection.py         # 走线槽布尔差集、笔筒底厚内径、开放夹口与内部空洞区分、挂臂挡唇与分度圆孔阵计量测试
│       ├── test_isolation.py          # 非法脚本拦截、show_object 归一化、无密钥保护、跨会话隔离、配额满事务回滚与 Guard 测试
│       ├── test_units.py              # 单位换算、模糊区间保护、中文特征计数、重复输出死循环检测与结束原因校验单元测试
│       ├── test_published.py          # 共享母版发布顺序、访客只读隔离与取消发布回归测试
│       └── test_live.py               # 显式开启的真实大模型端到端生成与四文件导出集成测试
└── frontend/
    ├── Dockerfile                     # Node 22 多阶段 Standalone 构建，非 root 用户 factory (10001) 运行
    ├── next.config.ts                 # Standalone 输出、关闭压缩防 SSE 缓冲、严格 CSP 与安全响应头配置
    ├── package.json                   # 前端依赖与构建/类型检查/ESLint/Playwright 测试脚本
    ├── playwright.config.ts           # Chromium 1440x900 暗色模式 E2E 配置（支持 SwiftShader 与原生 GPU 切换）
    ├── tsconfig.json                  # TypeScript 严格模式编译配置
    ├── public/
    │   └── studio_small_08_1k.hdr     # 本地自托管 CC0 摄影棚 HDR 环境光照贴图
    ├── src/
    │   ├── app/
    │   │   ├── layout.tsx             # 根布局，注入本地 Inter / JetBrains Mono / Noto Sans SC 可变字体
    │   │   ├── page.tsx               # 工作台顶栏、左中右三栏主画布、底部状态栏、窄屏导航栏与全局错误横幅
    │   │   ├── globals.css            # 工业暗色 CAD 主题样式系统、响应式断点与自定义控件视觉样式
    │   │   ├── icon.svg               # 品牌三维等轴测橙色立方体图标
    │   │   └── api/[...path]/route.ts # Node 运行时同源流式代理（转发至 Unix Socket / 本地端口，支持请求中止透传）
    │   ├── components/
    │   │   ├── Parameters.tsx         # 左栏：需求输入框、4 预设场景、自适应量程数值滑块/输入框与布尔开关
    │   │   ├── Viewport.tsx           # 中栏：WebGL 错误边界、视口模式切换、静力分析设置面板、材质球与快捷键监听
    │   │   ├── Scene.tsx              # Three.js 核心场景：STL 二进制 SHA-256 校验加载、自适应 DPR 相机架、0.2mm 层纹与应力着色器
    │   │   ├── Bed.tsx                # 256x256mm 热床自定义 GLSL 抗锯齿分级网格（50/10/2mm）与阴影接收平面
    │   │   ├── Annotations.tsx        # 零 React 重绘的 SVG 屏幕空间尺寸标尺（自动避让右侧工具栏）与六向坐标轴 Gizmo
    │   │   ├── Inspector.tsx          # 右栏：4 阶段流水线实时进度、DFM 体检摘要卡片、一键 AI 加固入口与语法高亮代码预览
    │   │   ├── Editor.tsx             # CodeMirror 6 Python 编辑器封装（支持 Mod-Enter 编译快捷键）
    │   │   └── Dialogs.tsx            # 原生模态框集合：访问密码登录、设计历史、系统引擎状态、完整 DFM 报告、工程规格与编译日志
    │   └── lib/
    │       ├── types.ts               # 前后端严格对齐的 TypeScript 数据模型、SSE 联合类型与格式化工具函数
    │       ├── api.ts                 # Fetch JSON 封装与 TextDecoderStream SSE 事件帧流式解析器
    │       └── useFactory.ts          # 工作台核心 Hook：初始化、登录、流式构建状态机、300ms 防抖合并、取消回滚与历史管理
    └── tests/
        ├── factory.spec.ts            # 完整浏览器 E2E 测试（编辑器编译、滑块防抖、导出哈希、视角材质、FEM、回滚、移动端与真实 LLM）
        └── orbit.spec.ts              # WebGL2 实际绘制帧拦截与 85 步轨道旋转帧率/自适应分辨率恢复性能基准测试
```

### 2.2 核心模块职责边界矩阵

| 服务归属 | 核心代码文件 | 关键职责与架构隔离红线 |
| --- | --- | --- |
| **`web` 服务** | `src/app/api/[...path]/route.ts` | 仅转发匹配 `^/api/[a-z0-9/-]+$` 的请求至 `FACTORY_API_SOCKET`（或 `127.0.0.1:8100`）；强制拦截 `> 150,000` 字节请求体（返回 413）；使用 `Readable.toWeb` 零缓冲透传 SSE 与二进制文件，并将前端 `request.signal` 取消信号直接传导至上游套接字。 |
| **`web` 服务** | `src/components/Scene.tsx` + `Annotations.tsx` | 下载二进制 STL 后比对 `dfm.stl_bytes` 与 Web Crypto `SHA-256`；执行 `-π/2` X 轴刚体旋转对齐 Three.js Y-up 世界坐标；在 `useFrame` 中直接操作 SVG DOM 矩阵与自适应 DPR，实现相机交互期间零 React 组件重渲染。 |
| **`api` 服务** | `backend/app/main.py` | **绝对不导入 `cadquery`、`trimesh` 或 `gmsh`**。负责 `Guard` 同源/JSON 校验、`factory_session` HMAC-SHA256 签名会话签发与核验、内存滑动窗口限流、全局并发信号量（`ai=LLM_CONCURRENCY`, `cad=2`, `active<=12`）及 HTTP/SSE 路由响应。 |
| **`api` 服务** | `backend/app/pipeline.py` + `llm.py` + `units.py` | 管理构建生命周期：按角色访问官方端点、执行显式物理量纲与特征数量对齐、实时剥离 `<think>` 推送代码增量、检测重复输出死循环、调度 `wire.request` 与 `kernel` 交互、管理最多 3 轮错误诊断自愈并在全部校验通过后调用 `store.save`。 |
| **`api` 服务** | `backend/app/store.py` | 使用 SQLite WAL 维护 `revisions` 元数据索引，在 `/store/parts/<32-hex>/` 原子落盘 `metadata.json`、`part.stl`、`part.step`；确保空间不足或异常时完整回滚事务，绝不破坏已有版本；提供管理员 CLI 发布共享示例。 |
| **`kernel` 服务** | `backend/app/kernel.py` + `sandbox.py` | 单线程启动并预加载重型 C++ 动态库（OCCT/VTK/CGAL/Gmsh），拒绝多线程环境下启动 `ForkingMixIn` 防止死锁；启动时清理多余环境变量；每请求 fork 第 1 层子进程，执行脚本时再 fork 第 2 层无描述符 `libseccomp` 沙盒子进程。 |
| **`kernel` 服务** | `backend/app/program.py` + `audit.py` | 在第 2 层沙盒内解析 Python AST、兼容末尾单变量 `show_object`、校验字面量 `PARAMS`、静态追踪所有参数到 `result` 的反向数据流可达性与角度单位误用，执行 `compile()` 并将唯一有效 Solid 序列化为二进制 B-Rep 写回单向管道。 |
| **`kernel` 服务** | `backend/app/geometry.py` + `inspection.py` + `stress.py` | 在第 1 层可信子进程中反序列化 B-Rep、居中贴床、导出并回读校验毫米制 STEP 与 Binary STL、运行六重拓扑/自交门禁、执行 7 类功能尺寸射线与布尔差集复测、计算 DFM 报告，以及按需执行 Gmsh + scikit-fem 四面体静力求解。 |

---

## 3. 核心异步流式处理时序图

以下时序图完整呈现了 **“自然语言生成 + 质检失败触发 AI 自愈重编译 + SSE 实时推送 + 双格式下载”** 与 **“滑块防抖免 LLM 直接重编译”** 两条核心生产链路：

```mermaid
sequenceDiagram
    autonumber
    actor User as 用户 (Browser)
    participant FE as 前端工作台 (useFactory / Scene)
    participant Proxy as Web 同源代理 (route.ts)
    participant API as FastAPI 服务 (main.py / pipeline.py)
    participant LLM as 规划与编程服务（按阶段分流）
    participant Kernel as 无网几何内核 (kernel.py / geometry.py)
    participant Jail as 二层沙盒进程 (sandbox.py / libseccomp)
    participant Store as 原子存储 (store.py / SQLite WAL)

    rect rgb(20, 32, 48)
    Note over User,Store: 链路一：自然语言生成 + 几何门禁拦截 + AI 自愈闭环 + 双格式交付
    User->>FE: 输入文字，可添加参考图，点击「预览形状与尺寸」
    FE->>Proxy: POST /api/plan（mode=generate，可选 images）
    Proxy->>API: Unix Socket (/run/factory/api.sock) 转发流式请求
    API-->>FE: SSE event: step (index=1, status="running", "提取尺寸、单位与装配公差")
    API->>LLM: Stage 1 请求规划模型 (SPEC_PROMPT + explicit_units + response_format=json_object)
    LLM-->>API: 返回工程规格、形状说明与草图参数
    API->>API: units.reconcile() 换算 cm/inch 并校正特征数量，生成 corrections
    API->>Kernel: 校验并绘制简化几何
    Kernel-->>API: 毫米制网格与外廓
    API-->>FE: SSE step 1 done，plan 事件结束本次请求
    FE-->>User: 旋转草图、参考图对照、尺寸来源和疑点
    opt 用户调整尺寸
        FE->>API: POST /api/plans/{id}/preview（version、params、tolerance_mm）
        API->>Kernel: 重算草图
        Kernel-->>API: 新网格
        API-->>FE: 返回新版本，旧版本失效
    end
    User->>FE: 确认并生成
    FE->>Proxy: POST /api/build（request 与 approval）
    Proxy->>API: 转发确认的草图版本
    API->>API: 校验会话、原始请求和版本，原子消费草图
    API-->>FE: SSE step 1 done，与已确认的 spec

    API-->>FE: SSE event: step (index=2, status="running", "编写 CadQuery 脚本")
    API->>LLM: Stage 2 请求编码模型 (CODE_PROMPT / PRISM_PROMPT + guidance + PARAMS 字面量)
    loop 每 120ms 节流推送且检测 repeating_tail
        LLM-->>API: 增量文本 chunk
        API-->>FE: SSE event: tokens & event: code_delta (剥离 think 标签)
    end
    API-->>FE: SSE event: source & event: step (index=2, status="done")

    API-->>FE: SSE event: step (index=3, status="running", "在隔离进程中构建 B-Rep")
    API->>Kernel: Unix Socket (/run/cad/cad.sock) 发送 {"op":"compile","code":...,"expected":...,"intent":...}
    Kernel->>Jail: os.fork() + 清空 Env/FD + RLIMIT + libseccomp EPERM 过滤
    Jail->>Jail: AST 白名单 + audit.py 参数可达性 + OCCT 执行脚本
    Jail-->>Kernel: 发现异常或 Stage 4 射线复测失败 (如 Floor check failed / Multiple solids)
    Kernel-->>API: 返回帧 {"event":"error","detail":"Traceback ..."}
    API-->>FE: SSE event: step (status="error") & event: repair (round=1, trace=...)

    Note over API,LLM: 自动触发第 1 轮 AI 自愈 (最多 3 轮)
    API-->>FE: SSE event: step (index=2, status="running", "第 1 / 3 轮自动修复")
    API->>LLM: 注入失败代码 + 真实出错行 + Traceback + correction_hint()
    LLM-->>API: 返回修正后的完整 CadQuery 脚本
    API-->>FE: SSE event: source & event: step (index=2, status="done")
    API->>Kernel: 重新发起隔离编译 {"op":"compile",...}
    Kernel->>Jail: 全新一次性沙盒进程执行
    Jail-->>Kernel: 单一有效正体积 Solid B-Rep 二进制流
    Kernel-->>API: 帧 {"event":"compiled","code":...,"params":...}
    API-->>FE: SSE event: step (index=3, status="done") & step (index=4, status="running")
    Kernel->>Kernel: place_on_bed() -> STEP 导出回读 -> Binary STL 导出 -> 六重流形/CGAL 自交校验 -> inspection.probe() -> 壁厚/悬垂 DFM
    Kernel-->>API: 帧 {"event":"result","dfm":...,"files":["stl","step"]} + 二进制字节流
    API->>Store: 计算 SHA-256 -> 临时目录 fsync -> SQLite BEGIN IMMEDIATE 原子重命名落盘
    API-->>FE: SSE event: step (index=4, status="done") & event: complete (part=meta)

    FE->>Proxy: GET /api/parts/{id}/file/stl
    Proxy->>API: 读取 /store/parts/{id}/part.stl
    API-->>FE: 返回 model/stl 二进制流
    FE->>FE: 校核 byteLength 与 Web Crypto SHA-256 -> 正交视口渲染新模型
    User->>Proxy: 点击「导出 STL」/「导出 STEP」下载交付文件
    end

    rect rgb(24, 40, 32)
    Note over User,Store: 链路二：拖动参数滑块 300ms 防抖免 LLM 直接重编译 (0 Token)
    User->>FE: 连续拖动滑块修改 desk_thickness_mm / hook_count
    FE->>FE: 300ms 防抖合并变更，若有旧 tune 请求立即 AbortController.abort()
    FE->>Proxy: POST /api/build {"mode":"tune","parent_id":"...","params":{...}}
    Proxy->>API: Unix Socket 转发
    API-->>FE: SSE step 1 skipped ("沿用工程参数") & step 2 skipped ("更新 PARAMS")
    API->>Kernel: {"op":"compile","code":prev.code,"params":req.params,"intent":...}
    Kernel->>Jail: AST 安全替换字面量 PARAMS -> OCCT 重构 B-Rep (0 次模型调用)
    Jail-->>Kernel: 新 B-Rep 二进制流
    Kernel->>Kernel: 双格式回读校验 + 功能尺寸复测 + DFM 实测
    Kernel-->>API: 返回新 STL / STEP 与 DFM 报告
    API->>Store: 保存为独立新版本 (保留 parent_id 与初始 defaults)
    API-->>FE: SSE event: complete (llm_calls=0)
    FE->>Proxy: 拉取新 STL 校验 SHA-256 并平滑更新三维视口与尺寸标尺
    end
```

---

## 4. RESTful 与 SSE 流式接口规范

### 4.1 全局通信与安全中间件契约（`Guard`）
- **同源策略**：不开放任何 CORS 响应头。写操作（`POST` / `DELETE` / `PUT` / `PATCH`）若携带 `Sec-Fetch-Site: cross-site`，直接返回 `HTTP 403 {"detail": "请通过同源 JSON 接口提交"}`。
- **请求体大小与格式硬限**：写请求必须包含合法数字 `Content-Length`（空 DELETE 可省略）。`/api/plan` 上限为 3,300,000 字节，`/api/connection` 上限为 4,096 字节，其他路由上限为 150,000 字节，否则返回 `HTTP 413 {"detail": "请求过大或缺少 Content-Length"}`；所有 `POST` 请求的 `Content-Type` 必须为 `application/json`，否则返回 `HTTP 403`。
- **会话凭证**：除 `/api/health`、`/api/login`、`/api/bootstrap` 外，其余接口均依赖 `Cookie: factory_session=<64位随机hex>.<64位HMAC-SHA256签名hex>`。缺失或签名不匹配返回 `HTTP 401 {"detail": "会话失效，请刷新工作台。"}`。

### 4.2 HTTP 接口总览表

| 序号 | Method | Path | 鉴权要求 | 速率限制 / 并发保护 | 功能说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | `GET` | `/api/health` | 免鉴权 | 3s Socket `ping` 超时 | 真实探活 `kernel` 几何进程并返回 `llm_configured` 状态；内核离线返回 `503` |
| 2 | `POST` | `/api/login` | 免鉴权 | 每客户端 IP `12 次 / 60s` | 校验 `FACTORY_PASSWORD` 并种下 `HttpOnly` 签名会话 Cookie |
| 3 | `GET` | `/api/bootstrap` | 自动签发或验密 | 无状态读 | 初始化工作台：未设密码时自动签发新会话，返回内核版本、模型名、可见历史与最新零件 |
| 3a | `POST` | `/api/plan` | 必需 Cookie | 计入 AI 生成配额 | 只规划新设计或加强，终止事件为 plan 或 failure |
| 3b | `GET` / `DELETE` | `/api/plans/{id}` | 同一会话 | 最多保留一小时 | 读回或放弃未确认方案 |
| 3c | `POST` | `/api/plans/{id}/preview` | 同一会话 | 本地重算限流 | 按版本重算参数与网格，不请求模型 |
| 4 | `POST` | `/api/build` | 必需 Cookie | AI 模式 `30 次/h`；编译模式 `45 次/min`；全局活跃流 `<= 12` | 核心四模式构建流（`generate` / `reinforce` / `tune` / `code`），返回 `text/event-stream` |
| 5 | `GET` | `/api/parts` | 必需 Cookie | 无状态读 | 列出当前会话私有历史版本及管理员已发布的共享版本摘要列表 |
| 6 | `GET` | `/api/parts/{part_id}` | 必需 Cookie | 无状态读 | 获取指定 32 位十六进制版本 ID 的完整 `metadata.json`（含规格、源码、DFM、阶段耗时与 SHA-256） |
| 7 | `DELETE` | `/api/parts/{part_id}` | 必需 Cookie | `Content-Length <= 150KB` | 删除当前会话所属的未发布私有版本（共享版本或他人版本返回 `404`） |
| 8 | `GET` | `/api/parts/{part_id}/file/{kind}` | 必需 Cookie | 无状态文件流 | 下载验证通过的交付文件，`kind` 取值 `stl`、`step`、`py`、`json` |
| 9 | `POST` | `/api/parts/{part_id}/stress` | 必需 Cookie | 每会话 `12 次 / 60s`；CAD 忙时返回 `429` | 对指定零件 STEP 实体执行 Gmsh + scikit-fem 线弹性静力求解并返回三维表面应力网格 |

---

### 4.3 各接口详细 JSON Schema 与载荷定义

#### 4.3.1 `GET /api/health` — 健康检查

- **Response JSON Schema（HTTP `200 OK` 或 `503 Service Unavailable`）**：
```json
{
  "type": "object",
  "required": ["ready", "cadquery", "trimesh", "llm_configured", "llm_routing"],
  "properties": {
    "ready": { "type": "boolean", "description": "kernel Unix Socket 连通且返回版本号时为 true" },
    "cadquery": { "type": ["string", "null"], "example": "2.8.0" },
    "trimesh": { "type": ["string", "null"], "example": "5.2.6" },
    "llm_routing": { "enum": ["aihubmix", "direct", "gateway", "single"] },
    "llm_configured": { "type": "boolean", "description": "规划和编程路由都已配置，未验证实际授权" }
  }
}
```

#### 4.3.2 `POST /api/login` — 工作台密码登录

- **Request JSON Schema**：
```json
{
  "type": "object",
  "required": ["password"],
  "properties": {
    "password": { "type": "string", "description": "与服务端 FACTORY_PASSWORD 进行常量时间比对" }
  }
}
```
- **Response JSON Schema（HTTP `200 OK`，同时通过 `Set-Cookie` 下发 `factory_session`）**：
```json
{
  "type": "object",
  "required": ["ok"],
  "properties": {
    "ok": { "type": "boolean", "const": true }
  }
}
```
- **异常状态码**：`401`（`{"detail": "访问密码不正确"}`）、`429`（超出每分钟 12 次尝试，含 `Retry-After` 头）。

#### 4.3.3 `GET /api/bootstrap` — 会话与首屏状态初始化

未发布共享零件且当前会话没有私有历史时，接口返回 `history: []` 与 `part: null`，前端显示空热床、需求写法提示和空参数区。已有私有历史时，最新私有版本排在共享版本之前。默认恢复 `history[0]` 对应的零件及需求，遇到损坏或丢失的记录会继续查找下一条可用版本。

- **Response JSON Schema（HTTP `200 OK`；若启用了 `FACTORY_PASSWORD` 且无有效 Cookie 则返回 `401`）**：
```json
{
  "type": "object",
  "required": ["kernel", "model", "routing", "history", "part", "retention_days", "max_revisions"],
  "properties": {
    "kernel": {
      "type": "object",
      "required": ["ready", "cadquery", "trimesh"],
      "properties": {
        "ready": { "type": "boolean" },
        "cadquery": { "type": ["string", "null"] },
        "trimesh": { "type": ["string", "null"] }
      }
    },
    "model": { "type": ["string", "null"], "description": "两路配置齐全后返回模型摘要，否则为 null" },
    "routing": {
      "type": "object",
      "required": ["mode", "targets"],
      "properties": {
        "mode": { "enum": ["aihubmix", "direct", "gateway", "single"] },
        "targets": {
          "type": "array",
          "minItems": 2,
          "maxItems": 2,
          "items": {
            "type": "object",
            "required": ["role", "model", "configured"],
            "properties": {
              "role": { "enum": ["planner", "worker"] },
              "model": { "type": "string" },
              "configured": { "type": "boolean" }
            }
          }
        }
      }
    },
    "history": {
      "type": "array",
      "items": { "$ref": "#/$defs/Entry" }
    },
    "part": {
      "oneOf": [{ "$ref": "#/$defs/Part" }, { "type": "null" }],
      "description": "按 history 顺序取首个可用零件的完整对象，没有可用版本时为 null"
    },
    "retention_days": { "type": "integer", "minimum": 1, "maximum": 3650, "example": 14 },
    "max_revisions": { "type": "integer", "minimum": 2, "maximum": 1000, "example": 40 }
  }
}
```

#### 4.3.4 `POST /api/build` — 核心参数化构建与重编译 SSE 流

新设计和加强先向 `/api/plan` 提交需求，新设计可以附带最多 3 张按视角标记的 JPEG 数据。响应的 `plan` 事件给出 `data.plan`，包括 `id`、`version`、`request`、`spec` 和 `mesh`。图片只发给规划模型。单 API 进程最多缓存 48 份草图，同一会话最多 3 份，重启后失效。完成修改后使用最新的 `request` 和 `approval` 提交建模。原会话、版本、请求内容必须全部匹配，该方案只能消费一次。重复、过期或旧版本需要重新核对，禁止自动重发。旧浏览器直接调用 AI 构建接口时返回 428 并提示刷新。详见 [接口说明](guide.md)。

下列字段供构建请求使用，按模式执行的校验以 [pipeline.Build](../backend/app/pipeline.py) 为准。
```json
{
  "type": "object",
  "additionalProperties": false,
  "properties": {
    "mode": {
      "type": "string",
      "enum": ["generate", "reinforce", "tune", "code"],
      "default": "generate"
    },
    "approval": {
      "type": ["object", "null"],
      "additionalProperties": false,
      "required": ["plan_id", "version", "confirmed"],
      "properties": {
        "plan_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
        "version": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
        "confirmed": {"const": true}
      }
    },
    "strengthen": {"type": "boolean", "default": false},
    "auto_repair": {"type": "boolean", "default": false},
    "load_check": {"type": ["object", "null"], "description": "按当前工况加强时使用 loads.LoadCheck"},
    "prompt": {
      "type": "string",
      "maxLength": 2000,
      "default": "",
      "description": "mode=generate 时必填且非纯空白"
    },
    "parent_id": {
      "type": ["string", "null"],
      "pattern": "^[a-f0-9]{32}$",
      "default": null,
      "description": "mode=tune 或 reinforce 时必填；mode=code 时可选"
    },
    "params": {
      "type": "object",
      "maxProperties": 32,
      "additionalProperties": { "type": ["boolean", "number", "integer"] },
      "default": {},
      "description": "mode=tune 时必填且非空，支持部分字段增量覆盖"
    },
    "code": {
      "type": "string",
      "maxLength": 32768,
      "default": "",
      "description": "mode=code 时必填且非纯空白"
    }
  }
}
```

- **Response Header**：`Content-Type: text/event-stream; charset=utf-8`、`Cache-Control: no-cache, no-transform`、`X-Accel-Buffering: no`。
- **SSE 事件流全类型 JSON Schema 与真实载荷规范**：

| SSE `event` 名 | 触发时机 | `data` JSON Schema 与字段约束 | 真实载荷示例 |
| --- | --- | --- | --- |
| `: keep-alive` | 队列静默满 10 秒 | 标准 SSE 注释行（无 `event:` 与 `data:`） | `: keep-alive\n\n` |
| `step` | 阶段 1~4 状态切换时 | `{"index": 1..4, "status": "running" \| "done" \| "skipped" \| "error", "detail": string, "elapsed_ms": integer}` | `{"index":3,"status":"done","detail":"OCCT · 单一有效实体","elapsed_ms":285}` |
| `tokens` | LLM 流式推理期间每 ≥ 120ms | `{"index": 1 \| 2, "chars": integer, "call": integer}`（`chars` 为当前调用累计接收字符数） | `{"index":2,"chars":642,"call":2}` |
| `spec` | Stage 1 参数提取与 `units.reconcile` 完成后 | `{"spec": Spec}`（含 `title`、`params`、`labels`、`tolerance_mm`、`constraints`、`load_kg` 及可选 `corrections`） | `{"spec":{"title":"双耳机桌夹挂钩","params":{"desk_thickness_mm":25,"wall_thickness_mm":5,"hook_count":2,"cable_slot":true},"labels":{"desk_thickness_mm":"桌板厚度","wall_thickness_mm":"壁厚","hook_count":"挂钩数量","cable_slot":"走线槽"},"tolerance_mm":0.3,"constraints":["夹口朝-Y","末端上翘挡唇"],"load_kg":1.0,"corrections":[{"parameter":"desk_thickness_mm","from":2.5,"to":25,"source":"2.5 cm"}]}}` |
| `code_delta` | Stage 2 开启 `LLM_STREAM=true` 且识别到代码头后每 ≥ 120ms | `{"text": string}`（已剥离 `<think>` 块与尾部围栏的纯净 Python 增量片段） | `{"text":"import cadquery as cq\nPARAMS = {\n    \"outer_diameter_mm\": 50,\n"}` |
| `source` | Stage 2 单轮完整脚本生成完毕后 | `{"code": string}`（去除 Markdown 围栏后的完整待编译脚本） | `{"code":"import cadquery as cq\nPARAMS = {\"radius_mm\": 20, \"height_mm\": 10}\nresult = cq.Workplane(\"XY\").circle(PARAMS[\"radius_mm\"]).extrude(PARAMS[\"height_mm\"])"}` |
| `repair` | Stage 2/3/4 失败并准备进入下一轮 AI 自愈前（最多 3 次） | `{"round": 1..3, "stage": 2..4, "trace": string}` | `{"round":1,"stage":3,"trace":"Traceback (most recent call last):\n  File \"part.py\", line 14, in <module>\nProgramError: Unused PARAMS: base_thickness_mm."}` |
| `complete` | 四阶段全部通过且文件与 SQLite 原子落盘成功后（终态） | `{"part": Part}`（完整版本元数据，结构见第 5 节） | `{"part":{"id":"c43acb50b5cd4581b41390f2a7f6b51a","created":1766779200000,"kind":"generate","parent_id":null,"prompt":"做一个外径50毫米、内径22毫米、厚度4毫米的圆形垫圈。","spec":{"title":"圆形平垫圈","params":{"outer_diameter_mm":50,"inner_diameter_mm":22,"thickness_mm":4},"labels":{"outer_diameter_mm":"外径","inner_diameter_mm":"内径","thickness_mm":"厚度"},"tolerance_mm":0.3,"constraints":["中心通孔"],"load_kg":null},"defaults":{"outer_diameter_mm":50,"inner_diameter_mm":22,"thickness_mm":4},"code":"import cadquery as cq\nPARAMS = {\n    \"outer_diameter_mm\": 50,\n    \"inner_diameter_mm\": 22,\n    \"thickness_mm\": 4,\n}\nresult = cq.Workplane(\"XY\").circle(PARAMS[\"outer_diameter_mm\"]/2).circle(PARAMS[\"inner_diameter_mm\"]/2).extrude(PARAMS[\"thickness_mm\"])\n","model":"gpt-4.1","llm_calls":2,"repairs":[],"elapsed_ms":14520,"sha256":{"stl":"9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b","step":"1f2e3d4c5b6a798897a6b5c4d3e2f109182736455463728190a1b2c3d4e5f607"}}}` |
| `failure` | 不可恢复错误或耗尽 3 轮自愈后（终态，不落盘） | `{"index": 1..4, "message": string, "trace"?: string}` | `{"index":3,"message":"已用完 3 轮自动修复。几何编译或校验失败，未发布文件。","trace":"OCCT found a non-solid, short edge or invalid B-Rep"}` |

#### 4.3.5 `GET /api/parts`、`GET /api/parts/{part_id}`、`DELETE /api/parts/{part_id}`、`GET /api/parts/{part_id}/file/{kind}`

- **`GET /api/parts` Response Schema**：
```json
{
  "type": "array",
  "items": {
    "type": "object",
    "required": ["id", "title", "kind", "created", "published"],
    "properties": {
      "id": { "type": "string", "pattern": "^[a-f0-9]{32}$" },
      "title": { "type": "string" },
      "kind": { "type": "string", "enum": ["generate", "reinforce", "tune", "code"] },
      "created": { "type": "integer", "description": "Unix 毫秒时间戳" },
      "published": { "type": "integer", "enum": [0, 1], "description": "0=当前会话私有版本，1=管理员发布的全局共享母版" }
    }
  }
}
```
  *排序规则*：当前会话的私有版本（`published=0`）永远排在共享示例之前，按 `created DESC` 倒序；共享母版按管理员发布时的指定顺序排列。

- **`GET /api/parts/{part_id}` Response**：返回第 5.1 节定义的完整 `Part` JSON 对象；不存在或无权访问返回 `HTTP 404 {"detail": "该版本不存在、已过期或不属于当前会话。"}`。
- **`DELETE /api/parts/{part_id}` Response**：删除私有记录与磁盘目录，返回 `HTTP 200 {"ok": true}`；若目标为 `published > 0` 的共享版本或非本人版本，返回 `HTTP 404`。
- **`GET /api/parts/{part_id}/file/{kind}`**：
  - `kind = "stl"`：`Content-Type: model/stl`，`Content-Disposition: attachment; filename="part-{id[:8]}.stl"`，80 字节头 + 4 字节小端三角面计数 + `50 * N` 字节标准二进制毫米制 STL。
  - `kind = "step"`：`Content-Type: model/step`，`Content-Disposition: attachment; filename="part-{id[:8]}.step"`，以 `ISO-10303-21;` 开头的精确毫米制 OCCT B-Rep STEP 文件。
  - `kind = "py"`：`Content-Type: text/plain; charset=utf-8`，`Content-Disposition: attachment; filename="part-{id[:8]}.py"`，经 AST 规范化与几何验证的纯净 CadQuery Python 源码。
  - `kind = "json"`：`Content-Type: application/json`，`Content-Disposition: attachment; filename="part-{id[:8]}.json"`，完整 `metadata.json`（含零基面索引数组与双文件 SHA-256）。

#### 4.3.6 `POST /api/parts/{part_id}/stress` — 四面体有限元静力求解

- **Request JSON Schema（`main.StressSettings`）**：
```json
{
  "type": "object",
  "properties": {
    "load_kg": { "type": "number", "exclusiveMinimum": 0, "maximum": 5000, "default": 1 },
    "fixed": { "type": "string", "enum": ["-X", "+X", "-Y", "+Y", "-Z", "+Z"], "default": "-Z" },
    "direction": { "type": "string", "enum": ["-X", "+X", "-Y", "+Y", "-Z", "+Z"], "default": "-Z" }
  }
}
```
- **Response JSON Schema（HTTP `200 OK`）**：
```json
{
  "type": "object",
  "required": [
    "surface", "face_mpa", "peak_mpa", "scale_mpa", "displacement_mm",
    "nodes", "elements", "fixed_nodes", "force_nodes", "fixed_depth_mm",
    "loaded_depth_mm", "young_mpa", "poisson", "force_n", "load_kg", "fixed", "direction"
  ],
  "properties": {
    "surface": {
      "type": "object",
      "required": ["vertices_mm", "indices", "node_mpa"],
      "properties": {
        "vertices_mm": { "type": "array", "items": { "type": "number" }, "description": "外表面节点扁平 XYZ 毫米坐标 (长度 3*V)" },
        "indices": { "type": "array", "items": { "type": "integer" }, "description": "朝外绕序三角面零基顶点下标 (长度 3*F)" },
        "node_mpa": { "type": "array", "items": { "type": "number" }, "description": "体积加权恢复后的表面节点等效应力 MPa (长度 V)" }
      }
    },
    "face_mpa": { "type": "array", "items": { "type": "number" }, "description": "按原始 STL 面序排列的 IDW 近邻估计应力 (兼容字段)" },
    "peak_mpa": { "type": "number", "description": "全体四面体单元最大 von Mises 应力 (MPa)" },
    "scale_mpa": { "type": "number", "description": "表面节点应力第 99 百分位值 (视口色带上限)" },
    "displacement_mm": { "type": "number", "description": "最大节点合位移 (mm)" },
    "nodes": { "type": "integer" },
    "elements": { "type": "integer" },
    "fixed_nodes": { "type": "integer" },
    "force_nodes": { "type": "integer" },
    "fixed_depth_mm": { "type": "number" },
    "loaded_depth_mm": { "type": "number" },
    "young_mpa": { "type": "number", "const": 3000.0 },
    "poisson": { "type": "number", "const": 0.35 },
    "force_n": { "type": "number", "description": "load_kg * 9.80665" },
    "load_kg": { "type": "number" },
    "fixed": { "type": "string" },
    "direction": { "type": "string" }
  }
}
```
- **异常状态码**：`429`（`CAD 正忙，请稍后重试` 或超出每分钟 12 次限制）、`422`（`应力分析未完成 · <具体几何/残差原因>`）。

#### 4.3.7 内部 IPC 协议：`api <-> kernel` Unix Socket 帧格式（`wire.py`）
为彻底杜绝 Python `pickle` 反序列化漏洞，`api` 与 `kernel` 之间采用 **4 字节网络字节序无符号整数（`!I`）长度前缀 + UTF-8 紧凑 JSON（禁止 NaN） / 原始二进制块** 协议：
- 元数据帧上限：`MAX_METADATA = 10 MiB`（`kernel` 读取请求头硬限 `192 KiB`）；
- 二进制文件帧上限：`MAX_BLOB = 48 MiB`；
- 支持三种操作码（`op`）：
  1. `{"op": "ping"}` → 返回 `{"event": "result", "cadquery": "2.8.0", "trimesh": "5.2.6"}`；
  2. `{"op": "compile", "code": "...", "params": {...}, "expected"?: {...}, "intent"?: {...}}` → 先返回 `{"event": "compiled", "code": "...", "params": {...}}`，再返回 `{"event": "result", "dfm": {...}, "files": ["stl", "step"]}` 后紧跟 `[4B len + stl_bytes]` 与 `[4B len + step_bytes]`；出错则返回 `{"event": "error", "detail": "..."}`；
  3. `{"op": "stress", "settings": {...}}` 后紧跟 `[4B len + stl_bytes]` 与 `[4B len + step_bytes]` → 返回 `{"event": "result", ...stress_dict}`。

#### 4.3.8 双模型配置与会话联测

- `GET /api/connection` 返回 `source`、`model`、`routing`、`config`、`presets`、`candidate` 和 `check`。配置包含接入方式、型号、公开地址、密钥存在标志、测试状态与版本号，没有明文密钥。来源为 `none`、`session` 或 `environment`。个人记录损坏时返回 `unavailable`，阻止意外使用服务器密钥。
- `POST /api/connection` 接收同源回环地址或 HTTPS 页面的 JSON，最多 4,096 字节。须有有效会话、`Sec-Fetch-Site: same-origin` 和 `X-Factory-Action: connection`。提交 `action`、上次任务 ID `previous`、配置版本 `revision`（无值传 null）及已有暂存编号 `candidate_id`。并发冲突返回 409。可用随机的 32 位十六进制 `next_revision` 核对提交回执，断线仅重读状态。
- `save` 直接保存，`probe` 双端测试通过后保存。两者在 `config` 传入 `provider`（`aihubmix`、`openrouter`、`direct`、`custom`）、两项模型 ID、`json_mode` 和 `max_tokens`。官方直连分别使用 `openai_api_key` 与 `anthropic_api_key`，其他模式使用 `api_key`。自定义网关另需 `base_url`。只有当前会话的接入方式和规范化地址均相同时才可省略已保存的密钥。
- `probe.py` 并发向两端各发一次固定短请求，每次输出上限 16 个令牌、总限时 20 秒。每会话每分钟最多 6 次测试，进程最多同时测试 4 组。失败只返回角色和预设诊断，保留旧配置。探测与生成均禁止跳转。自定义网关每次连接前校验所有 DNS 结果，再绑定选定 IP，保留域名用于 Host 和 TLS 校验。拒绝元数据、链路本地、未指定、多播及普通私网目标，允许明确的回环地址和 Docker 宿主机别名。
- `session_configs` 用 Fernet 加密整份配置。HMAC-SHA256 使用服务器签名材料、用途标识、版本及会话 Cookie 派生密钥。事务内比对版本并回读验证。可继续读取旧 `aihubmix_keys`，成功保存后替换旧记录。`forget` 删除本会话的个人配置和暂存，恢复服务器默认路由。后续请求的健康状态、初始化信息和建模流程均使用当前配置。
- `local` 运行本地 CAD 检查。AiHubMix 兼容操作包括 `stage` 暂存、`configure` 联测新密钥、`resume` 继续、`restart` 重测、`discard` 删除暂存及 `retest` 复测。启动检查后响应 202，前端只轮询状态，可通过 `cancel` 取消。任务状态为 `running`、`passed`、`failed` 或 `cancelled`。
- 付费联测要求核对响应模型、Astra 规划与 Opus 编程顺序、真实的圆角报错和 Opus 修复、尺寸、体积、文件长度与 SHA-256。全部通过后，服务端对个人密钥加密并在 SQLite 事务内回读。后续构建按请求加载当前配置，运行中的构建继续使用自己的快照。个人设置不写入 `.env`。
- 网关身份校验使用 [AiHubMix 模型映射与回退文档](https://docs.aihubmix.com/cn/api/Model-Mapping-Fallback) 中的 `X-Aihubmix-Model`、`X-Aihubmix-Fallback` 及响应正文 `model`。只有固定 AiHubMix 接口可以提供网关证据。已确认路由时可接受空正文型号或经白名单核对的同版本别名。缺少网关型号时要求正文精确匹配请求型号或其有效日期快照。发生回退、型号冲突、跨快照切换或缺少可用证据时立即拒绝。具体判定由 `model_identity.py` 统一执行，CLI 和服务共用。
- 身份失败时 `check.identity` 提供有限枚举 `issue`、请求型号 `requested`、网关型号 `gateway`、正文型号 `body` 和冲突分片型号 `changed`。不符合公开型号格式的值会隐藏，不回传密钥、整份响应头或正文。规划和数值修复读取完整 JSON，生成 Python 代码保留流式响应，阶段进度仍通过 SSE 传输。
- `GET /api/connection/{part_id}/file/{stl|step}` 只提供同一会话当前联测产生的已校验文件。联测使用独立的版本命名空间，原设计的版本、历史和下载保持不变。进度存储在单进程 API 内，页面刷新仍可读取，重启 API 后清空联测状态。

---

## 5. 前后端核心数据结构与状态机

### 5.1 核心领域对象 `Part` 与 `DFM` 数据结构（TypeScript / JSON 完整定义）

```typescript
export type Params = Record<string, number | boolean>;

export type Spec = {
  title: string;                    // 零件简短中文标题 (1..64 字符)
  params: Params;                   // 1..32 个扁平独立控制参数
  labels: Record<string, string>;   // 与 params 同键的中文无单位标签 (<=36 字符)
  tolerance_mm: number;             // 装配配合间隙，默认 0.3 mm (0..10)
  constraints: string[];            // 关键功能与外观约束短语数组 (<=30 项)
  load_kg: number | null;           // 目标承重载荷 kg (0..5000 或 null)
  corrections?: Array<{             // units.reconcile 记录的显式核对修正轨迹
    parameter: string;
    from: number | string | boolean | null;
    to: number | string | boolean;
    source: string;
  }>;
};

export type DFM = {
  watertight: boolean;              // STL 是否完全水密闭合
  manifold: boolean;                // Manifold 3D 核验无流形错误且体积一致
  consistent_winding: boolean;      // 所有三角面法向绕序一致且有向体积 > 0
  vertex_links: number;             // 半边邻接图单连通顶点扇数量 (必须等于引用顶点数)
  self_intersections: boolean;      // libigl CGAL 三角面自交检测结果 (必须为 false)
  triangles: number;                // 最终二进制 STL 三角面总数 (<= 350,000)
  vertices: number;                 // 合并同位置顶点后的唯一顶点数
  dimensions_mm: [number, number, number];      // STL 包围盒 [X, Y, Z] 毫米尺寸
  bounds_mm: [[number, number, number], [number, number, number]]; // [[xmin,ymin,zmin],[xmax,ymax,zmax]]
  surface_mm2: number;              // 外表面积 (mm²)
  volume_cm3: number;               // STL 网格积分体积 (cm³)
  mass_g: number;                   // PLA 一阶壳体+20%填充预估克重 (g)
  seconds: number;                  // 0.2mm 层高预估打印秒数
  print: {
    density_g_cm3: 1.24;
    infill: 0.2;
    layer_mm: 0.2;
    layers: number;
    flow_mm3_s: 5.5;
    wall_mm: 0.84;
    skin_mm: 0.8;
  };
  overhang: {
    threshold_deg: 45;
    faces: number[];                // 对应下载二进制 STL 的零基悬垂三角面下标数组
    area_mm2: number;
    area_pct: number;
    max_deg: number;
    severe: boolean;                // area_pct >= 5% 时为 true
  };
  wall: {
    threshold_mm: 1.2;
    sample_count: number;
    min_mm: number | null;
    p05_mm: number | null;
    thin_faces: number[];           // 低于 1.2 mm 的零基三角面下标数组
    thin: boolean;
  };
  fits_bed: boolean;                // max(X, Y) <= 256.0001 mm
  bed_contact_mm2: number;          // Z <= zmin + 0.025 mm 的贴床三角面总面积
  needs_attention: boolean;         // !fits_bed || overhang.severe || wall.thin || !bed_contact || !sample_count
  inspection: Record<string, number | string>; // 功能尺寸射线复测实测键值 (见 6.3 节)
  step_valid: boolean;              // STEP 独立回读是否为单一有效实体
  step_dimensions_mm: [number, number, number]; // STEP 精确 B-Rep 包围盒尺寸
  step_volume_cm3: number;          // STEP 精确体积 (cm³)
  solid_count: 1;
  stl_bytes: number;                // 严格等于 84 + 50 * triangles
  step_bytes: number;
  collapsed_removed: number;        // 导出时清理的 OCCT 极点数值零面积退化面数量
};

export type Part = {
  id: string;                       // 32 位小写 hex 唯一不可变版本 ID
  created: number;                  // 创建时刻毫秒时间戳
  kind: "generate" | "reinforce" | "tune" | "code";
  parent_id: string | null;
  prompt: string;
  spec: Spec;
  defaults: Params;                 // 该设计链条的初始默认参数（供「重置」按钮恢复）
  code: string;                     // 规范化后可独立复编译的 CadQuery Python 源码
  dfm: DFM;
  llm_routing?: "aihubmix" | "direct" | "gateway" | "single" | null; // 该版本使用的通道，纯本地为 null
  model_calls?: Array<{role: "planner" | "worker", model: string, reported_model: string | null, gateway_model?: string | null, gateway_fallback?: boolean, repair_round: number, status: "error" | "received"}>;
  model: string | null;             // 参与调用的请求模型摘要，未调用时为 null
  llm_calls: number;                // 已发起的模型请求数，手动编译与调参只在开启自愈且触发修复时调用
  intent_checks?: boolean;          // 是否启用了自然语言意图尺寸射线校验
  orthogonal_grip?: boolean;        // 是否属于正交直棱柱桌夹构型
  repairs: Array<{ round: number; stage: number; trace: string }>;
  stages: Array<{ index: number; status: string; elapsed_ms: number; detail: string }>;
  elapsed_ms: number;
  sha256: { stl: string; step: string };
};
```

### 5.2 持久化存储结构与会话鉴权机制（`store.py` & `main.py`）

1. **磁盘目录布局（位于 `DATA_DIR`，容器内挂载为 `/store`）**：
   - `/store/.session-key`：首次启动以 `0o600` 权限生成的 32 字节密码学随机密钥；内存中实际签名密钥由 `HMAC-SHA256(.session-key, FACTORY_PASSWORD)` 派生，因此修改 `FACTORY_PASSWORD` 会自动使所有旧会话 Cookie 立即失效。
   - `/store/factory.sqlite`（启用 `PRAGMA journal_mode=WAL`）：
     ```sql
     CREATE TABLE IF NOT EXISTS revisions (
         id TEXT PRIMARY KEY,
         owner TEXT NOT NULL,
         title TEXT NOT NULL,
         kind TEXT NOT NULL,
         created INTEGER NOT NULL,
         bytes INTEGER NOT NULL,
         published INTEGER NOT NULL DEFAULT 0
     );
     CREATE INDEX IF NOT EXISTS by_owner ON revisions(owner, created DESC);
     ```
   - `/store/parts/<32位hex_id>/`：每个版本拥有独立不可变子目录，内含 `metadata.json`、`part.stl`、`part.step`。
2. **会话派生与零明文隐私保护**：
   - 客户端 Cookie `factory_session` 格式为 `<token: 64 hex>.<hmac_sig: 64 hex>`，属性为 `HttpOnly; SameSite=Strict; Path=/; Max-Age=86400 * max(30, RETENTION_DAYS)`（开启 `SECURE_COOKIES=true` 时附加 `Secure`）。
   - 数据库 `revisions.owner` 列不存储原始 `token`，而是存储 `SHA-256(token)` 的十六进制摘要。即便数据库文件被备份查看，也无法反推伪造任何在线用户的 Cookie。
3. **无损原子写入与配额淘汰协议（`Store.save`）**：
   - 先在 `/store/parts/.tmp-xxxxxx/` 临时目录内以独占模式 `xb` 写入三个文件并逐一执行 `os.fsync()`；
   - 开启 SQLite `BEGIN IMMEDIATE` 写锁事务 → 计算过期版本（超过 `RETENTION_DAYS` 的未发布版本）与超出当前会话 `MAX_REVISIONS - 1` 的旧版本并执行 `DELETE` → 统计剩余总字节数 `SUM(bytes) + total` 是否超出 `STORAGE_LIMIT_MB` → 若超限则抛出 `OSError` 触发 SQLite 自动回滚（此前拟淘汰的旧记录和磁盘文件全部完好保留！）→ 未超限则 `INSERT` 新记录并将临时目录原子 `rename()` 为正式目录 → 事务提交成功后，再异步清理已淘汰旧版本的磁盘目录。

### 5.3 前后端协同构建状态机

```mermaid
stateDiagram-v2
    state "未初始化 (Bootstrapping)" as Booting
    state "密码锁定态 (Locked 401)" as Locked
    state "空热床待命 (IdleEmpty)" as IdleEmpty
    state "已加载有效零件 (IdleReady)" as IdleReady
    state "滑块 300ms 防抖等待 (Debouncing)" as Debouncing
    state "阶段1: 工程参数解析中 (Stage1Spec)" as Stage1Spec
    state "核对形状与尺寸 (ReviewPlan)" as ReviewPlan
    state "阶段2: CadQuery 代码生成中 (Stage2Code)" as Stage2Code
    state "阶段3: 沙盒 B-Rep 编译中 (Stage3Compile)" as Stage3Compile
    state "阶段4: 双格式回读与 DFM 质检中 (Stage4DFM)" as Stage4DFM
    state "AI 自动修复诊断中 (AutoRepair 1..3)" as AutoRepair
    state "构建失败回滚保留旧件 (BuildFailed)" as BuildFailed

    [*] --> Booting
    Booting --> Locked : "启用 FACTORY_PASSWORD 且无有效 Cookie"
    Locked --> Booting : "POST /api/login 验证通过"
    Booting --> IdleEmpty : "history 为空"
    Booting --> IdleReady : "加载最近私有版本或共享母版"

    IdleEmpty --> Stage1Spec : "提交 generate 需求"
    IdleEmpty --> Stage3Compile : "提交 code 编辑器源码 (跳过阶段 1/2)"

    IdleReady --> Stage1Spec : "提交 generate 或 reinforce"
    IdleReady --> Debouncing : "拖动参数滑块 / 切换开关"
    Debouncing --> Debouncing : "300ms 内继续修改 (重置计时器)"
    Debouncing --> IdleReady : "参数改回与当前版本一致"
    Debouncing --> Stage3Compile : "300ms 到期提交 tune (跳过阶段 1/2)"
    IdleReady --> Stage3Compile : "编辑器提交 code (跳过阶段 1/2)"

    Stage1Spec --> ReviewPlan : "收到 plan，规划流结束"
    ReviewPlan --> ReviewPlan : "修改参数后更新草图，或出现版本冲突后重新核对"
    ReviewPlan --> IdleReady : "修改需求，保留旧件"
    ReviewPlan --> IdleEmpty : "修改需求，未有成品"
    ReviewPlan --> Stage2Code : "确认并生成，消费当前版本"
    Booting --> ReviewPlan : "原标签页的未确认方案仍有效"
    Stage1Spec --> BuildFailed : "模型未配置 / 鉴权失败 / 校正后仍无效"

    Stage2Code --> Stage3Compile : "脚本输出完整"
    Stage2Code --> AutoRepair : "截断或 repeating_tail 死循环 (轮次 < 3)"
    Stage2Code --> BuildFailed : "耗尽 3 轮或上游中断"

    Stage3Compile --> Stage4DFM : "OCCT 输出单一正体积有效 Solid"
    Stage3Compile --> AutoRepair : "AI 模式语法/AST/OCCT 报错 (轮次 < 3)"
    Stage3Compile --> BuildFailed : "tune/code 模式报错或 AI 耗尽 3 轮"

    Stage4DFM --> IdleReady : "六重几何门禁 + 射线复测通过 + 原子落盘 complete"
    Stage4DFM --> AutoRepair : "AI 模式非水密/自交/功能尺寸不符 (轮次 < 3)"
    Stage4DFM --> BuildFailed : "tune/code 门禁未过或 AI 耗尽 3 轮"

    AutoRepair --> Stage2Code : "注入 Traceback + 出错行 + correction_hint"

    Stage1Spec --> IdleReady : "用户点击停止当前任务 (AbortController)"
    Stage2Code --> IdleReady : "用户点击停止当前任务 (AbortController)"
    Stage3Compile --> IdleReady : "用户取消或新滑块抢占旧 tune 流"
    BuildFailed --> IdleReady : "保留 lastRef 上一有效零件 / 关闭错误横幅"
    BuildFailed --> IdleEmpty : "无历史有效零件时返回空热床"
```

---

## 6. 关键技术难点与工程实现方案

### 6.1 难点一：双层 `fork()` 沙盒、`libseccomp` 内核级过滤与 AST 静态可达性审计

大模型生成的 Python 脚本属于典型的**不可信代码**，且 OCCT C++ 内核在处理极端退化几何时可能引发段错误（SIGSEGV）、死循环或内存暴涨。系统通过四道防线彻底解决安全与稳定性难题：

1. **单线程预加载 Fork Server（`kernel.py`）**：
   - `cadquery`、`OCP`、`vtk`、`igl`、`gmsh` 冷启动导入需数秒且占用数百 MB 共享只读页。`kernel.py` 在主进程单线程状态下一次性导入上述库（强制检查 `/proc/self/task` 线程数等于 1，防止多线程 `fork` 锁死），并清除除 `PATH`、`HOME`、`*_NUM_THREADS` 外的全部环境变量。
2. **双层子进程与资源增量限额（`sandbox.py`）**：
   - 第 1 层 `CADHandler` 子进程设置总请求保护（CPU `65 s`、增量虚拟内存 `+2700 MiB`、墙钟 `85 s`）；
   - 执行用户脚本时，`run_isolated()` 创建单向匿名管道 `os.pipe()` 并 `os.fork()` 出第 2 层评估子进程：
     - 调用 `prctl(PR_SET_PDEATHSIG, SIGKILL)` 确保父进程异常退出时子进程立即被内核强杀；
     - `os.environ.clear()` 并遍历 `/proc/self/fd` 关闭除管道 `writer` 外的所有文件描述符（彻底切断 Unix Socket 与标准输入）；
     - 读取 `/proc/self/statm` 当前基线虚拟内存，在已预加载的 OCCT 共享库基线之上精准施加 `+1024 MiB` 的 `RLIMIT_AS` 增量内存上限，同时施加 `RLIMIT_CPU = 25s`、`SIGALRM = 40s`、`RLIMIT_FSIZE = 64MiB`、`RLIMIT_CORE = 0`；
     - 将 OCCT 内部线程池锁死为单线程（`OSD_ThreadPool.DefaultPool_s(1)`）。
3. **`libseccomp` 默认 `EPERM` 系统调用白名单（`sandbox.py:apply_filter`）**：
   - 通过 `ctypes` 直接调用 `libseccomp.so.2`，先开启 `PR_SET_NO_NEW_PRIVS`，初始化默认动作为 `SCMP_ACT_ERRNO(EPERM)` 的过滤器，**仅放行 32 个纯内存计算与管道回写必需的系统调用**（`read`, `write`, `writev`, `close`, `fstat`, `lseek`, `brk`, `mmap`, `mprotect`, `munmap`, `mremap`, `madvise`, `getpid/tid/uid/euid/gid/egid`, `clock_gettime`, `gettimeofday`, `time`, `rt_sig*`, `sigaltstack`, `futex`, `sched_yield`, `sched_getaffinity`, `getrandom`, `restart_syscall`, `exit`, `exit_group`）。任何 `open`/`openat`、`socket`、`connect`、`clone`/`fork`、`execve`、`ptrace` 调用在 Linux 内核态直接返回 `EPERM`；若环境不支持 seccomp 则立即拒绝执行。
4. **AST 语法子集与参数反向可达性图审计（`program.py` & `audit.py`）**：
   - **AST 节点与属性白名单**：节点总数上限 `6,000`，仅允许 `NODES` 列表中的基础语句与表达式（禁止 `try`、`while`、`class`、`with`、`lambda`、`ImportFrom`、装饰器、类型注解、以下划线 `_` 开头的任何标识符以及对容器/字典的下标写操作 `ast.Subscript(ctx=Store)`）；`__builtins__` 仅注入 21 个纯计算函数（无 `open`、`eval`、`exec`、`getattr`、`__import__`），`cq` 与 `math` 使用 `SimpleNamespace` 封装只读公开符号。
   - **反向数据流可达性检查（`audit.py:used_parameters`）**：大模型常犯“声明了 `PARAMS['wall_thickness_mm']` 甚至赋值给局部变量，但最终构建 `result` 时忘了使用该变量”的隐蔽错误，导致前端滑块拖动毫无反应。`audit.py` 构建从变量写集合到变量读集合及 `PARAMS["key"]` 读取集合的依赖有向图，从终点 `"result"` 出发执行反向图遍历（BFS/DFS），若发现 `set(params) - reachable_params` 非空，直接报错 `"Unused PARAMS: ... Feed every control to result"`，逼迫模型在自愈轮次真正把每个滑块参数接入实体几何！同时静态追踪 `math.radians(...)` 返回值流向，拦截将弧度传入期望角度制（Degrees）的 `twistExtrude`、`rotate`、`revolve` 等高频错误。

### 6.2 难点二：无 LLM 亚秒级参数重编译与桌面端脚本兼容（`program.py`）

- **字面量头部定点替换**：强制约定脚本首条非导入语句必须是 `PARAMS = {...}` 且能通过 `ast.literal_eval()` 解析（包含 `1..32` 个布尔或 `[-10000, 10000]` 有限数值）。当处于 `tune` 模式时，`parse()` 校验 `overrides` 键名存在且布尔/数值类型严格一致（计数类参数额外校验为 `0..500` 整数），然后按 AST 定位的 `h.lineno .. h.end_lineno` 精确替换字典文本并保留脚本其余注释与行号结构，直接送入 OCCT 编译，全程 **0 Token、0 网络开销**，常规件耗时仅 **200 ~ 800 ms**。
- **CQ-editor `show_object` 无副作用归一化（`normalize_output`）**：仅当 AST 最后一条顶格语句为无关键字参数的单标识符调用 `show_object(var)`，且 `var` 已在脚本中赋值、未自定义同名函数、不与已有 `result` 冲突时，在源码层将其移除（当 `var == "result"`）或替换为 `result = var`，既兼容工程师从桌面端粘贴代码，又绝不在沙盒中暴露任何显示接口。

### 6.3 难点三：六重几何门禁、DFM 采样算法与 7 类功能尺寸射线计量

#### 6.3.1 六重几何与拓扑硬门禁（`geometry.py`）
1. **OCCT B-Rep 合法性与物理尺度校核**：`len(s.Solids()) == 1`、`len(Faces) <= 8000`、`s.isValid()`、`BRepAlgoAPI_Check(..., True, False).IsValid()`，且包围盒三轴尺寸均在 `[0.05 mm, 2000 mm]` 物理区间内；随后 `place_on_bed()` 将 XY 包围盒中心平移至 `(0, 0)`、最低点平移至 `Z = 0`（严禁任何缩放或篡改几何）。
2. **毫米制 STEP 独立回读核验**：以 `unit="MM"` 导出 `.step`（文件大小 `100 B < size < 48 MiB`），再用 `cq.importers.importStep` 重新解析，验证仍为 1 个有效 Solid，且与原 B-Rep 体积相对误差 `<= 2e-4`（0.02%）、包围盒各坐标绝对偏差 `<= 0.015 mm`。
3. **二进制 STL 离散精度与退化面净化**：以绝对线性偏差 `0.025 mm`、角度偏差 `0.115 rad` 导出二进制 STL（三角面数 `<= 350,000`）。针对 OCCT 在球极/回转极点偶发生成的零面积坍缩三角形，仅剔除高度 `< 1e-8` 的数值退化面后重新写出二进制字节并重读，确保后续所有面索引与最终下载的 `.stl` 文件 **100% 零基逐面对应**。校验 STL 与精确 B-Rep 包围盒偏差 `<= 0.06 mm`、体积相对偏差 `<= 1.2%`。
4. **水密性、绕序与正体积核验**：`mesh.merge_vertices(digits_vertex=8)`（保持面序不变），要求 `is_watertight == True`、`is_winding_consistent == True`、`is_volume == True`、`volume > 0`、无重复面。
5. **半边对偶流形顶点邻域图检测（`check_vertex_links`）**：普通水密检查（每条边恰好属于 2 个面）无法发现“两个立方体仅共用一个角点”的领结形（Bow-tie）非流形顶点。系统对 `edges_unique_inverse` 构建半边 `twin` 映射与面内后继 `successor` 稀疏邻接矩阵，使用 `scipy.sparse.csgraph.connected_components` 统计围绕顶点的闭合面扇（Face Fans）连通分量数 `fans`，若 `fans != 被引用的唯一顶点数` 则立即判定存在非流形奇异顶点并拒绝！
6. **CGAL 精确谓词自交检测与 Manifold 3D 交叉认证**：调用 `igl.copyleft.cgal.remesh_self_intersections(..., detect_only=True, first_only=True)` 检测是否存在任何自交三角面（例如两个未做 `.union()` 仅简单拼合穿透的网格）；再构造 `manifold3d.Manifold` 校验 `status() == Error.NoError` 且体积相对偏差 `<= 1e-5`。

#### 6.3.2 DFM 壁厚、悬垂与打印工艺估算（`geometry.py`）
- **确定性低差异壁厚采样（`thickness`）**：结合按三角面面积累积分布（CDF）均匀分层抽取的 `1024..6000` 个面内固定种子随机重心坐标点（`rng = default_rng(4181)`，保证多次版本迭代可比）与最多 `3,000` 个面中心点，沿内法线 `-n` 偏移 `0.002 mm` 发射 Embree 加速射线（`embreex`），仅采纳命中相对壁面外法线与射线方向点积 `dot > 0.80`（近似平行相对壁）的首交距离，统计最小值 `min_mm`、第 5 百分位 `p05_mm` 及 `< 1.2 mm` 的薄壁面索引 `thin_faces`。
- **切片器标准悬垂角识别**：排除最高顶点 `Z <= zmin + 0.025 mm` 的贴床底面，按 `angle = arcsin(clip(-n_z, 0, 1))` 计算悬垂角（竖直壁 `0°`，悬空朝下水平顶棚 `90°`）。`angle > 45°` 的三角面记入 `overhang.faces`，面积占比 `>= 5%` 标记 `severe = True`。
- **PLA 耗材与时长一阶壳体模型**：设 PLA 密度 `1.24 g/cm³`、两道 0.42 mm 外墙共 `0.84 mm`、上下各 4 层 0.2 mm 表皮共 `0.8 mm`、内部 `20%` 填充，按面法线水平/垂直分量加权估算壳体体积 `shell`，总挤出体积 `extruded = shell + 0.2 * (volume - shell)`，平均体积流量 `5.5 mm³/s` 乘 `1.2` 运动折算系数外加每层 `2.5 s` 换层开销。

#### 6.3.3 成品 STL 7 类功能尺寸射线与布尔差集复测（`inspection.py` & `kernel.py`）
当请求与参数提供明确依据时，直接对导出的 STL 网格进行非接触式几何计量，防止“水密但画错功能”：
1. **敞口容器总高与平底厚度**：在中心附近 5 个非对称偏移点从顶向下发射垂直射线，验证至少 4 点恰好产生 2 次交点（底面 `Z≈0` 与内腔底面 `Z≈floor_mm`），杜绝内腔切穿底板或封死顶部。
2. **光滑圆柱内腔直径**：在半高平面沿 48 个极角方向从中心向外发射水平射线，独立校验半径，防止内径算错（忘记减去棱纹深度）或内腔偏心。
3. **平行桌夹开放间隙与进入朝向**：在三轴 `27 × 27` 网格发射穿透射线寻找间距等于 `desk_thickness_mm + tolerance_mm`（容差 `±0.075 mm`）的成对内壁，并在间隙中点向横向发射逃逸射线，要求至少 3 条采样点的间隙能无遮挡通向指定开口方向（如 `-Y`），彻底区分真实开放夹口与封闭内部空洞。
4. **直角夹具上下爪共享咬合深度（`jaw_overlap`）**：从夹口净空向 `+Y` 测至止挡背板，再从上下两爪内壁微入材料处向 `-Y` 测至各自自由边，逐点取较短爪的重叠长度求中位数，防止“下爪够长但上爪被削短”。
5. **分离挂臂与末端上翘挡唇（`measure_arms`）**：在 `+Y` 侧 14 条横截面上从高空向下投射高密度网格包络，校验分离挂臂的连续区间段数 `arm_count`、臂宽 `arm_width_mm`、臂间净距 `arm_gap_mm` 以及自由端相对承托面的上翘高差 `lip_rise_mm`。
6. **走线槽开关真实布尔差集核验（`geometry.check_cut`）**：对于 `orthogonal_grip` 且 `cable_slot=True` 的设计，`kernel.py` 自动在第二个干净沙盒中将 `cable_slot` 设为 `False` 重编译一次，在**未重居中的原始脚本坐标系**下计算 `plain.cut(part)` 布尔差集，校验确实切除了单一连续局部缺口、未整宽削短上爪，并复核居中偏移、槽宽、槽深与垂直贯通厚度。
7. **圆盘外径、中心通孔与分度圆均布通孔阵列**：先用 Z 向射线验证孔心完全贯通，再用半高 24 向扇形射线验证孔径（抓出将直径误传给 `.circle(radius)` 导致孔大一倍的经典错误）；沿分度圆周投射 `4,096 .. 65,536` 条高密度 Z 向射线（跨 `0°/360°` 接缝闭合合并贯通弧段），精确清点通孔数量并校验等分角最大偏差。

#### 6.3.4 交互式四面体静力学有限元求解（`stress.py`）
- 使用 Gmsh OCC 内核直接读取精确 `.step` 实体，按最大包围盒尺寸的 `1/14` 作为目标网格尺寸划分一阶四面体网格（控制节点 `<= 11,000`、单元 `<= 240,000`，总体积与 STL 误差 `<= 12%`）。
- 自动在选定固定轴端搜索平面（或曲面的非共线窄帽区，秩 `>= 2`）固定全部自由度，在对端节点均分 `F = load_kg * 9.80665 N`。
- 使用 `scikit-fem` 组装各向同性线弹性刚度矩阵（PLA `E = 3000 MPa`, `ν = 0.35`），求解位移并校验相对残差 `<= 1e-5`。
- 按单元体积加权将四面体常数 von Mises 应力平滑恢复至节点，提取外表面三角网格并依据内部单元质心校正朝外绕序，交由前端自定义片元着色器在三角面内插值标量后再映射 5 色渐变色带（上限为表面节点 P99），保留局部应力梯度细节。

### 6.4 难点四：多故障模式感知的 AI 3 轮自愈闭环（`pipeline.py` & `llm.py`）

- 当 Stage 2/3/4 任一环节抛出 `IncompleteProgram` 或 `KernelError` 时，`pipeline.py` 在 `max_repairs = 3` 预算内构造结构化 `repair` 上下文：
  - **截断或重复循环（`incomplete=True`）**：不回传冗长残缺代码，直接附加精简重写指令（使用短变量名、`for` 循环代替重复语句、无注释、控制在 35 行以内）；
  - **编译或几何检验报错**：正则提取 `File "part.py", line (\d+)` 对应的源码精确行文本，附上末尾 `3,400` 字符清洁 Traceback（`clean_trace` 已隐去服务端绝对路径与内存地址）及 `correction_hint()` 针对 15+ 类高频错误生成的精准修复处方；
  - **重复同一错误脱困（`repeated=True`）**：若本轮报错末行与此前修复轮次完全相同，自动不把上一轮失败代码作为 `assistant` 历史塞入上下文，而是插入“此前尝试已多次因同一错误失败，请抛弃旧实现从原始规格重新构建”指令，显著提升小模型跳出死胡同的成功率。

---

## 7. 安全与熔断降级设计

| 防护维度 | 具体工程措施与阈值配置 | 故障/攻击触发时的系统行为 |
| --- | --- | --- |
| **容器网络与权限隔离** | `docker-compose.yml` 中 `web` 仅绑定 `${BIND_ADDRESS:-127.0.0.1}:${WEB_PORT:-3210}:3000`；`kernel` 设置 `network_mode: none`；三容器全部 `read_only: true`、`cap_drop: [ALL]`、`no-new-privileges:true`、`pids_limit: 128`、UID `10001`、`tmpfs` 挂载 `noexec,nosuid,nodev` | 即使 `kernel` 内的 C++ 几何库出现内存破坏漏洞，攻击者也无网络出栈通道、无 root 权限、无持久卷可写、无宿主机密钥可读 |
| **多级并发槽位与速率熔断** | 每会话限流：登录 `12/min`、AI 生成/加固 `MAX_GENERATIONS_PER_HOUR`（默认 `30/h`）、直接编译 `MAX_COMPILATIONS_PER_MINUTE`（默认 `45/min`）、静力求解 `12/min`；进程级并发：`app.state.ai` 信号量（`LLM_CONCURRENCY=2`）、`app.state.cad` 信号量（`2`）、`kernel` `max_children=4`、全局活跃 SSE 流上限 `12` | 超出个人限流返回 `429` + `Retry-After`；队列超 `12` 返回 `503 编译队列已满`；LLM 槽位满时 SSE 自动实时提示“等待模型服务空闲”而不直接报错 |
| **子进程超时强杀与内存保护** | 评估子进程 `RLIMIT_CPU=25s`、`SIGALRM=40s`、增量 `RLIMIT_AS=+1024MiB`；外层处理器 `CPU=65s`、`SIGALRM=85s`、增量 `+2700MiB`；`wire.request` 异步总超时 `100s`；容器硬内存上限 `kernel=4g`、`api=1g`、`web=1g` | 恶意指数级布尔网格爆炸或死循环在 40 秒/1GiB 内被内核直接信号终止（如退出码 `-14` / `-9`），主服务毫秒级回收僵尸进程并继续服务后续请求 |
| **无密钥 / 模型故障优雅降级** | `Settings.configured` 按角色检查型号、目标地址和密钥；前端依据 `boot.model` 状态控制引导提示，且将编辑器编译（`mode="code"`）、滑块微调（`mode="tune"`）、静力求解、历史浏览与双格式下载完全独立于 LLM 链路 | 无 API Key 或上游云端大模型宕机时，工作台自动降级为纯本地参数化 CadQuery Web IDE 与 DFM 质检台，已有版本调参与手写脚本编译 100% 正常可用 |
| **浏览器渲染与安全响应头保护** | `next.config.ts` 下发 `Content-Security-Policy`、`X-Frame-Options: SAMEORIGIN`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer`；`Viewport.tsx` 封装 `GLBoundary` React 错误边界与动态 DPR 降级 | WebGL2 上下文丢失或未开启硬件加速时显示友好重试面板而非白屏；软件渲染慢帧自动降分辨率防止浏览器主线程卡死 |
