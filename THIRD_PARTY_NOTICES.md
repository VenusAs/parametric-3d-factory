# 第三方组件与资源声明

Parametric 3D Factory 的原创源码和文档采用 [MIT 许可证](LICENSE)，版权归 VenusAs 所有。第三方软件、字体和环境贴图各自适用原作者的许可条款。项目的 MIT 授权不改变这些条款。

## 随仓库提供的资源

三维视口的环境贴图 [`studio_small_08_1k.hdr`](frontend/public/studio_small_08_1k.hdr) 来自 Sergej Majboroda 的 [Studio Small 08](https://polyhaven.com/a/studio_small_08)。Poly Haven 以 [CC0 1.0](https://polyhaven.com/license) 发布该资源。

## 前端构建产物

前端通过 [Fontsource](https://fontsource.org/) 安装 Inter、JetBrains Mono 和 Noto Sans SC 可变字体。Next.js 构建时将字体打包，浏览器从工作台所在站点加载。三套字体采用 [SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/)。[字体版权声明与许可全文](frontend/public/font-licenses.txt) 随 Web 镜像提供，可从工作台的 `/font-licenses.txt` 读取。

前端还使用 Next.js、React、Three.js、CodeMirror 等软件。完整的依赖版本和包许可标识见 [npm 锁文件](frontend/package-lock.json)。分发 Web 产物时请保留适用的上游版权及许可声明。

## 容器安装的运行时依赖

[后端 Dockerfile](backend/Dockerfile) 在构建时分别安装 [API 依赖](backend/api.txt) 和 [几何内核依赖](backend/kernel.txt)，后者包含 [CAD 与数值计算依赖](backend/requirements.txt)。仓库不包含这些依赖的预构建镜像或 Python 二进制包。下表列出主要组件，具体许可和例外请以所用版本随附的文件为准。

| 组件 | 用途 | 上游许可 |
| --- | --- | --- |
| [CadQuery](https://github.com/CadQuery/cadquery#license) | 参数化建模 | Apache-2.0 |
| [Open CASCADE Technology (OCCT)](https://github.com/Open-Cascade-SAS/OCCT/tree/V7_9_3) | 通过 OCP 使用 OCCT 的实体建模及 STEP 读写功能 | LGPL-2.1，附 [Open CASCADE 例外](https://github.com/Open-Cascade-SAS/OCCT/blob/V7_9_3/OCCT_LGPL_EXCEPTION.txt) |
| [Gmsh](https://gmsh.info/#Licensing) | 有限元网格划分 | 核心源码为 GPL-2.0-or-later，附上游例外。所用官方二进制包另见下文。 |
| [libigl](https://github.com/libigl/libigl) 及其 [Python 绑定](https://github.com/libigl/libigl-python-bindings) | 网格自交检查 | 核心为 MPL-2.0。本项目使用 `igl.copyleft.cgal`，需一并核对包内的 GPL 条款及 CGAL 许可。 |
| [CGAL](https://www.cgal.org/license.html) | 为 libigl 提供计算几何算法 | 依所用模块适用 GPL-3.0-or-later 或 LGPL-3.0-or-later，另有商业许可。 |
| [trimesh](https://github.com/mikedh/trimesh/blob/main/LICENSE.md) | STL 解析与网格检查 | MIT |
| [Manifold / manifold3d](https://github.com/elalish/manifold) | 实体布尔运算和流形检查 | Apache-2.0 |
| [scikit-fem](https://github.com/kinnala/scikit-fem) | 有限元静力求解 | BSD-3-Clause |

**Gmsh 二进制包的许可范围。** 本项目锁定的 [gmsh 5.0.0 Python 包](https://pypi.org/project/gmsh/5.0.0/) 标注为 AGPL-3.0-or-later。[Gmsh 手册](https://gmsh.info/doc/texinfo/gmsh.html#Copyright-and-credits) 说明，官方二进制构建包含采用 AGPL 的可选组件，整体适用 AGPL-3.0-or-later。可在安装目录的 `share/doc/gmsh/LICENSE.txt` 和 `share/doc/gmsh/licenses/` 核对核心许可、例外及组件清单。

如需重新分发镜像、修改依赖或将服务提供给其他用户，请按实际构建版本逐项核对版权声明、许可证副本、对应源代码和网络服务等相关要求。此清单只用于定位上游许可，不替代各组件的完整条款。
