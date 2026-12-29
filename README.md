# Parametric 3D Factory · 一句话 3D 打印件工厂

[![License MIT](https://img.shields.io/badge/License-MIT-2ea44f)](LICENSE)
[![CI](https://img.shields.io/badge/CI-GitHub_Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](docker-compose.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](backend/Dockerfile)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-111111?logo=nextdotjs&logoColor=white)](frontend/package.json)

在浏览器里描述想打印的零件，核对草图和尺寸，调整工程参数或修改 CadQuery 源码，检查壁厚与悬垂，最后导出 **STL 和 STEP**。

在网页选择[四种双模型接入方式](#2-双模型接入与模型分工)之一，连接后直接输入需求。服务器也支持[兼容 OpenAI 的 API](#显式启用兼容服务) 和[本机 Ollama 免费推理](#本机-ollama)。**没有 API Key 也能用**，在编辑器里粘贴[垫圈脚本](examples/washer.py)，即可本地编译、调参、检查几何并导出。

[启动工作台](#1-启动工作台) · [上手实测](docs/07_上手实测.md) · [部署与运维](docs/05_部署与运维手册_Ops.md) · [质量报告](docs/06_项目全面质量升级报告.md) · [第三方许可](THIRD_PARTY_NOTICES.md)

![螺旋笔筒的工作台示例，左侧调整尺寸和棱纹，中央预览实体，右侧查看 DFM 报告与 CadQuery 源码](docs/quality-assets/studio.png)

*图为已编译的螺旋笔筒。全新部署从空热床开始，截图中的零件不会预装。*

<details>
<summary>查看壁厚分析示例</summary>

![壁厚分析将圆环的 0.8 mm 薄壁标为红色，右侧显示工艺阈值和定位入口](docs/quality-assets/wall.png)

</details>

## 1. 启动工作台

使用 Linux x86-64 容器、Docker Engine 和 Compose v2，浏览器需要 WebGL 2。建议为容器准备 4 核 CPU、8 GiB 可用内存以及 12 GiB 空间。使用本机推理需另留模型内存。首次构建会从镜像仓库、PyPI、Debian 和 npm 下载 OCCT、VTK 等依赖，耗时依网络和磁盘而定。

在包含 `docker-compose.yml` 的项目目录运行以下命令。已有 `.env` 时保留原配置。

```bash
test -f .env || cp .env.example .env
chmod 600 .env
# 可先保留空密钥，启动后在工作台填写
docker compose up -d --build --wait
docker compose ps
curl -fsS http://127.0.0.1:3210/api/health
```

前台使用 `docker compose up --build`，安装了独立 Compose 命令的环境也可以用 `docker-compose up --build`。浏览器打开 [工作台](http://127.0.0.1:3210/)。仅 Web 服务对宿主机开放端口。默认监听本机回环地址，未向公网发布。健康检查会连接实际几何进程，`llm_configured` 只表示配置齐全，可在模型面板测试授权和可用性。

- 首次打开时，256 × 256 mm 热床、工程参数和设计历史均为空。「设计需求」框显示写法和示例，点「耳机挂钩」「螺旋笔筒」「手机支架」或「理线夹」只会填入文字。刷新时，同一浏览器会话会恢复最近一个可用的私有版本。
- **① 配置 AI 模型**。点空热床上的「立即配置模型」，选择接入方式并保存。已有可用配置时会直接显示第二步。
- **② 左上角输入需求生成**。保存后光标会移到「设计需求」框。输入文字后点「预览形状与尺寸」或按 Ctrl / ⌘ + Enter，核对草图后再点「确认并生成」。
- 没有密钥时也能启动，点「或跳过 AI，直接编写 CadQuery 脚本」即可使用本地几何功能。AI 生成缺少配置会明确提示，绝不返回替代零件。
- 网页保存的个人配置立即生效。仅在修改服务器的 `.env` 后执行 `docker compose up -d --force-recreate --no-deps api`，然后刷新网页。更改源码后执行 `docker compose up -d --build --wait`。
- 通过 `docker compose logs --tail 100 -f web api kernel` 看服务日志。执行 `docker compose down` 停机，保留持久卷。加上 `-v` 会删除包含模型与会话密钥的数据卷。

### 先看形状，再生成打印件

1. 纯文字就能预览。例如输入「做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm」。如果有实物或图纸，在需求框内点「添加参考图」，也可以粘贴或拖入，按实际方向标记视角。最多 3 张 JPG、PNG 或静态 WebP，单张不超过 12 MB 和 4800 万像素。请写清用途、至少一个实测尺寸、孔是否贯穿和要保留的空位。没有可靠比例尺的照片无法给出准确绝对尺寸。
2. 点击预览才把需求及选中的图片发送给规划模型，按用量计费。浏览器会按方向解码、去除原文件元数据并压缩成 JPEG，最长边 1600 像素。服务端重新解码验证。工作台不存原图或压缩图，识别出的特征和尺寸可随工程规格保留。请先裁掉图片中的敏感文字和无关人物。图片也会由你配置的模型服务商处理。
3. 拖动草图旋转，切换「正视」「右视」「俯视」核对外廓、朝向和开孔。带图时可以切回每张参考图对照。注意图纸读数、估算值和遮挡提示。草图是简化几何体的布尔组合，可省略圆角、螺纹及复杂曲面。此时没有新版本或新导出文件，背景视口仍是上一个已验证的零件。
4. 改数值后点「更新草图」，由本地几何内核重算，不调用模型。重算成功后，说明中引用的参数会同步显示新值和单位。缺失的尺寸标为「待核对」。若形状理解有误，点「修改需求」放弃草图，补充文字或调整图片再预览。关闭对话框可点「继续核对草图」。同一浏览器标签页刷新后可恢复最近一次已计算的方案。图片和未提交修改不会恢复。方案暂存在单个 API 进程内存中，最多 1 小时，每会话至多 3 份，合计最多 48 份，重启或超限时可能提前清除。
5. 只有「确认并生成」才将选定版本交给编程模型生成并校验 CadQuery。请求按用量计费。核对后的参数优先于原文字。生成后在「工程规格」查看初始草图外廓与当前实体尺寸。「AI 一键物理加强」也经过核对。手动编译、已有零件的参数滑块及独立的引擎联测沿用原流程。

## 2. 双模型接入与模型分工

打开[模型配置](http://127.0.0.1:3210/#model)，或点「工作台与引擎」（手机点「引擎」）。OpenAI GPT 负责尺寸、公差与草图规划，Anthropic Claude 负责编写 CadQuery 2.8 和根据 Traceback 修复脚本。默认型号为 `gpt-6.3-astra` 和 `claude-opus-5-6`。

| 接入方式 | 需要填写 | 服务地址 |
| --- | --- | --- |
| [AiHubMix](http://127.0.0.1:3210/#aihubmix) | 一把可访问两款模型的密钥 | `https://aihubmix.com/v1` |
| OpenRouter | 一把可访问两款模型的密钥 | `https://openrouter.ai/api/v1` |
| 官方直连 | OpenAI 和 Anthropic 各一把密钥 | OpenAI Chat Completions 和 Anthropic 原生 Messages，分别直连官方 API |
| 自定义聚合网关 | 一把密钥和网关 Base URL | 填写 OneAPI、NewAPI、LiteLLM 等的接口前缀，例如 `https://gateway.example.com/v1` |

「高级模型设置」可修改两项模型 ID、JSON Mode 和最大输出上限。OpenRouter 预填 `openai/gpt-6.3-astra` 与 `anthropic/claude-opus-5.6`，请按[模型目录](https://openrouter.ai/api/v1/models)及账号权限核对。自定义网关须同时支持两个模型的 Chat Completions 接口。容器访问宿主机服务可用 `host.docker.internal`，容器内的 `127.0.0.1` 指向 API 容器自身。

- **测试连接并保存**向两款模型各发送一次固定短请求，每次最多输出 16 个令牌，可能计费。两者均通过才保存。失败时面板标明角色和原因，当前配置保持不变。
- **直接保存**只校验并加密保存，不调用上游。此时显示「个人配置 · 未测试」，首次生成前可再做连接测试。
- **清除个人配置**恢复服务器默认值。未设置默认值时回到第一步。个人设置仅属于当前浏览器会话，修改同一接入和地址的参数时密钥可留空。换接入方式或地址需重新输入。

密钥仅可通过本机回环地址或同源 HTTPS 提交。局域网 HTTP 页面可以查看面板，不能提交密钥。请使用可信网关，公网地址建议使用 HTTPS。工作台不向浏览器回传密钥，也不把个人配置写入 `.env`。

### 可选的 CAD 检查与 AiHubMix 样件联测

「仅测本地」验证 CAD 编译、STL 和 STEP 下载及超大圆角错误拦截，不消耗模型额度。启用 AiHubMix 路由后，还可展开「可选 · AiHubMix 标准样件联测」，用固定的垫圈和圆角块验证生成与修复，按用量计费。两种检查都不会上传当前设计。

选择「仅暂存密钥」会加密保留 7 天，不调用模型。「确认并联测」先暂存，再发起样件检查。失败或停止后可在原浏览器「继续联测」，已通过的样件会先复核。此流程在联测通过后激活密钥，「清除暂存」保留当前生效的配置。普通保存与快速测试无需运行样件联测。

### 定位联测失败的原因

如果连接中断，先重新打开[密钥面板](http://127.0.0.1:3210/#aihubmix)查看最新状态。响应提前关闭时，面板会提示「未自动重发」。这类异常无法说明密钥是否有效，已发送的请求仍可能计费。若网关返回 HTTP 401，请检查密钥。若返回 403，请检查两款模型的访问权限。

[官方模型映射与回退说明](https://docs.aihubmix.com/cn/api/Model-Mapping-Fallback)列出了核对最终路由的两个响应头。面板对照请求型号、网关返回的 `X-Aihubmix-Model` 和响应正文的 `model`。网关记录可用于核对计费路由，不能独立证明底层权重。项目不会把请求值填入缺失的返回字段。

- 看到「仅网关核验」时，可在样件下方查看涉及的型号。正文缺少可单独核对的公开名称时，工作台会注明证据来源。对无法辨认的部署标识，只有网关最终型号与指定型号完全相同、未回退且标识在响应中保持稳定才可继续。仅含 GPT 或 Claude 字样的部署名称不再直接判为其他型号。可识别的不同版本、其他模型和服务变体依然会被拦截。原始部署标识不会进入设计历史或导出文件。
- 若网关明确回退或返回另一型号，请到 AiHubMix 检查该 Key 的模型映射、可用模型范围及错误回退。工作台会停止，保留原配置。
- 若网关和正文都未给出可验证的型号，或两者给出冲突的型号，请在控制台按时间核对调用记录。不要发送密钥、完整请求、Cookie 或授权头。身份错误不会自动重试。
- 浏览器提交期间断线后，系统只查询状态，并用提交编号核对暂存结果。不同标签页的旧操作不能覆盖新版密钥或启动新一轮联测。待验证期间，正常设计仍使用原配置。

无需密钥即可运行 `python3 tools/verify_models.py --catalog`。命令读取 [AiHubMix 公开目录](https://aihubmix.com/v1/models)，在本地逐一检查其他公开型号和回退标记是否会被拒绝。它不会发送推理请求。新增型号可能使用新的命名方式，更新部署前可用此命令复核识别规则。账户授权与输出质量仍需通过真实联测确认。

### 可选的服务器默认密钥与命令行

只有需要给所有会话配置默认密钥或从命令行测试云模型时，才需在项目根目录的 `.env` 里填写 `AIHUBMIX_API_KEY`。个人密钥优先。文件已被 Git 忽略，建议权限为 `600`。

```dotenv
LLM_ROUTING=aihubmix
PLANNER_MODEL=gpt-6.3-astra
WORKER_MODEL=claude-opus-5-6
AIHUBMIX_API_KEY=
CLAUDE_MAX_TOKENS=16384
```

| 阶段 | 模型与接口 | 实际任务 |
| --- | --- | --- |
| Step 1 | [GPT-6.3 Astra](https://aihubmix.com/model/gpt-6.3-astra) · AiHubMix | 规划尺寸、单位、装配公差与工程约束，识别可选参考图，给出待核对的草图方案并校正规格 JSON |
| Step 2 | [Claude Opus 5.6](https://aihubmix.com/model/claude-opus-5-6) · AiHubMix | 编写 CadQuery，对失败脚本和 Traceback 自愈，最多三轮。圆角和定位的数值修复仍由 Opus 处理 |
| Step 3、4 | 本地 CadQuery、OCCT 与网格检查 | 构造实体、复核、导出 STL / STEP。几何失败需要自愈时返回 Step 2 |

首次部署或更新源码用 `docker compose up -d --build --wait`。仅修改服务器的 `.env` 后，在同一 Compose 项目目录执行以下命令，随后刷新网页。命令行使用独立会话，无法读取浏览器个人密钥。

```bash
docker compose up -d --wait --force-recreate --no-deps api
python3 tools/verify_models.py
# 可选。实际提交一个垫圈和一个超大圆角故障用例，会产生模型调用费用
python3 tools/verify_models.py --live
```

工具使用 Python 3.10+ 标准库。端口有变化时加 `--origin http://127.0.0.1:端口`，启用工作台口令时加 `--password-stdin`。默认只看工作台加载的路由与配置状态。加 `--live` 后先展示标准垫圈方案。核对后输入「确认」或 `yes` 才会继续编程和圆角修复，随后核对模型返回 ID、调用顺序、修复轮次、几何结果及两种下载文件的摘要。

- 点击「工作台与引擎」可逐项核对两条路由。「已配置」只说明服务器持有密钥。实际授权和可调用性以真实请求为准。
- 未配置模型时，AI 生成与加强在发送需求前停止。手动编译、调参、几何检查和导出仍可使用。编辑器和调参自愈要手动开启，失败时才向 Worker 发送受影响的代码和诊断信息。
- 新版本的「日志」保留生成时的接入方式 `llm_routing`。工程记录 `model_calls` 分别保存请求型号、网关路由、正文型号、完成状态和修复轮次。旧件继续展示生成时的模型名。调用异常不会改投本地模型。模型间的分工由任务确定，规格 JSON 校正由 Planner 处理，涉及几何的数值修改由 Worker 处理，即使它只返回 JSON。
- 在 AiHubMix 模式下，两个阶段均固定使用 `https://aihubmix.com/v1/chat/completions`，不读取旧网关地址或其他供应商密钥。需求、相关工程资料和失败诊断可能经 AiHubMix 转交给相应模型。处理保密设计前请核对服务商的数据政策与账户权限。几何内核不接收密钥。网络瞬断、429 和 529 使用指数退避，认证或权限失败直接提示。

### 无密钥验证本地编译与导出

使用默认 AiHubMix 路由启动工作台后，在项目根目录执行以下命令。工具会在独立会话里编译[垫圈源码](examples/washer.py)，触发一次超大圆角错误，核对上一个有效版本及其 STL 和 STEP 下载。整个过程不调用模型。

```bash
python3 tools/verify_models.py --origin http://127.0.0.1:3210 --local --out .work/verified
```

若要验证云端授权和双模型分工，请按上面的密钥面板或命令行联测步骤操作。联测会产生模型调用费用。

### 显式启用兼容服务

以下选项设置服务器默认值，不影响已保存的个人配置。设置 `LLM_ROUTING=direct` 时，分别使用 `OPENAI_API_KEY` 和 `ANTHROPIC_API_KEY` 访问两家官方 API。旧配置可显式设为 `LLM_ROUTING=single`，使用 `LLM_BASE_URL`、`LLM_API_KEY` 和 `LLM_MODEL`。统一网关模式 `LLM_ROUTING=gateway` 使用相同地址和 Bearer 密钥，并按阶段发送 `PLANNER_MODEL` 和 `WORKER_MODEL`。两种兼容模式都会在地址末尾加 `/chat/completions`。

| 服务 | LLM_BASE_URL | 配置提示 |
| --- | --- | --- |
| [OpenAI](https://platform.openai.com/docs/api-reference/chat/create) | `https://api.openai.com/v1` | 用支持 Chat Completions 的模型 |
| [Claude 兼容接口](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk) | `https://api.anthropic.com/v1` | 选择可用的 Claude 模型，建议关闭 JSON mode 并设置输出上限 |
| [Gemini 兼容接口](https://ai.google.dev/gemini-api/docs/openai) | `https://generativelanguage.googleapis.com/v1beta/openai` | 使用 Gemini API 密钥与模型名 |
| [DeepSeek](https://api-docs.deepseek.com/) | `https://api.deepseek.com` | 检查所选模型对 JSON 与流式参数的支持 |
| [Ollama](https://docs.ollama.com/api/openai-compatibility) | `http://127.0.0.1:11434/v1` | 下方给出 Linux 上连接本机服务的方式 |

AiHubMix 模式下，规划和数值修复按完整 JSON 读取，Opus 编写 Python 仍可流式输出。该模式忽略旧服务的温度与输出长度，Opus 单独使用 `CLAUDE_MAX_TOKENS`。如果网关不接受 `response_format`，设置 `LLM_JSON_MODE=false`。工程参数仍会进行 JSON 解析与 Pydantic 校验。网关不提供增量响应时设置 `LLM_STREAM=false`，浏览器仍接收阶段 SSE。若显式启用 gateway 或 single 并需要限制长度，按服务要求设置 `LLM_MAX_TOKENS=4096` 及 `LLM_TOKEN_FIELD=max_tokens` 或 `max_completion_tokens`。默认 0 不发此参数。`LLM_TEMPERATURE=-1` 表示省略温度。`LLM_TIMEOUT` 是单次请求秒数，范围 10 到 3600。`LLM_CONCURRENCY` 限制并发调用数。

### 本机 Ollama

在宿主机运行 Ollama。仓库提供的 [Modelfile](ops/Modelfile) 仅设置推理参数。模型权重由 Ollama 单独下载，应用不会在启动时下载模型。也可以换成其他支持 Chat Completions 的本地模型。

```bash
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama create parametric-qwen3:4b -f ops/Modelfile
ollama list
```

Linux 上 Ollama 仅监听本机时，把以下值写入 `.env`。API 服务通过 Unix 套接字与前端通信，开启 host 模式仅用于它连接宿主机。无网络的建模服务仍然独立。Docker Desktop 可将地址改为 `http://host.docker.internal:11434/v1`，并用 `API_NETWORK_MODE=bridge`，前提是容器能访问该地址。

```dotenv
LLM_ROUTING=single
API_NETWORK_MODE=host
LLM_BASE_URL=http://127.0.0.1:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=parametric-qwen3:4b
LLM_TIMEOUT=1200
LLM_CONCURRENCY=1
LLM_TEMPERATURE=0.25
LLM_MAX_TOKENS=1600
LLM_STREAM=true
LLM_JSON_MODE=true
```

`ollama` 是无鉴权本地服务的兼容字段。需要鉴权的网关应填写真实凭据。CPU 推理可能持续数分钟。小模型可能漏掉特征、错误理解装配关系或连续修复失败。检查工程规格与所有几何特征，必要时修改代码或换用更强模型。

## 3. 工作流与操作

1. **需求转工程参数**。说明尺寸、方向、开口、配合间隙与载荷。第一轮模型返回标题、扁平的 `params`、中文标签、约束、`load_kg` 和 `tolerance_mm`。默认装配间隙为 0.3 mm。服务端会核对明确的单位、特征数量和桌板厚度。如果模型遗漏有唯一数值依据的夹持厚度或原文明确要求可关闭的走线槽开关，会在参数中补回并在 `spec.corrections` 记录依据。范围、冲突的数值和未识别的说法请在「工程规格」复核。格式不合格时允许一次 JSON 校正。
2. **生成 Python**。第二轮模型依据参数和约束撰写 CadQuery 脚本。能提供增量流的服务会返回真实字符数和代码片段。服务端对照已验证的规格规范化参数字典。检测到长段重复输出或上游明确报告截断时，会拒绝不完整脚本并尝试精简，和几何失败共用三轮修复预算。
3. **构建实体**。沙盒进行语法、参数依赖、角度单位及几何操作检查，在 OCCT 中执行。结果仅接受一个体积为正的有效实体。出错时，将实际异常与脚本送回模型，最多再修复 3 次。每次从新的隔离进程重试。可打开「日志」查看实际轮次和 Traceback。
4. **导出和 DFM**。生成二进制 STL 和 STEP，回读后验证。只有全部通过并写入存储才会返回新版本。失败会保留上次通过的零件。日志中的成功来自实际事件，界面没有本地模拟百分比。

滑块每个动画帧只更新最后一个值，松手、按键结束、移出焦点时立即同步末值。参数区独立订阅本地改动。拖动或按键尚未结束时暂停编译，结束后等待 300 ms，再留两次绘制机会处理迟到的输入。任何新输入都会取消原计划。换版时取消旧请求并核对父版本、参数和工况。「重置」恢复该设计的初始参数。

调参和手动编译默认跳过前两步，模型调用数为 0。编辑器中启用「编译失败时将源码和报错发给模型自动修复」后，失败才会发送源码和诊断。唯一的字面量圆角或倒角尺寸导致 OCCT 失败时，服务只接受模型返回的受限正数，保留圆角或倒角特征。若一次并集留下两个分离实体，且仅有一处明确的定位偏移与单轴实测间隙一致，服务只接受能抵消该偏移的有符号位移。每次修复都会从头运行实体建模和几何校验，复杂脚本的功能仍须人工核对。

所有模型请求共用并发限制与退避策略。网络超时、限流、部分服务端错误或不完整流默认最多额外重试 3 次，等待约 1.2、2.4、4.8 秒，分别附加 0 到 0.6 秒抖动。服务方的 `Retry-After` 可延长等待，超过 300 秒会提示稍后重试。等待期间释放推理名额。无效凭据直接报错。工程参数纠正、CAD 修复和网络重试分别计数。每个 API 进程同时接纳最多 12 个构建，超出返回 HTTP 503，建议 5 秒后重试。

- 左键旋转，右键平移，滚轮缩放，双击或按 `F` 适应视口。点 XYZ 轴端切换正交方向。`G` 切换热床，`D` 切换尺寸。
- `1`、`2`、`3` 分别打开实体、三角线框和热力图。热力图内可切换悬垂与受力分析。发现悬垂时点图例中的「仰视」，从斜下方看红色区域。从热床下方观察时网格自动隐藏，回到上方时恢复。四种外观只影响渲染。相机运动连续出现慢帧时，视口临时降低渲染分辨率，稳定后恢复清晰度并按需重绘。该过程保留完整三角网格、尺寸和导出精度。
- 需求框或代码编辑器中 `Ctrl/⌘ + Enter` 提交。顶部支持 STEP 和 STL 直接下载。完整报告提供 JSON 与原始 STL 的零基面索引，编辑器支持下载经验证的 `.py`。
- 输入「做一个薄如蝉翼但能挂重物」，立即提示结构强度不足风险。点「AI 一键物理加强」后按一个开口 J 形挂钩理解，未提供安装结构或载荷时保留「承重待验证」。生成脚本必须通过三处截面复测。若需要夹具、安装孔或承重指标，请明确给出约束。
- 右侧检测到薄壁或严重悬垂时，也可从原版本提交加强。壁厚检查以 1.2 mm 为筛查阈值。原版过薄时要求最薄截面实测增厚且不再低于阈值。仅为严重悬垂而修订时，要求悬垂面积与占比都减少。可点击「定位薄壁面」，在 DFM 报告中展开「三角面明细」，按原始 STL 面序虚拟滚动并筛选薄壁及悬垂面。
- 顶栏的音效开关在当前浏览器记忆。点击生成、加强、导出、异常和取消会在用户激活音频后触发 Web Audio 合成提示。静音或浏览器禁音时仍可通过状态栏、阶段和错误日志查看进展。
- 版本按签名浏览器会话隔离。清除站点 Cookie 或换浏览器可能失去私有历史访问权。重要成果请自行下载归档。
- 「工程规格」中的「调参失败时自动修复」只对本轮连续调参生效。默认关闭，切换历史版本、新建零件或刷新时重置。开启后正常调参仍走本地几何流程。发生错误会把必要的源码、参数和诊断发给已配置的模型，最多修复三轮，可能按量计费。编辑器使用独立开关。对能定位到单处圆角或倒角常量的 OCCT 故障，模型只能返回新的尺寸，不能删除该特征。

### CadQuery 脚本约定

允许 `import cadquery as cq` 和 `import math`。首条赋值必须为字面量字典 `PARAMS`，包含 1 到 32 个数字或布尔参数，用英文标识符命名。长度推荐 `_mm`、角度 `_deg`、计数 `_count`。参数要参与构建最终的 `result`，它应是单个 `cq.Workplane` 或 `cq.Shape`。允许普通辅助函数、条件、列表、for 循环和常用几何方法。文件操作、任意导入、类、反射、无限循环、自定义导出、直接修改参数字典和显示函数均不在允许列表中。详见 [program.py](backend/app/program.py) 与 [audit.py](backend/app/audit.py)。

从 CQ-editor 复制时，末尾独立一行的 `show_object(result)` 会在检查前移除。如果没有显式 `result`，末尾的 `show_object(part)` 可将已赋值变量 `part` 标为唯一输出，转换为 `result = part`。这只兼容单一变量标记，沙盒不会提供或执行显示函数。多个显示命令、带额外参数、表达式或与现有 `result` 冲突的输出均会被拒绝。导出的源码即转换后通过检查的版本。

下载脚本可在同版本 CadQuery 环境继续编辑。不要在非隔离环境中直接运行未经审阅的外部脚本。导出时服务端会把包围盒 XY 中心移至原点，最低点移到 Z=0。不会自动缩放、旋转、封洞或替换几何。

## 4. 几何和物理结果如何解读

### 几何门禁

服务保留一份精确 B-Rep，并在建模与导出两侧检查。OCCT 在建模和 STEP 回读时都检查实体有效性、短边和自干涉。毫米制 STEP 独立回读后必须仍为一个有效实体，体积相对误差上限 0.02%，包围盒坐标绝对容差 0.015 mm。二进制 STL 的线性偏差设置为 0.025 mm，角度偏差 0.115 rad，使用绝对公差。曲面三角化与 STEP 的包围盒可能有细微差别，两者分开展示。受限于三角化精度，若 STL 坐标偏差超过约 0.06 mm 或体积相对偏差超过 1.2%，该版本会被拒绝。

最终 STL 检查二进制长度和面数，只允许剔除数值退化的三角形，之后重新读取实际文件。合并重复顶点时保持面顺序，检查水密性、边绕序、有效正体积、重复面与退化面。沿半边的对边和下一条半边遍历每个顶点，排除多个互不连通面扇共用一个点的情况。使用 libigl 的 CGAL 检测三角形自交，再由 Manifold 独立核验。任何一项未通过都不会交付这一轮文件。单体内部可以有空腔。JSON 的所有面索引都对应下载文件中从 0 开始的三角形顺序。Three.js 只做坐标基变换，网格不缩放，浏览器能使用 Web Crypto 时还会校核 SHA-256。

服务将可明确匹配的带单位数值与原文对照，支持 mm、cm、m、inch、度、g、kg 和相应中文单位。中文数量词与显式重复特征也会交叉核对，例如“双耳机挂钩”中的两个挂钩。唯一匹配却有差异时，记录在工程规格的 `corrections`。参数可达性与角度单位检查只能发现部分问题。一个水密实体仍可能存在漏特征、装配过紧、薄弱部位或方向错误。打印前请逐项检查功能，尤其是接口尺寸、活动间隙与承重结构。

### 功能尺寸复核

只包含明确外径、内径和厚度的平垫圈会额外核对同心通孔、外廓、高度与 STEP 解析体积。体积按 π × (外径² − 内径²) × 厚度 ÷ 4 复算，取调参后的有效尺寸。开口环、偏心孔、倒角和其他附加特征沿用通用建模流程，避免错误套用此公式。

指令与参数共同给出足够的测量依据时，服务对自然语言生成、加固及其调参版本额外执行 STL 射线检查。检查失败会给模型返回具体诊断，仍受三轮修复上限约束。手动输入脚本时以用户编辑的源码为准。实测值可在完整 DFM 报告和 JSON 的 `dfm.inspection` 字段查看。

| 可识别的特征 | 测量方法与范围 |
| --- | --- |
| 直立、居中、敞口的笔筒等容器 | 中心附近 5 个垂直截线，至少 4 条覆盖平底。检查底厚、已知的总高。光滑同心圆柱内腔还可按中部 48 条径向射线估算内径 |
| 平行桌夹的装配间隙 | 逐轴采样外壳交点，搜索与桌板厚度加公差一致的夹口，要求至少 3 条射线对应的间隙可沿横向通向外部。对指定开口朝向的设计，检查沿选定方向能否进入 |
| 直角夹具的咬合深度 | 对夹口沿 −Y 且明确指定咬合深度的设计，从净空内部沿 +Y 测至背板，再从两爪内表面的材料内部向 −Y 测至各自边缘。每个位置取两者重叠深度，再检查中位数。仅有下爪伸得足够远时不会误判为完整咬合 |
| 直角夹具的分离挂臂 | 对夹口沿 −Y、挂臂沿 +Y 且有独立宽度、长度和数量参数的设计，投射上表面，按多条截面检查挂臂数量、宽度、臂间净距和上翘高度。如果用挂臂顶面作基准，挡唇高按前端与承托面之间的高差计算 |
| 走线槽 | 对启用 `cable_slot` 的直角夹具，另起沙盒关闭走线槽，核实开关确实切除了材料。明确指定上爪自由边的单个线槽时，再在脚本坐标系内对两次实体做布尔差集，检查切除区是否局部、连续并触及上爪自由边。若指定了正中位置、槽宽或贯穿壁厚，还会复核对应的几何范围。提供槽深参数或写明“槽深等于壁厚”时，会按实际切除范围核对深度。线材适配性需另行实测 |
| 圆板、垫圈的轴向中心通孔 | 先检验轴心射线是否穿过材料，再沿中部 24 个方向检查开口直径。可识别的外径和总厚度也分别复测 |
| 在分度圆上排列的轴向通孔 | 根据直径沿圆周投射 4,096 至 65,536 条 Z 向射线，合并首尾相邻的贯通区域，核对数量。明确要求均布时检查等分角偏差，有独立孔径参数时逐孔检查径向尺寸 |

这些有限采样依赖轴向、轮廓、参数名称和功能描述，有复杂偏心、倾斜或非常规结构时可能不适用。未识别到可测功能时仍执行通用几何和 DFM 检查。

### DFM 与耗材

| 项目 | 计算方式 |
| --- | --- |
| 包围盒与体积 | 由 [trimesh](https://trimesh.org/trimesh.base.html) 从最终 STL 计算，尺寸用 mm，体积由 mm³ 除以 1000 得到 cm³。热床适配针对当前方向的 XY 尺寸 |
| 悬垂 | Z 向上，面法线为 n。按切片常用约定，竖直壁为 0°，向下水平面为 90°。当 `asin(max(0, -n.z)) > 45°` 时标红，等价于法线与负 Z 轴夹角小于 45°。排除距最低点 0.025 mm 内的贴床面。按真实面面积求占比，达到 5% 发出严重警示 |
| 壁厚 | 确定性面积采样结合面心采样，沿内法线发射射线。只对近似平行相对壁面取最先交点距离，返回有效样本数、最小值、5% 分位与低于 1.2 mm 的面。采样无法穷尽细小特征 |
| PLA 克重 | 以 1.24 g/cm³ 计，外墙两道共 0.84 mm、顶底表皮各 0.8 mm。按法线对面面积加权估计壳体，剩余体积按 20% 填充。估计克重等于 `1.24 × (壳体体积 + 0.2 × 剩余体积)`，用 cm³ 代入 |
| 打印时长 | 按 0.2 mm 层高，采用平均流量 5.5 mm³/s，乘 1.2 运动系数，每层另加 2.5 s。不含支撑、裙边、调平、预热或换色。以实际切片器估计为准 |

### 静力热力图

在「热力图 → 受力分析」中，按线轴标签选择「打印材料」。选择后自动填入初筛参考值，可以直接改写，也可以清空后只看应力和位移。「恢复参考值」可撤回手填值。切换耗材将使用新耗材的参考值。没有匹配的耗材时，保留「未指定」并留空，或手填针对实际材料、工艺和工况验证过的许用应力。底部外观按钮仅用于渲染，耗材克重和打印时长估算仍沿用原有设置。

自动值取厂家 100% 填充试样的 XY 和 Z 向拉伸强度典型值中较小者除以 4。除数 4 是工作台为比较方案设置的经验值。拉伸强度与有限元等效应力的比较仅供静载初筛，无法给出成品的工程许用应力或额定承重。「查看取值依据与计算假设」可核对公式、材料数据表版本与试验条件。

| 拓竹材料及原始数据表 | XY / Z 向拉伸强度 (MPa) | 自动参考值 (MPa) | 求解用 Z 向弹性模量 (MPa) |
| --- | ---: | ---: | ---: |
| [PLA Basic V3.0](https://store.bblcdn.com/s1/default/58b85d0f3db94878854a28fdb8a0006e/Bambu_PLA_Basic_Technical_Data_Sheet.pdf) | 35 / 31 | 7.75 | 2060 |
| [PLA Matte V3.0](https://store.bblcdn.com/s7/default/5b061f2feeac4ba88f355a33248bbda7/Bambu_PLA_Matte_Technical_Data_Sheet.pdf) | 30 / 22 | 5.5 | 1670 |
| [PETG Basic V3.0](https://store.bblcdn.com/s7/default/696ec1d873084d049c735f3defc4610c/Bambu_PETG_Basic_Technical_Data_Sheet.pdf) | 51 / 35 | 8.75 | 2550 |
| [PETG HF V1.0](https://store.bblcdn.com/s6/default/20423d7f839c4a66b9712508549c68b4/Bambu_PETG_HF_TDS.pdf) | 34 / 23 | 5.75 | 1540 |
| [ABS V3.0](https://store.bblcdn.com/s7/default/23b4cf2b83d5470bb96d19970b5f3ae8/Bambu_ABS_Technical_Data_Sheet_V3.pdf) | 33 / 28 | 7 | 1960 |
| [ASA V3.0](https://store.bblcdn.com/ad7b08230c164e72856cffbe06bb7dc9.pdf) | 37 / 31 | 7.75 | 2120 |

载荷可填写正数或带 kg 的数值。许用应力可以留空，也可粘贴带 MPa 或「兆帕」的正数。两个输入框都支持全角数字和中文小数点，离开输入框时会自动整理数字格式。遇到如 `1,234` 这样容易混淆千位和小数的写法，请改成 `1234` 或 `1.234`。材料名称或不匹配的单位会保留在输入框中供修改，修正前无法运行分析。

更换材料、载荷、固定端、力方向、应力阈值或阈值来源后，图中会标注「上次结果」，须重新求解。超过当前阈值时可请求 AI 加强。服务重新读取已校验的原版文件，并向两版施加完全相同的材料参数和边界条件。只有原版确实超限、新版峰值更低且不超过阈值，才保存复算结果。失败时保留原版。打印承重需要按实际材料、方向和装夹条件试验。

「热力图 → 受力分析」按当前 STEP 实体用 Gmsh 建立一阶四面体网格，scikit-fem 求解小变形线弹性静力学。设置载荷（kg）、约束端与力方向。约束端全部自由度固定，力施加在对端，大小为质量乘以 9.80665 N/kg，在选中节点间均分。平面优先，曲面会选取能形成非共线约束的窄端区。求解前检查体积分布，求解后校核残差。界面显示单元 von Mises 应力峰值、最大位移、单元数及载荷条件。

视口从四面体单元提取朝外的边界三角面，校核其水密性、绕序和体积。节点值为相邻单元等效应力的体积加权平均值。着色器在三角面内插值节点值，再按色带着色。色带上限取当前应力阈值，留空时取表面节点值的第 99 百分位。单元峰值另列在静力分析面板中，可能高于色带上限。曲面上的求解网格与用于打印的 STL 离散精度不同。切回悬垂、实体或线框模式会恢复原始 STL 网格。静力分析不修改打印文件。

采用均质实心各向同性近似，未指定材料时使用默认 PLA 参数 E = 3000 MPa。所有工况统一假设 ν = 0.35。在固定载荷、几何、支点和泊松比下，更换弹性模量主要改变位移，应力峰值可以相同。该简化模型忽略 FDM 层间强度、填充、实际夹持接触、冲击、蠕变、温度与应力奇异性。网格较粗或局部特征过细时可能拒绝求解。实物承重需要工程验证和实测。

## 5. 服务、隔离与存储

```text
frontend/  Next.js App Router · TypeScript · Tailwind CSS · Framer Motion
  src/components/  React Three Fiber、drei、投影标注、CodeMirror 与工作台面板
  src/app/api/     同源流式转发，不在浏览器保管 LLM 密钥
backend/
  app/main.py      FastAPI、会话签名、限流、SSE 和文件路由
  app/llm.py       Chat Completions、规格校验、生成和修复提示
  app/units.py     显式单位换算与原文核对
  app/pipeline.py  4 阶段事件流、修复循环、无模型重编译
  app/store.py     SQLite WAL 索引、原子文件写入、历史和配额
  app/wire.py      Unix 套接字，带长度上限的 JSON 和二进制帧
  app/kernel.py    预加载 OCCT 的专用 fork 服务
  app/program.py   AST 与受限执行环境
  app/audit.py     参数引用与常见单位误用检查
  app/sandbox.py   子进程、描述符隔离、seccomp 与资源限制
  app/geometry.py  STEP、STL 与 DFM 实测
  app/inspection.py  成品网格功能尺寸复核
  app/stress.py    四面体静力分析
  tests/           真正运行几何内核的集成测试
tools/             生成与独立双格式切片验收
ops/               可选本机模型参数、独立切片镜像
docker-compose.yml 三个服务和独立持久卷
```

- Web 和 API 通过专用 Unix 套接字通信。API 与建模服务另用一个套接字。API 不导入 CadQuery，不执行生成的脚本。只有 API 能访问配置的模型地址、密钥与成品目录。
- CAD 容器禁网，无成品、宿主机源码或密钥挂载。每个请求独立 fork，脚本在第二层子进程运行，清除环境与继承描述符，仅保留单向响应管道。Linux seccomp 默认拒绝，允许最小内存、计时和管道调用，拒绝文件打开、网络、派生进程和执行外部程序。沙盒装载失败立即拒绝。禁止直接在 API 或浏览器执行模型输出。
- 默认脚本上限为 32,768 字符，子进程 CPU 25 s、墙钟 40 s、增量虚拟内存 1 GiB。整个 CAD 请求有独立限制。最大 8,000 个 B-Rep 面、350,000 个 STL 三角形。超限时简化特征或降低阵列数量。服务以非 root 用户运行，去除 Linux capabilities，使用只读根文件系统和限定大小的临时目录。
- 浏览器会话使用签名 HttpOnly Cookie。每次成功都创建独立版本。SQLite 事务与原子重命名配合，写入失败不会驱逐现有版本。默认每会话 40 个私有版本，保留 14 天，存储配额 3000 MiB，启动与写入时按规则清理。数据位于 Compose 的 `artifacts` 卷。备份时先停止写入，保留整个卷及隐藏的签名密钥。
- 模型请求会把需求、参数发给所配置的服务。修复和加固还包含源码和诊断。私有数据建议用本地或获准的推理服务。仅可将可信成员接入共享工作台。签名会话与可选共享密码不能替代面向公网的独立认证、审计、网络边界和用户级配额。

| 环境变量 | 默认 | 用途 |
| --- | --- | --- |
| `BIND_ADDRESS`、`WEB_PORT` | `127.0.0.1`、`3210` | 本地 Web 监听地址和端口 |
| `API_NETWORK_MODE` | `bridge` | API 到模型的网络模式 |
| `LLM_MAX_RETRIES` | `3` | 每次模型请求额外的网络重试次数，范围 1 到 5 |
| `FACTORY_PASSWORD` | 空 | 设置后，新会话需密码登录。改变密码将使旧签名失效，请先归档重要版本 |
| `SECURE_COOKIES` | `false` | 通过 HTTPS 提供服务时置为 `true` |
| `RETENTION_DAYS`、`MAX_REVISIONS` | `14`、`40` | 私有版本天数、每会话上限 |
| `STORAGE_LIMIT_MB` | `3000` | 成品总容量上限 |
| `MAX_GENERATIONS_PER_HOUR` | `30` | 每会话每小时生成或加固请求数 |
| `MAX_COMPILATIONS_PER_MINUTE` | `45` | 每会话每分钟直接编译数 |

单机部署使用一个 API 进程与本地 SQLite。若在受控团队网络中提供服务，建议保留回环绑定，在前方部署具备 TLS、认证和限流的反向代理，设置强访问密码及安全 Cookie。代理须禁用 SSE 缓冲和压缩，支持长连接，读超时留出余量。勿公开 Ollama 或 CAD 套接字。处理陌生用户脚本时应额外采用独立主机或虚拟机隔离，并对依赖定期更新与审计。

## 6. API、命令行和版本管理

API 仅供同源浏览器和授权客户端访问，不开放 CORS。请求用 JSON，保留相同 Cookie。一般写入体上限为 150,000 字节，预览接口为 3,300,000 字节，连接设置为 4,096 字节。自然语言生成通常各调用一次规划模型与编程模型，格式校正、重试和自动修复可能产生更多调用。

| 路径 | 行为 |
| --- | --- |
| `GET /api/health` | 检查 CAD 内核，离线返回 503 |
| `POST /api/login` | 提交 `password`，返回会话 Cookie |
| `GET /api/bootstrap` | 初始化会话，返回内核版本、配置模型名、历史及最近零件 |
| `GET /api/connection` | 当前会话的接入方式、两项型号、密钥是否就绪和四组预设，不回传密钥 |
| `POST /api/connection` | `probe` 测试并保存、`save` 直接保存、`forget` 清除个人配置。详见[接口约定](docs/02_技术架构与开发文档_TDD.md#438-双模型配置与会话联测) |
| `POST /api/plan` | 以 generate 或 reinforce 创建草图。SSE 终止事件为 plan 或 failure |
| `GET /api/plans/{id}` | 读取当前会话的未确认方案与网格 |
| `POST /api/plans/{id}/preview` | 提交当前 version、完整 params 和 tolerance_mm。重算成功才替换版本号 |
| `DELETE /api/plans/{id}` | 放弃未确认草图 |
| `POST /api/build` | 返回 `text/event-stream`。generate、reinforce 需带 approval 才会建模。旧浏览器页面未确认时会收到 428 刷新提示，避免付费后看不到草图。无浏览器请求头的旧客户端只会收到规划结果。tune、code 保持原接口 |
| `GET /api/failures` | 当前会话的失败记录摘要，最多 5 条，不含需求、代码和调用栈 |
| `GET /api/failures/{job_id}` | 读取本次错误、阶段、修复记录和已有脚本 |
| `DELETE /api/failures/{job_id}` | 删除该失败记录，保留已校验版本 |
| `GET /api/parts` | 列出当前会话可见版本 |
| `GET /api/parts/{id}` | 获取规格、源码、DFM、真实阶段耗时与文件摘要 |
| `DELETE /api/parts/{id}` | 删除当前会话所属的私有版本 |
| `GET /api/parts/{id}/file/{kind}` | 下载 stl、step、py 或 json |
| `POST /api/parts/{id}/stress` | 提交 `load_kg`、`fixed`、`direction`，可选 `material` 取自 `GET /api/bootstrap` 的 `stress_materials[].name`。方向为带正负号的大写 X、Y、Z，如 `-Z` |

静力接口返回的 `surface.vertices_mm` 是按 XYZ 依次排列的表面坐标，`surface.indices` 每三个元素构成一个外向三角面，节点下标从 0 开始。`surface.node_mpa` 按相同节点顺序存放恢复后的等效应力。`scale_mpa` 是色带上限，`peak_mpa` 是四面体单元峰值。兼容字段 `face_mpa` 按 STL 面序保留面心近邻估计，不能用它索引有限元表面。

新建时可给 `/api/plan` 传 `images` 数组。每张包含 `view` 和 `data`，前者取未指定、正面、背面、左侧、右侧、俯视、底面、斜视、细节或草图，后者是无 URL 前缀的 JPEG Base64，最多 1,048,576 字符。图片只发给规划模型，正式编程传入核对后的文字、识别结果和布局。

从预览 SSE 的 `plan` 事件读取 `data.plan`。返回的 `mesh.vertices` 为按 XYZ 平铺的毫米坐标，`mesh.indices` 每三项组成一个三角面。前端展示草图和规格供人工核对。确认时把最新草图的 `request` 原样展开，加上 `approval` 后提交给 `/api/build`，例如 `{"plan_id":"<当前草图 id>","version":"<当前 version>","confirmed":true}` 是 approval 字段的值。无需重传图片。方案只能确认一次。跨会话、旧版本、过期和请求不匹配会被拒绝。出现 409 后先重新核对，不自动重发计费请求。

各模式的请求字段如下。

| mode | 字段 | 模型 |
| --- | --- | --- |
| generate | `prompt`，最多 2000 字符，可选 `strengthen: true` | 解析需求与生成代码 |
| reinforce | `parent_id`，可选 `load_check`，含 `load_kg`、`fixed`、`direction` 和 `allowable_mpa`。选材时附带 `material`，自动值再附带 `reference_divisor` | 以当前脚本、规格、DFM 和可选的静力结果为依据修订，服务端校验自动值与材料数据一致 |
| tune | `parent_id`、`params`，支持部分更新 | 默认无调用，可显式启用 `auto_repair` |
| code | `code`，可选 `parent_id` | 默认无调用，可显式启用 `auto_repair` |

SSE 事件 `step` 含阶段索引、状态、描述与实际耗时。状态有 running、done、skipped、error。`tokens` 统计接收的**字符**，`code_delta` 为编写中的片段，`spec` 和 `source` 为完整规格与待编译脚本。`repair` 含轮次和实际 Traceback。以 `complete.part` 为通过验证的最终版本，失败以 `failure` 结束。即便收到 HTTP 200，调用方也须核对最后一个事件。静默 10 秒发送 SSE 注释心跳。

### 刷新页面后查看失败记录

在「编译流水线 → 失败记录」或「日志 → 查看失败记录」按任务号和时间定位。可下载诊断，或用「编辑失败脚本」打开独立副本并定位到报错行。调参失败时可核对实际编译参数。查看、下载和打开脚本不调用模型。默认编译在本地进行，只有通过检查才生成可导出的新版本。没有完整脚本时，请查看原始需求和失败阶段。

服务在发送终止事件 `failure` 前尝试写入加密记录。`saved` 表示是否保存成功。失败记录按浏览器会话隔离，保留最近 5 条，最多 7 天，受版本保留期限和诊断存储容量限制。切换浏览器或清除 Cookie 后无法访问。主动取消、生成中断、升级前未存档的失败无法通过这里恢复。若提示保存失败，请在离开页面前保留本次诊断。下载的 JSON 为明文，可能包含设计需求与源码，请妥善保存。

共享服务日志中的 `job`、`stage`、`reason`、`line` 和 `saved` 可用于排查，无需提交 Key。脚本行号按实际提交内容计算。仅当 STEP 已通过回读、STL 检测到三角面自交时，系统会从同一实体重新细化一次网格，全部检查通过后在体检中标记此操作。若仍有自交，按原策略进入修复流程或停止发布。

### 命令行生成与导出

生成加强方案并校验导出清单、程序、STL 和 STEP 可运行以下命令。

```bash
backend/.venv/bin/python tools/generate.py '做一个薄如蝉翼但能挂重物' --strengthen --out .work/verified
```

在 Python 3.12 环境安装 `httpx` 后运行。设置了访问密码时加 `--password-stdin`，从标准输入读取一行密码。命令行打印外形、外廓、尺寸来源和待核对事项。输入「确认」或 `yes` 才会继续生成。需要旋转查看时请使用网页工作台。

```bash
python3 tools/generate.py --out .work/output '做一个外径50毫米、内径22毫米、厚度4毫米的圆形垫圈。'
```

也可在无密码的本机部署中直接复用 API 容器的 Python，不依赖宿主机 Python 包。

```bash
docker compose exec api python -c "$(cat tools/generate.py)" --socket /run/factory/api.sock \
  '做一个外径50毫米、内径22毫米、厚度4毫米的圆形垫圈。'
```

**可选的共享设计**。服务器管理者可选择一个或多个已通过检查的真实 AI 生成版本，按顺序放入「设计历史」。第一个是新会话默认打开的零件。共享版本的需求、参数、源码、日志和文件将对所有能够进入工作台的人可见。请只选择允许共享的设计。浏览器无法通过 HTTP 设置共享版本。共享不会在每次刷新时扣费，用户的修改会生成各自的私有版本并优先显示。清空数据卷后共享记录也会消失。

```bash
# 从 CLI 的 Verified 行或工程记录中取得 32 位版本 ID
docker compose exec -T api python -m app.store "$PART_ID"
# 也可一次传入多个 ID。每次调用替换整份列表，任一 ID 无效则保留原列表
docker compose exec -T api python -m app.store "$PART_ID" "$OTHER_ID"
# 取消全部共享
docker compose exec -T api python -m app.store none
```

### 复编译已下载的文件

将同一版本的 `.json`、`.py`、`.stl`、`.step` 放在同一个目录，使用相同的文件名前缀。在有 `httpx` 的 Python 3.12 环境执行以下命令。可连续传入多个零件的主 JSON 文件。

```bash
python3 tools/verify_recompile.py ".work/output/$PART_ID.json" --strict-stl --out .work/recompile.json
```

脚本先核对本地源码和两个模型文件的摘要，再以独立会话向工作台的代码编译接口发送源码，验证模型调用次数为零、执行阶段、参数、拓扑、两种文件的回读尺寸、体积以及下载内容。只删除该次复核产生的新版本，最后对照会话历史。结果保存在新文件中。检查过程中不会在命令行解释器中执行零件脚本。

默认目标为 `http://127.0.0.1:3210`。仅向可信部署发送设计，其他地址可用 `--origin`，有密码时使用 `--password-stdin`。尺寸和体积的复测绝对允差分别为 0.0001 mm 和 0.0001 cm³。相同软件版本可加 `--strict-stl` 要求 STL 逐字节相同。不同的三角化顺序可能只改变文件摘要。STEP 文件头有写入时间，因此逐份验证下载摘要与该次导出记录的一致性。

批量复编译遇到明确的 HTTP 429 或 503 并且服务提供了两位以内的秒数型 `Retry-After` 时，工具关闭本次响应，等待限流窗口过去，再对该文件重试，最多 3 次。已经开始接收编译流后如果连接中断，工具会报告失败。请先检查设计历史，确认服务端是否已保存新版本。

### 独立切片验收

将同一次生成下载的 `.json`、`.stl`、`.step` 放到同一目录并使用相同文件名前缀。可用 `tools/generate.py` 的 `--out` 直接导出这组文件。安装 Docker 和 Python 3.12 即可执行下列命令。

```bash
docker build -f ops/Slicer.Dockerfile -t parametric3d-slicer:local ops
python3 tools/verify_slice.py ".work/output/$PART_ID.json" --report ".work/output/$PART_ID.slice.json"
```

对已核验来源的样件，也可以显式指定本机 Linux 版 PrusaSlicer。单件检查传入 `--exe /绝对路径/prusa-slicer`，联合验收导出 `FACTORY_PRUSA_EXE=/绝对路径/prusa-slicer`。此时可省略构建切片镜像的步骤。程序会把文件复制到独立临时目录执行，无法提供容器的网络隔离。两条路径均检查版本、文件摘要、流形、尺寸、每层挤出和末层高度。

工具对照原始 SHA-256，在独立无网络容器中让 PrusaSlicer 分别解析 STL 和 STEP，检查尺寸与单件流形结果，以首层和常规层高 0.2 mm、填充 20% 生成真实 G-code，确认存在挤出路径并核对末层高度。临时机床指令用完销毁，输出报告仅供交叉检查。不同切片器曲面离散精度、喷嘴和打印机配置会影响结果。在 Bambu Studio、Cura、PrusaSlicer 中以毫米、100% 比例导入 STL，核对尺寸再按实际机器重新切片。STEP 用于精确 CAD 二次编辑和支持 STEP 的切片器。请勿把测试用 G-code 直接交给设备。

### Bambu Studio 和 CuraEngine 交叉检查

另可用 [Bambu Studio](https://github.com/bambulab/BambuStudio/releases/tag/v02.09.02.65) 的[命令行入口](https://github.com/bambulab/BambuStudio/wiki/Command-Line-Usage)及 [CuraEngine](https://github.com/Ultimaker/CuraEngine) 对同一 STL 进行独立复核。这两套程序是可选的开发工具。请使用自己安装的程序及其对应版本的资源目录。先将下列环境变量设为本机实际路径。

```bash
# BBS_BIN 指向可执行文件，BBS_RESOURCES 是包含 profiles/BBL 的目录。
python3 tools/verify_desktop.py ".work/output/$PART_ID.json" --engine bambu \
  --exe "$BBS_BIN" --resources "$BBS_RESOURCES" --report ".work/output/$PART_ID.bambu.json"

# Cura 的 resources 下需要有 definitions/fdmprinter.def.json 和 fdmextruder.def.json。
python3 tools/verify_desktop.py ".work/output/$PART_ID.json" --engine cura \
  --exe CuraEngine --resources "$CURA_RESOURCES" --report ".work/output/$PART_ID.cura.json"
```

在无显示的 Linux 上可在 Bambu 命令前加 `xvfb-run -a`。脚本读取本机预设，在临时目录里展开预设继承。Bambu 使用 A1、0.4 mm 喷嘴、Generic PLA 和标准 0.20 mm 工艺。Cura 使用通用单挤出机配置。两者设置为 256 mm 平台、0.2 mm 层高、20% 填充。逐层检查挤出运动，识别相对/绝对挤出、圆弧段和挤出坐标重置。只留下 JSON 记录。

三个引擎的验证命令默认关闭支撑。遇到悬垂时可在原命令加 `--support`，并指定新的报告文件。此时会打开 45° 自动支撑。报告的 `support` 为请求设置，`support_extrusion_moves` 或 `support_xy_e_moves` 为切片器标注的支撑路径中实际出现的 XY 正挤出移动次数。切片器会根据桥接能力、局部形状和自身算法决定是否布置支撑。该测试检查刀路能否生成，不能替代实际设备上的方向选择和支撑设置。

本次 Bambu Studio 02.09.02.65 的命令行接口对 `.step` 返回不支持的格式。CuraEngine 4.13.0 测试使用 STL。STEP 的独立切片请使用上一节 PrusaSlicer 验证命令。三组实测记录见 [交付验收](docs/verification.md)。

### 从 STL 独立复测功能尺寸

安装下一节开发依赖后，可按零件形状任选以下命令。该工具先检查 STL 和原始报告中的 SHA-256，再直接测量网格，不会读取脚本或目标尺寸。仅适用于符合分析前提的设计，其他零件请结合切片预览和 CAD 测量工具核对。

```bash
# 同心圆内腔、均布等距棱纹、平底开口容器
backend/.venv/bin/python tools/measure_sections.py ".work/output/$PART_ID.json" --profile fluted --sections 32

# 圆外轮廓、轴向圆孔或螺栓孔阵列
backend/.venv/bin/python tools/measure_sections.py ".work/output/$PART_ID.json" --profile bores

# 各个面均与 XYZ 坐标面平行的直角零件
backend/.venv/bin/python tools/measure_sections.py ".work/output/$PART_ID.json" --profile orthogonal
```

`fluted` 按棱峰极角的圆谐波相位估算总扭转角。相邻截面间扭转须小于半个齿距，扭转较大时应提高 `--sections`。径向壁厚由外部谷半径减去内腔最大半径，与 DFM 沿法向的采样壁厚定义不同。`bores` 在高度的 17%、50%、83% 处截取轮廓，对各回路做最小二乘圆拟合。可用 `--out 新文件路径` 保存测量值。

`orthogonal` 用实际面的 X 和 Y 位置分区，在各分区中点沿 Z 投射射线，记录材料开始和结束的高度。以包围盒最小角为坐标原点，原始位置保存在 `origin_mm`。每个 Y 区段按 X 范围列出实心 Z 区间。相邻两个实心区间之间的空白就是该位置的净空。所有区间做体积积分后需与 STL 的体积一致。仅用于与坐标轴对齐、无圆弧或斜面的零件，最多 20,000 个分区。

## 7. 开发、验证和故障排查

推荐使用 Docker 运行几何服务。若需在宿主机调试，使用 Linux x86-64、Python 3.12、Node 22 或更高版本。先安装 [backend/Dockerfile](backend/Dockerfile) 中列出的系统依赖，包括 libseccomp2、libGLU、libGL 与 X11 运行库。终端一和二使用同一普通 Linux 用户。原生开发模式缺少容器外层隔离，只应处理可信请求。

```bash
# 终端一，在项目根目录执行
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r dev.txt
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 IGL_NUM_THREADS=1
.venv/bin/python -m app.kernel
```

```bash
# 终端二，在项目根目录执行
cd backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

```bash
# 终端三，在项目根目录执行
cd frontend
npm ci
npm run dev -- --webpack --hostname 127.0.0.1 --port 3210
```

原生模式默认内核套接字为 `/tmp/factory-cad.sock`，存储为后端的 `.work/store`。自定义内核路径时应在两个 Python 进程中导出相同的 `KERNEL_SOCKET`。可用 `FACTORY_API_PORT` 指定 Next.js 连接的本地 API 端口。

### 联合验收

完成容器部署与上面的 Python 环境准备后，在项目目录执行。建议使用独立部署和私有存储。默认命令不会发出模型请求。

```bash
(cd frontend && npm ci && npx playwright install chromium)
export FACTORY_ORIGIN=http://127.0.0.1:3210
./tools/quality_gate.sh --profile

# 完整验收会调用配置的真实模型，服务商可能按量计费
docker build -f ops/Slicer.Dockerfile -t parametric3d-slicer:local ops
./tools/quality_gate.sh --live --slice --strict-60hz
```

脚本要求健康检查通过，并运行 Ruff、Pytest、TypeScript、ESLint 和 Chromium。加 `--live` 会检查真实生成、耳机挂钩预设与走线槽、圆角故障修复、极薄承重需求、同工况加强以及重新编译。加 `--slice` 会用 PrusaSlicer 对本轮文件分别执行 STL 和 STEP 切片。已有实际导出文件时，还可加 `--samples /绝对路径/样件目录` 检查旧版本及发布隔离。默认使用 `.work/quality/run-*/` 单独保存日志、测试结果、参数与文件。可通过 `FACTORY_OUTPUT` 更改输出根目录。

当输入仅描述极薄与悬挂重物的冲突、没有指定其它物件或装配特征时，规格会注明按单个开口挂钩理解，安装方式与额定载荷均待确认。模型根据五个控制量编写沿 YZ 截面拉伸的脚本。无法取得合格源码时不会返回替代模型。`--live` 还从同一生成版本分别修改宽度、背板总高、开口、挡边高度和壁厚。每次要求零推理调用、真实 STL 变化、STEP 尺寸与解析体积一致，且三个实测截面均保留功能。结果见 `summary.json` 的 `hook_controls`。

样件目录需要至少两组由模型生成且 ID 不同的完整导出，每组使用同一文件名前缀的 `.json`、`.py`、`.stl`、`.step`。受密码保护的服务请在当前终端使用 `read -rs FACTORY_PASSWORD && export FACTORY_PASSWORD`。验收会发送真实设计给指定服务，只连接可信部署。测试日志、截图和文件可能含设计内容，请按项目权限保存。

验收完成后先查看 `summary.json` 中实际通过、跳过的项目及帧间隔，再按 `kernel.xml`、`inference.xml`、`browser.json`、`beam.json`、`occt/`、`recompile.json` 和 `slices/` 追溯启用的检查。出现错误即非零退出，保留 `quality.log` 和已有证据。仅在启用相应参数且结果完整时生成对应的统计项。没有配置历史样件时，发布隔离用例会明示跳过。若同时设置了 `--live`、`--samples`、性能检查和 `FACTORY_PROFILE_PROGRAM`，任何用例跳过都将导致验收失败。

提供样件或启用真实推理时，每个 STEP 都会在测试进程中重新打开，核对单实体、自干涉、短边、尺寸和体积，记录各类曲面的数量。样件目录只放同名前缀的四件套，缺件将中止验收。要单独回读可信的本机文件，可在项目目录执行以下命令。输出目录需为新路径。

```bash
backend/.venv/bin/python tools/verify_step.py --out .work/step-readback .work/evidence/samples/*.json
```

参考图的付费端到端用例需要单独启用，详见 [开发者复验](docs/07_上手实测.md#开发者复验)。常规门禁不会发出参考图推理请求。

在目标设备上设置 `FACTORY_NATIVE_GL=1` 使用浏览器自身的图形后端。默认在无显示器环境使用 SwiftShader。`--profile` 记录 600 次滑块输入的帧间隔和提交次数，并连续滚动三角面表格 120 帧，检查首尾行、可见行覆盖及挂载数。汇总脚本依据 `face-scroll.json` 中的原始时间戳重算滚动指标。`--strict-60hz` 要求滑块和滚动各自达到至少 59 帧/秒、P95 间隔不超过 18 ms。滑块实际样式更新覆盖率至少 95%，每轮只提交一次。默认滚动使用真实编译的薄壁圆环。设置 `FACTORY_PROFILE_PROGRAM=/绝对路径/part.py` 可改测指定的多面零件，并单独测量视口旋转帧率。建议使用交付包的 `samples/spiral.py`，面数需超过可见行数至少 11 行。

单独运行 `node tools/verify_types.cjs` 可检查本项目 TypeScript 源码、测试和配置中的显式 `any` 与类型检查抑制注释。完整验收将扫描结果保存在 `typescript.json`。

浏览器验收包含两项断网回归。Chromium 分别阻断反射贴图与调参请求，不替换响应。贴图失败时保留基础照明，检查三维操作、尺寸标注和 STL 下载摘要。调参中断时保留上个有效版本，提示先核对设计历史。恢复连接后需要再次操作才会发起新编译。后端对推理服务的瞬态错误仍会按策略自动退避重试。

历史回归在同一浏览器事件内快速切换两个版本，并双击同一版本的删除确认。只允许最后一次选择生效，删除最多发送一次。删除当前项时立即清除过期的导出链接，重新读取最近可用的版本，同时保留用户刚编辑的需求。

### 离线核对验收包

历史验收包单独交付，仓库内只保留[质量报告](docs/06_项目全面质量升级报告.md)和截图。没有验收包时可直接运行上面的离线联合验收。已有可信验收包时，将其解压到 `.work/evidence/`，确认该目录下有 `samples/` 和 `validation/`，再从仓库根目录执行以下命令。第一条只需要 Python 3.11 或更高版本，不执行样件中的 Python 源码。

```bash
python3 tools/verify_evidence.py .work/evidence
./tools/quality_gate.sh --samples .work/evidence/samples --slice --strict-60hz
```

离线检查会比对文件清单、源码与模型摘要，逐三角面复算 STL 有向边配对和有符号体积，再核对 STEP 回读、复编译、PrusaSlicer、Bambu Studio、CuraEngine 的既有记录。若修改或新增文件，请另存到包外。只有在源码版本和验收包匹配时，才给第一条命令加上 `--source .`，核对 `validation/source-files.sha256` 列出的项目文件。包内摘要供一致性核查使用，不能证明发布者身份。第二条需要完整开发和部署环境，会实际重新运行几何内核及 PrusaSlicer，使用从证据包读出的源码，模型调用为零。独立重复其他切片器的检查请参阅前文的命令。

### 测试

[GitHub Actions 工作流](.github/workflows/ci.yml) 在主分支推送及拉取请求时检查前端类型、代码规范和生产构建，运行后端离线测试，并用 `.env.example` 验证 Compose 配置。浏览器测试需另行启动工作台。

[交付验收记录](docs/verification.md) 包含真实推理、截面、重编译、两种格式切片和载荷缩放的测量结果。

```bash
cd backend
.venv/bin/ruff check app tests ../tools
.venv/bin/python -m pytest -q
# 可选，实际请求当前 .env 中的模型，可能产生费用
FACTORY_LIVE_PROMPT='设计一个外径38mm、内径18mm、厚度5mm的圆环' \
  .venv/bin/python -m pytest -q -m live
# 可选，用两份以上真实导出的零件在临时存储中检查共享顺序、隔离、撤销与失败回滚
FACTORY_VERIFIED_DIR="$BUNDLE" .venv/bin/python -m pytest -q tests/test_published.py
```

后端测试以单独的临时目录和真实 CAD 进程运行，涵盖尺寸、体积、STEP 回读、悬垂原始面序、薄壁、自交、编译失败、参数更新、力学线性、会话与事务回滚。默认跳过会产生推理成本的测试。没有替代提供商。

```bash
cd frontend
npm ci
npm run typecheck
npm run lint
npm run build
npx playwright install chromium
# 另一个终端内启动完整服务后执行
npm run test:e2e
# 按需启用真实自然语言请求
FACTORY_LIVE_PROMPT='设计一个直径35mm、高10mm、中心孔6mm的圆柱垫块' \
  npm run test:e2e -- --grep 'real LLM'
```

浏览器回归测试使用新会话，首页断言需要未发布共享零件的独立测试环境。默认连接 `http://127.0.0.1:3210`，可用 `FACTORY_ORIGIN` 指定其他地址。启用密码时将 `FACTORY_PASSWORD` 作为测试进程环境变量传入。测试直接操作 CodeMirror、滑块、布尔开关、三种视图、相机拖动、有限元、下载、历史与移动端。断网和回执丢失用例会定向阻断请求或响应。

在 `frontend` 目录运行以下命令复测三维视口。空工作台可使用仓库自带的垫圈脚本。若已有共享零件，可省略 `FACTORY_PROFILE_PROGRAM`，直接测试首个共享版本。

```bash
export FACTORY_PROFILE_PROGRAM=../examples/washer.py
# 与无显卡的 CI 主机对照，显式使用 SwiftShader
FACTORY_PROFILE_ORBIT=1 npm run test:e2e -- --grep 'orbit performance' --reporter=line
# 在有图形环境的工作站上让浏览器选择实际图形设备
FACTORY_NATIVE_GL=1 FACTORY_PROFILE_ORBIT=1 npm run test:e2e -- --grep 'orbit performance' --headed --reporter=line
```

测试在 1440 × 900 浏览器窗口内沿相同路径发送 85 个指针移动，记录发生 WebGL 绘制调用的动画帧，输出首件编号、三角形数量、渲染设备、每帧耗时分位数、每秒绘制帧数、运动分辨率与静止分辨率。以输出的 `renderer` 字段确认实际硬件。测试只观察绘制提交，无法测量显示器呈现时刻。使用脚本时会先本地编译，并在测试结束时删除测试版本。视口测试不调用模型。

### 常见问题

- **内核健康检查等待较久**。首次读取 OCCT、VTK、CGAL 需要磁盘和内存。检查 `docker compose logs kernel`，等待内核报告 Ready，并核对剩余磁盘与容器内存。不要以跳过沙盒解决权限问题。
- **日志出现 `OCCT evaluator exited (-14)`**。本项目的 Linux 运行环境使用 SIGALRM 限制单次脚本的实际耗时，40 秒包括等待调度和读取内存页的时间。镜像构建、大模型推理和几何编译共用一台机器时可能相互影响。先确认主机有足够可用内存，等构建完成再重新编译。持续超时可减少布尔运算和复杂曲面，或将推理部署到独立设备。
- **API 401、404 或 429**。确认会话 Cookie、模型密钥、路径、网关权限和调用频率。页面引擎在线只说明几何服务可用。修改 `.env` 后重新创建 API 容器。
- **SSE 断开或长时间无内容**。检查上游是否允许流模式、代理是否缓冲请求，以及单次推理超时。可从 CLI 直接对比 API 套接字输出。
- **任务失败时误刷新**。在原浏览器的「失败记录」查看对应任务。若错误发生在第 3 步，检查脚本行号和报错。第 4 步包含 STEP 回读与 STL 拓扑检查，可能没有对应的单行代码。不要在任务运行过程中刷新页面。
- **布尔或倒角失败**。检查接触是否只有单点或一条边，确认刀具体积切入实体，减小圆角，检查角度单位与 `result`。可用右侧日志定位实际失败行。手动编译不会把源码自动外发。
- **报告与切片估算不同**。比较实际热床朝向、材料密度、线宽、层数、支撑和填充。报告基于工程近似，切片器采用实际刀路与设备配置。
- **视口无法启动**。使用支持 WebGL 2 的现代浏览器并启用硬件加速。低功耗和软件光栅化环境的帧率会下降。

### 许可与资源

本项目原创源码和文档采用 [MIT 许可证](LICENSE)。分发镜像或构建产物前，请查阅[第三方组件与资源声明](THIRD_PARTY_NOTICES.md)。

本地 HDR 环境图使用 Poly Haven 的 [Studio Small 08](https://polyhaven.com/a/studio_small_08)，遵循 [CC0](https://polyhaven.com/license)。几何交换参见 [CadQuery 格式与导出](https://cadquery.readthedocs.io/en/latest/importexport.html)。网格自交检测使用 [libigl Python bindings](https://github.com/libigl/libigl-python-bindings) 的 CGAL 模块，有限元依赖 Gmsh 与 scikit-fem。分发镜像或集成到其他产品前，请核对依赖及字体各自的许可证。
