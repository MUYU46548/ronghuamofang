# -*- coding: utf-8 -*-
"""阶段 1 raw 分批 + 增量（P2，2026-12-27）自检。

钉住：
| 编号 | 判据 |
|---|---|
| B1 | 多篇合计超内联上限 → 按文件分批，累计稿逐批续写，最后完整落盘 |
| B2 | 只新增素材 → 只把新增篇送到模型；旧篇标 incremental，不重读 |
| B3 | 只有判否变化、没有新素材 → 不调用模型，不重写设定集 |
| B4 | 改内容/删素材 → 自动退回全量（不能拿旧累计稿蒙混） |
| B5 | 清指纹（触发重归并）→ 不走增量，全量重跑 |
| B6 | 中途一批失败 → 旧设定集不动；已送/未送在回执里如实分开 |
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

PASS, FAIL = [], []
CN = "一二三四五"


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


class Prog:
    def __init__(self):
        self.done = []
        self.failed = []

    def mark_stage_done(self, n):
        self.done.append(n)

    def set_stage(self, n, status, **kw):
        if status == "failed":
            self.failed.append(kw.get("error") or "")


class PauseCost:
    """记账后返回熔断；验证分批阶段不会一路烧过 token 闸门。"""

    def charge_cost(self, run_id, stage, chapter, result):
        return "pause"

    def status_detail(self, run_id=None, **kw):
        return {"state": "pause", "spent_yuan": 0.0, "tokens": 10,
                "reason": "tokens_total", "message": "测试熔断"}

    def spent(self, run_id=None):
        return 0.0


def make_project(prefix, count, fill=1200):
    """虚构项目：count 篇角色素材，每篇 > fill 字符；返回 (tmp, raw)。"""
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    raw = tmp / "materials" / "raw"
    raw.mkdir(parents=True)
    (tmp / "data").mkdir()
    shutil.copytree(REPO / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "factory", "reference"))
    for i in range(count):
        name = "角色" + CN[i] + ".md"
        marker = "P2_MARK_%s_%d" % (CN[i], i)
        body = "# 角色：角色%s\n\n%s\n%s\n" % (
            CN[i], marker, (CN[i] * fill))
        (raw / name).write_text(body, encoding="utf-8")
    return tmp, raw


class P2Client:
    """离线假模型：按任务里的 path_setting 落完整设定；可在第 N 批模拟失败。"""

    def __init__(self, fail_batch=None, drop_names=None):
        self.fail_batch = fail_batch
        self.drop_names = set(drop_names or ())
        self.task_bodies = []
        self.wrote = 0
        self.ran = 0

    def write_task(self, task_dir, name, body):
        self.wrote += 1
        p = Path(task_dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
        self.task_bodies.append(body)
        return p

    def run_task(self, task_file, **kw):
        self.ran += 1
        body = Path(task_file).read_text(encoding="utf-8")
        m = re.search(r"这是第\s+(\d+)\s+批", body)
        batch_no = int(m.group(1)) if m else 1
        if self.fail_batch and batch_no == self.fail_batch:
            return {"exit_code": 1, "stdout_tail": "", "stderr_tail":
                    "模拟第 %d 批失败" % batch_no, "tokens": 0,
                    "tokens_out": 0, "cost_yuan": 0.0, "requests": 1}
        out_m = re.search(r"^将设定集写入文件[:：]\s*(.+?)\s*$", body, re.M)
        man_m = re.search(r"^- 素材清单[:：]\s*(.+?)\s*$", body, re.M)
        if not out_m or not man_m:
            return {"exit_code": 1, "stdout_tail": "", "stderr_tail":
                    "任务缺少设定集路径/素材清单: %s" % task_file, "tokens": 0,
                    "tokens_out": 0, "cost_yuan": 0.0, "requests": 1}
        out = Path(out_m.group(1).strip())
        manifest = json.loads(Path(man_m.group(1).strip()).read_text(encoding="utf-8"))
        data = {"characters": [],
                "world": {"locations": [], "factions": [], "magic_system": [], "items": []},
                "plot_fragments": [], "timeline": [],
                "_meta": {"version": 1, "generated_from": ["p2-test"], "vault_readonly": True}}
        base_m = re.search(
            r"^- 上一轮/上一批累计稿[^\n]*?[:：]\s*(.+?)\s*$", body, re.M)
        if base_m:
            bp = Path(base_m.group(1).strip())
            if bp.exists():
                data = json.loads(bp.read_text(encoding="utf-8"))
        chars = list(data.get("characters") or [])
        names = {str(c.get("name") or "") for c in chars if isinstance(c, dict)}
        for it in manifest.get("materials") or []:
            name = str(it.get("name") or Path(str(it.get("rel") or "")).stem)
            if name in names:
                continue
            chars.append({"id": "c%d" % (len(chars) + 1), "name": name, "role": "角色",
                          "traits": [], "relations": [], "source": it.get("rel") or name})
            names.add(name)
        if self.drop_names:
            chars = [c for c in chars
                     if str((c or {}).get("name") or "") not in self.drop_names]
        data["characters"] = chars
        data.setdefault("world", {"locations": [], "factions": [], "magic_system": [],
                                  "items": []})
        data["plot_fragments"] = data.get("plot_fragments") or []
        data["timeline"] = data.get("timeline") or []
        data.setdefault("_meta", {"version": 1, "generated_from": ["p2-test"],
                                  "vault_readonly": True})
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"exit_code": 0, "stdout_tail": "", "stderr_tail": "", "tokens": 0,
                "tokens_out": 0, "cost_yuan": 0.0, "requests": 1}


def run_one(tmp, client, run_id, cost=None, cleanup=False):
    import stage1_consolidate as s1
    p = Prog()
    ok, msg = s1.run_stage(
        {}, {"materials": {"use_scraps": False}, "vault": {}, "book": {}},
        p, None, cost, client=client,
        task_dir=str(tmp / "data" / "state" / "tasks"),
        run_id=run_id, with_scraps=False, cleanup=cleanup)
    return ok, msg, p


def chars_of(tmp):
    data = json.loads((tmp / "data" / "setting" / "setting.json").read_text(encoding="utf-8"))
    return {str(c.get("name") or "") for c in data.get("characters") or []}


def main():
    import utils.llm_client as llm
    from utils import material_ledger as ml

    old_limit = llm.INLINE_CHAR_LIMIT
    llm.INLINE_CHAR_LIMIT = 4000              # 制造“多篇超限”，让分批真的发生
    tmp = raw = None
    cwd = os.getcwd()
    try:
        # ---------------- B1/B2/B3/B4/B5：一条连续素材流 ----------------
        tmp, raw = make_project("nf_p2_", 3)
        os.chdir(tmp)
        proj = {"materials": {"use_scraps": False}, "vault": {}, "book": {}}
        rdir = tmp / "data" / "setting"

        print("\n[B1] 多篇超限 → 按文件分批，累计稿逐批续写")
        c1 = P2Client()
        ok, msg, p = run_one(tmp, c1, "p2-b1")
        check("B1 初跑 stage1 完成", ok, msg)
        check("B1 真的分成多批", c1.ran >= 2 and c1.wrote >= 2, (c1.wrote, c1.ran))
        chars = chars_of(tmp)
        check("B1 最终设定集含三篇素材累计的角色",
              {"角色一", "角色二", "角色三"} <= chars, chars)
        check("B1 首批没有累计稿，后续批有累计稿输入",
              "上一轮/上一批累计稿" not in c1.task_bodies[0]
              and any("上一轮/上一批累计稿" in b for b in c1.task_bodies[1:]))
        check("B1 后续批的累计稿指向前一批输出",
              any("batch_01.json" in b for b in c1.task_bodies[1:]))
        rc = ml.load_receipt(tmp)
        check("B1 回执记录批次与 full 模式",
              rc.get("ok") is True and rc.get("mode") == "full"
              and int(rc.get("batches") or 0) >= 2, (rc.get("mode"), rc.get("batches")))
        rs = ml.receipt_summary(rc)
        check("B1 界面摘要带 mode / batches / incremental",
              rs.get("mode") == "full" and rs.get("batches") == rc.get("batches")
              and rs.get("incremental") is False,
              (rs.get("mode"), rs.get("batches"), rs.get("incremental")))
        man = json.loads((rdir / "materials_manifest.json").read_text(encoding="utf-8"))
        check("B1 全局指纹只在成功后写入", bool(man.get("_fingerprint")))
        st = json.loads((rdir / "stage1_state.json").read_text(encoding="utf-8"))
        check("B1 增量状态记录三篇 sha 与设定集 sha",
              len(st.get("shas") or []) == 3
              and st.get("setting_sha256") == ml.sha256_file(rdir / "setting.json"),
              (len(st.get("shas") or []), st.get("setting_sha256")))

        print("\n[B2] 只新增一篇 → 只送新增篇；旧篇增量不重读")
        (raw / "角色四.md").write_text("# 角色：角色四\n\nP2_ADDED_FOUR\n",
                                       encoding="utf-8")
        c2 = P2Client()
        ok, msg, p = run_one(tmp, c2, "p2-b2")
        check("B2 增量跑完成", ok, msg)
        check("B2 新增一篇只调用一次模型", c2.ran == 1, c2.ran)
        body2 = c2.task_bodies[0] if c2.task_bodies else ""
        check("B2 本次任务以旧设定集为累计稿",
              "上一轮/上一批累计稿" in body2 and "setting.json" in body2)
        check("B2 任务里不再列旧素材，只列新增素材",
              "角色四.md" in body2
              and all(x not in body2 for x in ("角色一.md", "角色二.md", "角色三.md")),
              body2[:260])
        batch_man = json.loads((rdir / "stage1_batches" /
                                "batch_01_manifest.json").read_text(encoding="utf-8"))
        check("B2 本批清单只有新增篇",
              [x.get("rel") for x in batch_man.get("materials") or []] == ["角色四.md"],
              [x.get("rel") for x in batch_man.get("materials") or []])
        check("B2 最终设定集保留旧角色并新增角色四",
              {"角色一", "角色二", "角色三", "角色四"} <= chars_of(tmp),
              chars_of(tmp))
        rc = ml.load_receipt(tmp)
        items = {it["name"]: it for it in rc.get("items") or []}
        check("B2 回执：旧篇 incremental、新篇 pending",
              rc.get("mode") == "incremental" and rc.get("incremental") is True
              and items.get("角色四.md", {}).get("status") == "pending"
              and all(items.get(n, {}).get("status") == "incremental"
                      for n in ("角色一.md", "角色二.md", "角色三.md")),
              {k: v.get("status") for k, v in items.items()})
        check("B2 计数分开：进模型 1 / 增量 3",
              rc.get("counts", {}).get("pending") == 1
              and rc.get("counts", {}).get("incremental") == 3, rc.get("counts"))
        rs2 = ml.receipt_summary(rc)
        check("B2 界面摘要告诉作者这是增量",
              rs2.get("mode") == "incremental" and rs2.get("incremental") is True
              and rs2.get("batches") == 1,
              (rs2.get("mode"), rs2.get("incremental"), rs2.get("batches")))

        print("\n[B3] 只有判否变化、没有新增 → 不调用模型")
        before_setting = (rdir / "setting.json").read_bytes()
        sha_one = ml.sha256_file(raw / "角色一.md")
        ml.decide(tmp, [sha_one], "reject", "测试判否，不读它",
                  names={sha_one: "角色一.md"})
        c3 = P2Client()
        ok, msg, p = run_one(tmp, c3, "p2-b3")
        check("B3 判否变化无需模型", ok and c3.ran == 0, (msg, c3.ran))
        check("B3 设定集字节原样不动",
              (rdir / "setting.json").read_bytes() == before_setting)
        rc = ml.load_receipt(tmp)
        items = {it["name"]: it for it in rc.get("items") or []}
        check("B3 回执标为增量空转且分开 rejected/incremental",
              rc.get("mode") == "incremental-noop" and rc.get("reused") is True
              and items.get("角色一.md", {}).get("status") == "rejected"
              and items.get("角色二.md", {}).get("status") == "incremental",
              (rc.get("mode"), {k: v.get("status") for k, v in items.items()}))
        rs3 = ml.receipt_summary(rc)
        check("B3 摘要把空转原因带给界面",
              rs3.get("reused") is True
              and "没有新增素材" in (rs3.get("reuse_reason") or ""),
              rs3.get("reuse_reason"))

        print("\n[B4] 改了旧素材 → 自动退回全量，不能拿旧累计稿蒙混")
        with open(raw / "角色二.md", "a", encoding="utf-8") as f:
            f.write("\nP2_CHANGED_TWO\n")
        c4 = P2Client()
        ok, msg, p = run_one(tmp, c4, "p2-b4")
        check("B4 改动素材后全量跑完成", ok, msg)
        rc = ml.load_receipt(tmp)
        check("B4 模式=full，所有活跃素材重新进模型，没有 incremental",
              rc.get("mode") == "full" and rc.get("incremental") is False
              and rc.get("counts", {}).get("pending") == 3
              and rc.get("counts", {}).get("incremental") == 0, rc.get("counts"))
        check("B4 最终设定集只剩当前活跃素材（被否的旧角色不复活）",
              {"角色二", "角色三", "角色四"} <= chars_of(tmp)
              and "角色一" not in chars_of(tmp), chars_of(tmp))

        print("\n[B5] 清指纹 → 不走增量，全量重跑")
        (raw / "角色五.md").write_text("# 角色：角色五\n\nP2_ADDED_FIVE\n",
                                       encoding="utf-8")
        man_path = rdir / "materials_manifest.json"
        man = json.loads(man_path.read_text(encoding="utf-8"))
        man["_fingerprint"] = None
        man_path.write_text(json.dumps(man, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        c5 = P2Client()
        ok, msg, p = run_one(tmp, c5, "p2-b5")
        rc = ml.load_receipt(tmp)
        check("B5 清指纹后即使有状态也走全量",
              ok and rc.get("mode") == "full"
              and rc.get("counts", {}).get("pending") == 4
              and rc.get("counts", {}).get("incremental") == 0,
              (msg, rc.get("mode"), rc.get("counts")))
        check("B5 新篇与旧篇一起重跑并都落到设定集",
              {"角色二", "角色三", "角色四", "角色五"} <= chars_of(tmp),
              chars_of(tmp))

        print("\n[B5b] 旧条目必留校验：本批输出漏掉旧角色 → 失败，不落盘")
        (raw / "角色六.md").write_text("# 角色：角色六\n\nP2_ADDED_SIX\n",
                                       encoding="utf-8")
        keep_before = (rdir / "setting.json").read_bytes()
        c_keep = P2Client(drop_names={"角色二"})
        ok_keep, msg_keep, _p = run_one(tmp, c_keep, "p2-b5b")
        check("B5b 模型漏掉旧角色 → 整轮失败",
              (not ok_keep) and "旧条目未保留" in msg_keep
              and "角色二" in msg_keep, msg_keep)
        check("B5b 漏条时旧设定集不落盘",
              (rdir / "setting.json").read_bytes() == keep_before)
        check("B5b 漏条时新素材不落进设定集", "角色六" not in chars_of(tmp))
        rck = ml.load_receipt(tmp)
        check("B5b 回执点名漏掉的旧角色",
              rck.get("ok") is False and "角色二" in (rck.get("error") or ""),
              rck.get("error"))

        print("\n[B6] 中途一批失败 → 旧设定集不半写，回执分开“已送/未送”")
        tmp_fail, raw_fail = make_project("nf_p2fail_", 3)
        try:
            os.chdir(tmp_fail)
            rdir_f = tmp_fail / "data" / "setting"
            rdir_f.mkdir(parents=True, exist_ok=True)
            old = {"characters": [{"id": "old", "name": "旧设定", "role": "主角",
                                   "traits": [], "relations": []}],
                   "world": {"locations": [], "factions": [], "magic_system": [],
                             "items": []},
                   "plot_fragments": [], "timeline": [],
                   "_meta": {"version": 1, "generated_from": ["old"]}}
            old_bytes = (json.dumps(old, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            (rdir_f / "setting.json").write_bytes(old_bytes)
            man_old = {"count": 0, "materials": [], "_fingerprint": "old-manifest"}
            (rdir_f / "materials_manifest.json").write_text(
                json.dumps(man_old, ensure_ascii=False), encoding="utf-8")
            cf = P2Client(fail_batch=2)
            okf, msgf, pf = run_one(tmp_fail, cf, "p2-b6")
            check("B6 第二批失败 → 整轮失败", (not okf)
                  and "第 2 批" in msgf, msgf)
            check("B6 旧设定集字节完全不动",
                  (rdir_f / "setting.json").read_bytes() == old_bytes)
            check("B6 全局 manifest 不被失败覆盖（下次不会误判复用）",
                  json.loads((rdir_f / "materials_manifest.json").read_text(
                      encoding="utf-8")).get("_fingerprint") == "old-manifest")
            check("B6 没有写出成功状态", not (rdir_f / "stage1_state.json").exists())
            rcf = ml.load_receipt(tmp_fail)
            items_f = {it["name"]: it for it in rcf.get("items") or []}
            sts_f = [it.get("status") for it in rcf.get("items") or []]
            check("B6 回执：已跑批保持 pending，后续批 not_run",
                  rcf.get("ok") is False and rcf.get("batches") == 1
                  and sts_f.count("pending") == 2
                  and sts_f.count("not_run") == 1,
                  (rcf.get("batches"), {k: v.get("status") for k, v in items_f.items()}))
            check("B6 失败批之前的批文件保留、失败批没有产出",
                  (rdir_f / "stage1_batches" / "batch_01.json").exists()
                  and not (rdir_f / "stage1_batches" / "batch_02.json").exists())

            print("\n[B6b] 批间断点续跑：复用上次已完成的批")
            check("B6b 失败前已完成的第 1 批留下续跑索引",
                  (rdir_f / "stage1_batches" / "batch_01_state.json").exists())
            stale_state = (rdir_f / "stage1_batches" / "batch_01_state.json").read_bytes()
            stale_batch = (rdir_f / "stage1_batches" / "batch_01.json").read_bytes()
            cf2 = P2Client()
            okr, msgr, _pr = run_one(tmp_fail, cf2, "p2-b6-resume")
            check("B6b 续跑完成", okr, msgr)
            check("B6b 只重跑失败批之后的批（复用第 1 批）",
                  cf2.ran == 2, cf2.ran)
            check("B6b 续跑的第一个任务就是第 2 批",
                  bool(cf2.task_bodies) and "这是第 2 批" in cf2.task_bodies[0],
                  (cf2.task_bodies[0][:120] if cf2.task_bodies else ""))
            rcf2 = ml.load_receipt(tmp_fail)
            check("B6b 回执标明复用 1 批且最终完成",
                  rcf2.get("ok") is True and rcf2.get("batches") == 3
                  and rcf2.get("resumed_batches") == 1
                  and rcf2.get("resumed_items") == 1,
                  (rcf2.get("batches"), rcf2.get("resumed_batches"),
                   rcf2.get("resumed_items")))
            check("B6b 最终设定集含三篇素材的角色",
                  {"角色一", "角色二", "角色三"} <= chars_of(tmp_fail),
                  chars_of(tmp_fail))
            check("B6b 成功后清掉续跑索引",
                  not list((rdir_f / "stage1_batches").glob("batch_*_state.json")))
            check("B6b 成功后换了批次 epoch",
                  (rdir_f / "stage1_batches" / ".epoch").exists())

            print("\n[B6c] 成功后即使旧续跑索引被留下，epoch 变了 → 仍重新调模型")
            man_after = json.loads(
                (rdir_f / "materials_manifest.json").read_text(encoding="utf-8"))
            man_after["_fingerprint"] = None
            (rdir_f / "materials_manifest.json").write_text(
                json.dumps(man_after, ensure_ascii=False), encoding="utf-8")
            (rdir_f / "stage1_batches" / "batch_01_state.json").write_bytes(stale_state)
            (rdir_f / "stage1_batches" / "batch_01.json").write_bytes(stale_batch)
            c_again = P2Client()
            ok_again, msg_again, _pa = run_one(tmp_fail, c_again, "p2-b6-again")
            check("B6c 残留旧状态也不复用，三批都重新调用",
                  ok_again and c_again.ran == 3,
                  (msg_again, c_again.ran))
        finally:
            os.chdir(tmp)
            shutil.rmtree(tmp_fail, ignore_errors=True)

        print("\n[B7] 分批中途触到预算闸门 → 停止，不落盘")
        tmp_p, raw_p = make_project("nf_p2pause_", 3)
        try:
            os.chdir(tmp_p)
            rdir_p = tmp_p / "data" / "setting"
            rdir_p.mkdir(parents=True, exist_ok=True)
            old_p = {"characters": [{"id": "old", "name": "旧设定", "role": "主角",
                                     "traits": [], "relations": []}],
                     "world": {"locations": [], "factions": [], "magic_system": [],
                               "items": []},
                     "plot_fragments": [], "timeline": [],
                     "_meta": {"version": 1, "generated_from": ["old"]}}
            old_p_bytes = (json.dumps(old_p, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            (rdir_p / "setting.json").write_bytes(old_p_bytes)
            cp = P2Client()
            okp, msgp, pp = run_one(tmp_p, cp, "p2-b7", cost=PauseCost())
            check("B7 预算熔断 → 整轮失败", (not okp) and "熔断" in msgp, msgp)
            check("B7 熔断后旧设定集不落盘",
                  (rdir_p / "setting.json").read_bytes() == old_p_bytes)
            check("B7 只跑熔断前那一批", cp.ran == 1, cp.ran)
            rcp = ml.load_receipt(tmp_p)
            check("B7 回执记熔断且未完成",
                  rcp.get("ok") is False and "熔断" in (rcp.get("error") or ""),
                  rcp.get("error"))
            check("B7 没写成功状态", not (rdir_p / "stage1_state.json").exists())
            check("B7 熔断前那批已落下续跑索引",
                  (rdir_p / "stage1_batches" / "batch_01_state.json").exists())

            print("\n[B7b] 熔断后恢复：复用熔断前那批继续跑")
            cr = P2Client()
            okr, msgr, _pr = run_one(tmp_p, cr, "p2-b7-resume")
            check("B7b 恢复运行完成", okr, msgr)
            check("B7b 只跑后面的两批（复用第 1 批）",
                  cr.ran == 2, cr.ran)
            rcpr = ml.load_receipt(tmp_p)
            check("B7b 回执标明复用 1 批",
                  rcpr.get("ok") is True and rcpr.get("resumed_batches") == 1
                  and rcpr.get("resumed_items") == 1,
                  (rcpr.get("resumed_batches"), rcpr.get("resumed_items")))
            check("B7b 最终设定集含三篇素材的角色",
                  {"角色一", "角色二", "角色三"} <= chars_of(tmp_p),
                  chars_of(tmp_p))
        finally:
            os.chdir(tmp)
            shutil.rmtree(tmp_p, ignore_errors=True)

        print("\n[B8] 重新归并清理：按未否决素材重读，忽略旧 canon，成功后重冻 canon")
        tmp_c, raw_c = make_project("nf_p2clean_", 4)
        try:
            os.chdir(tmp_c)
            rdir_c = tmp_c / "data" / "setting"
            rdir_c.mkdir(parents=True, exist_ok=True)
            sha4 = ml.sha256_file(raw_c / "角色四.md")
            ml.decide(tmp_c, [sha4], "reject", "测试清理：不用它",
                      names={sha4: "角色四.md"})
            old_c = {
                "characters": [
                    {"id": "old1", "name": "角色四", "role": "角色",
                     "traits": [], "relations": []},
                    {"id": "old2", "name": "已定稿旧人", "role": "角色",
                     "traits": [], "relations": []},
                ],
                "world": {"locations": [], "factions": [], "magic_system": [],
                          "items": []},
                "plot_fragments": [], "timeline": [],
                "_meta": {"version": 1, "generated_from": ["old"]},
            }
            old_c_bytes = (json.dumps(old_c, ensure_ascii=False, indent=2)
                           + "\n").encode("utf-8")
            (rdir_c / "setting.json").write_bytes(old_c_bytes)
            (rdir_c / "canon.json").write_bytes(old_c_bytes)
            (rdir_c / "materials_manifest.json").write_text(
                json.dumps({"count": 0, "materials": [],
                            "_fingerprint": "old-canon-manifest"},
                           ensure_ascii=False), encoding="utf-8")

            cn = P2Client()
            ok_n, msg_n, _pn = run_one(tmp_c, cn, "p2-clean-normal")
            check("B8 普通全量归并：模型漏掉 canon 旧条目 → 失败",
                  (not ok_n) and "旧条目未保留" in msg_n
                  and "已定稿旧人" in msg_n, msg_n)
            check("B8 普通归并失败时设定集/canon 都不动",
                  (rdir_c / "setting.json").read_bytes() == old_c_bytes
                  and (rdir_c / "canon.json").read_bytes() == old_c_bytes)
            check("B8 普通归并的任务确实带了 canon",
                  any("canon.json" in b for b in cn.task_bodies))

            cc = P2Client()
            ok_c, msg_c, _pc = run_one(tmp_c, cc, "p2-clean", cleanup=True)
            check("B8 重新归并清理成功", ok_c, msg_c)
            rcc = ml.load_receipt(tmp_c)
            check("B8 回执标 cleanup、模式 full、三篇活跃素材都进模型",
                  rcc.get("ok") is True and rcc.get("cleanup") is True
                  and rcc.get("mode") == "full"
                  and rcc.get("counts", {}).get("pending") == 3,
                  (rcc.get("cleanup"), rcc.get("mode"), rcc.get("counts")))
            check("B8 cleanup 的任务不再带 canon 路径",
                  bool(cc.task_bodies)
                  and all("canon.json" not in b for b in cc.task_bodies))
            check("B8 清理后的设定集只剩当前未否决素材",
                  chars_of(tmp_c) == {"角色一", "角色二", "角色三"},
                  chars_of(tmp_c))
            canon_data = json.loads(
                (rdir_c / "canon.json").read_text(encoding="utf-8"))
            canon_names = {str(c.get("name") or "")
                           for c in canon_data.get("characters") or []
                           if isinstance(c, dict)}
            check("B8 清理后 canon 按新设定重冻（旧人/已否决都离开）",
                  {"角色一", "角色二", "角色三"} <= canon_names
                  and "已定稿旧人" not in canon_names
                  and "角色四" not in canon_names, canon_names)
            check("B8 摘要把 cleanup=true 带给界面",
                  ml.receipt_summary(rcc).get("cleanup") is True)
        finally:
            os.chdir(tmp)
            shutil.rmtree(tmp_c, ignore_errors=True)
    finally:
        llm.INLINE_CHAR_LIMIT = old_limit
        os.chdir(cwd)
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
