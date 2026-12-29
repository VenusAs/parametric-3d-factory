<div align="center">

<img src="./frontend/src/app/icon.svg" alt="Parametric 3D Factory 标志" width="80" height="80" />

# Parametric 3D Factory · 一句话 3D 打印件工厂

**用文字描述零件，也可以附上参考图。先核对 3D 草图和尺寸，再生成可调参数的模型。**

[![CI](https://github.com/VenusAs/parametric-3d-factory/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/VenusAs/parametric-3d-factory/actions/workflows/ci.yml)
[![CadQuery 2.8](https://img.shields.io/badge/CadQuery-2.8-ef762b)](./backend/requirements.txt)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ed?logo=docker&logoColor=white)](./docker-compose.yml)
[![MIT](https://img.shields.io/badge/License-MIT-27966b)](./LICENSE)

[工作台演示](#demo)　·　[快速开始](#start)　·　[用 AI 建模](#ai)　·　[更多文档](#docs)

</div>

<a id="demo"></a>

## 🧩 工作台演示

> 做一个开式叶轮，外径 96 mm，总高 26 mm，中心通孔直径 12 mm。均布 10 片弧形叶片，叶片厚 2.4 mm，底盘厚 4 mm。

![工作台实机截图。左侧调整叶片数量和厚度，中央预览带尺寸标注的橙色叶轮，右侧显示几何检查结果和 CadQuery 源码](./docs/quality-assets/workbench-impeller.png)

上图由工作台本地编译[叶轮脚本](./examples/impeller.py)得到。试着把左侧的**叶片数量**从 10 改成 12，观察叶片间距和耗材估算的变化。确认尺寸后，导出 **STL** 送去切片，或导出 **STEP** 继续在 CAD 中编辑。

<a id="start"></a>

## 🚀 快速开始

准备好 Docker 和 Compose v2，使用支持 WebGL 2 的浏览器。容器运行环境为 Linux x86-64。

```bash
git clone https://github.com/VenusAs/parametric-3d-factory.git
cd parametric-3d-factory
test -f .env || cp .env.example .env
docker compose up -d --build --wait
```

打开 [本机工作台](http://127.0.0.1:3210/)。首次启动会看到一张空热床。

> [!TIP]
> **没有 API Key 也能复现上图。** 点击「或跳过 AI，直接编写 CadQuery 脚本」，粘贴[叶轮源码](./examples/impeller.py)，再点「编译并应用」。调参、几何检查和导出都在本地完成。

<a id="ai"></a>

## ✨ 用 AI 建模

1. **连接模型。** 点击「立即配置模型」。AiHubMix、OpenRouter 和自定义网关可用一把支持两个模型的密钥，官方直连需分别填写 OpenAI 和 Anthropic 的密钥。
2. **描述零件。** 在左上角写明用途、关键尺寸和开孔方向。可附最多 3 张参考图，建议给出至少一个实测尺寸作为比例依据。
3. **核对再生成。** 点击「预览形状与尺寸」，旋转草图检查方向和孔位。修改尺寸后点「更新草图」，满意后点「确认并生成」。
4. **打印前检查。** 在热力图里查看薄壁和悬垂。受力分析可按所选材料填入参考许用应力，支持手动调整。试算结果不能作为额定承重。

默认由 GPT-6.3 Astra 规划尺寸与公差，Claude Opus 5.6 编写和修复 CadQuery 脚本。AI 预览会将需求和所选图片发送给配置的服务商，预览、生成和修复可能按量计费。详见[模型接入说明](./docs/guide.md#2-双模型接入与模型分工)。

<a id="docs"></a>

## 📚 更多文档

[上手实测](./docs/07_上手实测.md) · [使用与开发手册](./docs/guide.md) · [部署与运维](./docs/05_部署与运维手册_Ops.md) · [测试与验收](./docs/04_测试与项目验收文档_UAT.md)

[MIT 许可证](./LICENSE) · [第三方资源声明](./THIRD_PARTY_NOTICES.md)
