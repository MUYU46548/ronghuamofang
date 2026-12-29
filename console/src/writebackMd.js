/**
 * 成品回写 · 审稿页用的极简 Markdown 渲染（2026-12-27，零依赖）。
 *
 * 与 md.js 的区别（不复用它，避免动到手册/帮助页）：
 *  - 双链 `[[目标]]` / `[[目标#标题]]` / `[[目标|别名]]` 渲染成可点按钮（data-wb-link / data-wb-heading），
 *    由页面事件委托调库内只读参考（不跳 Obsidian、不执行脚本）；
 *  - 标题带 `data-wb-h` 供 `[[#标题]]` 滚动定位；
 *  - callout `> [!info] 标题` 渲染成带标题的引用块；
 *  - 所有文字先转义再解析，只认白名单语法。
 */

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

const WIKI_RE = /\[\[([^\]|#]*)(?:#([^\]|]*))?(?:\|([^\]]*))?\]\]/g;

export function inline(text) {
  let s = esc(text);
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => {
    codes.push(c);
    return "\u0000C" + (codes.length - 1) + "\u0000";
  });
  // 双链：转义后的文本里方括号仍是原样
  s = s.replace(WIKI_RE, (_, target, head, alias) => {
    const t = String(target || "").trim();
    const h = String(head || "").trim();
    const label = String(alias || "").trim() || (t && h ? t + " § " + h : (t || h || "（空链接）"));
    return '<button type="button" class="wb-wikilink" data-wb-link="' + esc(t)
      + '" data-wb-heading="' + esc(h) + '">' + esc(label) + "</button>";
  });
  s = s.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g,
    (_, t, u) => '<a href="' + u + '" target="_blank" rel="noreferrer">' + t + "</a>");
  s = s.replace(/\u0000C(\d+)\u0000/g, (_, i) => "<code>" + esc(codes[Number(i)]) + "</code>");
  return s;
}

function listDepth(ln) {
  const m = /^([ \t]*)/.exec(ln);
  const ws = m ? m[1] : "";
  let n = 0;
  for (const ch of ws) n += ch === "\t" ? 4 : 1;
  return Math.min(3, Math.floor(n / 2));
}

/** 块级渲染 → HTML 字符串。 */
export function renderWritebackMarkdown(src) {
  let text = String(src || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const out = [];
  let lines = text.split("\n");
  let i = 0;

  // frontmatter 整块当只读原文摆出来（审稿时要看得见元数据）
  if (lines[0] === "---") {
    let end = -1;
    for (let k = 1; k < lines.length; k += 1) {
      if (lines[k] === "---") { end = k; break; }
    }
    if (end > 0) {
      out.push('<pre class="wb-fm">' + esc(lines.slice(0, end + 1).join("\n")) + "</pre>");
      lines = lines.slice(end + 1);
      i = 0;
    }
  }

  const flushPara = (buf) => {
    if (!buf.length) return;
    out.push("<p>" + inline(buf.join(" ")) + "</p>");
    buf.length = 0;
  };
  const para = [];

  while (i < lines.length) {
    const ln = lines[i];

    if (/^```/.test(ln)) {
      flushPara(para);
      const lang = ln.replace(/^```/, "").trim();
      const body = [];
      i += 1;
      while (i < lines.length && !/^```/.test(lines[i])) {
        body.push(lines[i]);
        i += 1;
      }
      i += 1;
      out.push('<pre class="wb-code"' + (lang ? ' data-lang="' + esc(lang) + '"' : "")
        + "><code>" + esc(body.join("\n")) + "</code></pre>");
      continue;
    }

    const h = /^(#{1,6})\s+(.*)$/.exec(ln);
    if (h) {
      flushPara(para);
      const lv = h[1].length;
      const title = h[2].trim();
      out.push("<h" + lv + ' data-wb-h="' + esc(title) + '">' + inline(title) + "</h" + lv + ">");
      i += 1;
      continue;
    }

    if (/^\s*\|.*\|\s*$/.test(ln) && i + 1 < lines.length
        && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      flushPara(para);
      const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(ln);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) {
        rows.push(cells(lines[i]));
        i += 1;
      }
      out.push('<table class="wb-table"><thead><tr>'
        + head.map((c) => "<th>" + inline(c) + "</th>").join("")
        + "</tr></thead><tbody>"
        + rows.map((r) => "<tr>" + r.map((c) => "<td>" + inline(c) + "</td>").join("") + "</tr>").join("")
        + "</tbody></table>");
      continue;
    }

    // 引用 / callout
    if (/^>\s?/.test(ln)) {
      flushPara(para);
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) {
        buf.push(lines[i].replace(/^>\s?/, ""));
        i += 1;
      }
      const first = (buf[0] || "").trim();
      const cm = /^\[!([A-Za-z0-9_-]+)\][+-]?\s*(.*)$/.exec(first);
      if (cm) {
        out.push('<blockquote class="wb-callout" data-kind="' + esc(cm[1].toLowerCase()) + '">'
          + '<div class="wb-callout-title">' + inline(cm[2] || cm[1]) + "</div>"
          + "<p>" + inline(buf.slice(1).filter((x) => x.trim()).join(" ")) + "</p></blockquote>");
      } else {
        out.push('<blockquote class="wb-quote"><p>' + inline(buf.join(" ")) + "</p></blockquote>");
      }
      continue;
    }

    if (/^\s*[-*+]\s+/.test(ln)) {
      flushPara(para);
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        const d = listDepth(lines[i]);
        items.push('<li data-depth="' + d + '">' + inline(lines[i].replace(/^\s*[-*+]\s+/, "")) + "</li>");
        i += 1;
      }
      out.push('<ul class="wb-ul">' + items.join("") + "</ul>");
      continue;
    }

    if (/^\s*\d+[.)]\s+/.test(ln)) {
      flushPara(para);
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        const d = listDepth(lines[i]);
        items.push('<li data-depth="' + d + '">' + inline(lines[i].replace(/^\s*\d+[.)]\s+/, "")) + "</li>");
        i += 1;
      }
      out.push('<ol class="wb-ol">' + items.join("") + "</ol>");
      continue;
    }

    if (/^\s*(?:---|\*\*\*|___)\s*$/.test(ln)) {
      flushPara(para);
      out.push("<hr>");
      i += 1;
      continue;
    }

    if (!ln.trim()) {
      flushPara(para);
      i += 1;
      continue;
    }

    para.push(ln.trim());
    i += 1;
  }
  flushPara(para);
  return out.join("\n");
}

export function diffClasses(line) {
  if (/^\+\+\+|^---/.test(line)) return "wb-diff-meta";
  if (line.startsWith("+")) return "wb-diff-add";
  if (line.startsWith("-")) return "wb-diff-del";
  if (line.startsWith("@@")) return "wb-diff-hunk";
  return "wb-diff-same";
}
