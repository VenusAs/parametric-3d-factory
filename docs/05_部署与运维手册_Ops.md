# Parametric 3D Factory（一句话 3D 打印件工厂）部署与运维手册（Ops）

- **文档版本**：v1.1（增加图文规划路由与两阶段调用）
- **项目目录**：`parametric-3d-factory`
- **定位与目标**：确保任何研发或运维工程师在 **15 分钟内** 完成安全隔离的生产级一键部署，精准管控大模型 Token 成本，具备完整的监控日志检索与线上故障快速自愈能力。

---

## 1. 系统与运行环境依赖清单

### 1.1 宿主机硬件资源配置要求

| 资源维度 | 最低运行配置（云端 API 模式） | 生产推荐配置（云端 API 模式） | 本机共置离线推理配置（宿主机运行 Ollama） | 说明 |
| --- | --- | --- | --- | --- |
| **CPU 架构与核心** | Linux `x86_64`，4 核 | Linux `x86_64`，8 核及以上（高主频优先，加速 OCCT 布尔与 CGAL 网格检查） | Linux `x86_64`，8 ~ 16 核（`ops/Modelfile` 默认分配 6 线程推理） | OCCT B-Rep 求解与单次脚本沙盒为单核密集型，多核支撑并发请求与构建 |
| **系统内存（RAM）** | 8 GiB 可用内存 | 16 GiB 可用内存 | 16 ~ 32 GiB 系统内存（或独立 GPU 显存 ≥ 8 GiB） | 容器硬限额合计 `6 GiB`（`kernel: 4g` + `api: 1g` + `web: 1g`），宿主机需预留 OS 余量 |
| **磁盘可用空间** | 12 GiB SSD | 30 GiB NVMe SSD | 40 GiB+ NVMe SSD（另存 GGUF 模型权重） | 含 Debian 基础镜像、OCCT/VTK/CGAL/Gmsh 二进制包及默认 `3000 MiB` 成品存储卷 |
| **网络要求** | 构建期需访问 Docker Hub / PyPI / npm / Debian 源；运行期仅 `api` 需要访问 `aihubmix.com`，可选直连模式访问两家官方 API，兼容模式访问 `LLM_BASE_URL` | 绑定 `127.0.0.1:3210`，前置 TLS + 认证反向代理对受控团队内网开放 | 构建完成后可 **100% 物理断网离线运行**（字体与 HDR 贴图全部本地自托管） | `kernel` 几何容器在任何模式下均强制 `network_mode: none` 纯断网运行 |

### 1.2 软件环境与依赖清单

| 角色 / 模式 | 依赖组件 | 版本要求 | 必选 / 可选 | 关键用途与内核校验项 |
| --- | --- | --- | :---: | --- |
| **宿主机操作系统** | Linux Kernel (`x86_64`) | Kernel ≥ `5.15`（推荐 Debian 12 / Ubuntu 22.04 LTS / Ubuntu 24.04 LTS） | 必选 | 必须启用 `CONFIG_SECCOMP_FILTER=y` 且允许 `PR_SET_NO_NEW_PRIVS`（`sandbox.py` 强制校验，不支持则拒绝执行） |
| **容器生产部署** | Docker Engine | `>= 24.0` | 必选 | 支持多阶段 BuildKit、只读根文件系统、`cap_drop: [ALL]`、`tmpfs` 与资源硬限 |
| **容器编排工具** | Docker Compose | `v2.20+`（`docker compose` 插件） | 必选 | 支持 `--wait` 健康检查编排依赖链（`kernel -> api -> web`）与命名 Unix Socket 卷 |
| **客户端浏览器** | 现代桌面/移动浏览器 | Chrome / Edge `116+`、Firefox `118+`、Safari `17+` | 必选 | 必须支持 **WebGL 2**（建议开启硬件图形加速）与 Web Crypto API（用于 STL SHA-256 校核） |
| **本地裸机开发** | Python | `3.12.x` | 仅裸机开发 | 运行 `backend`（`api` 与 `kernel`）及 `tools/*.py` 验收脚本 |
| **本地裸机开发** | Node.js & npm | Node.js `>= 22.0`（推荐 `22 LTS`），npm `>= 10` | 仅裸机开发 | 构建与调试 Next.js 16.5 / React 19.3 前端工作台与 Playwright E2E |
| **本地裸机开发** | Linux 系统动态库 | `libseccomp2`, `libglu1-mesa`, `libgl1`, `libxrender1`, `libxt6`, `libxi6`, `libxext6`, `libsm6`, `libgomp1`, `libxinerama1`, `libxcursor1`, `libxft2`, `libxfixes3`, `libxrandr2`, `libfontconfig1`, `libx11-6`, `libice6` | 仅裸机开发 | OCCT / VTK / Gmsh 无头几何渲染与 `libseccomp.so.2` 系统调用沙盒依赖（容器模式已内置于 `backend/Dockerfile`） |
| **可选离线推理** | Ollama / vLLM | Ollama `>= 0.9`（配 `qwen3:4b-instruct-2507-q4_K_M` 或更强编码模型） | 可选 | 提供本机零数据外发 OpenAI 兼容 `/v1/chat/completions` 推理服务 |
| **可选独立验收** | PrusaSlicer 容器 / Bambu Studio / CuraEngine | 由 `ops/Slicer.Dockerfile` 自动构建 `prusa-slicer` | 可选（QA 验收） | 运行 `tools/verify_slice.py` 与 `tools/verify_desktop.py` 进行真实 G-code 刀路核验 |

---

## 2. 完整的 `.env` 环境变量配置表与模型路由规范

### 2.1 全量环境变量配置详表（100% 映射 `config.py` / `docker-compose.yml` / `route.ts`）

#### A. 大模型连接、路由与超参数组

| 环境变量名 | 默认值 | 必填性 | 取值范围 / 类型 | 安全级别 | 详细功能说明 |
| --- | --- | :---: | --- | :---: | --- |
| `LLM_ROUTING` | aihubmix | 选填 | aihubmix / direct / gateway / single | 普通 | 默认 AiHubMix，无自动降级 |
| `PLANNER_MODEL` | gpt-6.3-astra | 双模型模式 | 模型 ID | 普通 | 空间尺寸、公差与 JSON 校正 |
| `WORKER_MODEL` | claude-opus-5-6 | 双模型模式 | 模型 ID | 普通 | 编写代码及全部 Traceback 修复 |
| `AIHUBMIX_API_KEY` | 空 | 可选服务器默认值 | SecretStr | 机密 | 浏览器个人密钥优先，同一密钥需同时允许 Astra 和 Opus |
| `OPENAI_API_KEY` | 空 | 仅 direct | SecretStr | 机密 | OpenAI 规划密钥 |
| `ANTHROPIC_API_KEY` | 空 | 仅 direct | SecretStr | 机密 | Anthropic 写码与自愈密钥 |
| `CLAUDE_MAX_TOKENS` | 16384 | 选填 | 1..128000 | 普通 | AiHubMix 或官方接入时 Opus 的输出上限 |
| `LLM_BASE_URL` | https://api.openai.com/v1 | 兼容模式 | URL | 普通 | 不带 /chat/completions 后缀 |
| `LLM_API_KEY` | 空 | 兼容模式 | SecretStr | 机密 | 兼容网关 Bearer 密钥 |
| `LLM_MODEL` | gpt-4.1 | single | 模型 ID | 普通 | 显式单模型模式 |
| `LLM_TIMEOUT` | `360` | 选填 | 整数 `10 .. 3600`（秒） | 普通 | 单次 LLM 请求总超时秒数（TCP 连接超时固定 20s）；宿主机纯 CPU 跑 Ollama 建议调至 `1200` |
| `LLM_STREAM` | `true` | 选填 | 布尔 `true` / `false` | 普通 | 控制增量输出。AiHubMix 规划和数值修复读取完整 JSON，编写脚本可流式输出。前端阶段进度仍由 SSE 提供 |
| `LLM_JSON_MODE` | `true` | 选填 | 布尔 `true` / `false` | 普通 | Stage 1 提取规格时是否发送 `response_format: {"type": "json_object"}`；Claude 兼容网关等不支持该字段时须设为 `false` |
| `LLM_TEMPERATURE` | `-1` | 选填 | 浮点数 `-1 .. 2` | 普通 | 采样温度；设为 `< 0`（默认 `-1`）时请求体**完全省略** `temperature` 字段（兼容推理模型）；本地小模型推荐 `0.1 ~ 0.25` |
| `LLM_MAX_TOKENS` | `0` | 选填 | 整数 `0 .. 65536` | 普通 | 单次输出最大 Token 数；设为 `0` 时省略该字段；Claude 兼容层建议设 `4096`，本地 4B 模型建议设 `1600` |
| `LLM_TOKEN_FIELD` | `max_tokens` | 选填 | `max_tokens` 或 `max_completion_tokens` | 普通 | 配合 `LLM_MAX_TOKENS > 0` 使用的输出上限参数键名，适配不同厂商接口契约 |
| `LLM_CONCURRENCY` | `2` | 选填 | 整数 `1 .. 12` | 普通 | `api` 进程内全局并发大模型调用信号量上限；本地单卡/CPU 推理建议设为 `1` |

#### B. 网络暴露、访问鉴权与会话安全组

| 环境变量名 | 默认值 | 必填性 | 取值范围 / 类型 | 安全级别 | 详细功能说明 |
| --- | --- | :---: | --- | :---: | --- |
| `BIND_ADDRESS` | `127.0.0.1` | 选填 | IPv4 地址 | 高 | `web` 容器绑定到宿主机的监听地址；默认仅本机回环可访问，前置本机反代时保持 `127.0.0.1` |
| `WEB_PORT` | `3210` | 选填 | 端口号 `1024 .. 65535` | 普通 | `web` 容器映射到宿主机的 HTTP 端口 |
| `API_NETWORK_MODE` | `bridge` | 选填 | `bridge` 或 `host` | 高 | `api` 容器网络模式；仅在 Linux 宿主机连接仅监听 `127.0.0.1:11434` 的本机 Ollama 时设为 `host`（`kernel` 始终为 `none`） |
| `FACTORY_PASSWORD` | `""`（空） | 团队共享推荐必填 | 字符串（`SecretStr`） | **机密** | 工作台共享访问密码；设置后所有新会话必须先登录；**注意：修改密码会使所有旧会话签名失效，修改前请先归档重要版本** |
| `SECURE_COOKIES` | `false` | HTTPS 部署必填 `true` | 布尔 `true` / `false` | 高 | 是否为 `factory_session` Cookie 附加 `Secure` 标志；通过 HTTPS 反向代理对外服务时**必须**设为 `true` |

#### C. 存储生命周期配额与防刷限流组

| 环境变量名 | 默认值 | 必填性 | 取值范围 / 类型 | 安全级别 | 详细功能说明 |
| --- | --- | :---: | --- | :---: | --- |
| `RETENTION_DAYS` | `14` | 选填 | 整数 `1 .. 3650`（天） | 普通 | 未发布私有版本的保留天数，启动与每次新版本写入时自动清理超期私有记录 |
| `MAX_REVISIONS` | `40` | 选填 | 整数 `2 .. 1000`（个） | 普通 | 单个浏览器会话最多保留的私有历史版本数（管理员 CLI 发布的共享母版不受此限） |
| `STORAGE_LIMIT_MB` | `3000` | 选填 | 整数 `100 .. 1000000`（MiB） | 普通 | `/store` 成品总容量硬上限（含 STL + STEP + JSON）；达到上限时拒绝写入并无损回滚事务 |
| `MAX_GENERATIONS_PER_HOUR` | `30` | 选填 | 正整数 `>= 1` | 普通 | 单会话每小时允许发起的 AI 生成（`generate`）与 AI 加固（`reinforce`）请求总数 |
| `MAX_COMPILATIONS_PER_MINUTE` | `45` | 选填 | 正整数 `>= 1` | 普通 | 单会话每分钟允许发起的免模型滑块调参（`tune`）与代码编译（`code`）请求总数 |

#### D. 容器内部 IPC 与本地裸机调试专用变量（Compose 已内置，裸机按需覆盖）

| 环境变量名 | Compose 容器内固定值 | 裸机开发默认值 | 作用范围与说明 |
| --- | --- | --- | --- |
| `KERNEL_SOCKET` | `api`: `/run/cad/cad.sock`<br>`kernel`: `/run/factory/cad.sock` | `/tmp/factory-cad.sock` | `api` 与 `kernel` 通信的 Unix Domain Socket 路径（裸机修改时两进程须保持一致） |
| `DATA_DIR` | `/store` | `.work/store` | SQLite WAL 数据库、`parts/` 制品目录与 `.session-key` 存放根目录 |
| `FACTORY_API_SOCKET` | `/run/factory/api.sock` | 未设置（走本地端口） | `web` Next.js 同源代理连接 `api` Uvicorn 的 Unix Socket 路径 |
| `FACTORY_API_PORT` | 未使用（走 Unix Socket） | `8100` | 裸机开发未配置 `FACTORY_API_SOCKET` 时，Next.js 转发 `127.0.0.1` 的目标端口 |
| `OPENBLAS_NUM_THREADS` / `MKL_NUM_THREADS` / `OMP_NUM_THREADS` / `IGL_NUM_THREADS` | `1`（已在 `backend/Dockerfile` 固化） | **裸机必设 `1`** | 强制底层 BLAS / OpenMP / CGAL 在主进程保持单线程，否则 `kernel.py` 启动时检测到多线程将主动退出防 `fork` 死锁 |

---

### 2.2 `PLANNER_MODEL` / `WORKER_MODEL` 路由策略与安全红线说明

1. **AiHubMix 双模型**　两个阶段均使用 `https://aihubmix.com/v1/chat/completions` 和 `AIHUBMIX_API_KEY`。密钥只交给 API 服务。不能通过用户提示词更改目标地址。缺少密钥时不会发起模型请求。仅主动设为 `LLM_ROUTING=direct` 才会改用两家官方 API 和各自密钥。
2. **兼容模式**　`LLM_ROUTING=gateway` 将两种角色发往统一网关，`LLM_ROUTING=single` 使用一个模型处理两阶段。下表及 LLM_TEMPERATURE、LLM_MAX_TOKENS、LLM_TOKEN_FIELD 仅适用于兼容模式。

   | 模型服务商 | `LLM_BASE_URL` 配置值 | `LLM_JSON_MODE` | `LLM_MAX_TOKENS` & `LLM_TOKEN_FIELD` |
   | --- | --- | :---: | --- |
   | **OpenAI 官方** | `https://api.openai.com/v1` | `true` | `0`（推理模型需限制时用 `max_completion_tokens`） |
   | **Anthropic Claude 兼容层** | `https://api.anthropic.com/v1` | **`false`** | **`4096`** + `max_tokens` |
   | **Google Gemini 兼容层** | `https://generativelanguage.googleapis.com/v1beta/openai` | `true` | `0` 或 `4096` + `max_tokens` |
   | **DeepSeek 官方** | `https://api.deepseek.com` | `true`（Reasoner 设 `false`） | `4096` + `max_tokens` |
   | **本机 Ollama (`ops/Modelfile`)** | `http://127.0.0.1:11434/v1`（配 `API_NETWORK_MODE=host`） | `true` | `1600` + `max_tokens` |

3. **密钥安全铁律**：
   - **严禁**给任何密钥添加 `NEXT_PUBLIC_` 前缀（防止 Next.js 构建时将凭据打包进客户端 JS Bundle）；
   - `.env` 文件创建后必须立即执行 `chmod 600 .env`，且严禁提交至 Git 仓库（已被 `.gitignore` 排除）；
   - `kernel` 容器严禁传入 `AIHUBMIX_API_KEY`、`OPENAI_API_KEY`、`ANTHROPIC_API_KEY`、任何 `LLM_*` 或 `FACTORY_PASSWORD` 环境变量。

---

### 2.3 部署用 `.env` 模板

#### 浏览器个人配置

打开[模型配置](http://127.0.0.1:3210/#model)可选 AiHubMix、OpenRouter、官方直连或自定义聚合网关。「测试连接并保存」向两款模型各发一次短请求，可能计费。「直接保存」不调用上游。更换接入方式或地址需要重新输入密钥，个人配置优先于所有服务器路由，包括 `single`。点击「清除个人配置」恢复服务器默认值，无需重建容器。

只在本机回环地址或同源 HTTPS 下开放提交。反向代理须保留外部 Host、Origin 和 Sec-Fetch-Site，关闭正文、Cookie 和授权头记录。公网部署开启工作台口令、HTTPS 和安全 Cookie。通过局域网 HTTP 访问时可查看配置面板，提交凭据请改用 HTTPS。

自定义网关只接受无凭据、无查询参数和无片段的 HTTP(S) 地址。建议使用可信 HTTPS 服务。Docker 中使用 `http://host.docker.internal:4000/v1` 等地址访问宿主机上对容器网络开放的服务。容器中的回环地址仅指容器自身。不要将密钥写在网关 URL 里。

SQLite 中的个人配置为 Fernet 密文，解密需要签名材料与当前有效 Cookie。备份卷按机密处理。配置和 Cookie 各自的期限为 `max(30, RETENTION_DAYS)` 天，以先过期者为准。失去原 Cookie 或修改签名材料后需重新设置。AiHubMix 暂存密钥和已复核样件的续测信息保留 7 天。运行中的联测由单个 API 进程维护，重启前请等待它结束。

#### 模板 A 使用 AiHubMix 调用 Astra 和 Opus

```dotenv
# ================= 大模型推理路由配置 =================
LLM_ROUTING=aihubmix
PLANNER_MODEL=gpt-6.3-astra
WORKER_MODEL=claude-opus-5-6
AIHUBMIX_API_KEY=
CLAUDE_MAX_TOKENS=16384
LLM_TIMEOUT=360
LLM_STREAM=true
LLM_JSON_MODE=true
LLM_TEMPERATURE=-1
LLM_MAX_TOKENS=0
LLM_TOKEN_FIELD=max_tokens
LLM_CONCURRENCY=2

# ================= 网络、鉴权与会话安全 =================
BIND_ADDRESS=127.0.0.1
WEB_PORT=3210
API_NETWORK_MODE=bridge
# 团队共享部署请设置强随机密码；单人本机回环使用可留空
FACTORY_PASSWORD=
# 前置 HTTPS TLS 反向代理时务必改为 true
SECURE_COOKIES=false

# ================= 存储配额与防刷限流 =================
RETENTION_DAYS=14
MAX_REVISIONS=40
STORAGE_LIMIT_MB=3000
MAX_GENERATIONS_PER_HOUR=30
MAX_COMPILATIONS_PER_MINUTE=45
```

#### 模板 B：连接 Linux 宿主机本地 Ollama（100% 数据不出境离线部署）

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

BIND_ADDRESS=127.0.0.1
WEB_PORT=3210
FACTORY_PASSWORD=
SECURE_COOKIES=false
RETENTION_DAYS=14
MAX_REVISIONS=40
STORAGE_LIMIT_MB=3000
MAX_GENERATIONS_PER_HOUR=30
MAX_COMPILATIONS_PER_MINUTE=45
```

---

## 3. 本地启动与 Docker Compose 一键部署命令

### 3.1 Docker Compose 生产环境 15 分钟一键部署（标准推荐）

```bash
# 1. 在仓库根目录运行，确认当前目录包含 Compose 文件
test -f docker-compose.yml

# 2. 初始化环境变量并收紧文件读写权限（若已有 .env 则保留原配置）
test -f .env || cp .env.example .env
chmod 600 .env
# 个人配置在工作台 /#model 填写。需要 AiHubMix 服务器默认密钥时才设置 .env 中的 AIHUBMIX_API_KEY

# 3. （可选，仅本机 Ollama 模式执行）拉取权重并按 ops/Modelfile 创建定制推理模型
# ollama pull qwen3:4b-instruct-2507-q4_K_M
# ollama create parametric-qwen3:4b -f ops/Modelfile

# 4. 校验 Compose 编排语法并后台构建启动三服务栈，等待全部健康检查变为 healthy
docker compose config --quiet
docker compose up -d --build --wait

# 5. 核对三容器运行状态与端口绑定
docker compose ps
curl -fsS http://127.0.0.1:3210/api/health
```

启动成功后，在支持 WebGL 2 的浏览器打开[工作台](http://127.0.0.1:3210/)。新部署没有预发布零件，首次访问应看到空热床和设计需求写法提示。刷新页面会恢复当前会话最近一个可用的私有版本。

### 3.2 日常运维操作命令速查（热更配置、发布共享件、备份恢复与升级）

```bash
# ---------- 1. 修改 .env 模型密钥或限流参数后热重建 api 容器（无需重编重型 kernel 镜像） ----------
docker compose up -d --force-recreate --no-deps api

# ---------- 2. 源码更新后平滑重新构建并等待就绪 ----------
docker compose up -d --build --wait

# ---------- 3. 管理员发布/替换/撤销工作台默认共享母版（仅限真实 generate 成功件 32 位 ID） ----------
# 发布一个或多个共享版本（第一个 ID 为新访客默认打开零件）：
docker compose exec -T api python -m app.store "$PART_ID_1" "$PART_ID_2"
# 取消全部共享。新访客恢复空热床，原作者仍能在自己的会话中查看版本。
docker compose exec -T api python -m app.store none

# ---------- 4. 成品数据卷（含 SQLite WAL、STL/STEP 制品与 .session-key）一致性冷备份与恢复 ----------
# 备份前先停写容器（切勿加 -v 参数！-v 会销毁持久卷）：
docker compose stop api
docker run --rm -v parametric3d_artifacts:/store:ro -v "$(pwd)":/backup \
  debian:bookworm-slim tar -czf "/backup/parametric3d-store-$(date +%Y%m%d-%H%M%S).tar.gz" -C /store .
docker compose start api

# ---------- 5. 停机维护 ----------
docker compose down          # 正常停机并完整保留 artifacts 数据卷
# docker compose down -v     # 【高危】彻底销毁容器与全部历史模型及会话密钥，仅重置环境时使用
```

### 3.3 本地裸机三终端开发启动命令（仅限可信本地调试）

> **安全提示**：裸机开发模式仍启用 `libseccomp` 与 `RLIMIT` 子进程沙盒，但缺少 Docker 只读根文件系统与 `network_mode: none` 容器外层屏障，仅限开发机本机处理可信请求。

```bash
# 三个终端都从仓库根目录开始。
# ========== 终端 1：启动单线程预加载 OCCT 几何内核服务 ==========
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r dev.txt
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 IGL_NUM_THREADS=1
.venv/bin/python -m app.kernel

# ========== 终端 2：启动 FastAPI 业务编排服务 ==========
cd backend
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100

# ========== 终端 3：启动 Next.js 前端工作台 ==========
cd frontend
npm ci
npm run dev -- --webpack --hostname 127.0.0.1 --port 3210
```

### 3.4 团队内网 HTTPS 反向代理（Nginx）生产参考配置

若需在团队局域网通过 HTTPS 域名访问，请保持 `.env` 中 `BIND_ADDRESS=127.0.0.1`、`SECURE_COOKIES=true` 并设置强 `FACTORY_PASSWORD`，在宿主机 Nginx 中配置关闭 SSE 缓冲与压缩：

```nginx
server {
    listen 443 ssl http2;
    server_name cad-factory.internal.example.com;

    ssl_certificate     /etc/nginx/ssl/cad-factory.crt;
    ssl_certificate_key /etc/nginx/ssl/cad-factory.key;

    # 预览接口允许最多 3,300,000 字节的 JSON，其他接口仍按应用层各自上限校验。
    client_max_body_size 3300000;

    location / {
        proxy_pass http://127.0.0.1:3210;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;

        # 流式转发上传内容和两段 SSE，避免代理缓存图片或阻塞事件。
        proxy_request_buffering off;
        proxy_buffering off;
        proxy_cache off;
        gzip off;
        chunked_transfer_encoding on;
        proxy_read_timeout 1500s;
        proxy_send_timeout 1500s;
    }
}
```

---

使用单 API 进程运行当前工作台。待确认方案保存在进程内存中，最多 1 小时，重启后失效。重载前检查生成任务与待确认草图。外层网关应允许规划请求通过，关闭请求体日志和图片归档。Web 与 API 都会检查图片请求体上限。原有 256 KiB 的代理配置会导致部分图片预览在到达服务前就收到 413。

## 4. 健康检查方式

### 4.1 三层联动健康探针拓扑

```mermaid
flowchart LR
    Probe(["外部监控 / 运维 curl"]) -->|"GET http://127.0.0.1:3210/api/health"| WebHC["web 容器 (/dev/tcp 零进程探针 -> route.ts)"]
    WebHC -->|"Unix Socket (/run/factory/api.sock)"| ApiHC["api 容器 (FastAPI /api/health)"]
    ApiHC -->|"Unix Socket (/run/cad/cad.sock · wire.ping 3s 超时)"| KernelHC["kernel 容器 (返回 CadQuery 与 trimesh 实载版本号)"]
```

### 4.2 端到端 HTTP 健康检查命令与返回报文解读

```bash
curl -fsS http://127.0.0.1:3210/api/health | python3 -m json.tool
```

- **正常健康响应（HTTP `200 OK`）**：
  ```json
  {
    "ready": true,
    "cadquery": "2.8.0",
    "trimesh": "5.2.6",
    "llm_configured": true
  }
  ```
- **几何内核离线/启动中异常响应（HTTP `503 Service Unavailable`）**：
  ```json
  {
    "ready": false,
    "cadquery": null,
    "trimesh": null,
    "llm_configured": true
  }
  ```
- **关键字段运维判读准则**：
  - `ready`：代表 `web -> api -> kernel` 两条 Unix Socket 链路与预加载了 OCCT 的 `kernel` 进程**真实在线可响应**；若为 `false`，HTTP 状态码必为 `503`。
  - `llm_configured` 只说明两条路由配置齐全。检查授权和实际模型时运行 `python3 tools/verify_models.py --live`，这会产生费用。

### 4.3 容器级独立分层探活诊断命令

当外层探针异常时，可分别单独测试 `kernel` 与 `api` 内部 Unix Socket 定位故障层：

```bash
# 1. 直接探活无网 kernel 容器的 CAD 套接字
docker compose exec -T kernel python -c \
  "import asyncio,os; from app.wire import ping; print(asyncio.run(ping(os.environ['KERNEL_SOCKET'])))"

# 2. 直接通过 api-socket 探活 FastAPI 容器
docker compose exec -T api python -c \
  "import httpx; r=httpx.Client(transport=httpx.HTTPTransport(uds='/run/factory/api.sock')).get('http://api/api/health'); print(r.status_code, r.text)"
```

---

## 5. 单次任务 Token 成本估算与防刷限流策略

### 5.1 各构建模式单次任务 Token 消耗拆解

下表的 Token 数是历史纯文字样例估算。实际账单受图片数量、分辨率、草图复杂度和重试次数影响。选择图片时没有模型调用，点击预览后会单独产生规划费用。即使放弃方案，已发生的规划费用也不会撤销。每次重新规划都会产生新的请求。确认同一方案不重复规划。

| 用户操作模式 | 触发接口与 `mode` | LLM 调用次数 | 平均 Input Tokens | 平均 Output Tokens | 合计 Tokens / 次 | 备注 |
| --- | --- | :---: | ---: | ---: | ---: | --- |
| **手动修改草图尺寸** | `POST /api/plans/{id}/preview` | **0 次** | `0` | `0` | `0 Tokens` | 本地重算，成功后返回新版本 |
| **首次生成（0 修复直通）** | `POST /api/plan` → 确认 → `POST /api/build` (`generate`) | **2 次**（1 规划 + 1 编码） | `~1,850`（Stage 1 `~650` + Stage 2 `~1,200`） | `~650`（JSON `~180` + Python `~470`） | **~2,500 Tokens** | 占常规清晰需求的大多数 |
| **复杂件生成（含 2 轮自愈）** | `POST /api/plan` → 确认 → `POST /api/build` (`generate`) | **4 次**（1 规划 + 1 编码 + 2 修复） | `~6,400`（修复轮携带源码与末尾 Traceback） | `~1,650` | **~8,050 Tokens** | 最极端耗尽 1 次 JSON 校正 + 3 轮自愈封顶 **6 次** 调用（约 `12,500` Tokens） |
| **AI 薄壁/悬垂加固** | `POST /api/plan` → 确认 → `POST /api/build` (`reinforce`) | **2 ~ 3 次** | `~2,900`（携带父版本规格、源码与 DFM 数据） | `~750` | **~3,650 Tokens** | 按需手动点击触发 |
| **工程参数滑块微调** | `POST /api/build` (`tune`) | **0 次** | `0` | `0` | **0 Tokens（零成本）** | 纯本地 AST 替换 `PARAMS` + OCCT 编译 |
| **在线代码编辑器编译** | `POST /api/build` (`code`) | **0 次** | `0` | `0` | **0 Tokens（零成本）** | 纯本地沙盒几何编译 |
| **有限元静力受力分析** | `POST /api/parts/{id}/stress` | **0 次** | `0` | `0` | **0 Tokens（零成本）** | 纯本地 Gmsh + scikit-fem 求解 |
| **打开共享母版并改尺寸导出** | `GET /api/bootstrap` + `tune` | **0 次** | `0` | `0` | **0 Tokens（零成本）** | 产线高频派生标准件零推理开销 |

### 5.2 主流模型单次任务费用测算对比表

*按行业综合加权均值（约 70% 首轮直通 + 30% 触发 1~2 轮自愈，**单次自然语言生成加权平均消耗：Input `3,200` Tokens + Output `950` Tokens**；汇率按 `1 USD ≈ 7.20 CNY` 估算）：*

| 模型选型方案 | 代表模型配置 | 参考单价（Input / Output 每百万 Tokens） | 单次直通成本（2,500 Tok） | 加权平均单次生成成本（含自愈均摊） | 1,000 次自然语言生成总成本（伴随无限次免费滑块调参） |
| --- | --- | --- | --- | --- | --- |
| **云端旗舰单模型** | `gpt-4.1` | `$2.00` / `$8.00` | `$0.0089`（约 `¥0.064`） | **`$0.0140`（约 `¥0.101`）** | `~$14.00`（约 **`¥101`**） |
| **云端高阶编码模型** | `claude-sonnet-4-6` | `$3.00` / `$15.00` | `$0.0153`（约 `¥0.110`） | **`$0.0239`（约 `¥0.172`）** | `~$23.85`（约 **`¥172`**） |
| **网关异构双模型路由** | `PLANNER_MODEL=gpt-4.1-mini`<br>`WORKER_MODEL=gpt-4.1` | Planner: `$0.40 / $1.60`<br>Worker: `$2.00 / $8.00` | `$0.0074`（约 `¥0.053`） | **`$0.0124`（约 `¥0.089`）** | `~$12.40`（约 **`¥89`**） |
| **国产高性价比旗舰** | `deepseek-chat` (DeepSeek-V3) | `¥2.00` / `¥8.00`（标准时段） | `¥0.0089` | **`¥0.0140`（约 1.4 分钱）** | **约 `¥14.00`** |
| **本机离线推理** | Ollama `parametric-qwen3:4b` | `$0`（仅宿主机电费） | **`¥0.00`** | **`¥0.00`** | **`¥0.00`** |

### 5.3 四层防刷限流与预算熔断体系

1. **第一层（单请求载荷与跨站硬拦截）**：`web` 反代与 `api` `Guard` 双重强制 `Content-Length <= 150,000` 字节，`Build.prompt <= 2,000` 字符，LLM 单响应流读取硬上限 `65,536` 字符，`repeating_tail()` 8 KiB 四连重复实时断流（彻底杜绝单次恶意请求烧穿数万 Output Tokens）。
2. **第二层（会话级内存滑动窗口限流）**：
   - AI 消耗型操作（`generate` + `reinforce`）：严格受 `MAX_GENERATIONS_PER_HOUR`（默认 `30 次/小时/会话`）限制，超限立即返回 `HTTP 429` 及精确 `Retry-After` 头；
   - CPU 消耗型操作：直接编译受 `MAX_COMPILATIONS_PER_MINUTE`（默认 `45 次/分钟/会话`）限制；静力有限元分析受 `12 次/分钟/会话` 限制；密码登录受 `12 次/分钟/IP` 防暴力破解限制。
3. **第三层（全局并发信号量与队列背压熔断）**：
   - `app.state.ai = Semaphore(LLM_CONCURRENCY)`（默认最多 `2` 个并发大模型请求，其余自动排队）；
   - `app.state.cad = Semaphore(2)` + `kernel` `max_children = 4`（防止并发 OCCT/CGAL 挤爆内存）；
   - `app.state.active >= 12` 时直接快速失败返回 `HTTP 503 编译队列已满，请稍后重试`。
4. **第四层（共享访问密码与上游账户硬预算封顶）**：团队环境开启 `FACTORY_PASSWORD` 阻断未授权调用，并在 AiHubMix 或目标网关控制台配置月度 API Key 消费硬上限（Hard Limit）。

---

## 6. 核心日志埋点字段与监控检索

### 6.1 隐私安全日志规范与核心字段表

为防止专有工业零件设计外泄，后端业务日志（Logger 名：`uvicorn.error.factory`，配合 `--no-access-log` 隐藏 URL 参数）遵循 **“只记状态计数与耗时，不打用户 Prompt、源码与业务几何 Traceback”** 的脱敏原则：

| 日志来源容器 | 日志事件模板 / 格式 | 核心埋点字段及含义 |
| --- | --- | --- |
| **`api` 容器**<br>（阶段流转埋点） | `job=<12hex> mode=<str> step=<1..4> status=<str> elapsed_ms=<int> calls=<int>` | • `job`：单次构建流水线 12 位唯一追踪 ID（如 `a8f31c90e4b2`）<br>• `mode`：`generate` / `reinforce` / `tune` / `code`<br>• `step`：`1`（规格解析）、`2`（脚本生成/修复）、`3`（沙盒 B-Rep 编译）、`4`（双格式回读与 DFM）<br>• `status`：`running` / `done` / `skipped` / `error`<br>• `elapsed_ms`：当前阶段累计真实耗时（毫秒）<br>• `calls`：该任务截至当前累计发起的大模型请求次数 |
| **`api` 容器**<br>（终态与自愈埋点） | `job=<12hex> event=<str> repairs=<0..3> calls=<int>` | • `event`：`repair`（触发自愈）、`complete`（成功落盘交付）、`failure`（构建失败未发布）<br>• `repairs`：已消耗的自动修复轮次数（`0..3`）<br>• `calls`：本次任务总 LLM 调用次数（`tune`/`code` 恒为 `0`） |
| **`kernel` 容器**<br>（几何引擎启动） | `Ready: CadQuery <ver>, trimesh <ver> at <socket_path>` | • 标识单线程预加载 OCCT / VTK / CGAL / Gmsh 完成并开始监听 Unix Socket |
| **零件持久化档案**<br>（`/store/parts/<id>/metadata.json`） | 完整 JSON 审计对象 | • 持久化记录该零件的 `model`、`llm_calls`、`elapsed_ms`、`stages[]`、`repairs[]`、`spec.corrections[]` 与双文件 `sha256` |

### 6.2 常用生产日志检索命令

```bash
# 1. 实时跟踪三个容器的合并输出日志
docker compose logs --tail 100 -f web api kernel

# 2. 检索最近所有构建任务的成败终态、自愈次数与模型调用量
docker compose logs api | grep -E "event=(complete|failure|repair)"

# 3. 检索是否存在存储空间满或 CAD 套接字连接级系统异常
docker compose logs api kernel | grep -iE "error|exception|traceback|exited"
```

---

## 7. 高频线上故障排查 FAQ（8 大实战案例）

### FAQ-01：首次执行 `docker compose up -d --build --wait` 耗时较长，或 `kernel` 长时间处于 `health: starting`
- **故障现象**：首次构建下载慢，或容器启动后前几十秒 `/api/health` 返回 `503`。
- **排查命令**：
  ```bash
  docker compose ps
  docker compose logs --tail 50 kernel
  df -h && free -h
  ```
- **根因与解决方案**：
  1. `kernel` 镜像需安装 OCCT、VTK、libigl (CGAL)、Gmsh、SciPy 等大型二进制轮子，且进程启动时需单线程预加载全部 C++ 动态库（`docker-compose.yml` 已为此预留 `start_period: 900s`）。待 `docker compose logs kernel` 打印 `Ready: CadQuery 2.8.0...` 后会自动转为 `healthy`。
  2. 国内网络构建缓慢时，可在构建命令中传入镜像源参数：`docker compose build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`。
  3. 切勿为了跳过等待而禁用沙盒或删除 `depends_on: service_healthy`。

### FAQ-02：工作台底部显示“引擎在线”，但首页仍提示“第一步：连接 AI 模型”（或改了 `.env` 密钥未生效）
- **故障现象**：`/api/health` 返回 `{"ready": true, "cadquery": "2.8.0", "trimesh": "5.2.6", "llm_configured": false}`，或更换模型供应商后仍请求旧模型。
- **排查命令**：
  ```bash
  python3 tools/verify_models.py
  ```
- **根因与解决方案**：
  1. 在原浏览器的「工作台与引擎」确认接入方式和两个模型 ID。点「测试连接并保存」检查授权和服务地址。若需要使用服务器默认值，先点「清除个人配置」，再核对根目录 `.env` 的路由及对应密钥。保留本地 CAD 功能无需密钥。
  2. Docker 容器环境变量仅在容器创建时注入，普通 `docker compose restart api` **不会**重新读取 `.env`！修改 `.env` 后必须执行：
     ```bash
     docker compose up -d --force-recreate --no-deps api
     ```
     随后刷新浏览器工作台页面。

### FAQ-03：编译日志报错 `OCCT evaluator exited (-14)` 或 `exited (-9)`
- **故障现象**：Stage 3 构建实体在约 40 秒后中断，或细分极密网格时崩溃。
- **排查命令**：
  ```bash
  docker stats --no-stream
  ```
- **根因与解决方案**：
  1. 退出码 `-14` 对应 `SIGALRM`（信号 14）：`sandbox.py` 为单次脚本设置了 **40 秒墙钟硬上限**（以及 **25 秒 CPU 时间上限**）。若宿主机同时在进行镜像编译、CPU 大模型推理和复杂布尔运算导致 I/O 或 CPU 争抢，墙钟可能超时。请确保宿主机内存充足，或将本地大模型迁移至独立显卡/独立推理机。
  2. 若在空闲机器上仍超时或报 `-9` / `MemoryError`（超出 `+1024 MiB` 增量内存上限），说明脚本包含过多串行三维布尔差集（如在循环中逐个 `.cut()` 上百个孔）。改用在同一二维草图上批量 `.pushPoints()` / `.polarArray().hole()` 一次成型即可降至 1 秒以内。

### FAQ-04：Linux 宿主机运行 Ollama，容器内点击生成报错 `无法连接到配置的模型服务，请检查地址和网络`
- **故障现象**：宿主机 `curl http://127.0.0.1:11434/v1/models` 正常，但 `api` 容器连不上。
- **排查命令**：
  ```bash
  ss -tlnp | grep 11434
  grep -E "^(API_NETWORK_MODE|LLM_BASE_URL)=" .env
  ```
- **根因与解决方案**：
  - Linux 原生 Docker 的 `bridge` 网络中，容器内的 `127.0.0.1` 指向容器自身而非宿主机，且 Ollama 默认仅监听宿主机 `127.0.0.1:11434`。
  - 在 `.env` 中显式设置 `LLM_ROUTING=single`、`API_NETWORK_MODE=host` 与 `LLM_BASE_URL=http://127.0.0.1:11434/v1`，执行 `docker compose up -d --force-recreate --no-deps api` 即可（`web` 与 `api` 通过 Unix Socket 通信不受影响，`kernel` 仍保持断网 `none` 隔离）。

### FAQ-05：调用大模型立即报错 `LLM HTTP 400 · 参数或模型能力不兼容，请核对 JSON 模式和 token 设置`
- **故障现象**：Stage 1 一启动即返回 HTTP 400。
- **排查与解决方案**：
  1. **不支持 `json_object`**：Anthropic Claude OpenAI 兼容接口或部分推理模型（如 `deepseek-reasoner`）不接受 `response_format: {"type": "json_object"}`。在 `.env` 中设置 `LLM_JSON_MODE=false`（后端仍会通过 `read_spec()` 提取 JSON 并做 Pydantic 强校验）。
  2. **输出 Token 字段名冲突**：部分服务商要求显式传 `LLM_MAX_TOKENS=4096`；而 OpenAI `o3/o4-mini` 等推理模型不接受 `max_tokens` 字段，只接受 `LLM_TOKEN_FIELD=max_completion_tokens` 且要求 `LLM_TEMPERATURE=-1`。按对应模型要求调整 `.env` 后重建 `api` 容器。
  3. **URL 重复拼接**：检查 `LLM_BASE_URL` 末尾是否误写了 `/chat/completions`（正确写法为 `https://api.openai.com/v1`）。

### FAQ-06：接入企业反向代理（Nginx / Cloudflare）后，生成过程无流式进度动画，或长耗时任务报 `504 Gateway Time-out`
- **故障现象**：本地 `127.0.0.1:3210` 实时吐代码正常，经域名访问时卡住几十秒不动甚至超时断开。
- **排查与解决方案**：
  - 反向代理默认开启了响应缓冲（Buffering）或 Gzip 压缩，将 `text/event-stream` 攒在网关内存里，且默认 `60s` 读超时小于大模型多轮自愈耗时。
  - 按本文档 **3.4 节** 在反向代理上配置 `proxy_buffering off;`、`gzip off;` 及 `proxy_read_timeout 1500s;`。

### FAQ-07：裸机开发启动 `python -m app.kernel` 立即报错退出：`Refusing a multithreaded fork server`
- **故障现象**：在宿主机终端直接运行 `.venv/bin/python -m app.kernel` 启动失败。
- **根因与解决方案**：
  - NumPy / SciPy / libigl 导入时若未限制线程环境变量，OpenBLAS 或 OpenMP 会提前派生后台线程池；而在多线程进程中调用 `os.fork()` 会导致子进程互斥锁永久死锁，因此 `kernel.py` 主动检测 `/proc/self/task` 线程数并拒绝带病启动。
  - 在启动 `app.kernel` 前**必须先导出**：
    ```bash
    export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 IGL_NUM_THREADS=1
    ```

### FAQ-08：浏览器中栏 3D 视口无法渲染（显示“当前浏览器未能启动 WebGL 2 视口”）或旋转卡顿
- **故障现象**：三维画布区域显示错误提示卡片，或高分辨率屏幕拖动明显掉帧。
- **排查与解决方案**：
  1. 在 Chrome 地址栏访问 `chrome://gpu`，检查 `WebGL2` 是否为 `Hardware accelerated`；若在虚拟机或企业策略下被禁用，开启浏览器设置中的“使用图形加速功能（如果可用）”并重启浏览器。
  2. 工作台内置了连续慢帧（`> 21 ms`）自动动态降低渲染 DPR 的保护机制，松开鼠标后自动恢复 100% 原始清晰度，不会损失任何导出 STL/STEP 的几何精度。
