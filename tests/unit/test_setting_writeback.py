# -*- coding: utf-8 -*-
"""成品回写（2026-12-27）：夹具判据（对应筹划验收标准，全部有反例）。

验收点：
  A 模板结构回检：删槽位后与模板逐字相同（diff=0）；少一节/多一字段/改字段名 → 红；
    缺字段/节为“（待补充）”且无删节。
  B 清单闸：未放行草稿数 = 0；放行后 > 0。
  C 审核闸：通过前沙盒无本批文件；通过后出现；驳回不出现且理由入库。
  D 库只读：配置的两个正典目录哈希前后一致（零新增/修改）。
  E 草稿 frontmatter 无审核状态字段。
  F 改草稿一个字符（sha256 变）→ 已通过状态自动回待审。
  G 补充稿：整页新稿 + 与现库词条 diff；旧页哈希不变。
  H 修订建议：含 文件/改前/改后/理由/出处；通过后仅落沙盒。
  I 换结构不同的模板仍可套；无模板 / 解析不了 → 报错且零写入。

用法：python tests/unit/test_setting_writeback.py
"""
import io
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

from utils import setting_writeback as wb                    # noqa: E402
from writeback_fixture import (DEFAULT_LIST, StubClient,      # noqa: E402
                               hash_tree, make_workspace, sha256_bytes)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def expect_raises(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return e
    return None


def draft_files(ws, batch_id):
    d = ws["root"] / "data" / "writeback" / batch_id / "drafts"
    return sorted(d.glob("*.md")) if d.is_dir() else []


def item_by_name(m, name):
    for it in m.get("items", []):
        if it.get("name") == name:
            return it
    return None


def vault_canon_hash(ws):
    return hash_tree([ws["vault"] / "canon-a", ws["vault"] / "canon-b"])


def frontmatter_of(text):
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 4)
    return text[4:end] if end >= 0 else ""


# ---------------------------------------------------------------- A 模板回检

def test_template_recheck(tmp):
    print("[A] 模板切槽 / 套值 / 结构回检")
    from utils.dsh_client import DshClient
    c = DshClient(dsh_bin="dsh")
    check("成品回写任务走写作工具边界（禁 shell / 搜索 / 联网）",
          c._is_writing_task("x/writeback_list_wb-1.md")
          and c._is_writing_task("x/writeback_fill_wb-1_i001.md"))
    ws = make_workspace(Path(tmp) / "A")
    tpl, sha = wb.load_template(ws["templates"], "角色模板.md")
    check("模板能切出槽位", len(tpl["slots"]) >= 5, len(tpl["slots"]))
    check("模板 sha256 已记", len(sha) == 64, sha[:12])
    check("模板里的 tags 块列表不被切成空槽位",
          not any((s.get("label") or "") == "tags" for s in tpl["slots"]),
          [s for s in tpl["slots"] if s.get("label") == "tags"])

    draft = wb.render_with_values(tpl, {})
    r = wb.recheck(draft, tpl)
    check("空值渲染后结构回检过（diff=0）", r["ok"], r["errors"])
    check("缺字段/节写（待补充）", wb.PLACEHOLDER in draft and draft.count(wb.PLACEHOLDER) >= 3,
          draft.count(wb.PLACEHOLDER))
    check("删槽位后与模板固定行逐字相同",
          wb.strip_slots(draft, tpl) == wb.template_skeleton(tpl))
    check("无删节（标题数不变）",
          len([x for x in draft.splitlines() if x.startswith("#")])
          == len([x for x in tpl["text"].splitlines() if x.startswith("#")]))
    import yaml
    fm0 = yaml.safe_load(frontmatter_of(draft))
    check("空值草稿 frontmatter 合法 YAML 且 tags 保留模板列表",
          isinstance(fm0, dict) and fm0.get("tags") == ["模板文件"], fm0)
    bad_yaml_tags = draft.replace("tags:\n- 模板文件",
                                  "tags: [新作]\n- 模板文件")
    check("反例·tags 拼 inline 列表 + 块项 → 回检红",
          not wb.recheck(bad_yaml_tags, tpl)["ok"],
          wb.recheck(bad_yaml_tags, tpl)["errors"])
    bad_tags_changed = draft.replace("- 模板文件", "- 模板文件\n- 新作")
    check("反例·模板 tags 列表多一项 → 回检红",
          not wb.recheck(bad_tags_changed, tpl)["ok"],
          wb.recheck(bad_tags_changed, tpl)["errors"])

    filled = {}
    for s in tpl["slots"]:
        if s["kind"] == "field":
            filled[s["id"]] = "填好的" + s["label"]
        elif s["kind"] in ("content", "callout"):
            filled[s["id"]] = "（测试）正文内容"
        else:
            filled[s["id"]] = "2026-12-27"
    draft2 = wb.render_with_values(tpl, filled)
    check("填满槽位后回检仍过", wb.recheck(draft2, tpl)["ok"], wb.recheck(draft2, tpl)["errors"])
    fm2 = yaml.safe_load(frontmatter_of(draft2))
    check("填满槽位后 frontmatter 仍是合法 YAML", isinstance(fm2, dict), fm2)

    # 反例：模板本身的 frontmatter 不是合法 YAML → 载入就报错
    bad_tpl_err = None
    try:
        wb.parse_template("---\ntitle: 坏: 值\n---\n\n# 正文\n\n- 名称：\n", "坏模板.md")
    except Exception as e:                                      # noqa: BLE001
        bad_tpl_err = e
    check("反例·模板 frontmatter 不是合法 YAML → 载入报错",
          bad_tpl_err is not None, bad_tpl_err)
    # 反例：模型把值写成会破坏 YAML 的单行 → 回检红
    tpl_yaml = wb.parse_template("---\ntitle:\n---\n\n# 正文\n\n- 名称：\n",
                                 "yaml校验模板.md")
    yaml_slot = next(s for s in tpl_yaml["slots"] if s["kind"] == "fm")
    bad_yaml_draft = wb.render_with_values(tpl_yaml, {yaml_slot["id"]: "坏: 值"})
    check("反例·字段值让 frontmatter 变非法 YAML → 回检红",
          not wb.recheck(bad_yaml_draft, tpl_yaml)["ok"],
          wb.recheck(bad_yaml_draft, tpl_yaml)["errors"])

    # 反例：少一节 / 多一个字段 / 改字段名 / 删字段 / 内容里加标题
    bad_rename_sec = draft.replace("## 角色介绍", "## 人物介绍")
    check("反例·改一节标题 → 红", not wb.recheck(bad_rename_sec, tpl)["ok"])
    bad_drop_sec = draft.replace("### 关系\n", "")
    check("反例·少一节（删标题）→ 红", not wb.recheck(bad_drop_sec, tpl)["ok"])
    bad_extra_field = draft.replace("- 别名：（待补充）\n",
                                    "- 别名：（待补充）\n- 新字段：x\n")
    check("反例·多一个字段 → 红", not wb.recheck(bad_extra_field, tpl)["ok"])
    bad_rename_field = draft.replace("- 别名：", "- 别称：")
    check("反例·改字段名 → 红", not wb.recheck(bad_rename_field, tpl)["ok"])
    bad_drop_field = draft.replace("- 别名：（待补充）\n", "")
    check("反例·删一个字段 → 红", not wb.recheck(bad_drop_field, tpl)["ok"])
    bad_heading_in_content = draft.replace("### 关系", "## 多出来的节\n\n### 关系")
    check("反例·内容槽位里加标题 → 红", not wb.recheck(bad_heading_in_content, tpl)["ok"])
    bad_empty_field = draft.replace("- 别名：（待补充）", "- 别名：")
    check("反例·字段留空（没写待补充）→ 红", not wb.recheck(bad_empty_field, tpl)["ok"])

    # 内容槽位与后续字段同前缀（歧义边界）：内容里出现“- 上级：”，不能把字段错认成内容开头。
    tpl_amb = wb.parse_template("# 关系\n\n自由内容\n\n- 上级：\n", "歧义边界模板.md")
    amb_content = next(s for s in tpl_amb["slots"] if s["kind"] == "content")
    amb_field = next(s for s in tpl_amb["slots"] if s["kind"] == "field")
    amb_draft = wb.render_with_values(tpl_amb, {
        amb_content["id"]: "- 上级：内容里的关系\n- 其他：说明",
        amb_field["id"]: "真正的上级",
    })
    check("歧义边界·内容行与后续字段同前缀仍回检过",
          wb.recheck(amb_draft, tpl_amb)["ok"], wb.recheck(amb_draft, tpl_amb)["errors"])
    check("歧义边界·去掉槽位后与模板固定行相同",
          wb.strip_slots(amb_draft, tpl_amb) == wb.template_skeleton(tpl_amb))
    amb_bad = amb_draft.replace("- 上级：真正的上级", "- 上级：")
    check("反例·歧义边界下字段留空 → 红", not wb.recheck(amb_bad, tpl_amb)["ok"])

    # 槽位值校验：字段不能多行；内容槽位不能带标题
    field_slot = next(s for s in tpl["slots"] if s["kind"] == "field")
    content_slot = next(s for s in tpl["slots"] if s["kind"] == "content")
    e1 = expect_raises(lambda: wb.render_with_values(tpl, {field_slot["id"]: "第一行\n第二行"}))
    check("反例·字段值写多行 → 报错", e1 is not None)
    e2 = expect_raises(lambda: wb.render_with_values(tpl, {content_slot["id"]: "## 新节"}))
    check("反例·槽位值带标题行 → 报错", e2 is not None)
    callout_slot = next((s for s in tpl["slots"] if s["kind"] == "callout"), None)
    if callout_slot is not None:
        e3 = expect_raises(lambda: wb.render_with_values(
            tpl, {callout_slot["id"]: "> [!info] 嵌套引用块"}))
        check("反例·callout 槽位里写 > 引用块头 → 报错", e3 is not None)
    else:
        e3 = expect_raises(lambda: wb.render_with_values(
            tpl, {content_slot["id"]: "> [!info] 嵌套引用块"}))
        check("反例·内容槽位里写引用块头 → 报错", e3 is not None)

    # 结构不同的模板（地点）也能套
    tpl_b, sha_b = wb.load_template(ws["templates"], "地点模板.md")
    draft_b = wb.render_with_values(tpl_b, {})
    check("换一份结构不同的模板 → 仍可套且回检过",
          wb.recheck(draft_b, tpl_b)["ok"] and sha_b != sha,
          wb.recheck(draft_b, tpl_b)["errors"])


# ---------------------------------------------------------------- B/C/D/E/F/G/H

def test_full_flow(tmp):
    print("[B-J] 清单闸 / 审计闸 / 库只读 / sha 回待审 / 补充稿 / 修订建议")
    ws = make_workspace(Path(tmp) / "B")
    stub = StubClient()
    vault_before = vault_canon_hash(ws)
    m = wb.create_batch(ws["root"], str(ws["docx"]), str(ws["templates"]),
                        book_name="雾港纪年", vault=str(ws["vault"]), client=stub)
    batch = m["batch_id"]
    check("起批落 manifest 且未放行", m["released"] is False and bool(batch))
    check("源快照已复制且 sha256 一致",
          (ws["root"] / "data" / "writeback" / batch / "source.docx").is_file()
          and m["source"]["sha256"] == sha256_bytes(ws["docx"].read_bytes()))
    check("起批时草稿数 = 0（清单闸）", len(draft_files(ws, batch)) == 0)
    check("清单 4 条候选（含 1 条不建）", len(m["items"]) == 4
          and sum(1 for x in m["items"] if x["decision"] == "skip") == 1,
          [(x["name"], x["decision"]) for x in m["items"]])
    sel = item_by_name(m, "塞尔·兰")
    xia = item_by_name(m, "夏绾")
    jing = item_by_name(m, "鲸民密室")
    check("库内已有词条判为补充已有", sel and sel["decision"] == "supplement"
          and sel["library"]["exists"] and "塞尔·兰" in sel["library"]["path"], sel and sel["library"])
    check("库内没有的词条判为新建", xia and xia["decision"] == "new"
          and xia["library"]["exists"] is False)
    check("模型说新建、库里已有 → 自动改补充并留 note",
          jing and jing["decision"] == "supplement" and "已有" in (jing.get("note") or ""))
    src_paras = wb.read_docx_source(ws["docx"])["paragraphs"]
    check("依据校验通过（引文逐字命中）",
          sel and sel["basis"] and sel["basis"][0]["chapter"] == "第一章 潮声"
          and any(sel["basis"][0]["quote"] in p["text"] for p in src_paras),
          sel and sel["basis"])
    check("库只读（起批后正典目录哈希不变）", vault_canon_hash(ws) == vault_before)

    # 改清单：换模板 / 翻档位；非法模板被拒
    m = wb.save_list(ws["root"], batch, [
        {"id": xia["id"], "template": "地点模板.md"},
        {"id": item_by_name(m, "卖鱼的路人")["id"], "decision": "new"},
    ])
    check("改清单成功（换模板 + 改档位）",
          item_by_name(m, "夏绾")["template"] == "地点模板.md"
          and item_by_name(m, "卖鱼的路人")["decision"] == "new")
    check("改清单后草稿仍为 0", len(draft_files(ws, batch)) == 0)
    m = wb.save_list(ws["root"], batch, [
        {"id": item_by_name(m, "卖鱼的路人")["id"], "decision": "skip"}])
    e_bad_tpl = expect_raises(lambda: wb.save_list(
        ws["root"], batch, [{"id": xia["id"], "template": "不存在.md"}]))
    check("反例·清单里选不存在的模板 → 报错", e_bad_tpl is not None)

    # 放行 → 草稿
    m = wb.release_batch(ws["root"], batch, client=stub)
    check("放行后 released=true 且草稿数 > 0",
          m["released"] is True and len(draft_files(ws, batch)) > 0,
          len(draft_files(ws, batch)))
    check("放行后草稿数 = 清单里新建+补充的条数",
          len(draft_files(ws, batch)) == 3, len(draft_files(ws, batch)))
    check("放行后再改清单被拒",
          expect_raises(lambda: wb.save_list(ws["root"], batch,
                                             [{"id": xia["id"], "decision": "skip"}])) is not None)
    for it in m["items"]:
        if it["decision"] == "skip":
            continue
        text = (ws["root"] / "data" / "writeback" / batch / it["draft_rel"]).read_text(encoding="utf-8")
        fm = frontmatter_of(text)
        check("E·frontmatter 无审核状态字段（%s）" % it["name"],
              not re.search(r"pending|approved|rejected|审核状态|review_status", fm, re.I),
              fm[:80])
        check("每条草稿结构回检过（%s）" % it["name"],
              wb.recheck(text, wb.load_template(ws["templates"], it["template"])[0])["ok"])
    xia_item = item_by_name(m, "夏绾")
    xia_text = (ws["root"] / "data" / "writeback" / batch / xia_item["draft_rel"]).read_text(encoding="utf-8")
    check("I·换结构不同模板（地点）生成的新稿带地点骨架",
          "# 地点概述" in xia_text and "## 角色介绍" not in xia_text)
    check("模板 sha256 记进清单", all(it.get("template_sha256")
                                      for it in m["items"] if it["decision"] != "skip"))

    # 补充稿：整页新稿 + diff；旧页哈希不变
    sel_item = item_by_name(m, "塞尔·兰")
    old_role = (ws["vault"] / "canon-a" / "人物" / "塞尔·兰.md").read_bytes()
    old_role_sha = sha256_bytes(old_role)
    check("G·补充稿有整页新稿", bool(sel_item["draft_rel"])
          and (ws["root"] / "data" / "writeback" / batch / sel_item["draft_rel"]).is_file())
    diff_file = ws["root"] / "data" / "writeback" / batch / sel_item["diff_rel"]
    diff_text = diff_file.read_text(encoding="utf-8") if diff_file.is_file() else ""
    check("G·补充稿有与现库词条 diff（含 -/+ 行）",
          "---" in diff_text and "+" in diff_text and "-" in diff_text, diff_text[:120])
    check("G·旧页哈希不变",
          sha256_bytes((ws["vault"] / "canon-a" / "人物" / "塞尔·兰.md").read_bytes())
          == old_role_sha)

    # C 审核闸：通过前沙盒无本批文件
    sandbox_book = ws["vault"] / "ai-sandbox" / "writeback" / "雾港纪年"
    check("C·通过前沙盒无本批文件",
          not sandbox_book.exists()
          or not list(sandbox_book.rglob("*.md")))

    res = wb.review_item(ws["root"], batch, sel_item["id"], "approve")
    check("C·通过后沙盒出现补充稿",
          res["status"] == "approved"
          and (sandbox_book / "补充稿" / "塞尔·兰.md").is_file()
          and (sandbox_book / "补充稿" / "塞尔·兰.diff.md").is_file(), res.get("sandbox_path"))
    check("C·清单落沙盒（含模板来源与 sha256）",
          (sandbox_book / "清单.md").is_file() and (sandbox_book / "清单.json").is_file()
          and "模板 sha256" in (sandbox_book / "清单.md").read_text(encoding="utf-8"))

    jing_item = item_by_name(m, "鲸民密室")
    res_rej = wb.review_item(ws["root"], batch, jing_item["id"], "reject",
                             note="正文依据不足，先不建")
    m_after = wb.get_batch(ws["root"], batch)
    check("C·驳回只改状态并留理由",
          res_rej["status"] == "rejected"
          and item_by_name(m_after, "鲸民密室")["reject_reason"] == "正文依据不足，先不建")
    check("C·驳回的不落沙盒",
          not (sandbox_book / "补充稿" / "鲸民密室.md").exists()
          and not (sandbox_book / "词条" / "鲸民密室.md").exists())
    check("C·驳回理由进了清单",
          "正文依据不足，先不建" in (sandbox_book / "清单.md").read_text(encoding="utf-8"))
    e_rej = expect_raises(lambda: wb.review_item(ws["root"], batch, xia_item["id"], "reject"))
    check("反例·驳回不填理由 → 报错", e_rej is not None)

    res_x = wb.review_item(ws["root"], batch, xia_item["id"], "approve")
    check("C·通过的新建词条落沙盒 词条/ 目录",
          res_x["status"] == "approved"
          and (sandbox_book / "词条" / "夏绾.md").is_file())
    check("通过写入的是草稿原文",
          (sandbox_book / "词条" / "夏绾.md").read_text(encoding="utf-8") == xia_text)

    # H 修订建议
    rv = wb.add_revision(ws["root"], batch, "canon-a/人物/塞尔·兰.md",
                         "夏绾的旧友。", "夏绾的旧友，守灯塔的人。",
                         "与正文第二章冲突", "第二章 白蚀 第 4 段")
    check("H·修订建议五项齐全且进同队列",
          rv["id"] == "r001" and rv["target_exists"] is True
          and all(rv.get(k) for k in ("target_file", "before", "after", "reason", "source")))
    e_rv = expect_raises(lambda: wb.add_revision(
        ws["root"], batch, "canon-a/人物/塞尔·兰.md", "", "x", "y", "z"))
    check("反例·修订建议缺字段 → 报错", e_rv is not None)
    rev_res = wb.review_item(ws["root"], batch, rv["id"], "approve")
    rv_file = sandbox_book / rev_res["sandbox_path"]
    rv_text = rv_file.read_text(encoding="utf-8") if rv_file.is_file() else ""
    check("H·修订建议通过后只落沙盒且五项写在文件里",
          rv_file.is_file() and "修订建议" in rev_res["sandbox_path"]
          and all(k in rv_text for k in ("canon-a/人物/塞尔·兰.md", "夏绾的旧友。",
                                         "夏绾的旧友，守灯塔的人。", "与正文第二章冲突",
                                         "第二章 白蚀 第 4 段")))

    # F sha256 变 → 已通过自动回待审
    m_now = wb.get_batch(ws["root"], batch)
    xia_item = item_by_name(m_now, "夏绾")
    xia_text2 = (ws["root"] / "data" / "writeback" / batch / xia_item["draft_rel"]).read_text(encoding="utf-8")
    new_text = xia_text2.replace("（测试）由正文整理的内容。", "（测试）由正文整理的内容。", 1)
    # 改一个字符（必须仍是合法槽位值）：在某个字段值末尾加“！”
    new_text = re.sub(r"(- 名称：夏绾)", r"\1！", new_text, count=1)
    if new_text == xia_text2:
        new_text = xia_text2.replace("夏绾", "夏绾！", 1)
    res_edit = wb.save_draft(ws["root"], batch, xia_item["id"], new_text)
    m_now = wb.get_batch(ws["root"], batch)
    check("F·改草稿一个字符 → 已通过状态自动回待审",
          res_edit["status"] == "pending"
          and item_by_name(m_now, "夏绾")["status"] == "pending",
          res_edit.get("status"))
    check("F·草稿 sha256 已变",
          item_by_name(m_now, "夏绾")["draft_sha256"] != xia_item["draft_sha256"])
    # 直接改盘也回待审（界面/手改两条路都守住）
    wb.review_item(ws["root"], batch, xia_item["id"], "approve")
    p_draft = ws["root"] / "data" / "writeback" / batch / xia_item["draft_rel"]
    p_draft.write_text(p_draft.read_text(encoding="utf-8").replace("夏绾！", "夏绾!!", 1),
                       encoding="utf-8")
    m_now = wb.get_batch(ws["root"], batch)
    check("F·直接改盘（sha256 变）也自动回待审",
          item_by_name(m_now, "夏绾")["status"] == "pending")

    # 反例：结构回检不过的草稿不保存
    before_bad = p_draft.read_text(encoding="utf-8")
    e_bad = expect_raises(lambda: wb.save_draft(
        ws["root"], batch, xia_item["id"],
        before_bad.replace("# 地点概述", "# 地点概览", 1)))
    check("反例·结构回检不过的草稿保存被拒且文件不变",
          e_bad is not None and p_draft.read_text(encoding="utf-8") == before_bad)

    # 模板 sha 变了 → 不能按旧回检放行
    tpl_path = ws["templates"] / "地点模板.md"
    tpl_path.write_text(tpl_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    m_now = wb.get_batch(ws["root"], batch)
    check("模板 sha 变了会在批次里标出来",
          item_by_name(m_now, "夏绾").get("template_changed") is True,
          item_by_name(m_now, "夏绾").get("template_changed"))
    e_tpl = expect_raises(lambda: wb.review_item(ws["root"], batch, xia_item["id"], "approve"))
    check("反例·模板 sha256 变了 → 通过被拒", e_tpl is not None, str(e_tpl)[:80])

    # D 库只读（整条流程跑完哈希一致）
    check("D·整条流程前后正典目录哈希一致",
          vault_canon_hash(ws) == vault_before)
    check("旧沙盒区一个字节没动",
          (ws["vault"] / "ai-sandbox" / "old-zone" / "旧草稿.md").read_text(
              encoding="utf-8") == "# 旧草稿\n\n不该被动到。\n")
    check("沙盒落在 <库>/<配置的沙盒子目录>/<书名>/",
          sandbox_book.is_dir()
          and sandbox_book.parent == ws["vault"] / "ai-sandbox" / "writeback")
    return ws, batch


# ---------------------------------------------------------------- I 零写入

def test_zero_write(tmp):
    print("[I] 无模板 / 解析不了 / 库外沙盒 → 报错且零写入")
    # 1) 解析不了的模板
    ws = make_workspace(Path(tmp) / "I1", with_broken=True)
    before = vault_canon_hash(ws)
    items = [dict(DEFAULT_LIST[1], template="坏模板.md")]
    stub = StubClient(items=items)
    m = wb.create_batch(ws["root"], str(ws["docx"]), str(ws["templates"]),
                        book_name="雾港纪年", vault=str(ws["vault"]), client=stub)
    batch = m["batch_id"]
    e = expect_raises(lambda: wb.release_batch(ws["root"], batch, client=stub))
    m2 = wb.get_batch(ws["root"], batch)
    sandbox_book = ws["vault"] / "ai-sandbox" / "writeback" / "雾港纪年"
    check("解析不了的模板 → 放行报错", isinstance(e, wb.TemplateError), str(e)[:100])
    check("解析不了 → 草稿数 0 且未放行",
          len(draft_files(ws, batch)) == 0 and m2["released"] is False)
    check("解析不了 → 沙盒零写入",
          not sandbox_book.exists() or not list(sandbox_book.rglob("*")))
    check("解析不了 → 库哈希不变", vault_canon_hash(ws) == before)

    # 2) 模板文件在放行前被删（找不到）
    ws2 = make_workspace(Path(tmp) / "I2")
    before2 = vault_canon_hash(ws2)
    stub2 = StubClient(items=[dict(DEFAULT_LIST[1], template="角色模板.md")])
    m2b = wb.create_batch(ws2["root"], str(ws2["docx"]), str(ws2["templates"]),
                          book_name="雾港纪年", vault=str(ws2["vault"]), client=stub2)
    (ws2["templates"] / "角色模板.md").unlink()
    e2 = expect_raises(lambda: wb.release_batch(ws2["root"], m2b["batch_id"], client=stub2))
    check("找不到模板 → 报错", isinstance(e2, wb.TemplateError), str(e2)[:100])
    check("找不到模板 → 零草稿、零沙盒",
          len(draft_files(ws2, m2b["batch_id"])) == 0
          and not (ws2["vault"] / "ai-sandbox" / "writeback" / "雾港纪年").exists())
    check("找不到模板 → 库哈希不变", vault_canon_hash(ws2) == before2)

    # 3) 无模板目录 / 空模板目录
    ws3 = make_workspace(Path(tmp) / "I3")
    empty_dir = Path(tmp) / "I3" / "empty_tpl"
    empty_dir.mkdir(parents=True, exist_ok=True)
    e3 = expect_raises(lambda: wb.create_batch(
        ws3["root"], str(ws3["docx"]), str(empty_dir),
        book_name="雾港纪年", vault=str(ws3["vault"]), client=StubClient()))
    e4 = expect_raises(lambda: wb.create_batch(
        ws3["root"], str(ws3["docx"]), str(Path(tmp) / "I3" / "no_such"),
        book_name="雾港纪年", vault=str(ws3["vault"]), client=StubClient()))
    check("空模板目录 / 模板目录不存在 → 报错", e3 is not None and e4 is not None)
    check("起批失败不留半截批次（data/writeback 无批次）",
          not (ws3["root"] / "data" / "writeback").exists()
          or not list((ws3["root"] / "data" / "writeback").iterdir()))

    # 4) 沙盒不能落正典 / 不能库外 / 不能空库路径
    ws4 = make_workspace(Path(tmp) / "I4")
    before4 = vault_canon_hash(ws4)
    e5 = expect_raises(lambda: wb.create_batch(
        ws4["root"], str(ws4["docx"]), str(ws4["templates"]),
        book_name="雾港纪年", vault=str(ws4["vault"]),
        sandbox_subdir="canon-a/回写草稿", client=StubClient()))
    e6 = expect_raises(lambda: wb.create_batch(
        ws4["root"], str(ws4["docx"]), str(ws4["templates"]),
        book_name="雾港纪年", vault=str(ws4["vault"]),
        sandbox_subdir="../库外", client=StubClient()))
    e7 = expect_raises(lambda: wb.create_batch(
        ws4["root"], str(ws4["docx"]), str(ws4["templates"]),
        book_name="雾港纪年", vault="", client=StubClient()))
    check("沙盒落正典 / 库外 / 空库路径 → 全被拒",
          e5 is not None and e6 is not None and e7 is not None,
          [str(x)[:30] for x in (e5, e6, e7)])
    check("被拒后库哈希不变、零草稿", vault_canon_hash(ws4) == before4)

    # 5) 模型失败 / 依据造假
    ws5 = make_workspace(Path(tmp) / "I5")
    e8 = expect_raises(lambda: wb.create_batch(
        ws5["root"], str(ws5["docx"]), str(ws5["templates"]),
        book_name="雾港纪年", vault=str(ws5["vault"]), client=StubClient(fail=True)))
    check("模型调用失败 → 起批报错、不留批次", e8 is not None
          and not (ws5["root"] / "data" / "writeback").exists())
    fake_basis = [dict(DEFAULT_LIST[1], basis=[
        {"chapter": "第一章 潮声", "paragraph": 99, "quote": "这句原文根本不存在"}])]
    m5 = wb.create_batch(ws5["root"], str(ws5["docx"]), str(ws5["templates"]),
                         book_name="雾港纪年", vault=str(ws5["vault"]),
                         client=StubClient(items=fake_basis))
    it5 = m5["items"][0]
    check("模型编造引文 → 依据被丢弃并计数",
          it5["basis"] == [] and it5["basis_dropped"] >= 1,
          (it5["basis"], it5["basis_dropped"]))


# ---------------------------------------------------------------- 只读库辅助

def test_vault_helpers(tmp):
    print("[V] 库只读参考（双链解析 / 搜索 / 同类别 / 索引页 / 路径越界）")
    ws = make_workspace(Path(tmp) / "V")
    stub = StubClient()
    m = wb.create_batch(ws["root"], str(ws["docx"]), str(ws["templates"]),
                        book_name="雾港纪年", vault=str(ws["vault"]), client=stub)
    batch = m["batch_id"]
    sel = item_by_name(m, "塞尔·兰")
    hit = wb.resolve_vault_target(ws["vault"], "塞尔")
    check("别名解析到现库词条", hit and hit["path"].endswith("塞尔·兰.md"), hit)
    hit2 = wb.resolve_vault_target(ws["vault"], "雾港纪年")
    check("书名解析到官方作品词条", hit2 and "canon-b" in hit2["path"], hit2)
    word = wb.search_vault(ws["vault"], "灯塔")
    check("全库搜索命中正文", any("塞尔·兰.md" in r["path"] for r in word), word[:2])
    ctx = wb.vault_context(ws["vault"], sel, canonical_dirs=["canon-a", "canon-b"],
                           exclude_dirs=["ai-sandbox"], index_dir="index-pages")
    check("同类别已有含角色词条",
          any("塞尔·兰.md" in x["path"] for x in ctx["same_category"]), ctx["same_category"][:2])
    check("索引页入口列出官方角色索引",
          any(x["name"] == "官方角色索引" for x in ctx["indexes"]), ctx["indexes"][:3])
    check("补充条目带现库词条全文（只读）",
          ctx["existing"] and "塞尔·兰" in ctx["existing"]["content"])
    e = expect_raises(lambda: wb.read_vault_page(ws["vault"], "../config/system.yaml"))
    check("反例·库页路径越界 → 报错", e is not None)
    check("通过/驳回/改草稿前均未写库", not (
        ws["vault"] / "ai-sandbox" / "writeback").exists())


def main():
    tmp = tempfile.mkdtemp(prefix="nf_writeback_")
    try:
        test_template_recheck(tmp)
        test_full_flow(tmp)
        test_zero_write(tmp)
        test_vault_helpers(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n结果：PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项：" + "；".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
