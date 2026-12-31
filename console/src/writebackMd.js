/**
 * 成品回写 · 审稿页用的 Markdown 入口（2026-12-27；2026-12-31 收口到 md.js）。
 *
 * 解析器本体已经合并进 `md.js`（一份核心、零依赖、先转义再解析）；
 * 这里只保留“审稿页要不要那些扩展”的开关，避免调用方与测试改 import：
 *  - 双链 `[[目标]]` / `[[目标#标题]]` / `[[目标|别名]]` → 可点按钮（data-wb-link / data-wb-heading）；
 *  - 标题带 `data-wb-h`（`[[#标题]]` 滚动定位用）；
 *  - callout `> [!info] 标题`；
 *  - 开头 `---` 元数据块渲染成键值表（不把整段 YAML 压在正文最上面）。
 */
import { renderMarkdown, inline as coreInline } from "./md.js";

export const WRITEBACK_MD_OPTIONS = {
  headingShift: 0,
  headingAttrs: true,
  wikilinks: true,
  frontmatter: true,
  callouts: true,
  tasks: true,
};

/** 块级渲染 → HTML 字符串。 */
export function renderWritebackMarkdown(src) {
  return renderMarkdown(src, WRITEBACK_MD_OPTIONS);
}

export function inline(text) {
  return coreInline(text, WRITEBACK_MD_OPTIONS);
}

export function diffClasses(line) {
  if (/^\+\+\+|^---/.test(line)) return "wb-diff-meta";
  if (line.startsWith("+")) return "wb-diff-add";
  if (line.startsWith("-")) return "wb-diff-del";
  if (line.startsWith("@@")) return "wb-diff-hunk";
  return "wb-diff-same";
}
