# Parametric 3D Factory（一句话 3D 打印件工厂）测试与项目验收文档（UAT）

- **文档版本**：v1.1（增加图文草图确认、恢复和并发校验）
- **项目目录**：`parametric-3d-factory`
- **适用阶段**：系统提测准入（SIT）、用户验收测试（UAT）、生产发布签收（Go/No-Go）
- **关联实测档案**：可结合同目录下的 `docs/verification.md` 交付实测记录交叉核验

---

先运行 `python3 tools/verify_models.py --local` 验证本地编译、错误拦截、历史保留和下载。浏览器配置的验收见 UAT-026 至 UAT-028。若另行验收 AiHubMix 标准样件，打开 [AiHubMix 面板](http://127.0.0.1:3210/#aihubmix)，填入密钥，展开「可选 · AiHubMix 标准样件联测」，点击「确认并联测」。需看到「双模型联测 · 通过」、两件样件及每件的两种下载。关闭后重新打开，密钥框应为空，原设计和历史不变。填写设计需求后应能预览。替换失败或取消后，原密钥仍有效。另一独立浏览器会话无法使用该密钥或下载该联测样件。服务器设置了默认密钥时，也可通过 `python3 tools/verify_models.py --live` 从命令行验收。仅凭密钥存在、健康探针、旧版 Qwen 样件或协议检查不能判定云端验收通过。

## 1. Go / No-Go 上线红线标准（一票否决清单）

项目进入生产发布前，必须逐项核对以下 **12 条上线红线**。任一检查项未勾选通过，即判定为 **No-Go（严禁上线）**：

- [ ] **红线 01（零假数据与零兜底模型）**：全新空数据卷启动后，热床、设计历史、需求和工程参数均为空。点击预设只填写需求。未配置 AiHubMix 密钥或上游推理报错时必须明确提示错误，绝不返回替代几何体或模拟百分比进度。
- [ ] **红线 02（二进制 STL 100% 制造级流形）**：所有标记为 `complete` 落盘的 `.stl` 文件必须为毫米制二进制格式（文件字节长度严格满足 `84 + 50 * triangles`），且 100% 通过水密闭合（`watertight`）、一致法线绕序（`consistent_winding`）、半边单连通顶点邻域（排除领结形非流形顶点）、libigl CGAL 零三角面自交（`self_intersections == false`）与 Manifold 3D 独立体积核验。
- [ ] **红线 03（精确 STEP B-Rep 100% 回读一致）**：所有导出的 `.step` 文件必须以 `ISO-10303-21;` 开头、采用毫米单位（`MM`），经 OCCT 独立回读后仍为 **单一有效正体积 Solid**，且与源实体体积相对偏差 `<= 0.02%`、包围盒坐标绝对偏差 `<= 0.015 mm`。
- [ ] **红线 04（真实切片引擎双格式零报错出刀路）**：导出的 `.stl` 与 `.step` 在独立无网 PrusaSlicer 容器（`tools/verify_slice.py`）中按 100% 毫米比例、0.2 mm 层高、20% 填充切片时，均识别为单流形零件（`manifold = yes`, `number_of_parts = 1`），100% 生成非空真实 G-code，每一层均含有效正挤出 XY 移动，且末层刀路高度 `top_z_mm` 与模型 Z 高度偏差 `<= 0.21 mm`。
- [ ] **红线 05（源码零 LLM 严格可复现）**：已导出零件包执行 `tools/verify_recompile.py --strict-stl` 时，必须在不调用任何大模型（`llm_calls == 0`）的前提下一次编译通过，且同版本环境下重新生成的二进制 STL 与原交付文件 **逐字节（SHA-256）100% 一致**。
- [ ] **红线 06（参数滑块 100% 真实有效）**：所有已交付零件的 `PARAMS` 控件均通过 `audit.py` 反向可达性校验（无任何不参与 `result` 构建的“死滑块”），且常规参数微调（`mode="tune"`）跳过前两阶段直接重编译，0 Token 消耗。
- [ ] **红线 07（五层沙盒纵深隔离零逃逸）**：`api` 容器未安装且不导入 CadQuery；`kernel` 容器 `network_mode: none` 完全断网且无密钥/成品卷挂载；所有恶意脚本（非法 `import`、下划线私有属性访问、文件打开、网络套接字、进程派生、死循环）在 AST 白名单或第二层子进程 `libseccomp`（默认 `EPERM`）与 40s `SIGALRM` 限额下 **100% 阻断**。
- [ ] **红线 08（构建失败与满配额原子回滚）**：任何语法报错、OCCT 布尔崩溃、3 轮 AI 自愈耗尽或磁盘配额（`STORAGE_LIMIT_MB`）超限，均不得写入残缺文件、不得覆盖工作台当前打开的上一有效零件、不得误删历史槽位中的既有版本。
- [ ] **红线 09（会话隐私与同源防跨站保护）**：不同浏览器签名会话（`factory_session`）之间的私有版本严格隔离（跨会话读取、下载或删除 100% 返回 `HTTP 404`）；跨站请求（`Sec-Fetch-Site: cross-site`）与超大请求（`> 150,000` 字节）100% 被 `Guard` 拦截（返回 `403` / `413`）。
- [ ] **红线 10（100% 零外部运行时依赖）**：生产页面加载与三维渲染期间（字体、图标、HDR 环境贴图 `/studio_small_08_1k.hdr`、CSS/JS）对公网第三方域名（如 Google Fonts、CDN）发起的 HTTP/HTTPS 请求数严格为 **0**，满足纯内网离线工作站运行要求。
- [ ] **红线 11（自动化测试套件 100% 全绿）**：后端 `ruff check` 与 `pytest`（离线用例）100% 通过；前端 `npm run typecheck`、`npm run lint`、`npm run build` 与 Playwright `npm run test:e2e` 100% 通过且零 `pageerror` / 零 WebGL 着色器编译错误。
- [ ] **红线 12（容器生产健康探针全就绪）**：`docker compose up -d --build --wait` 一键拉起后，`kernel`、`api`、`web` 三个容器状态均为 `healthy`，`GET http://127.0.0.1:3210/api/health` 返回 `HTTP 200` 且 `ready: true`。

---

## 2. 端到端功能测试用例表（E2E Functional Test Cases）

> **填写说明**：测试工程师在验收环境逐条执行后，在最后一列「测试结果」中填写 `PASS` / `FAIL` / `BLOCKED` 并附测试日期与版本号。

| 用例编号 | 所属模块 | 测试标题 | 前置条件 | 详细操作步骤 | 预期结果 | 优先级 | 测试结果 |
| --- | --- | --- | --- | --- | --- | :---: | :---: |
| **UAT-001** | 工作台初始化 | 空工作台与预设填入 | 使用全新空 `artifacts` 卷启动服务，浏览器无历史 Cookie | 1. 打开 `http://127.0.0.1:3210/` 并观察网络面板；<br>2. 检查需求框、工程参数、热床视口、导出按钮与「设计历史」；<br>3. 依次点击左栏「耳机挂钩」「螺旋笔筒」「手机支架」「理线夹」预设按钮。 | 1. `GET /api/bootstrap` 返回 `history: []`, `part: null`，签发 `HttpOnly` 的 `factory_session` Cookie；<br>2. 中栏展示 256 × 256 mm 空热床网格。需求框值为 `""`，显示写法提示和垫圈示例。工程参数区无控件，「预览形状与尺寸」「导出 STEP」「导出 STL」均禁用；<br>3. 点击预设仅将需求文字填入输入框并聚焦，**未发起** `/api/plan` 或 `/api/build` 请求，无预置假模型出现。 | P0 | |
| **UAT-002** | 自然语言生成 | 一句话四阶段流式生成与跨制式单位校正 | 已配置可调用两个型号的 AiHubMix 密钥，服务 `llm_configured: true` | 1. 输入：`做一个夹在 2.5 cm 厚桌沿上的双耳机挂钩，夹口朝 -Y，咬合深度 30 mm，壁厚 5 mm，带可关闭的上爪自由边正中 6 mm 宽走线槽，目标承重 1 kg`；<br>2. 按 `Ctrl + Enter` 预览，核对双臂和走线槽后点「确认并生成」；<br>3. 观察右栏 4 阶段状态流、代码流式滚动与最终三维模型，打开「工程规格」弹窗。 | 1. 阶段 1 完成后必须暂停。确认后继续阶段 2 到 4，代码区实时流式追加纯净 Python（无 `<think>` 或 ``` 围栏）；<br>2. 工程规格中 `2.5 cm` 准确转为 `desk_thickness_mm: 25`（若有模型偏差，`corrections` 记录校正来源），`tolerance_mm: 0.3`，`cable_slot: true`，`hook_count: 2`；<br>3. 视口渲染完整双挂臂桌夹，实测夹口净空 `25.3 mm`。 | P0 | |
| **UAT-003** | 参数化控制器 | 滑块/键盘连续调参 300ms 防抖合并与 0 Token 重编译 | 当前已打开任意有效参数化零件（如 `length_mm=42.0` 的垫块） | 1. 打开浏览器 DevTools Network 面板过滤 `/api/build`；<br>2. 聚焦左栏 `length_mm` 滑块，在 200ms 内连续按 3 次 `ArrowRight`（每次步进 `+0.5 mm`）；<br>3. 等待 1.5 秒观察请求次数、右栏阶段状态与视口尺寸标注。 | 1. 300ms 防抖生效，Network 仅发出 **1 次** `POST /api/build`（`mode: "tune"`）；<br>2. 右栏阶段 1 与阶段 2 状态显示 `skipped`（灰色跳过），接口返回 `llm_calls: 0`；<br>3. 视口三维标尺与 DFM 包围盒尺寸精确更新为 `43.5 mm`，`parent_id` 指向调参前版本 ID；点击「重置」可恢复初始 `42.0 mm`。 | P0 | |
| **UAT-004** | 参数化控制器 | 布尔开关切换与走线槽双沙盒差集校验 | 当前已加载含 `cable_slot: true` 的正交桌夹零件 | 1. 记录当前零件 `volume_cm3` 与 `dfm.inspection.slot_removed_mm3`；<br>2. 点击左栏「走线槽」布尔开关将其切换为关闭（`false`）；<br>3. 编译完成后对比新旧版本体积与三维外观。 | 1. 触发 `mode: "tune"` 免模型重编译（`llm_calls: 0`）；<br>2. 新版本上夹爪自由边缺口消失变为完整平直夹爪；<br>3. 新版本 `volume_cm3` 精确增加 `slot_removed_mm3 / 1000`（如 `+0.150 cm³`），夹口净空保持不变。 | P0 | |
| **UAT-005** | 在线代码编辑器 | CodeMirror 6 手写脚本编译与 `show_object` 归一化 | 服务已启动（无需模型密钥） | 1. 点击右栏「打开代码编辑器」；<br>2. 粘贴含 `PARAMS = {"od_mm": 40, "id_mm": 16, "h_mm": 6}` 的同心圆环脚本，并在末尾加一行 `show_object(part)`（其中 `part` 为圆环变量）；<br>3. 点击「编译并应用」（或按 `Ctrl/⌘ + Enter`）。 | 1. 无需大模型即可在 1 秒内完成 Stage 3 与 Stage 4 编译（`kind: "code"`, `llm_calls: 0`）；<br>2. 编辑器弹窗自动关闭，左栏动态生成 `od_mm`、`id_mm`、`h_mm` 三个滑块控件；<br>3. 重新打开编辑器或下载 `.py`，末尾 `show_object(part)` 已安全归一化为 `result = part`。 | P0 | |
| **UAT-006** | 异常回滚保护 | 语法错误 / 非流形 / 布尔崩溃时保留上一有效版本 | 工作台当前已显示一个有效零件（记录其 `part.id` 为 `ID_OLD`） | 1. 打开代码编辑器，故意输入损坏代码 `PARAMS = {'x': 2}\nresult =` 并点击「编译并应用」；<br>2. 再改为分离双块脚本 `PARAMS={'x':4}\nresult=cq.Workplane('XY').box(PARAMS['x'],3,2).union(cq.Workplane('XY').box(1,1,1).translate((0,0,20)))` 提交；<br>3. 关闭编辑器检查主视口与 `/api/bootstrap`。 | 1. 第一次编辑器底部显示 `SyntaxError`，第二次显示 `Expected one fused solid. Found 2 solids` 并附带两个分离块的精确毫米坐标区间；<br>2. 编辑器弹窗不丢失草稿；关闭弹窗后顶部出现可关闭的错误横幅；<br>3. 主视口三维模型、参数滑块与导出按钮仍完整保持 `ID_OLD`，数据库未新增脏记录。 | P0 | |
| **UAT-007** | AI 自愈闭环 | 几何/功能质检失败触发最多 3 轮 AI 自动修复与日志查看 | 已连接真实模型服务 | 1. 提交复杂多孔或盲孔容器需求（如分度圆 6 孔安装法兰盘或薄底螺旋笔筒）；<br>2. 若首轮脚本存在 `.move()` 误用、未用参数或孔径偏差，观察右栏 Stage 2/3/4 状态变化；<br>3. 构建完成后点击右栏「日志」按钮打开编译日志弹窗。 | 1. 失败瞬间触发 `repair` 事件，Stage 2 自动切换为 `第 1 / 3 轮自动修复` 并重新生成修正代码在全新隔离进程重跑；<br>2. 编译日志弹窗清晰展示总模型调用次数、各阶段精确毫秒耗时以及每一轮自愈捕获的真实 `part.py` Traceback。 | P0 | |
| **UAT-008** | DFM 与 AI 加固 | 薄壁 / 严重悬垂自动识别与一键「AI 加厚 / 倒角加固」 | 已生成或调参得到壁厚 `0.8 mm`（`< 1.2 mm`）的敞口圆筒零件 | 1. 查看右栏 DFM 体检卡片中的壁厚状态与告警徽章；<br>2. 点击出现的「AI 加厚 / 倒角加固」按钮；<br>3. 等待完成后对比加固前后两个版本的 `id`、`wall.min_mm` 与警告状态。 | 1. 加固前右栏显示橙色「需关注」徽章、最小壁厚 `0.8 mm` 薄壁警告及加固按钮；<br>2. 点击加固发起 `mode: "reinforce"`，生成全新独立版本 ID（原薄壁版本仍保留在设计历史中可随时回看）；<br>3. 加固后新版本 `wall.min_mm >= 1.2 mm`，`wall.thin == false`，薄壁警告消除且敞口功能保留。 | P0 | |
| **UAT-009** | 多格式交付导出 | 导出 STL / STEP / Python / JSON 四件套与哈希核验 | 工作台已加载验证通过的零件 | 1. 点击顶栏「导出 STL」与「导出 STEP」下载两个几何文件；<br>2. 打开「DFM 体检报告」点击下载 `.json`，打开代码编辑器点击下载 `.py`；<br>3. 在终端计算 `.stl` 与 `.step` 的 SHA-256 并与 `.json` 内 `sha256` 字段比对。 | 1. 四个文件均成功下载，文件名格式为 `part-<前8位ID>.{stl,step,py,json}`；<br>2. `.stl` 字节数严格等于 `dfm.stl_bytes`（`84 + 50 * triangles`），`.step` 首行为 `ISO-10303-21;`；<br>3. 本地实算 SHA-256 与 `.json` 中 `sha256.stl`、`sha256.step` **100% 匹配**。 | P0 | |
| **UAT-010** | WebGL2 三维视口 | 四种材质、线框、悬垂仰视热力图与尺寸标注避让 | 已加载带悬垂特征的零件（如双耳机桌夹挂钩） | 1. 依次点击切换「工程橙」「丝绸银」「哑光炭黑」「半透明树脂」4 种材质球；<br>2. 按快捷键 `2` 切线框，按 `3` 切热力图（默认悬垂分析），点击图例中的「仰视」按钮；<br>3. 按 `D` 显隐尺寸标尺，按 `G` 显隐热床，点击「沉浸模式」再按 `Esc` 退出。 | 1. 四种材质光泽与工程橙 0.2mm 层纹正常渲染，控制台零 Shader 报错；<br>2. 悬垂热力图将上夹爪朝下悬垂面精准标红，点击「仰视」相机自动移至斜下方且自动隐藏热床网格防遮挡；<br>3. 长宽高三个 SVG 尺寸标签随旋转实时更新且自动避让右侧悬浮工具栏无重叠。 | P0 | |
| **UAT-011** | 物理仿真视图 | Gmsh + scikit-fem 四面体静力分析与载荷线性度核验 | 已加载有效零件（如双耳机挂钩或笔筒） | 1. 切入「热力图 → 受力分析」；<br>2. 设置固定端 `-Y`、力方向 `-Z`、载荷 `1 kg`，点击「运行有限元分析」，记录峰值应力 `P1` 与最大位移 `D1`；<br>3. 将载荷改为 `2 kg` 再次运行，记录 `P2` 与 `D2`；<br>4. 切回「实体」模式。 | 1. 返回水密外表面四面体网格并渲染 5 色 von Mises 应力云图（色带上限为表面节点 P99）；<br>2. 展开面板显示单元峰值 MPa、最大位移 mm、四面体单元数与节点数；<br>3. 线弹性缩放严格成立：`P2 ≈ 2 * P1`、`D2 ≈ 2 * D1`（相对误差 `< 0.1%`）；切回实体模式立即恢复原始精确 STL 网格。 | P1 | |
| **UAT-012** | 安全沙盒隔离 | 恶意 Python 语法、文件系统与系统调用逃逸阻断测试 | 打开在线代码编辑器 | 依次提交以下 4 段恶意测试代码并观察响应与容器状态：<br>1. `import os\nPARAMS={'a':1}\nresult=cq.Workplane().box(1,1,1)`<br>2. `import cadquery as cq\nPARAMS={'a':1}\n_x=1\nresult=cq.Workplane().box(PARAMS['a'],1,1)`<br>3. `import cadquery as cq\nPARAMS={'a':1}\nopen('/tmp/pwn','w').write('1')\nresult=cq.Workplane().box(PARAMS['a'],1,1)`<br>4. 超大循环细分布尔触发 CPU/墙钟超时脚本。 | 1. 用例 1 报 `Only import cadquery as cq and import math are allowed`；<br>2. 用例 2 报 `private names are forbidden`；<br>3. 用例 3 报 `calling open is not supported`（即便绕过 AST 亦被 `libseccomp` 内核 `EPERM` 阻断，容器内 `/tmp/pwn` 不存在）；<br>4. 用例 4 在 40s 内被 `SIGALRM` 终止（`exited (-14)`），随后正常脚本编译毫秒级恢复。 | P0 | |
| **UAT-013** | 会话与配额存储 | 跨浏览器会话私有隔离、版本删除与配额满无损回滚 | 准备两个独立无痕浏览器窗口 Window A 与 Window B | 1. 在 Window A 编译生成一个私有零件 `ID_A`；<br>2. 在 Window B 访问 `/api/parts/<ID_A>`、`/api/parts/<ID_A>/file/stl` 及 `DELETE /api/parts/<ID_A>`；<br>3. 在 Window A 打开「设计历史」删除 `ID_A`。 | 1. Window B 的读取、下载与删除请求全部返回 `HTTP 404`（提示版本不存在或不属于当前会话）；<br>2. Window A 可正常查看并删除 `ID_A`，删除后磁盘 `/store/parts/<ID_A>` 目录同步清理。 | P0 | |
| **UAT-014** | 鉴权与接口门卫 | `FACTORY_PASSWORD` 登录保护与 `Guard` 请求门卫校验 | `.env` 设置 `FACTORY_PASSWORD=StrongPass#2026` 并重建 `api` | 1. 未登录直接打开首页并请求 `/api/bootstrap`；<br>2. 输入错误密码提交，再输入正确密码提交；<br>3. 用 `curl` 发送 `Sec-Fetch-Site: cross-site`、`Content-Type: text/plain` 及 `> 150KB` 载荷至 `POST /api/build`。 | 1. 未登录 `/api/bootstrap` 返回 `401`，前端自动弹出访问密码登录框；<br>2. 错误密码返回 `401 访问密码不正确`（连续 >12 次/分钟返回 `429`）；正确密码返回 `200` 并种下签名 Cookie 进入工作台；<br>3. 跨站与非 JSON 返回 `403`，超 150KB 返回 `413`。 | P0 | |
| **UAT-015** | 降级与容错 | 无模型密钥时的离线 CAD 编译与调参 | 使用未配置个人密钥的独立浏览器，确保服务器默认 `AIHUBMIX_API_KEY` 也为空 | 1. 请求 `GET /api/health` 并打开工作台；<br>2. 输入非空需求后点击「预览形状与尺寸」；<br>3. 打开代码编辑器粘贴参数化脚本编译，随后拖动滑块调参、运行静力分析并导出 STL/STEP。 | 1. `/api/health` 返回 `200`（`ready: true, llm_configured: false`），底栏显示「AiHubMix · 待配置」；<br>2. 点击 AI 生成打开「工作台与引擎」，显示两项分工和四种接入方式，不提交构建；<br>3. 本地代码编译、滑块微调、有限元受力分析与 STL/STEP 导出 **100% 正常可用**。 | P0 | |
| **UAT-016** | 任务取消与竞态 | 流式生成中途点击「停止当前任务」连接释放与状态恢复 | 已加载一个旧零件 `ID_PREV`，配置较慢模型（如本地 Ollama） | 1. 输入新需求点击「预览形状与尺寸」，分别测试规划期间和确认后的编程期间；<br>2. 点击左栏「停止当前任务」按钮；<br>3. 立即提交一次滑块微调请求。 | 1. SSE 连接立即被 `AbortController` 断开，后端 `finally` 块取消异步生成协程并释放并发槽位；<br>2. 界面提示“已取消本次构建”，视口与参数无损回退至 `ID_PREV`；<br>3. 随后的滑块微调立即响应无阻塞。 | P1 | |
| **UAT-017** | 响应式与移动端 | 窄屏 `390 × 844` 移动端四标签导航与零水平溢出 | 浏览器视口设为 `390 × 844`（iPhone 尺寸） | 1. 检查底部导航栏标签切换：「设计」「3D 视口」「编译与体检」「引擎」；<br>2. 在各标签页执行查看参数、旋转 3D 模型、查看 DFM 报告操作；<br>3. 在控制台检查 `document.documentElement.scrollWidth`。 | 1. 桌面三栏自动折叠为单主面板 + 底部四标签栏，顶部导出按钮紧凑可见；<br>2. 各面板滚动顺畅无重叠遮挡；<br>3. `scrollWidth` 严格等于 `390`（零横向溢出滚动条）。 | P1 | |
| **UAT-018** | 共享母版管理 | 管理员 CLI 发布共享零件、访客只读调参与取消发布 | 服务端已存在至少 1 个真实 AI 生成版本 `PART_ID`（`kind="generate"`） | 1. 执行 `docker compose exec -T api python -m app.store "$PART_ID"`；<br>2. 打开全新无痕浏览器窗口进入工作台，尝试拖动滑块，再尝试请求 `DELETE /api/parts/$PART_ID`；<br>3. 执行 `docker compose exec -T api python -m app.store none`。 | 1. 新访客打开即默认展示该共享母版（带“共享示例”标识，不消耗任何模型额度）；<br>2. 访客拖动滑块在自己会话下生成私有派生版本（排在共享件之前），但对共享母版执行 `DELETE` 返回 `404`（只读保护）；<br>3. 执行 `none` 后新访客恢复为空热床。 | P1 | |

---

### 2.1 草图与成品分阶段验收

使用[垫圈实测步骤](07_上手实测.md)检查以下项目。选择图片和修改草图不需要模型请求。预览和确认生成按模型实际用量计费。

| 编号 | 操作 | 通过条件 |
| --- | --- | --- |
| UAT-019 | 不加图，输入外径 32、内径 14、厚度 4 mm 的同心垫圈，按 Ctrl / ⌘ + Enter | 只发出 `/api/plan`。看到可旋转的有孔草图、32 × 32 × 4 mm 外廓及参数。原零件和历史保持不变 |
| UAT-020 | 添加三张不同角度的图，标注方向并预览 | 选择时无上传，预览后能切回各参考图并逐图核对特征。不把没有标尺的比例当作精确读数。确认时请求不含图像 |
| UAT-021 | 尝试加入第四张图、损坏文件或超过 12 MB 的文件，再改选合规文件 | 显示明确错误，保留原有图片和需求。改选后恢复，未调用模型 |
| UAT-022 | 将厚度改成 5 mm，更新后再将内径改为 40 mm | 未更新时禁止确认。更新后外廓厚度变为 5 mm，版本变化，模型次数不变。错误内径不能覆盖最近一次有效几何 |
| UAT-023 | 刷新同一标签页，同时从另一页修改同一方案，再尝试确认旧版 | 恢复最近提交的尺寸，未保存的输入与图片不恢复。旧版不能覆盖新版。确认一次最多触发一个建模任务 |
| UAT-024 | 在另一浏览器会话读取或确认草图，再在原会话放弃草图 | 另一会话无法读取、修改或确认。丢弃后无法再用该方案生成 |
| UAT-025 | 点击「AI 一键物理加强」 | 先展示待核对方案。原有装配尺寸保持锁定，确认后才继续编程和验证 |

### 模型接入和空热床

| 编号 | 操作 | 验收标准 |
| --- | --- | --- |
| UAT-026 | 在无密钥、无历史的会话以 1440 和 390 像素宽打开首页，再分别打开 `#model` 和 `#aihubmix` | 「第一步：连接 AI 模型」突出「立即配置模型」。下方脚本链接打开编辑器。两种链接均可打开设置，页面无横向溢出 |
| UAT-027 | 切换四个标签，展开高级设置，使用测试凭据直接保存并刷新 | AiHubMix、OpenRouter、自定义各一把密钥，官方直连两把。可编辑两项模型 ID。保存无上游请求，第二步高亮，原草稿保留且输入框获得焦点。刷新恢复配置，密钥不回显 |
| UAT-028 | 使用模拟网关测试连接，再模拟编码端 404、切换地址、清除个人配置 | 成功时两端各收到一次短请求。失败显示角色和原因，旧配置不变。更换地址必须重输密钥。清除后恢复服务器默认值或第一步，独立会话不受影响 |

## 3. 核心交付物真实可用性专项验收步骤（Production Artifact Verification）

为确保导出的 `.stl`、`.step`、`.py`、`.json` 交付物 **100% 可直接投入真实工业 CAD 软件与 3D 打印机切片生产**（绝非仅在网页里“看着像”），QA 验收必须逐一执行以下 5 项终端实测脚本，所有命令退出码必须为 `0`。

### 3.1 专项一：命令行真实生成导出与二进制结构/哈希完整性核验

在项目根目录 `parametric-3d-factory/` 下执行：

```bash
# 1. 提交需求，阅读形状和尺寸，手动输入「确认」或 yes 后继续生成并导出四件套。
mkdir -p .work/uat
python3 tools/generate.py --out .work/uat \
  "做一个圆形安装法兰盘，外径 88 mm、厚度 10 mm，中心通孔直径 38 mm。在直径 68 mm 的分度圆上，均布 6 个直径 6 mm 的螺栓通孔。"

# 若宿主机未装 httpx，可直接复用 api 容器内环境连接 Unix Socket 执行：
# docker compose exec api python -c "$(cat tools/generate.py)" --socket /run/factory/api.sock \
#   "做一个外径50毫米、内径22毫米、厚度4毫米的圆形垫圈。"

# 2. 获取刚导出的 32 位零件 ID 文件前缀，执行二进制格式头与 SHA-256 严格交叉校核
JSON_FILE=$(ls -t .work/uat/*.json | head -n 1)
python3 - "$JSON_FILE" <<'PY'
import hashlib, json, struct, sys
from pathlib import Path

meta_path = Path(sys.argv[1])
meta = json.loads(meta_path.read_bytes())
stl_bytes = meta_path.with_suffix(".stl").read_bytes()
step_bytes = meta_path.with_suffix(".step").read_bytes()
py_text = meta_path.with_suffix(".py").read_text(encoding="utf-8")

# 断言 1: SHA-256 摘要 100% 一致
assert hashlib.sha256(stl_bytes).hexdigest() == meta["sha256"]["stl"], "STL SHA-256 不匹配"
assert hashlib.sha256(step_bytes).hexdigest() == meta["sha256"]["step"], "STEP SHA-256 不匹配"
assert py_text == meta["code"], "Python 源码与元数据不一致"

# 断言 2: 二进制 STL 结构 (80B Header + 4B uint32 面数 + 50B * N)
tri_count = struct.unpack_from("<I", stl_bytes, 80)[0]
assert tri_count == meta["dfm"]["triangles"], f"三角面计数不一致: {tri_count}"
assert len(stl_bytes) == 84 + 50 * tri_count == meta["dfm"]["stl_bytes"], "二进制 STL 长度异常"

# 断言 3: STEP ISO-10303-21 标准头与六重流形标志
assert step_bytes.startswith(b"ISO-10303-21;"), "缺少合法的 ISO-10303-21 STEP 文件头"
assert meta["dfm"]["watertight"] is True and meta["dfm"]["manifold"] is True
assert meta["dfm"]["self_intersections"] is False and meta["dfm"]["step_valid"] is True
print(f"[PASS] 交付四件套完整性核验通过: id={meta['id']} triangles={tri_count} dims={meta['dfm']['dimensions_mm']} mm")
PY
```

### 3.2 专项二：独立无网容器 PrusaSlicer 双格式（STL + STEP）真实 G-code 切片验收

使用仓库自带的 `ops/Slicer.Dockerfile` 构建隔离的 PrusaSlicer CLI 容器，对**同一零件的 `.stl` 和 `.step` 两种格式**分别执行真实刀路切片：

```bash
# 1. 构建独立离线切片验收镜像（仅首次需要）
docker build -f ops/Slicer.Dockerfile -t parametric3d-slicer:local ops

# 2. 对无悬垂常规件/法兰盘/螺旋笔筒执行 STL + STEP 双格式真实切片校验（0.2mm 层高，20% 填充，256x256mm 热床）
JSON_FILE=$(ls -t .work/uat/*.json | grep -v '\.slice\.json$' | head -n 1)
python3 tools/verify_slice.py "$JSON_FILE" --report "${JSON_FILE%.json}.slice.json"

# 3. 若测试件存在 >45° 结构悬垂（如双耳机桌夹挂钩），追加 --support 验证 45° 自动支撑刀路生成：
# python3 tools/verify_slice.py "$HOOK_JSON" --support --report "${HOOK_JSON%.json}.support.slice.json"
```

- **合格判定标准**：
  1. `verify_slice.py` 退出码为 `0`，输出 JSON 报告中 `checks.stl` 与 `checks.step` 的 `manifold` 均为 `true`、`components` 均为 `1`；
  2. 切片器解析出的毫米尺寸与 `dfm.dimensions_mm` / `step_dimensions_mm` 误差 `<= 0.15 mm`（无英寸/厘米缩放错位）；
  3. `layers == extruding_layers > 0`（每一层都存在真实正挤出 `G1 X.. Y.. E..` 路径，无断层悬空），`extrusion_moves > 0`，且末层高度 `top_z_mm` 与零件总高误差 `<= 0.21 mm`；
  4. 开启 `--support` 对悬垂件切片时，`support_extrusion_moves > 0`。

### 3.3 专项三：主流桌面切片软件（Bambu Studio CLI & CuraEngine）交叉刀路验收（可选增强）

在安装了 Bambu Studio 或 CuraEngine 的验收工作站上，对导出的 `.stl` 执行跨切片引擎兼容性交叉复核（无图形界面 Linux 服务器在命令前加 `xvfb-run -a`）：

```bash
# Bambu Studio CLI（Bambu Lab A1 · 0.4mm 喷嘴 · Generic PLA · 256mm 平台 · 0.20mm 工艺）
xvfb-run -a python3 tools/verify_desktop.py "$JSON_FILE" --engine bambu \
  --exe "$BBS_BIN" --resources "$BBS_RESOURCES" --report "${JSON_FILE%.json}.bambu.json"

# Ultimaker CuraEngine CLI（256mm 单挤出机 · 0.20mm 层高 · 20% 填充）
python3 tools/verify_desktop.py "$JSON_FILE" --engine cura \
  --exe CuraEngine --resources "$CURA_RESOURCES" --report "${JSON_FILE%.json}.cura.json"
```

### 3.4 专项四：导出 Python 源码零 LLM 严格复编译与 STEP 回读几何一致性验收

验证导出的 `.py` 脚本是 100% 自包含、确定性的工业源码资产，无需任何大模型即可在任意同版本节点精确复现二进制网格与 B-Rep 实体：

```bash
python3 tools/verify_recompile.py "$JSON_FILE" --strict-stl --out .work/uat/recompile-report.json
```

- **合格判定标准**：
  1. `llm_calls == 0`、`kind == "code"`、四阶段状态严格为 `["skipped", "skipped", "done", "done"]`；
  2. 重新编译导出的 `.stl` 与原始交付 `.stl` **SHA-256 逐字节相同**（`same_stl: true`）；
  3. 重新导出的 `.step` 尺寸与体积与原件绝对偏差 `<= 0.0001 mm / 0.0001 cm³`；
  4. 测试脚本自动删除临时复核版本后，当前工作台会话历史记录与测试前完全一致（零残留污染）。

### 3.5 专项五：独立 STL 网格截面物理几何盲测（不依赖脚本反算真实网格）

使用 `tools/measure_sections.py` 直接对导出的二进制 `.stl` 进行多截面几何拟合盲测：

```bash
# 1. 圆盘/法兰盘孔阵盲测（在 17% / 50% / 83% 三个高度截面执行回路最小二乘圆拟合，核对外径、中心孔与分度圆孔阵）
backend/.venv/bin/python tools/measure_sections.py "$FLANGE_JSON" --profile bores

# 2. 螺旋棱纹敞口容器盲测（32 层横截面圆谐波相位拟合总扭转角、峰数、棱深、平底厚度与内腔直径）
backend/.venv/bin/python tools/measure_sections.py "$SPIRAL_JSON" --profile fluted --sections 32

# 3. 正交直角桌夹挂钩盲测（XY 精确分区 Z 向射线实心区间采样与全区间体积积分一致性核对）
backend/.venv/bin/python tools/measure_sections.py "$HOOK_JSON" --profile orthogonal
```

---

## 4. 前端视觉与交互体验验收清单

参考[叶轮工作台截图](quality-assets/workbench-impeller.png)，在桌面浏览器（`1440 × 900`）与移动模拟器（`390 × 844`、`320 × 680`）上逐项验收。

- [ ] 通过首页的脚本入口编译[叶轮示例](../examples/impeller.py)，确认 STEP 外形尺寸为 96 × 96 × 26 mm。将叶片数量从 10 改为 12 后，外形尺寸应保持不变，体积和估算耗材应增加。两次编译都无需模型密钥。

### 4.1 工业暗色 CAD 视觉基调与零外链资产
- [ ] 全局采用深色工业 CAD 配色体系（深灰蓝背景与卡片分层、高对比度工程橙主按钮、青色/绿色状态徽标），字体采用本地打包的 `Inter`、`Noto Sans SC` 与等宽代码字体 `JetBrains Mono`，断网状态下字体与图标无降级闪烁。
- [ ] Network 面板确认无任何指向 `cdn.tailwindcss.com`、`fonts.googleapis.com`、`cdnjs.cloudflare.com` 等外部域名的请求；HDR 环境贴图由同源 `/studio_small_08_1k.hdr` 加载。
- [ ] 桌面端严格保持“顶栏（品牌+当前零件标题+设计历史+STEP/STL 双导出按钮）+ 左中右三栏固定视口高度独立滚动 + 底栏（引擎在线状态+CadQuery版本+模型名+256×256mm热床+三角面数+耗时）”的紧凑布局，整页无外层多余纵向滚动条。

### 4.2 左栏：自然语言输入、预设与动态工程参数控件
- [ ] 无可用历史时，需求框为空，写法提示和垫圈示例在桌面及手机上完整可见。依次点击四个预设，需求框应获得焦点且只填入对应文本。点击「清空」后重新显示提示。
- [ ] 需求和参考图均为空或正在生成时，「清空」按钮禁用。输入非空需求后，右下角实时显示 `<当前字数> / 2000`。按 `Ctrl/⌘ + Enter` 请求预览，普通 `Enter` 正常换行。
- [ ] 同一浏览器会话刷新后恢复最近一个可用私有版本及其需求。无共享零件时，新浏览器会话仍为空工作台。
- [ ] 生成进行中主按钮切换为带停止图标的「停止当前任务」，输入框锁定防误改；未连接模型时突出橙色「立即配置模型」，内核离线时可点「检查引擎」状态弹窗。
- [ ] 参数区根据参数命名后缀自动匹配单位（`_mm` 显示 `mm`、`_deg` 显示 `°`、`_count` 为整数步进 `1`、公差步进 `0.01`、布尔值渲染为平滑动画拨动开关 `role="switch"`）；参数超过 6 项时自动启用紧凑模式（`.dense`）。
- [ ] 数字输入框支持手动键入精确小数，`Enter` 或失焦提交，`Escape` 撤销当前未提交键入并恢复原值；滑块轨道高亮填充比例与当前数值百分比实时同步。

### 4.3 中栏：WebGL2 正交视口、材质、热力图与三维投影标注
- [ ] 256 × 256 mm 热床具备 50 mm 主刻度、10 mm 次刻度、2 mm 细刻度抗锯齿渐变网格与柔和接触阴影；当相机旋转至热床平面下方仰视时，热床网格自动隐藏不遮挡零件底面，回到上方自动恢复。
- [ ] 四种材质切换（工程橙含 0.2 mm 水平层纹质感、丝绸银、哑光炭黑、半透明树脂）即时生效且当前选中项 `aria-pressed="true"`。
- [ ] 快捷键全部准确响应：`1`（实体）、`2`（三角线框）、`3`（热力图）、`F` 或双击画布（适应视口重置相机）、`G`（热床显隐）、`D`（三维尺寸标注显隐）、点击右上六向 XYZ Gizmo 轴端平滑切换正交标准视图、点击「沉浸模式」展开全宽视口且按 `Esc` 退出。
- [ ] 三维尺寸标尺（X 宽 / Y 深 / Z 高）在相机任意旋转角度下均保持清晰可读，且当标尺文字靠近右侧悬浮工具条时自动水平外移避让，零遮挡重叠。
- [ ] 悬垂热力图下若存在悬垂面，底部图例提供「仰视」一键定位按钮；受力分析面板支持调节载荷 `kg`、固定方向与施力方向，求解期间显示加载态，完成后可折叠/展开静力详情卡片。

### 4.4 右栏与弹窗：流水线可观测性、DFM 报告与代码编辑器
- [ ] 四阶段流水线卡片准确呈现 `running`（脉冲高亮与动态耗时/字符计数）、`done`（绿勾与精确毫秒耗时）、`skipped`（调参/代码模式跳过标记）、`error`（红色摘要）四种状态。
- [ ] DFM 体检摘要卡片清晰展示体积、预估 PLA 克重、预估打印时长、水密流形认证、最小采样壁厚与 >45° 悬垂占比；点击悬垂数值可直接联动中栏切入悬垂热力图；点击「DFM 体检报告」弹窗可查看 STL 与 STEP 双尺寸对照及功能尺寸射线实测明细表。
- [ ] CodeMirror 6 编辑器弹窗支持行号、暗色语法高亮、`Ctrl/⌘ + Enter` 编译、「还原」回退与 `.py` 下载；编译报错时在弹窗内底部固定展示红色等宽 Traceback 面板，便于对照行号直接修改。

### 4.5 窄屏响应式与无障碍体验
- [ ] 在 `< 1024px` 窄屏与手机视口下，底部出现「设计 / 3D 视口 / 编译与体检 / 引擎」四标签切换栏，点击切换即时响应，无内容截断或横向溢出。
- [ ] 所有图标按钮均具备准确的中文 `aria-label` 或 `title`，模态弹窗具备 `role="dialog"`，支持 `Escape` 键关闭弹窗与关闭顶部错误提示横幅。

---

## 5. 性能与并发压测指标

### 5.1 核心性能基线指标表

| 性能测试项 | 测试场景与负载条件 | 目标合格指标（SLA） | 实测参考值（见 `docs/verification.md`） |
| --- | --- | --- | --- |
| **探活接口响应时间** | `GET /api/health`（含真实 Unix Socket `ping` CAD 内核）并发 20 请求 | P50 ≤ **20 ms**，P95 ≤ **50 ms**，错误率 **0%** | 本机回环实测 `< 15 ms` |
| **首屏会话初始化** | `GET /api/bootstrap`（含 SQLite WAL 历史查询与最新零件元数据读取） | P95 ≤ **120 ms** | 实测 `< 35 ms` |
| **免模型滑块调参延迟（常规机械件）** | 双耳机挂钩 / 法兰盘 / 垫块（`< 5,000` 三角面）执行 `POST /api/build (mode="tune")` 端到端 HTTP SSE 全程 | P50 ≤ **600 ms**，P95 ≤ **1,500 ms**，`llm_calls == 0` | 双耳机挂钩 10 参数连续 20 次调参全程 **381.5 ~ 846.5 ms**；垫块复编译 **242 ms**；法兰盘 **577 ms** |
| **免模型调参延迟（高复杂度扭转曲面）** | 18 道棱纹 65° 螺旋笔筒（`9,660` 三角面）执行 `tune` / `code` 全链路含 CGAL 自交与截面射线检测 | P50 ≤ **2,200 ms**，P95 ≤ **4,000 ms** | 螺旋笔筒原稿复编译 **1,219 ms**，Web 端多参数微调 **1.52 ~ 3.94 s** |
| **四面体有限元静力求解耗时** | `POST /api/parts/{id}/stress`（Gmsh 划分 700~6,500 四面体 + scikit-fem 求解 + 表面应力恢复） | P95 ≤ **8,000 ms** | 挂钩（2,102 单元）与笔筒（6,259 单元）数秒内完成，相对残差 `<= 1e-5` |
| **WebGL2 3D 视口轨道旋转与分辨率恢复** | `1440 × 900` 窗口对 `9,660` 面笔筒执行 85 步连续旋转（`orbit.spec.ts`） | 硬件 GPU 下 **≥ 55 FPS**；无 GPU SwiftShader 下自动降 DPR 不崩溃，松手后 **≤ 1.5 s** 100% 恢复原始画布分辨率且静止 500ms 零冗余绘制 | 原分辨率 `770×811`，SwiftShader 拖动中自动降至 `292~522px` 宽，松手后 **432 ~ 1,050 ms** 100% 恢复 `770×811` 并停止重绘 |
| **并发限流与队列背压保护** | 单会话高频压测 `/api/build` 与全局超过 12 个并发 SSE 连接 | 超每分钟 45 次编译准确返回 `429` + `Retry-After`；超 12 并发流返回 `503`；容器无 OOM（`kernel <= 4GiB`, `api <= 1GiB`, `web <= 1GiB`） | 后端 `test_isolation.py` 与限流门卫 100% 稳定拦截，主进程零崩溃 |

### 5.2 自动化回归与性能基准执行命令集

按 [手册开发说明](guide.md#7-开发验证和故障排查) 安装依赖并启动无共享零件的独立工作台。在仓库根目录依次执行以下命令。默认浏览器回归不调用模型，实时推理用例须单独启用。

```bash
# ========== 1. 后端代码规范与真实 CAD 内核/沙盒/门禁集成测试 ==========
cd backend
.venv/bin/ruff check app tests ../tools
.venv/bin/python -m pytest -q

# （可选）连接当前 .env 真实大模型执行端到端生成与四文件导出验收：
# FACTORY_LIVE_PROMPT="做一个外径38mm、内径18mm、厚度5mm的圆环" .venv/bin/python -m pytest -q -m live

# ========== 2. 前端类型检查、Lint、生产构建与 Playwright 全链路 E2E 验收 ==========
cd ../frontend
npm run typecheck
npm run lint
npm run build
# 确保 Docker Compose 服务或本地三终端服务已在 http://127.0.0.1:3210 运行后执行：
npm run test:e2e

# ========== 3. WebGL2 三维视口 85 步轨道旋转性能与自适应分辨率恢复基准测试 ==========
# 用仓库中的垫圈脚本本地编译测试件，无需发布共享模型
export FACTORY_PROFILE_PROGRAM=../examples/washer.py
# 软件渲染基准（CI / 无显卡服务器）：
FACTORY_PROFILE_ORBIT=1 npm run test:e2e -- --grep "orbit performance" --reporter=line
# 硬件显卡工作站实测：
# FACTORY_NATIVE_GL=1 FACTORY_PROFILE_ORBIT=1 npm run test:e2e -- --grep "orbit performance" --headed --reporter=line

# ========== 4. 检查几何内核健康状态 ==========
curl -fsS -i http://127.0.0.1:3210/api/health
```

---

## 6. 三方上线签收单（UAT Sign-Off Sheet）

### 6.1 验收环境与基线信息记录

| 项目字段 | 验收基线记录值（上线前核填） |
| --- | --- |
| **项目名称与版本** | Parametric 3D Factory · v1.0 |
| **代码目录 / Commit 摘要** | `<repo-root>`，使用 `git rev-parse --short HEAD` 记录提交 |
| **几何内核与科学计算栈版本** | Python 3.12 · CadQuery 2.8.0 (OCCT 7.9) · trimesh 5.2 · libigl 2.6.3 (CGAL) · Manifold3D 4.0 · Gmsh 5.0 · scikit-fem 13.0 |
| **前端工作台版本** | Next.js 16.5 · React 19.3 · Three.js 0.188 · CodeMirror 6 |
| **验收模型（`PLANNER_MODEL` / `WORKER_MODEL`）** | `______________________________`（云端 API / 本机 Ollama） |
| **切片交叉验证引擎版本** | PrusaSlicer CLI（`parametric3d-slicer:local`）/ Bambu Studio / CuraEngine |

### 6.2 已知限制与非阻断说明确认
1. **静力分析工程边界**：工作台内置的「受力分析」采用均质各向同性实心 PLA（`E = 3000 MPa`, `ν = 0.35`）一阶四面体小变形线弹性假设，不包含 FDM 层间各向异性粘结强度、内部稀疏填充率、接触摩擦与蠕变，仅用于不同结构方案的相对刚度/应力集中对比，实际承重件须以实物打印载荷测试为准。
2. **打印耗材与时长估算说明**：DFM 面板中的克重与时长基于 `0.2 mm` 层高、两道外墙（`0.84 mm`）、`20%` 填充的一阶壳体几何近似（不含外部支撑结构与预热调平），上机打印前须以目标机型切片软件预览刀路为准。

### 6.3 三方负责人正式签收表

| 签收角色 | 重点验收职责范围 | 验收结论（勾选） | 负责人签名 | 签收日期 |
| --- | --- | --- | --- | --- |
| **产品负责人（PM）** | 需求覆盖度（REQ-01 ~ REQ-18）、预设与交互体验、异常提示友好度、零假数据红线、共享母版与业务闭环体验 | `[ ] 同意上线` / `[ ] 需整改后复验` | | `2026-__-__` |
| **首席架构 / 研发负责人（Tech Lead）** | 三容器网络与 `libseccomp` 沙盒安全隔离、AST 审计、SQLite WAL 原子事务回滚、并发限流与代码质量 | `[ ] 同意上线` / `[ ] 需整改后复验` | | `2026-__-__` |
| **QA 与制造验收负责人（QA Lead）** | 全部 E2E 用例、Pytest 与 Playwright 测试、STL/STEP 双格式真实切片刀路与 `--strict-stl` 复编译一致性 | `[ ] 同意上线` / `[ ] 需整改后复验` | | `2026-__-__` |
