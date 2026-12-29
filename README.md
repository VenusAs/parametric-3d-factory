<div align="center">

<img src="./frontend/src/app/icon.svg" width="84" height="84" alt="Parametric 3D Factory 标志" />

# Parametric 3D Factory · 一句话 3D 打印件工厂

**写下需求，可附参考图。核对草图、调整尺寸，再导出 STL、STEP 和 CadQuery 源码。**

<p>
  <a href="https://github.com/VenusAs/parametric-3d-factory/actions/workflows/ci.yml"><img src="https://github.com/VenusAs/parametric-3d-factory/actions/workflows/ci.yml/badge.svg?branch=main" height="22" alt="持续集成" /></a>
  <a href="./backend/requirements.in"><img src="./media/badges/cadquery.svg" alt="CadQuery 2.8.0" /></a>
  <a href="./frontend/package.json"><img src="./media/badges/next.svg" alt="Next.js 16.5.3" /></a>
  <a href="./examples"><img src="./media/badges/samples.svg" alt="5 个可离线运行的示例" /></a>
  <a href="./LICENSE"><img src="./media/badges/license.svg" alt="MIT 许可证" /></a>
</p>

[实机演示](#demo) · [零件示例](#parts) · [快速开始](#start) · [AI 生成实录](#ai) · [打印前检查](#checks) · [工作原理](#flow) · [部署与测试](#deploy) · [文档](#docs)

</div>

---

<a id="demo"></a>

## 🎬 实机演示

**给叶轮多加两片叶片，外径会跟着变吗？要多用多少耗材？**

![在工作台旋转叶轮，把叶片数量从 10 改为 12，核对尺寸和耗材，再下载 STL 和 STEP](./media/demo.gif)

录屏用的是[开式叶轮脚本](./examples/impeller.py)。把**叶片数量**从 10 调到 12，叶片间距变小了。两次导出的 STEP 回读尺寸都是 **96 × 96 × 26 mm**，预估耗材相差 **3.1 g**。

| 模型文件 | STEP 实体体积 | 预估 PLA 用量 |
| --- | ---: | ---: |
| [10 片叶轮 STL](./media/models/impeller-10.stl) | 55.72 cm³ | 39.7 g |
| [12 片叶轮 STL](./media/models/impeller-12.stl) | 58.98 cm³ | 42.8 g |

[查看高清工作台截图](./docs/quality-assets/workbench-impeller.png) · [下载全部 10 组样件与复验记录](./media/parts.zip?raw=true)

> [!TIP]
> **没有 API Key 也能复现。** [启动工作台](#start)，点空热床上的「或跳过 AI，直接编写 CadQuery 脚本」，粘贴[叶轮源码](./examples/impeller.py)，点「编译并应用」。把「叶片数量」改成 `12`，按回车。想看清叶片间距，可以点视口右上角的 **Z** 轴。

<a id="parts"></a>

## 🧩 再试四个零件

下面是同一套工作台在 **390 × 844** 手机视口中的实机画面。第一张打开了壁厚分析。点图看大图，点表中零件名拿源码。

<p align="center">
  <a href="./media/mobile-washer.webp"><img src="./media/mobile-washer.webp" width="23%" alt="平垫圈的壁厚分析，中心留有贯穿孔" /></a>
  <a href="./media/mobile-flange.webp"><img src="./media/mobile-flange.webp" width="23%" alt="带六个均布安装孔的银色法兰盘" /></a>
  <a href="./media/mobile-holder.webp"><img src="./media/mobile-holder.webp" width="23%" alt="带十八道螺旋棱纹的开口笔筒" /></a>
  <a href="./media/mobile-hook.webp"><img src="./media/mobile-hook.webp" width="23%" alt="桌边双挂钩的夹爪、走线槽和两条挂臂" /></a>
</p>

| CadQuery 源码 | 只改一个参数 | 观察结果 |
| --- | --- | --- |
| [平垫圈](./examples/washer.py) | 外径 32 → 40 mm | 外圈变宽，中心孔仍是 14 mm，厚度仍是 4 mm。 |
| [法兰盘](./examples/flange.py) | 安装孔从 6 个改成 8 个 | 分度圆直径仍是 68 mm，相邻孔的夹角从 60° 变为 45°。 |
| [螺旋笔筒](./examples/spiral_holder.py) | 扭转角度 65° → 35° | 侧面看，18 道棱纹变得更直。筒高仍是 96 mm。 |
| [桌边双挂钩](./examples/desk_hook.py) | 关闭「走线槽」 | 上夹爪的缺口消失，实体增加 150 mm³，夹口仍是 25.3 mm。 |

<details>
<summary><strong>为什么法兰盘多开两个孔，工作台反而预估会多用一点料？</strong></summary>

把「bolt hole count」从 6 改为 8。新增的两个通孔直径 6 mm、深 10 mm，挖掉了约 **0.5655 cm³**，同时也多出了两圈需要打印的孔壁。

工作台把外壳和内部填充分开估算。按默认 20% 填充计算，这个例子里新增孔壁抵消了挖走的填充，估算克重从 **23.67 g** 微升到 **23.75 g**。换喷嘴、墙数或切片策略，结果都可能变化。可以拿[两版样件](./media/parts.zip?raw=true)在自己的切片器里对照。[查看估算方法](./docs/guide.md#dfm-与耗材)

</details>

<a id="start"></a>

## 🚀 快速开始

准备 Docker、Compose v2 和支持 WebGL 2 的浏览器。容器使用 Linux x86-64，建议为它们预留 4 核 CPU、8 GiB 内存和 12 GiB 磁盘空间。首次构建需要联网下载依赖。

```bash
git clone https://github.com/VenusAs/parametric-3d-factory.git
cd parametric-3d-factory
test -f .env || cp .env.example .env
chmod 600 .env
docker compose up -d --build --wait
```

打开 [本机工作台](http://127.0.0.1:3210/)。第一次会看到一张空热床。想先做出一个零件，选「或跳过 AI，直接编写 CadQuery 脚本」，把下面这段完整粘进去。

```python
import cadquery as cq

PARAMS = {"outer_diameter_mm": 32, "inner_diameter_mm": 14, "thickness_mm": 4}
result = (
    cq.Workplane("XY")
    .circle(PARAMS["outer_diameter_mm"] / 2)
    .circle(PARAMS["inner_diameter_mm"] / 2)
    .extrude(PARAMS["thickness_mm"])
)
```

1. 点**编译并应用**。右侧应显示 **32 × 32 × 4 mm**，工作台中央出现一个带通孔的垫圈。
2. 左侧把**外径**改到 `40`，按回车。等新版本通过校验，确认尺寸变成 **40 × 40 × 4 mm**。
3. 要打印，下载 **STL** 交给切片器。要在 CAD 里继续加工，下载 **STEP**。想保留可调的建模过程，一起保存 **Python 源码**。

<details>
<summary>查看编辑器和自写脚本的约定</summary>

![工作台里的 CadQuery 编辑器，底部橙色按钮用于编译并应用](./media/editor.webp)

第一条赋值写成字面量字典 `PARAMS`，工作台会把数字和布尔值变成控件。长度用 `_mm`，角度用 `_deg`，计数用 `_count`。最终把一个有效实体赋给 `result`。可导入 `cadquery` 和 `math`。更多限制见[脚本约定](./docs/guide.md#cadquery-脚本约定)。

</details>

<a id="ai"></a>

## ✨ 用一句话或参考图建模

> 请做一个外径 32 毫米、内径 14 毫米、厚度 4 毫米的平垫圈。

![从输入一句话到生成平垫圈，切换草图视角、确认生成、旋转成品，最后导出 STEP 和 STL](./media/ai-generation.gif)

点「预览形状与尺寸」，切到俯视图看孔是否居中，再从右视图核对厚度。点「确认并生成」后，AI 编写 CadQuery 脚本，工作台编译并检查实体。STEP 回读尺寸为 **32 × 32 × 4 mm**，STL 在三个不同高度测得的内径都是 **14 mm**。

本次使用本地 Qwen3-4B-Instruct-2507，规划和生成共耗时约 82 秒。动图已剪短等待时间。

[下载这次生成的平垫圈（CadQuery 源码、STEP、STL 和测量结果）](./media/models/ai-washer.zip?raw=true)

### 换成自己的零件

点「立即配置模型」，或打开[模型配置面板](http://127.0.0.1:3210/#model)。**AiHubMix、OpenRouter 和自定义聚合网关**可用一把能访问两个模型的密钥。选**官方直连**时，分别填写 OpenAI 和 Anthropic 的密钥。

<details>
<summary>查看模型分工、配置界面和计费时机</summary>

![模型配置面板，可选 AiHubMix、OpenRouter、官方直连或自定义聚合网关](./media/providers.webp)

默认由 `gpt-6.3-astra` 规划尺寸、公差和草图，`claude-opus-5-6` 编写和修复 CadQuery 脚本。可在「高级模型设置」里调整型号。实际可用的模型取决于服务商和账号权限。

- **直接保存**会加密保存当前会话的配置，不发起推理。「测试连接并保存」会向两个模型各发一次请求。
- **预览形状与尺寸**会把需求和所选图片发给配置的规划服务。确认生成、模型修复和重新规划也可能计费。
- **更新草图**在本地运行。手写脚本和调参默认不调用模型。如果主动开启自动修复，失败时会把源码和错误信息发给模型。

[双模型接入与分工](./docs/guide.md#2-双模型接入与模型分工) · [使用本机 Ollama](./docs/guide.md#本机-ollama)

</details>

手边有实物时，可以像下图这样附上不同视角的参考图。

<p align="center">
  <a href="./media/reference.webp"><img src="./media/reference.webp" width="29%" alt="同一垫圈的斜视、俯视和右侧三张参考图" /></a>
  <a href="./media/review.webp"><img src="./media/review.webp" width="67%" alt="在核对形状与尺寸对话框中把垫圈厚度改为 8 mm，并更新俯视草图" /></a>
</p>

1. **给出比例依据。** 纯文字就能开始。有实物时，可再放入最多 3 张 JPG、PNG 或静态 WebP，标明视角和至少一个实测尺寸。提交前裁掉敏感内容。
2. **换个方向看。** 点「预览形状与尺寸」。俯视能看清孔是否居中，切到右视才能看清厚度。右图用项目的本地校准件演示把厚度从 4 改到 8 mm。点「更新草图」，再看 Z 向尺寸。
3. **确认后再生成。** 方向或孔位有误，点「修改需求」。核对完点「确认并生成」，在编译流水线里看建模和校验结果。草图可能省略圆角等细节，最终形状以成品为准。

<a id="checks"></a>

## 🔍 打印前，同样的红色代表什么？

左图和右图是同一个[桌边双挂钩](./examples/desk_hook.py)。从下往上看，红色标出了悬空的底面。换到静力分析，红色集中在夹爪根部。

<p align="center">
  <a href="./media/hook-overhang.webp"><img src="./media/hook-overhang.webp" width="48%" alt="悬垂分析，桌夹上爪下表面被标成红色" /></a>
  <a href="./media/hook-stress.webp"><img src="./media/hook-stress.webp" width="48%" alt="静力分析，颜色表示给定边界条件下的等效应力分布" /></a>
</p>

- **尺寸对吗？** 打开「DFM 体检报告」，对照 STEP 回读尺寸、实体数和 STL 水密性。还要单独核对孔位和夹口，外廓相同的零件也可能装不上。
- **哪里需要支撑？** 点「热力图 → 悬垂分析」。当前朝向下，超过 45° 的悬垂面积约占 9.4%。在切片器里试试换个摆放方向或开启支撑，再看「壁厚分析」中低于 1.2 mm 的采样区域。
- **哪里值得加强？** 点「受力分析」，选材料、固定面和载荷方向，运行有限元分析。保持载荷和约束一致，调大壁厚后对比峰值应力和位移。

> [!IMPORTANT]
> 受力图用于静载初筛。夹持方式、打印方向、层间结合和填充都会影响实物强度。图中的 1 kg 是输入载荷，不能当作额定承重。样件已做几何与切片验证，尚未实物试打或验证承重。

<a id="flow"></a>

## 📐 工作原理

```mermaid
flowchart TD
    A["文字和可选参考图"] -->|规划模型| B["核对草图 · 本地改尺寸"]
    B -->|确认| C["编程模型生成 CadQuery"]
    C --> D["隔离编译与实体检查"]
    E["粘贴脚本"] --> D
    F["调整已有零件的参数"] --> D
    D -->|允许修复时重试| C
    D -->|有效单实体| G["双格式回读与 DFM 检查"]
    D -->|编译失败| I["保留上一个有效版本"]
    G -->|未通过| I
    G -->|通过| H["保存版本 · 预览与导出"]
```

脚本需要修复时，工作台会把实际异常交给编程模型，最多尝试 3 轮。编译或校验失败时，可以在「日志」里查出错步骤，再从设计历史打开上一个通过的版本。

| 服务 | 职责 | 源码入口 |
| --- | --- | --- |
| `web` | Next.js、React Three Fiber 和 CodeMirror 负责参数面板、三维视口和脚本编辑。 | [界面组件](./frontend/src/components) · [工作台状态](./frontend/src/lib/useFactory.ts) |
| `api` | FastAPI 通过 SSE 推送进度，管理模型调用、会话和 SQLite 版本索引。 | [路由](./backend/app/main.py) · [编译流程](./backend/app/pipeline.py) · [版本存储](./backend/app/store.py) |
| `kernel` | 无网络的几何服务使用 CadQuery 和 OCCT 构建实体，检查网格，执行可选静力计算。 | [隔离执行](./backend/app/sandbox.py) · [几何检查](./backend/app/geometry.py) · [静力求解](./backend/app/stress.py) |

<details>
<summary>从脚本或其他客户端调用工作台</summary>

客户端要保留同一会话的 Cookie。规划和编译接口以事件流返回进度。AI 生成需要提交已核对方案的确认信息。

| 接口 | 用途 |
| --- | --- |
| `GET /api/bootstrap` | 初始化会话，读取引擎状态和最近的零件。 |
| `POST /api/plan` | 从文字和可选图片生成待核对草图。 |
| `POST /api/plans/{id}/preview` | 提交修改后的参数，在本地重新计算草图。 |
| `POST /api/build` | 确认生成、手动编译或基于已有版本调参。 |
| `GET /api/parts/{id}/file/{kind}` | 下载 `stl`、`step`、`py` 或 `json`。 |

[完整接口与会话约定](./docs/guide.md#6-api命令行和版本管理) · [命令行生成工具](./tools/generate.py)

</details>

<a id="deploy"></a>

## 🐳 部署与测试

默认只在本机 `127.0.0.1:3210` 提供网页服务。若端口已占用，改 `.env` 中的 `WEB_PORT`，重新运行启动命令，并把下面的地址换成新端口。

```bash
docker compose ps
curl -fsS http://127.0.0.1:3210/api/health
python3 tools/verify_models.py --origin http://127.0.0.1:3210 --local --out .work/verified
```

健康检查返回 `"ready": true` 即可使用几何内核。上面的离线测试会编译垫圈、拦截错误脚本、检查历史并下载 STL 和 STEP。排错用 `docker compose logs --tail 100 web api kernel`。停机用 `docker compose down`，保留数据卷。

### 联合验收

[样件包](./media/parts.zip?raw=true)含 5 种零件的原始版和调参版，共 **10 份 STEP、10 份 STL**，附源码、参数、独立回读与切片记录。全部由本地编译生成。PrusaSlicer 2.5.0 分别读取两种格式，以 0.2 mm 层高、20% 填充切片，桌边挂钩开启自动支撑。

<details>
<summary>复跑叶轮的浏览器测试，或检查下载的样件</summary>

在已启动的默认工作台上，使用 Node.js 22 或 24，在项目根目录执行。

```bash
(
  cd frontend
  npm ci
  npx playwright install chromium
  npm run test:e2e -- tests/factory.spec.ts --grep 'README impeller'
)
```

单独复核 10 片叶轮的两种文件格式，只需 Docker 和 Python 3。

```bash
python3 -m zipfile -e media/parts.zip .work/samples
docker build -f ops/Slicer.Dockerfile -t parametric3d-slicer:local ops
python3 tools/verify_slice.py .work/samples/01-impeller/original.json
```

[完整联合验收](./docs/guide.md#联合验收)涵盖后端、浏览器、几何回读和可选的真实模型联测。启用 `--live` 会向配置的模型服务发送请求，可能产生费用。

</details>

<a id="docs"></a>

## 📚 文档

| 你想做什么 | 从这里开始 |
| --- | --- |
| 做出第一个零件，学会调参和回退 | [上手实测](./docs/07_上手实测.md) · [使用与开发手册](./docs/guide.md) |
| 了解产品范围和模型分工 | [产品需求 PRD](./docs/01_产品需求文档_PRD.md) · [提示词与评测规范](./docs/03_AI提示词与评测规范_PromptSpec.md) |
| 看懂架构，部署和维护服务 | [技术架构 TDD](./docs/02_技术架构与开发文档_TDD.md) · [部署与运维](./docs/05_部署与运维手册_Ops.md) |
| 核对验收标准和历史结果 | [测试与项目验收](./docs/04_测试与项目验收文档_UAT.md) · [质量升级报告](./docs/06_项目全面质量升级报告.md) |

[MIT 许可证](./LICENSE) · [第三方资源声明](./THIRD_PARTY_NOTICES.md) · [回到实机演示](#demo)
