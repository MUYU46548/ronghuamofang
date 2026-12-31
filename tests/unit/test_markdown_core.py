# -*- coding: utf-8 -*-
"""统一 Markdown 渲染核心的判据（2026-12-31，M2=A 零依赖统一自研）。

## 为什么要有
`md.js` 与 `writebackMd.js` 原来是两份实现、三套样式（`.help-article` / `.md-body` / `.wb-md`），
修一处漏一处。2026-12-31 合成一份核心后，这里钉住“合并后不能退回旧毛病”的几条：
中文软换行不插空格、硬换行保留、嵌套列表真是嵌套、表格对齐/转义、链接协议白名单、
强调语法、frontmatter 元数据表、双链、callout、标题层级（手册 +1 / 回写保留）、先转义再解析。

用法：python tests/unit/test_markdown_core.py
"""
import io
import json
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "console" / "src"
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def run_node(js):
    p = subprocess.run(
        ["node", "--input-type=module", "-e", js],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    return p.stdout, p.stderr


SAMPLES = {
    "cjk": "第一行\n第二行",
    "hard": "第一行\\\n第二行",
    "nested": "- 一\n  - 子一\n- 二",
    "align": "| A | B |\n|---|:---:|\n| 1 | 2 |",
    "table_escape": "| a | b |\n|---|---|\n| x\\|y | z |",
    "link_bad": "[x](javascript:alert(1))",
    "link_rel": "[x](../a.md)",
    "em": "**粗** *斜* ~~删~~ `码`",
    "wb": "---\ntags:\n- 模板文件\n时间: 2026-01-01\n---\n# 标题\n\n[[目标#标题|别名]]\n\n> [!info] 提示\n> 内容",
    "callout": "> [!info] 提示\n> 内容",
    "xss": "<script>alert(1)</script>",
    "help_head": "# 标题",
    "ordered_cont": "1. 甲\n   续行\n2. 乙\n   - 子\n\n| A | B |\n|---|---|\n| 1 | 2 |",
}

JS = f"""
import {{ renderMarkdown, inline, safeUrl }} from {json.dumps((SRC / "md.js").as_uri())};
import {{ renderWritebackMarkdown }} from {json.dumps((SRC / "writebackMd.js").as_uri())};
const S = {json.dumps(SAMPLES, ensure_ascii=False)};
const out = {{
  cjk: renderMarkdown(S.cjk),
  hard: renderMarkdown(S.hard),
  nested: renderMarkdown(S.nested),
  align: renderMarkdown(S.align),
  table_escape: renderMarkdown(S.table_escape),
  link_bad: renderMarkdown(S.link_bad),
  link_bad_url: safeUrl("javascript:alert(1)"),
  link_data_url: safeUrl("data:text/html,<script>alert(1)</script>"),
  link_ok_url: safeUrl("https://example.com/a?b=1#c"),
  link_rel: renderMarkdown(S.link_rel),
  em: inline(S.em),
  wb: renderWritebackMarkdown(S.wb),
  callout: renderMarkdown(S.callout),
  help_head: renderMarkdown(S.help_head),
  xss: renderMarkdown(S.xss),
  ordered_cont: renderMarkdown(S.ordered_cont),
}};
console.log(JSON.stringify(out));
"""


def main():
    md = SRC / "md.js"
    wb = SRC / "writebackMd.js"
    check("md.js 存在", md.is_file())
    check("writebackMd.js 存在（薄封装，不再自带解析器）", wb.is_file())
    if not (md.is_file() and wb.is_file()):
        return finish()

    out, err = run_node(JS)
    real_err = [ln for ln in (err or "").splitlines()
                if ln.strip() and (
                    "Error" in ln or "TypeError" in ln or "ReferenceError" in ln
                    or ln.lstrip().startswith("at "))]
    check("渲染核心能在 node 下跑（无真错误）", not real_err, real_err[:3])
    if not out.strip():
        check("有输出", False, (err or "")[:200])
        return finish()
    got = json.loads(out)
    cjk = got["cjk"]
    check("中文软换行不插空格（不再 join(' ')）",
          "第一行第二行" in cjk and "第一行 第二行" not in cjk, cjk)
    check("硬换行（行尾反斜杠）保留为 <br>", "<br>" in got["hard"], got["hard"])
    check("嵌套列表是真嵌套（子列表在父 li 里）",
          "<li>一<ul" in got["nested"] and "</ul></li><li>二" in got["nested"], got["nested"])
    check("表格对齐写进对应 th/td",
          'style="text-align:center"' in got["align"], got["align"])
    check("表格单元格里的转义竖线不拆列",
          "x|y" in got["table_escape"] and "<td>z</td>" in got["table_escape"], got["table_escape"])
    check("危险链接（javascript:）不生成可点锚",
          "<a" not in got["link_bad"] and "javascript:" in got["link_bad"], got["link_bad"])
    check("safeUrl 拒绝 javascript: / data:",
          got["link_bad_url"] == "" and got["link_data_url"] == "",
          (got["link_bad_url"], got["link_data_url"]))
    check("safeUrl 放行 https 与相对路径",
          got["link_ok_url"].startswith("https://") and got["link_ok_url"],
          got["link_ok_url"])
    check("相对链接正常生成", "<a" in got["link_rel"] and "../a.md" in got["link_rel"], got["link_rel"])
    check("强调：粗体 / 斜体 / 删除线 / 行内码",
          "<b>粗</b>" in got["em"] and "<i>斜</i>" in got["em"]
          and "<s>删</s>" in got["em"] and "<code>码</code>" in got["em"], got["em"])
    wb_html = got["wb"]
    check("回写：frontmatter 渲染成元数据表（不把整段 YAML 压在正文上）",
          "md-fm" in wb_html and "模板文件" in wb_html and "md-fm-raw" not in wb_html,
          wb_html[:160])
    check("回写：双链带 data-wb-link / data-wb-heading",
          'data-wb-link="目标"' in wb_html and 'data-wb-heading="标题"' in wb_html
          and ">别名</button>" in wb_html,
          wb_html[-260:])
    check("回写：# 保持 h1 且带 data-wb-h；手册 # 变成 h2",
          "<h1 data-wb-h=\"标题\">标题</h1>" in wb_html
          and "<h2>标题</h2>" in got["help_head"], (got["help_head"], wb_html[:120]))
    check("callout 带标题区", "md-callout" in got["callout"]
          and "md-callout-title" in got["callout"] and "内容" in got["callout"], got["callout"])
    check("先转义再解析：<script> 不会变成真标签",
          "<script>" not in got["xss"] and "&lt;script&gt;" in got["xss"], got["xss"])
    oc = got["ordered_cont"]
    check("有序列表续行不吞后面的表格（表不落进 <ol>）",
          "md-table" in oc and oc.find("</ol>") < oc.find("md-table"), oc[:160])

    # 反例 / 非恒真证明：证明上面的判据真的会红，不是恒绿
    print("\n反例 / 非恒真证明")
    check("★ 反例：若中文行用空格拼（旧 join(' ')），判据会红",
          not ("第一行第二行" in "第一行 第二行"))
    check("★ 非恒真：安全链接确实生成 <a（所以‘javascript: 无 a’那条能被认出）",
          "<a" in got["link_rel"], got["link_rel"])
    return finish()


def finish():
    print("\n" + "=" * 60)
    print("Markdown 渲染核心：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
