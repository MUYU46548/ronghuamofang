/**
 * Markdown 渲染核心（零依赖；2026-12-31 把 md.js 与 writebackMd.js 合成一份）。
 *
 * ## 为什么坚持不装库
 *
 * 本项目前端刻意克制依赖。手册 / 讨论 / 成品回写要的语法很少：
 * 标题 / 段落 / 列表（含嵌套与任务项）/ 表格 / 代码块 / 引用（含 callout）/
 * 粗体 / 斜体 / 删除线 / 行内码 / 链接 / 图片 / 双链。装一个通用解析器反而多一条供应链。
 *
 * ## 安全
 *
 * 所有文字**先转义再解析**；只认下面的白名单语法，其余原样当文本。
 * 链接只允许 http(s) / mailto / 站内锚点 / 相对路径，`javascript:` 这类一律退回文本。
 *
 * ## 选项（renderMarkdown(src, options)）
 *
 * - `headingShift`：标题层级偏移。手册默认 +1（`#` → `<h2>`，不跟页面 h1 抢层级）；
 *   回写页传 0（保留原层级，用样式把 h1/h2 压到 18px 档）。
 * - `headingAttrs`：标题带 `data-wb-h="标题"`（回写页标题锚 `[[#标题]]` 要它）。
 * - `wikilinks`：把 `[[目标]]` / `[[目标#标题]]` / `[[目标|别名]]` 渲染成可点按钮。
 * - `frontmatter`：开头 `---` 元数据块渲染成键值表（解析不了才退回原文块）。
 * - `callouts`：`> [!kind] 标题` 渲染成带标题的引用块。
 * - `tasks`：`- [ ]` / `- [x]` 任务项。
 */

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** 反转义（esc 的逆操作，只用于“已经转义过的文本里取出的值再拼进属性”）。 */
function unesc(s) {
  return String(s == null ? "" : s)
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, "&");
}

const SAFE_URL = /^(?:https?:\/\/|mailto:|#|\/|\.{1,2}\/)/i;

/** 链接白名单：只放行 http(s) / mailto / 站内锚点 / 相对路径；javascript:/data: 一律拒绝。 */
export function safeUrl(url) {
  const s = String(url || "").trim();
  if (!s) return "";
  if (/^(?:javascript|data|vbscript|file):/i.test(s)) return "";
  if (SAFE_URL.test(s)) return s;
  // 无协议的相对路径（不含冒号，避免 foo:bar 被当协议放行）
  if (/^[\w./-]+(?:[?#].*)?$/.test(s)) return s;
  return "";
}

function isCjk(ch) {
  return /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]/.test(ch || "");
}

/** 行内渲染：`code` / ![图](url) / [[双链]] / [文字](链接) / **粗** / *斜* / ~~删~~。 */
export function inline(text, opts = {}) {
  const o = opts || {};
  let s = String(text == null ? "" : text)
    .replace(/\u0000/g, "")
    .replace(/\r\n?/g, "\n");
  s = esc(s);
  const stash = [];
  const hold = (html) => {
    stash.push(html);
    return "\u0000" + (stash.length - 1) + "\u0000";
  };

  // 行内码优先（里面的 ** / [[ ]] 不该被当语法）
  s = s.replace(/`([^`\n]+)`/g, (_, c) => hold("<code>" + esc(unesc(c)) + "</code>"));

  // 图片
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => {
    const u = safeUrl(unesc(url));
    if (!u) return m;
    return hold('<img class="md-img" src="' + esc(u) + '" alt="' + esc(unesc(alt)) + '" />');
  });

  // 双链（先于普通链接）
  if (o.wikilinks) {
    s = s.replace(/\[\[([^\]|#]*)(?:#([^\]|]*))?(?:\|([^\]]*))?\]\]/g, (_, target, head, alias) => {
      const t = unesc(String(target || "")).trim();
      const h = unesc(String(head || "")).trim();
      const label = unesc(String(alias || "")).trim() || (t && h ? t + " § " + h : (t || h || "（空链接）"));
      return hold(
        '<button type="button" class="md-wikilink" data-wb-link="' + esc(t)
        + '" data-wb-heading="' + esc(h) + '">' + esc(label) + "</button>");
    });
  }

  // 普通链接（协议白名单；不安全的退回原文文本，不生成可点锚）
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, url) => {
    const u = safeUrl(unesc(url));
    if (!u) return m;
    return '<a href="' + esc(u) + '" target="_blank" rel="noreferrer">' + t + "</a>";
  });

  // 强调（*** *** 先于 ** **；斜体要求不跨行且两侧不被 * 夹住）
  s = s.replace(/\*\*\*([^*\n]+)\*\*\*/g, "<b><i>$1</i></b>");
  s = s.replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
  s = s.replace(/~~([^~\n]+)~~/g, "<s>$1</s>");
  s = s.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<i>$2</i>");

  s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => stash[Number(i)] || "");
  return s;
}

/** 段内软换行：中文相邻不插空格；行尾两个空格或反斜杠 = 硬换行 `<br>`。 */
function joinLines(rawLines, o) {
  const parts = [];
  for (let k = 0; k < rawLines.length; k += 1) {
    let raw = String(rawLines[k] || "");
    let hard = false;
    if (/\\$/.test(raw)) {
      raw = raw.slice(0, -1);
      hard = true;
    } else if (/\s{2,}$/.test(raw)) {
      raw = raw.replace(/\s+$/, "");
      hard = true;
    }
    const trimmed = raw.trim();
    const html = inline(trimmed, o);
    if (k < rawLines.length - 1) {
      const prev = trimmed;
      let nextRaw = String(rawLines[k + 1] || "").trim();
      // 下一行若带硬换行标记，先剥掉再取首字符
      if (/\\$/.test(nextRaw)) nextRaw = nextRaw.slice(0, -1);
      else if (/\s{2,}$/.test(nextRaw)) nextRaw = nextRaw.replace(/\s+$/, "");
      const a = prev.slice(-1);
      const b = nextRaw.slice(0, 1);
      const glue = (isCjk(a) && isCjk(b)) || (isCjk(a) && /[，。；：、！？）》】”’]/.test(b))
        || (/[（《【“‘]/.test(a) && isCjk(b)) ? "" : " ";
      parts.push(html + (hard ? "<br>" : glue));
    } else {
      parts.push(html);
    }
  }
  return parts.join("");
}

const FENCE_RE = /^(\s*)(```+|~~~+)\s*([^\s`]*)\s*$/;
const HEADING_RE = /^(\s{0,3})(#{1,6})\s+(.*)$/;
const HR_RE = /^\s{0,3}(?:---|\*\*\*|___)\s*$/;
const QUOTE_RE = /^\s{0,3}>\s?/;
const LIST_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/;

function isBlockStart(line) {
  return FENCE_RE.test(line) || HEADING_RE.test(line) || HR_RE.test(line)
    || QUOTE_RE.test(line) || LIST_RE.test(line);
}

function listMarker(line) {
  const m = LIST_RE.exec(line);
  if (!m) return null;
  const indent = m[1].replace(/\t/g, "    ").length;
  const marker = m[2];
  const ordered = /\d/.test(marker);
  const num = ordered ? parseInt(marker, 10) : 0;
  return {
    indent,
    ordered,
    num,
    markerLen: marker.length + 1,
    text: m[3],
  };
}

function splitRow(line) {
  let s = String(line || "").trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let k = 0; k < s.length; k += 1) {
    const ch = s[k];
    if (ch === "\\" && s[k + 1] === "|") {
      cur += "|";
      k += 1;
      continue;
    }
    if (ch === "|") {
      cells.push(cur.trim());
      cur = "";
      continue;
    }
    cur += ch;
  }
  cells.push(cur.trim());
  return cells;
}

function sepAlign(cell) {
  const s = String(cell || "").trim();
  if (!/^:?-{3,}:?$/.test(s)) return null;
  const l = s.startsWith(":");
  const r = s.endsWith(":");
  if (l && r) return "center";
  if (r) return "right";
  if (l) return "left";
  return null;
}

function tableLine(line) {
  return /\|/.test(line) && !FENCE_RE.test(line);
}

function renderTable(lines, start, o) {
  const head = splitRow(lines[start]);
  const aligns = splitRow(lines[start + 1]).map(sepAlign);
  let i = start + 2;
  const rows = [];
  while (i < lines.length && lines[i].trim() && tableLine(lines[i])) {
    rows.push(splitRow(lines[i]));
    i += 1;
  }
  const cellHtml = (tag, txt, idx) => {
    const al = aligns[idx];
    return "<" + tag + (al ? ' style="text-align:' + al + '"' : "") + ">" + inline(txt || "", o) + "</" + tag + ">";
  };
  const html = '<div class="md-table-wrap"><table class="md-table"><thead><tr>'
    + head.map((c, idx) => cellHtml("th", c, idx)).join("")
    + "</tr></thead><tbody>"
    + rows.map((r) => "<tr>" + r.map((c, idx) => cellHtml("td", c, idx)).join("") + "</tr>").join("")
    + "</tbody></table></div>";
  return { html, next: i };
}

function renderItem(item, o) {
  let task = null;
  const parts = item.parts.map((p) => (p.type === "text"
    ? { type: "text", lines: p.lines.slice() }
    : { type: "list", html: p.html }));
  const firstText = parts.length && parts[0].type === "text" ? parts[0] : null;
  if (o.tasks !== false && firstText && firstText.lines.length) {
    const tm = /^\[([ xX])\]\s+(.*)$/.exec(firstText.lines[0]);
    if (tm) {
      task = tm[1].toLowerCase() === "x";
      firstText.lines = [tm[2]].concat(firstText.lines.slice(1));
    }
  }
  const body = parts.map((p) => (p.type === "text"
    ? (p.lines.length ? joinLines(p.lines, o) : "")
    : p.html)).join("");
  const box = task === null ? ""
    : '<input type="checkbox" class="md-task-box" disabled' + (task ? " checked" : "") + ' aria-label="'
      + (task ? "已完成" : "未完成") + '" /> ';
  return (task === null ? "" : '<span class="md-task-mark">' + box + "</span>") + body;
}

function parseList(lines, start, o, baseIndent) {
  const first = listMarker(lines[start]);
  const ordered = first.ordered;
  const startNum = first.num;
  const tag = ordered ? "ol" : "ul";
  const cls = ordered ? "md-ol" : "md-ul";
  const startAttr = ordered && startNum !== 1 ? ' start="' + startNum + '"' : "";
  let html = "<" + tag + ' class="' + cls + '"' + startAttr + ">";
  let i = start;

  while (i < lines.length) {
    const m = listMarker(lines[i]);
    if (!m || m.indent !== baseIndent || m.ordered !== ordered) break;
    const contentIndent = baseIndent + m.markerLen;
    const item = { parts: [{ type: "text", lines: [m.text] }] };
    const addText = (line) => {
      const last = item.parts[item.parts.length - 1];
      if (last && last.type === "text") last.lines.push(line);
      else item.parts.push({ type: "text", lines: [line] });
    };
    i += 1;

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) {
        // 空行：看下一非空行是否仍属于本项（缩进够深）或本列表
        let j = i + 1;
        while (j < lines.length && !lines[j].trim()) j += 1;
        if (j >= lines.length) {
          i = j;
          break;
        }
        const nx = lines[j];
        const nm = listMarker(nx);
        const nIndent = nx.replace(/\t/g, "    ").match(/^(\s*)/)[1].length;
        const sameList = nm && nm.indent === baseIndent && nm.ordered === ordered;
        const sameOrDeeperItem = nIndent >= contentIndent;
        const listContinues = nm && nm.indent >= baseIndent;
        if (sameList || sameOrDeeperItem || listContinues) {
          i = j;
          continue;
        }
        i = j;
        break;
      }
      const nm = listMarker(line);
      const nIndent = line.replace(/\t/g, "    ").match(/^(\s*)/)[1].length;
      if (nm && nm.indent === baseIndent) break;      // 同级下一项（或另一类型，外层会停）
      if (nm && nm.indent > baseIndent) {
        const nested = parseList(lines, i, o, nm.indent);
        item.parts.push({ type: "list", html: nested.html });
        i = nested.next;
        continue;
      }
      if (nm && nm.indent < baseIndent) break;
      if (nIndent >= contentIndent) {
        addText(line.trim());
        i += 1;
        continue;
      }
      // 懒续行：没有空行且不是新块（help 手册里续行常见 0~3 空格）。
      // 表格行（`|...`）也算新块：否则列表会把后面的表格吞成列表项文本。
      if (!isBlockStart(line) && !/^\s*\|/.test(line)) {
        addText(line.trim());
        i += 1;
        continue;
      }
      break;
    }
    html += "<li>" + renderItem(item, o) + "</li>";
    // 下一项是否同类型同缩进：是则继续；否则收尾（空白已被上面跳过到下一非空）
    if (i >= lines.length) break;
    const nm2 = listMarker(lines[i]);
    if (!(nm2 && nm2.indent === baseIndent && nm2.ordered === ordered)) break;
  }
  html += "</" + tag + ">";
  return { html, next: i };
}

function renderFrontmatter(fmLines) {
  const rows = [];
  let cur = null;
  let raw = false;
  const inner = fmLines.slice(1, -1);
  for (const line of inner) {
    if (!line.trim()) continue;
    const m = /^([^\s:#][^:]*):\s*(.*)$/.exec(line);
    if (m) {
      cur = { key: m[1].trim(), vals: m[2].trim() ? [m[2].trim()] : [] };
      rows.push(cur);
      continue;
    }
    if (/^\s*-\s+/.test(line) && cur) {
      cur.vals.push(line.replace(/^\s*-\s+/, "").trim());
      continue;
    }
    if (/^\s+/.test(line) && cur) {
      cur.vals.push(line.trim());
      continue;
    }
    raw = true;
    break;
  }
  if (raw || !rows.length) {
    return '<pre class="md-fm-raw">' + esc(fmLines.join("\n")) + "</pre>";
  }
  const items = rows.map((r) => {
    const val = r.vals.length ? r.vals.join("、") : "（空）";
    return '<div class="md-fm-row"><dt>' + esc(r.key) + "</dt><dd>" + esc(val) + "</dd></div>";
  }).join("");
  return '<div class="md-fm"><div class="md-fm-title">元数据</div><dl class="md-fm-list">' + items + "</dl></div>";
}

/** 块级渲染核心。 */
function renderBlocks(lines, o) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    if (!ln.trim()) {
      i += 1;
      continue;
    }

    // 代码块
    const fm = FENCE_RE.exec(ln);
    if (fm) {
      const fence = fm[2][0].repeat(Math.min(3, fm[2].length));
      const lang = fm[3] || "";
      const body = [];
      i += 1;
      while (i < lines.length && !new RegExp("^\\s*" + fence + "\\s*$").test(lines[i])) {
        body.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      out.push('<pre class="md-code"' + (lang ? ' data-lang="' + esc(lang) + '"' : "")
        + "><code>" + esc(body.join("\n")) + "</code></pre>");
      continue;
    }

    // 标题
    const h = HEADING_RE.exec(ln);
    if (h) {
      const rawLv = h[2].length;
      const lv = Math.max(1, Math.min(6, rawLv + (o.headingShift || 0)));
      const title = h[3].trim();
      out.push("<h" + lv + (o.headingAttrs ? ' data-wb-h="' + esc(title) + '"' : "")
        + ">" + inline(title, o) + "</h" + lv + ">");
      i += 1;
      continue;
    }

    // 分隔线
    if (HR_RE.test(ln)) {
      out.push("<hr>");
      i += 1;
      continue;
    }

    // 表格
    if (tableLine(ln) && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1])) {
      const t = renderTable(lines, i, o);
      out.push(t.html);
      i = t.next;
      continue;
    }

    // 引用 / callout
    if (QUOTE_RE.test(ln)) {
      const buf = [];
      while (i < lines.length && QUOTE_RE.test(lines[i])) {
        buf.push(lines[i].replace(QUOTE_RE, ""));
        i += 1;
        // 引用块里的空行继续吸收（遇到空 > 行也保留）
        if (i < lines.length && !lines[i].trim() && i + 1 < lines.length && QUOTE_RE.test(lines[i + 1])) {
          buf.push("");
          i += 1;
        }
      }
      const first = (buf[0] || "").trim();
      const cm = o.callouts === false ? null : /^\[!([A-Za-z0-9_-]+)\][+-]?\s*(.*)$/.exec(first);
      if (cm) {
        const inner = buf.slice(1).join("\n");
        out.push('<blockquote class="md-callout" data-kind="' + esc(cm[1].toLowerCase()) + '">'
          + '<div class="md-callout-title">' + inline(cm[2] || cm[1], o) + "</div>"
          + renderBlocks(inner.split("\n"), o) + "</blockquote>");
      } else {
        out.push('<blockquote class="md-quote">' + renderBlocks(buf, o) + "</blockquote>");
      }
      continue;
    }

    // 列表
    if (LIST_RE.test(ln)) {
      const lm = listMarker(ln);
      const parsed = parseList(lines, i, o, lm.indent);
      out.push(parsed.html);
      i = parsed.next;
      continue;
    }

    // 段落（直到空行或新块）
    const para = [];
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])
           && !(tableLine(lines[i]) && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1]))) {
      para.push(lines[i]);
      i += 1;
    }
    if (para.length) {
      out.push("<p>" + joinLines(para, o) + "</p>");
    } else {
      // 兜底防死循环：当前行当普通文本吃掉
      out.push("<p>" + inline(lines[i].trim(), o) + "</p>");
      i += 1;
    }
  }
  return out.join("\n");
}

/**
 * 渲染 Markdown → HTML 字符串。
 * @param {string} src
 * @param {{headingShift?: number, headingAttrs?: boolean, wikilinks?: boolean,
 *          frontmatter?: boolean, callouts?: boolean, tasks?: boolean}} [options]
 */
export function renderMarkdown(src, options = {}) {
  const o = Object.assign({
    headingShift: 1,
    headingAttrs: false,
    wikilinks: false,
    frontmatter: false,
    callouts: true,
    tasks: true,
  }, options || {});
  const text = String(src == null ? "" : src).replace(/\r\n?/g, "\n");
  let lines = text.split("\n");
  const out = [];

  // frontmatter：只在显式要求且第一行是 --- 时吸走
  if (o.frontmatter && lines[0] === "---") {
    let end = -1;
    for (let k = 1; k < lines.length; k += 1) {
      if (lines[k] === "---" || lines[k] === "...") {
        end = k;
        break;
      }
    }
    if (end > 0) {
      out.push(renderFrontmatter(lines.slice(0, end + 1)));
      lines = lines.slice(end + 1);
    }
  }

  out.push(renderBlocks(lines, o));
  return out.filter(Boolean).join("\n");
}

/** 从 md 里取第一个 `# 标题`（手册目录用）。 */
export function mdTitle(src) {
  const m = /^#\s+(.+)$/m.exec(String(src || ""));
  return m ? m[1].trim() : "";
}
