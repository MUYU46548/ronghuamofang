# -*- coding: utf-8 -*-
"""存量资料 → 候选词条（2026-12-05）—— 零 token、确定性，只摊候选不写库。

## 为什么要它

`vault-plan` 能说清“哪些算资料、哪些重复、哪些打架”，但下一步仍然卡着：
作者手上是一堆散文件，不是 `setting.json`，而 `setting-export` 只认设定集。
这一层把**资料文件**变成**候选词条草稿**：一条资料 → 一条候选，带来源路径与摘录。

## 它故意“笨”

- 分类只按路径/标题/开头的关键词（角色/人物、地点/场景、势力/组织、体系/规则），
  猜不出就归“设定”——**不调模型**，因为“机器猜这文件是什么”本来就该由人纠正；
- 同名只保留最长的一份，其余记成“另见”（不合并内容：合并是作者的活）；
- 每条都带 `status: 候选` 与 `source:` ——搬进库前一眼能看出“这是没审过的”；
- 写入只走 `setting_export` 的**同一套落地口径**（Obsidian 沙盒 / 兼容 Markdown 目录），
  不新开第二条写盘路径。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from utils.vault_inventory import collect

#: 路径/标题关键词 → 分类（顺序有意义：先匹配的先用）
CAT_RULES = (
    ("角色", ("角色", "人物", "character", "cast")),
    ("地点", ("地点", "场景", "location", "place")),
    ("势力", ("势力", "组织", "派系", "faction", "guild")),
    ("体系", ("体系", "规则", "设定", "世界观", "system", "rule", "lore")),
)
DEFAULT_CAT = "设定"
EXCERPT = 160


def classify(rel: str, title: str, head: str) -> str:
    """分类：**先看路径与标题**，都没有线索才看正文开头。

    为什么分两遍：正文里提到“角色/地点”是常事（一句话里就能出现三个词），
    拿它当第一依据会把整库都判成同一类 —— 路径与标题才是人放的分类意图。
    """
    for hay in (("%s %s" % (rel, title)).lower(), (head or "").lower()):
        for cat, keys in CAT_RULES:
            for k in keys:
                if k in hay:
                    return cat
    return DEFAULT_CAT


def stable_id(source: str) -> str:
    """来源路径 → 稳定 id（前 12 位）。

    抄的是 Obsidian 官方 importer 的做法：**Source ID** 让“导入过的东西”在改名/移动后
    还能被认出来，重复导入不产生副本（`obsidian-importer` 2.2.0 的发布说明原话：
    "Source IDs help recognize imported notes after they are moved or renamed"）。
    我们也需要它：作者的库会一直改名、搬目录。
    """
    return hashlib.sha1(str(source).encode("utf-8")).hexdigest()[:12]


def build_candidates(root_dir, classify_model=None) -> Dict[str, Any]:
    """资料文件 → 候选词条。只读。

    `classify_model`：可选，签名 `(items) -> {source: cat}`；给了就用它覆盖关键词分类，
    并在候选里标 `classified_by: model`（作者问卷 Q2=B：暂时用模型分类，
    但必须标明是模型判的、且能一键退回关键词）。
    """
    items = [i for i in collect(root_dir) if i.get("ok") and not i.get("meta")]
    cands: List[Dict[str, Any]] = []
    for it in items:
        rel = it.get("rel") or it.get("path")
        title = (it.get("title") or it.get("stem") or "").strip()
        head = (it.get("head") or "").strip()
        cands.append({
            "cat": classify(rel, title, head),
            "name": title,
            "source": rel,
            "id": stable_id(rel),
            "chars": it.get("chars", 0),
            "excerpt": head[:EXCERPT],
            "classified_by": "keyword",
        })

    if classify_model is not None:
        try:
            got = classify_model([{"source": c["source"], "name": c["name"],
                                   "excerpt": c["excerpt"]} for c in cands]) or {}
            for c in cands:
                v = got.get(c["source"]) or got.get(c["name"])
                if v in ("角色", "地点", "势力", "体系", "设定"):
                    if v != c["cat"]:
                        c["keyword_cat"] = c["cat"]
                    c["cat"] = v
                    c["classified_by"] = "model"
        except Exception as e:                                 # noqa: BLE001
            return {"root": str(Path(root_dir)), "files": len(items), "candidates": [],
                    "by_cat": {}, "error": "模型分类失败（%s: %s）—— 已中止，"
                    "没退回关键词、也没写任何文件" % (type(e).__name__, str(e)[:120])}

    # 同名同类：留最长的一份，其余记成“另见”（不合并内容）
    kept: Dict[tuple, Dict[str, Any]] = {}
    for c in cands:
        key = (c["cat"], c["name"])
        cur = kept.get(key)
        if cur is None:
            kept[key] = dict(c, also=[], sources=[c["source"]])
            continue
        if c["chars"] > cur["chars"]:
            old = {"source": cur["source"], "chars": cur["chars"]}
            cur.update({k: c[k] for k in ("chars", "excerpt", "source", "id",
                                          "classified_by")})
            cur["also"] = cur["also"] + [old]
        else:
            cur["also"].append({"source": c["source"], "chars": c["chars"]})
        cur["sources"].append(c["source"])
    out = sorted(kept.values(), key=lambda x: (x["cat"], -x["chars"], x["name"]))
    return {"root": str(Path(root_dir)), "files": len(items),
            "candidates": out, "by_cat": _count(out)}


def _parse_model_cats(text: str) -> Dict[str, str]:
    """从模型回执里抠出 {名称或来源: 分类}。抠不出来就返回空（调用方据此回落关键词）。"""
    raw = (text or "").strip()
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except Exception:                                          # noqa: BLE001
        return {}
    out: Dict[str, str] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, str) and v.strip() in ("角色", "地点", "势力", "体系", "设定"):
                out[str(k).strip()] = v.strip()
    return out


MODEL_BATCH = 30
MODEL_SYSTEM = (
    "你是中文小说的设定整理助手。用户会给你一批资料文件的“文件名 + 开头片段”，"
    "请判断每份资料属于哪一类：角色 / 地点 / 势力 / 体系 / 设定。"
    "只输出一个 JSON 对象：{\"名称\": \"分类\"}，不要解释、不要代码围栏。"
    "判断不了就用“设定”。"
)


def model_classifier(root=".", batch_size: int = MODEL_BATCH):
    """造一个“用模型分类”的函数（作者问卷 Q2=B：暂时用模型，等更好的办法）。

    - 每批一次调用（默认 30 份/批），成本 = 批数；
    - 模型判的会在候选里标 `classified_by: model`，作者一眼能看出这条不是关键词判的；
    - 调用失败/回执抠不出 JSON → **整次中止并报错**，不悄悄退回关键词
      （静默降级 = 作者以为用了模型，其实没有）。
    """
    def _fn(items: List[Dict[str, Any]]) -> Dict[str, str]:
        from utils.book_extract.llm import make_call
        from utils.config_io import load_config_yaml
        from utils.llm_client import make_client
        cfg = load_config_yaml("config/system.yaml")
        client = make_client(cfg, "default")
        call = make_call(client, max_tokens=1200, system=MODEL_SYSTEM)
        out: Dict[str, str] = {}
        for i in range(0, len(items), batch_size):
            chunk = items[i:i + batch_size]
            lines = ["%d. 文件：%s；开头：%s"
                     % (j + 1, it.get("source") or it.get("name"),
                        (it.get("excerpt") or "").replace("\n", " ")[:80])
                     for j, it in enumerate(chunk)]
            prompt = ("给下面 %d 份资料分类，输出 JSON 对象（键用文件名）：\n\n"
                      % len(chunk)) + "\n".join(lines)
            text = call(prompt)
            got = _parse_model_cats(text)
            if not got:
                raise RuntimeError("模型回执里抠不出分类 JSON（第 %d 批）" % (i // batch_size + 1))
            for it in chunk:
                name = str(it.get("name") or "")
                src = str(it.get("source") or "")
                if got.get(src):
                    out[src] = got[src]
                elif got.get(name):
                    out[name] = got[name]
        return out
    return _fn

def _sha_of(p: Path) -> str:
    """盘上文件的 sha256（读不到返回空串 → 当作“不知道”，宁可覆盖前备份）。"""
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        return ""


def _count(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    d: Dict[str, int] = {}
    for r in rows:
        d[r["cat"]] = d.get(r["cat"], 0) + 1
    return d


def render_candidate(c: Dict[str, Any], book: str = "") -> str:
    """候选条目 Markdown。`status: 候选` 是给作者看的：还没审过。"""
    head = [
        "---", "title: %s" % c["name"], "category: %s" % c["cat"],
        "status: 候选", "source: %s" % c["source"],
        # 稳定 id（抄 obsidian-importer 的 Source ID）：主文件改名/搬目录后仍认得出，
        # 重复导出不会因为它换了名字就多出一份。
        "rhmf_id: %s" % (c.get("id") or stable_id(c["source"])),
        "book: %s" % (book or "（未命名书）"), "---", "", "# %s" % c["name"], "",
        ("- **分类**：%s（**模型判的**，可能不准，以你为准）" % c["cat"]
         if c.get("classified_by") == "model" else
         "- **分类**：%s（按路径/标题关键词判的，可能不准，以你为准）" % c["cat"]),
        "- **来源**：%s（%d 字）" % (c["source"], c["chars"]),
    ]
    if c.get("excerpt"):
        head += ["", "> " + c["excerpt"].replace("\n", " ")]
    if c.get("also"):
        head += ["", "另见（同名同类的其它文件，内容未合并）："]
        head += ["- %s（%d 字）" % (a["source"], a["chars"]) for a in c["also"]]
    return "\n".join(head) + "\n"


def write_candidates(root_dir, target: Dict[str, Any], dry_run: bool = True,
                     book: str = "", batch_size: int = 0,
                     classify_model=None) -> Dict[str, Any]:
    """把候选写到 target（`setting_export.resolve_target` 的结果）。

    `batch_size > 0` 时按批次分目录（`批次-01/`），并把这些行并进台账（`候选清单.json`）
    —— 台账跟文件同生共死，清掉目录就一起没，不留“幽灵待审”。
    """
    built = build_candidates(root_dir, classify_model=classify_model)
    written: List[Dict[str, str]] = []
    skipped: List[Dict[str, str]] = []
    if not target.get("ok"):
        return {"built": built, "written": written, "skipped": skipped,
                "error": target.get("error", "")}
    base = Path(target["dir"])
    size = max(0, int(batch_size or 0))
    batch_rows: Dict[str, List[Dict[str, str]]] = {}

    # 抄 obsidian-importer 另一条规矩：**你在 Obsidian 里改过的，不要覆盖**。
    # 判据：清单里记着“上次我们写进去的 sha”；现在盘上的 sha 不一样 = 你动过。
    known = {}
    try:
        from utils.vault_review import load as _load_ledger
        known = {i.get("id"): i for i in (_load_ledger(base).get("items") or []) if i.get("id")}
    except Exception:                                          # noqa: BLE001
        known = {}

    for n, c in enumerate(built["candidates"]):
        bdir = base
        bid = ""
        if size:
            bid = "批次-%02d" % (n // size + 1)
            bdir = base / bid
        fn = "候选·%s·%s.md" % (c["cat"], re.sub(r"[\\/:*?\"<>|\n\r\t]+", "_", c["name"]))
        p = bdir / fn
        text = render_candidate(c, book=book)
        new_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        row = known.get(c.get("id") or stable_id(c["source"])) or {}
        if p.exists() and row.get("file_sha") and row["file_sha"] != _sha_of(p):
            skipped.append({"cat": c["cat"], "name": c["name"], "path": str(p),
                            "why": "你在笔记里改过这一份，没覆盖"})
            written.append({"cat": c["cat"], "name": c["name"], "source": c["source"],
                            "path": str(p), "batch": bid, "skipped": "edited"})
            continue
        written.append({"cat": c["cat"], "name": c["name"], "source": c["source"],
                        "path": str(p), "batch": bid, "file_sha": new_sha})
        batch_rows.setdefault(bid, []).append(
            {"cat": c["cat"], "name": c["name"], "source": c["source"],
             "file": str(p), "id": c.get("id") or stable_id(c["source"]),
             "file_sha": new_sha})
        if dry_run:
            continue
        bdir.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")

    ledger = {}
    if size and not dry_run:
        from utils.vault_review import merge_batch
        for bid, rows in batch_rows.items():
            ledger[bid] = merge_batch(base, bid, rows, dry_run=False)
    return {"built": built, "written": written, "skipped": skipped,
            "dry_run": bool(dry_run), "batch_size": size, "ledger": ledger,
            # 把“实际落到哪个目录”回给调用方：审核清单在**导出目录**里，
            # 界面拿源目录去读清单会读不到（2026-12-05 截图时发现）。
            "target": {"mode": target.get("mode"), "dir": str(base)}}


def format_report(res: Dict[str, Any]) -> str:
    built = res.get("built") or {}
    rows = built.get("candidates") or []
    out = ["存量资料 → 候选词条：%s" % built.get("root", ""),
           "  资料 %d 个文件 → 候选 %d 条（%s）"
           % (built.get("files", 0), len(rows),
              "、".join("%s %d" % (k, v) for k, v in sorted((built.get("by_cat") or {}).items()))
              or "无")]
    for c in rows[:14]:
        extra = ("（另见 %d 份）" % len(c["also"])) if c.get("also") else ""
        out.append("    · [%s] %s ← %s%s" % (c["cat"], c["name"], c["source"], extra))
    if len(rows) > 14:
        out.append("    … 另有 %d 条" % (len(rows) - 14))
    if res.get("error"):
        out.append("  ⚠ 不能写：%s" % res["error"])
    elif res.get("dry_run"):
        out.append("  （dry-run：只列不写；加 --write 才落到目录里）")
    else:
        out.append("  已写 %d 个候选文件（status: 候选，搬进库前请自己过一遍）"
                   % len(res.get("written") or []))
        led = res.get("ledger") or {}
        if led:
            out.append("  台账：%d 批 · 待审 %d 条"
                       % (len(led), sum(int(v.get("added", 0)) for v in led.values())))
    return "\n".join(out)
