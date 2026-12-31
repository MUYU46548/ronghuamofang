# 第三方组件与许可（THIRD-PARTY NOTICES）

绒花墨坊（Ronghua Mofang / NovelForge）本体以 **MIT** 许可发布（见 `LICENSE`）。
程序在运行期使用/分发下列第三方组件，各自保留其原始许可与版权声明。版本以
`requirements.txt`（Python 运行依赖）与 `console/package.json`（桌面控制台依赖）为准；
下表写的是当前锁定的主要版本。

## 运行期依赖（Python）

| 组件 | 版本 | 许可 | 用途 | 项目主页 |
|------|------|------|------|----------|
| python-docx | 1.2.0 | MIT | 生成 Word 成品（阶段 7） | https://github.com/python-openxml/python-docx |
| lxml | 6.1.2 | BSD-3-Clause | python-docx 的底层 XML 引擎 | https://lxml.de/ |
| PyYAML | 6.0.2 | MIT | 读取 `config/*.yaml` | https://pyyaml.org/ |
| typing_extensions | 4.16.0 | PSF-2.0 | python-docx 运行期依赖 | https://github.com/python/typing_extensions |
| pdfminer.six | 20260107 | **MIT** | 读 `.pdf` 参考稿正文（文风拆解用） | https://github.com/pdfminer/pdfminer.six |
| charset-normalizer | 3.5.3 | MIT | pdfminer.six 的依赖 | https://github.com/jawah/charset_normalizer |

完整锁定版本见 `requirements.txt`；传递依赖的实际版本以安装元数据为准。

> **关于 .pdf 支持（2026-11-29 换库）**：此前用的是 PyMuPDF，它是 **AGPL-3.0**
> （或买 Artifex 商业许可）。AGPL 的硬条款是“分发即传染”—— 只要把安装包交给
> 第二个人，整个程序就得按 AGPL 开源。现在换成 **pdfminer.six（MIT）**，
> 打包可以安全地带它分发给任何人。
>
> 换库依据（实测，不是估算）：同一批真实书稿上，pdfminer.six 与 PyMuPDF 抽出的
> **汉字数完全一致**（29661/29661、166/166），汉字序列相似度 0.9995，
> 差异只是章标题在目录与正文两处的排序。我们只需要“抽正文”这一个能力，
> pdfminer.six 正好覆盖，且是纯 Python、无二进制。
>
> 代码里仍保留一条 PyMuPDF 回落分支，只为兼容**装过它的老机器**；
> 新安装包不再包含 PyMuPDF。

## 桌面控制台（Node / Electron）

### 运行与打包

| 组件 | 版本 | 许可 | 用途 |
|------|------|------|------|
| Electron | 28.3.3 | MIT | 桌面外壳（Chromium + Node） |
| Vue | 3.5.40 | MIT | 控制台前端框架 |
| Vite | 5.4.21 | MIT | 前端构建 |
| electron-builder | 26.x | MIT | 打包（NSIS / portable） |
| electron-updater | 6.x | MIT | 自动更新 |
| d3-force / d3-drag / d3-scale / d3-selection / d3-zoom | 3.x / 4.x | ISC | 关系图力导向布局 |
| clsx | 2.x | MIT | 条件类名拼接（界面基座组件） |
| tailwind-merge | 2.x | MIT | 合并 Tailwind 类名（界面基座组件） |
| Tailwind CSS | 3.x | MIT | 控制台样式基座 |

### 构建与开发工具（不随安装包分发）

| 组件 | 版本 | 许可 | 用途 |
|------|------|------|------|
| @vitejs/plugin-vue | 5.2.1 | MIT | Vue 单文件组件编译 |
| postcss | 8.4.49 | MIT | CSS 处理 |
| autoprefixer | 10.4.20 | MIT | 浏览器前缀 |
| concurrently | 10.0.5 | MIT | 并行开发脚本 |
| cross-env | 10.1.0 | MIT | 跨平台环境变量 |
| wait-on | 9.1.0 | MIT | 等待端口就绪 |
| ico | 0.3.3 | MIT | 图标相关脚本（包内 MIT-LICENSE） |
| jimp | 1.6.1 | MIT | 图标图像处理 |
| png-to-ico | 3.0.2 | MIT | PNG 转 ICO |

完整锁定版本见 `console/package.json`。

## 开发与测试工具（Python，不随安装包分发）

| 组件 | 版本 | 许可 | 用途 |
|------|------|------|------|
| pyflakes | 3.4.0 | MIT | 静态检查 |
| Playwright | 1.63.* | Apache-2.0 | 真机视觉验收 |
| MCP Python SDK（`mcp`） | 2.2.0 | MIT | MCP 握手自检 |

## 研究参考（未包含代码，不构成依赖）

- **AI_NovelGenerator**（https://github.com/YILING0013/AI_NovelGenerator ，**AGPL-3.0**）：
  2026-12-13 与 2026-12-22 仅只读核对其公开的数据结构、流程与检查做法，
  用于评估与设计参考。**没有复制、改写搬运其源代码、提示词或素材**，也没有把它列为
  依赖、随安装包分发或据此改变本项目的开源许可（本体仍为 MIT）。
  相关评估与实现记录见本机 `docs/`（不进 Git、不随包分发）；本文件的这段声明随仓库与安装包保留。

## 不使用的内容

- 本项目**不分发**任何模型权重或推理框架，也**不自带任何模型调用**（2026-11-25 起）：
  模型调用全部交给 **DSH（DeepSeek Harness）** 执行层，模型、渠道与凭据都由 DSH
  自己的配置决定，墨坊不保存 Key、界面里也没有填 Key 的入口。
- 运行时工作区（`data/`、`history/`、`output/`、`materials/`）中的内容属于用户本人创作，
  不在开源许可覆盖范围内。

## 免责声明

本软件按“原样”提供，不附带任何明示或暗示的担保。使用本软件生成的文本内容（小说、设定等）
由使用者自行负责；通过 DSH 调用第三方模型产生的费用与合规责任亦由使用者承担。
