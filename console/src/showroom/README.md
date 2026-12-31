# 绒花墨坊 · 界面样板房（showroom）

> 给开发 / 施工 AI 看的墨坊界面标准。**每个 `.vue` 顶部的固定字段文件头是唯一真源**；
> 这里只指路、列地址与运行前提，不重复抄规矩。
> 样板房只在开发模式可见；打包版没有入口、没有一个字节的样板房代码。

## 地址 ↔ 文件

| 地址（dev） | 源文件 | 说明 |
|---|---|---|
| `#/showroom` | `blocks/CatalogBlock.vue` | 默认块 = 控件目录（与 `/catalog` 同一块） |
| `#/showroom/catalog` | `blocks/CatalogBlock.vue` | 控件目录：主题与 18 个常用令牌、字号、间距圆角、状态色、Button / Input / Tabs / 表格 / 表单 / 弹窗 / 空态 / 加载 / 滚动条 / 错误；每节写“该用 / 不该用” |
| `#/showroom/editor` | `blocks/EditorBlock.vue` | 编辑台：左章列表工具轨 / 中间正文纸墨轨 / 右侧检查器工具轨（参照 ChapterDesk + ChapterEditor） |
| `#/showroom/review` | `blocks/ReviewBlock.vue` | 审稿台：左操作区工具轨 / 右引文纸墨轨（参照 ReviewConsole） |
| `#/showroom/ledger` | `blocks/LedgerBlock.vue` | 台账：汇总 + 筛选 / 搜索 + 素材台账表 + 选中行详情 + 空态（参照素材 / 设定页与 ReviewLedgerPanel） |
| `#/showroom/run` | `blocks/RunBlock.vue` | 运行台：当前状态卡 + 八阶段列表 + 写作讨论（参照流水线页与 DiscussBookPanel） |
| `#/showroom/settings` | `blocks/SettingsBlock.vue` | 设置表单：左分组导航 + 预算与止烧 / 素材与归并 / 文风 / 导出 / 引擎与模型（参照设置页 / 文风 / 写作预设） |

承载壳：`ShowroomShell.vue`（一屏只挂一块；顶部只放品牌、六块页签（UiTabs 工具轨）、10 套主题下拉、上一块 / 下一块）。
入口：`console/src/main.js` 在 `import.meta.env.DEV` 为真且 hash 命中 `#/showroom` 时动态挂载
`showroom/mountShowroom.js`；生产构建里该分支被删掉，不生成样板房分包，也没有路由字符串。
主题：`themes.js` 只登记墨坊已有的 10 套主题（与 `App.vue` 的 `THEMES` / `DARK_THEMES` 逐项一致），
用自己的 localStorage 键 `mofang_showroom_theme`，不碰正式界面的 `mofang_theme`。

## 怎么开

1. 在 `console/` 下跑 `npm run dev:serve`（vite，5180 端口）或 `npm run dev`。
2. 打开 `http://localhost:5180/#/showroom`（也可直接开上面六块地址之一）。
3. 顶部“主题”下拉切 10 套主题；上一块 / 下一块按 `catalog → editor → review → ledger → run → settings` 走。
4. 控件目录里也能直接点 10 个主题按钮切主题（与下拉同一状态）。
5. 端口：5180 只是默认；被别的 dev 服务占用时**直接换一个空闲端口**（不要杀别人的进程），例如在 `console/` 下
   `node node_modules/vite/bin/vite.js --config vite.config.js --port 5181 --strictPort`，再打开
   `http://localhost:5181/#/showroom`。`tests/e2e/e2e_showroom.py` 默认自起随机空闲端口，不依赖 5180。

## 怎么照抄

1. 按页类选一块：控件标准查 `CatalogBlock.vue`；逐字编辑 / 审阅台编辑态抄 `EditorBlock.vue`；
   意见流转抄 `ReviewBlock.vue`；清单 / 台账抄 `LedgerBlock.vue`；流水线 / 讨论抄 `RunBlock.vue`；
   设置表单抄 `SettingsBlock.vue`。
   滚动条：长内容统一加 `.scroll-slim`（`style.css` 定义；样例在 `CatalogBlock.vue`“滚动条”节），
   不每处再写 `::-webkit-scrollbar`；也不要同时写 `scrollbar-width`（Chromium 会忽略滑块样式）。
2. **先读该 `.vue` 顶部文件头**（用途 / 何时照抄 / 必用 / 尺寸与间距 / 能放 / 不能放 / 禁改 / 可换 / 参照真页），
   再读 template 与样式；只换“可换”里列出的示例文案 / 数据，不碰“禁改”。
3. 用 `console/src/components/ui/` 的 `Ui*` 新变体重搭（见下表）；颜色只走 `style.css` 的 `theme-*` 变量；
   不 import `App.vue`、`apiBase.js` 或任何业务组件，不接接口、不写项目。
4. **运行前提（文件头已写，不是新规矩）**：
   - `console/src/style.css` 必须整份加载（它带 `@tailwind` 指令、10 套 `:root.theme-*` 变量与纸墨令牌）；
     独立跑时需要同一份 Vite + Tailwind（preflight 关）配置
     （`console/vite.config.js` / `tailwind.config.js` / `postcss.config.js`）。
   - `console/src/showroom/showroom.css` 也要带上（样板房专用、开发模式专用）：它负责不继承旧侧栏
     216px 左内边距（壳与单块都认：`html:has([data-showroom-shell], [data-showroom-block])`），
     以及块内重置（`p/h/ul` 零边距、`button/select/textarea/input` 继承字体与字号、
     `button/select` 零 padding 与字色继承），并补回 Tailwind preflight 被关掉后的
     **border 底座**（`border-width:0; border-style:solid; border-color:var(--border)`）——
     少这一条，块里所有只写 `border` / `border-b` 的边框都不画（盲抄试跑实测）。
     `showroom.css` 必须排在 `style.css` 之后加载；块根元素必须保留 `data-showroom-block="<id>"`，
     否则这些重置不生效，会出现非 4 倍间距、216px 偏移、边框不画与深色主题下按钮字色不跟主题。
   - `Ui*` 基座组件都 import `console/src/lib/cn.js`（依赖 `clsx` + `tailwind-merge`，版本见
     `console/package.json`）；独立项目要一并带上 `src/lib/cn.js`，否则解析直接失败。
   - 独立项目若原样复用仓库的 `tailwind.config.js` / `postcss.config.js`（它们是 CommonJS
     `module.exports`），临时 `package.json` **不要写 `"type": "module"`**，否则 Vite 报
     `module is not defined in ES module scope`；要么保持 CJS，要么把配置改成 ESM / 改名 `.cjs`。
   - `console/src/style.css` 的 `.brand-mark` 引用 `./assets/logo-light.svg` / `logo-dark.svg`：
     独立工程不用 `.brand-mark` 就不必带 `console/src/assets/`；要用就把 `console/src/assets/` 一并复制
     （缺了只是控制台 404，不影响块渲染）。复用仓库 `node_modules` 时把 Vite 的 `cacheDir` 指到临时目录
     （或复制依赖），否则预构建缓存会写回 `console/node_modules/.vite/`。
   - 主题类挂在 `<html>`：`theme-<id>`，暗色再加 `is-dark`（`themes.js` 的 `setShowroomTheme` 已处理；
     自己搭时至少要给 `<html>` 挂上）。纸墨轨的 6 个令牌每套主题都有；系统宋体栈不打包字体。
   - 字号四档：18（标题）/ 15（纸墨正文、卡片标题）/ 13（工具界面）/ 12（辅助）；
     正文不得低于 13；间距只用 4 的倍数（样板常用 4 / 8 / 12 / 16 / 20 / 24 / 32）；可点区 ≥ 28×28。
5. 出同视口（1280×800、DPR 1）截图，按验收线自查；改 Ui* 只加新变体 / 补新成员，默认变体与旧页零改动。

### 独立入口最小示例（只抄一块、不挂 ShowroomShell）

```js
import { createApp } from "vue";
import "./style.css";        // 必须整份，含 @tailwind 指令与 10 套主题变量
import "./showroom/showroom.css"; // 必须整份，且排在 style.css 之后（border 底座 / 重置 / 216px）
import EditorBlock from "./showroom/blocks/EditorBlock.vue";
import { isKnownTheme, setShowroomTheme } from "./showroom/themes.js";

const q = new URLSearchParams(location.search).get("theme");
setShowroomTheme(q && isKnownTheme(q) ? q : "purple");
createApp(EditorBlock).mount("#app");
```

独立试跑还需要一个含 `<div id="app"></div>` 与模块入口的 `index.html`（Vite 的宿主页；本次盲抄
临时工程就是只写了这一个空壳）。上面的相对路径按“把仓库的 `src/showroom/`、`src/components/ui/`、
`src/lib/`、`style.css` 原样放进独立工程 `src/` 下”来写；目录层级保持一样，块的相对 import 就不用改。

`mountShowroom.js` 里也是同样顺序（先 `style.css`，后 `showroom.css`），只是多挂了 `ShowroomShell`。

## 基座新增（默认变体一个类都没改）

| 组件 | 新入口 | 说明 |
|---|---|---|
| `UiButton.vue` | `track="tool" \| "paper"` | 工具轨 32px / 纸墨轨 36px 宋体 15；语义 `variant` 不变，`mini` / `primary` / `danger` 等 e2e 钩子保留 |
| `UiCard.vue` | `variant="tool" \| "paper"` | 工具面板（扁平 1px 边、16 内边距）/ 纸墨稿纸（`--paper*`、宋体、24 内边距） |
| `UiInput.vue` | `variant="tool" \| "paper"` | 工具 32px / 纸墨 15px · 1.75 正文框；显式 v-model 不变 |
| `UiBadge.vue` | `track="tool" \| "paper"` | 4px 网格徽标（8/4、8px 圆角）/ 纸墨洗底 |
| `UiTable.vue` | `variant="tool"` | 4px 网格单元格（8/4）、表头 `--field-head`、行悬停 `--field-hover`、空行同样 4px 网格 |
| `UiField.vue` | `track="tool" \| "paper"` | 8 / 12px 间距、错误用 `--ink-bad`（默认仍用旧样式） |
| `UiEmptyState.vue` | `track="tool" \| "paper"` | 工具 / 纸墨空态（图标 15px，不再出 22px 第 5 档字号）；根带 `data-empty-state` |
| `UiDialog.vue` | `variant="tool" \| "paper"` | 工具 / 纸墨弹窗（关闭键 28×28、焦点可见）；遮罩统一走 `--scrim`（与旧 `black/35` 同值） |
| `UiTabs.vue` | 新成员，`track="tool" \| "paper"` | 水平页签条：工具 32px / 纸墨 40px；2px 内阴影选中态；`items` + `v-model` |

主题 token 新增（只增不改）：每套主题补 `--paper` / `--paper-ink` / `--paper-muted` /
`--paper-rule` / `--paper-wash` / `--paper-seal`（纸墨暖底每套一档派生值）与 `--ink-soft`
（工具轨次级文字，十套主题实测在卡片 / 底色 / 控件底 / 选中态上都 ≥ 4.5:1）；
`:root` 补 `--font-serif` 与 `--scrim`。
主题数量仍为 10，既有配色一个没动。

## 验收产物（本地 `docs/`，按仓规不进 Git）

- `docs/showroom/screenshots/`：1280×800、DPR 1 真截图。
  - 默认亮紫 + 暗夜紫：六块各一张 = 12 张；另补 2 张控件目录弹窗打开态（工具 / 纸墨）= 14 张。
  - 10 套主题各出编辑台 + 控件目录：20 张（与上合并去重后新增 16 张）→ 共 30 张；
    另附 2 张 `catalog-full-*`（1280 宽 × 1200 高，用来看长页下半部分；不进 1280×800 最小集）与
    1 张 `catalog-dialog-paper-purple.png`（纸墨弹窗打开态）。
  - `states/`：10 套主题 ×（控件目录“更多”ghost 按钮的悬停 / 按下）= 20 张。
- `docs/showroom/验收记录-20261227.md`：看过哪些图、机器扫结果、回归结果、未验项如实登记。
  - `tests/e2e/e2e_showroom.py`：10 套主题 × 6 块 + 两个弹窗打开态（字号 / 间距 / 对比度 / 可点区 / 空态），
    10 套主题 × 6 块的焦点 Tab 走查 + 两个弹窗打开态的焦点走查（焦点进弹窗并在弹窗内循环），
    每主题悬停 / 按下 / 过渡 / 加载动画（含 `prefers-reduced-motion`），全轮 console error 为 0。
- `docs/showroom/TRIAL_20261227.md` + `docs/showroom/trials/`：干净子会话盲抄的记录与 1280×800 截图：
  第 1/2 轮“编辑台”深浅两张；第 3 轮六块 × 10 套主题 60 张（`trials/blocks-20261227/`，报告 `blind-copy-blocks-REPORT.md`）。

样板房不是产品功能：不接真实数据 / 接口、不保存项目；不挂进旧 `App.vue` 的菜单或设置；生产构建不得包含它。
