# -*- coding: utf-8 -*-
"""成品回写测试夹具（2026-12-27）。

专名一律取自 `ci/fictional-map.txt` 的虚构侧（雾港纪年宇宙：塞尔·兰 / 夏绾 /
雾港纪年 / 鲸民密室 / 织术者公约会），不抄任何真实素材。夹具在临时目录里现造：
- 成品 Word（python-docx 写，Heading 1 分章）
- 两份结构不同的模板（角色 / 地点）
- 一个最小知识库（canon-a / canon-b 两个正典目录 + index-pages 索引目录 + ai-sandbox 旧沙盒区）

目录名全部是新造的通用名（不抄本机真实库的目录结构）；真实目录结构写在
gitignored 的 `config/writeback.local.yaml` 里，测试里由 `write_local_config` 写进临时根。
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional


ROLE_TEMPLATE = """---
publish: true
tags:
- 模板文件
创建日期: null
编号:
---
> [!info] 提示
> 本页面是关于角色的词条。

# 角色信息

- 正式名称：
- 别名：
- 所属世界：

## 角色介绍

### 能力

### 关系

- `[[角色A]]`：关系说明
"""

PLACE_TEMPLATE = """---
publish: true
tags:
- 模板文件
时间: null
---
> [!abstract] 概述
> 请输入文本

# 地点概述

- 名称：
- 类别：
- 所在地：

# 结构设定

*描述外观与结构*

- 核心构造：
- 禁入区域：

# 其他资料
"""

BROKEN_TEMPLATE = "这不是一份模板：没有任何标题、字段或可填槽位。\n"

EXISTING_ROLE = """---
publish: true
tags:
- 新作
- 角色文档
创建日期: 2026-01-01
最后更新: 2026-01-01
aliases:
- 塞尔
---
> [!info] 提示
> 本页面是关于角色的词条。

# 角色信息

- 正式名称：塞尔·兰
- 别名：塞尔
- 所属世界：雾港

夏绾的旧友，守灯塔的人。
"""

EXISTING_BOOK = """---
publish: true
tags:
- 官方书籍
创建日期: 2026-01-01
---
# 概述

- 书名：雾港纪年
- 作者：守灯人
"""

EXISTING_PLACE = """---
publish: true
tags:
- 场景地点
---
# 概述

- 名称：鲸民密室
- 类别：建筑
"""

INDEX_ROLE = """---
publish: true
tags:
- 索引
---
# 角色池

- [[塞尔·兰]]
"""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_tree(paths: List[Path]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for base in paths:
        if base.is_file():
            out[str(base)] = sha256_bytes(base.read_bytes())
            continue
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file():
                out[p.relative_to(base).as_posix()] = sha256_bytes(p.read_bytes())
    return out


def build_docx(path: Path) -> Path:
    """成品 Word 夹具：两章、四段，含虚构名。"""
    import docx
    doc = docx.Document()
    doc.add_paragraph("雾港纪年")
    doc.add_heading("第一章 潮声", level=1)
    doc.add_paragraph("塞尔·兰站在雾港的码头上，手里握着一盏岚灯。他说灯从未熄灭。")
    doc.add_paragraph("夏绾从鲸民密室走出来，她告诉塞尔·兰：灯要熄了。")
    doc.add_heading("第二章 白蚀", level=1)
    doc.add_paragraph("织术者公约会的人围住了码头，塞尔·兰把岚灯举过头顶。")
    doc.add_paragraph("一个卖鱼的路人小声嘀咕着今天的潮水。")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def build_templates(template_dir: Path, include_broken: bool = False) -> Path:
    template_dir.mkdir(parents=True, exist_ok=True)
    (template_dir / "角色模板.md").write_text(ROLE_TEMPLATE, encoding="utf-8")
    (template_dir / "地点模板.md").write_text(PLACE_TEMPLATE, encoding="utf-8")
    if include_broken:
        (template_dir / "坏模板.md").write_text(BROKEN_TEMPLATE, encoding="utf-8")
    return template_dir


def build_vault(vault: Path) -> Path:
    (vault / "canon-a" / "人物").mkdir(parents=True, exist_ok=True)
    (vault / "canon-a" / "地点").mkdir(parents=True, exist_ok=True)
    (vault / "canon-b" / "书籍").mkdir(parents=True, exist_ok=True)
    (vault / "index-pages").mkdir(parents=True, exist_ok=True)
    (vault / "canon-a" / "人物" / "塞尔·兰.md").write_text(EXISTING_ROLE, encoding="utf-8")
    (vault / "canon-a" / "地点" / "鲸民密室.md").write_text(EXISTING_PLACE, encoding="utf-8")
    (vault / "canon-b" / "书籍" / "雾港纪年.md").write_text(EXISTING_BOOK, encoding="utf-8")
    (vault / "index-pages" / "官方角色索引.md").write_text(INDEX_ROLE, encoding="utf-8")
    # 一份旧沙盒目录（验证回写只新增自己的目录，不动旧区）
    old = vault / "ai-sandbox" / "old-zone" / "旧草稿.md"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("# 旧草稿\n\n不该被动到。\n", encoding="utf-8")
    return vault


LOCAL_CONFIG = """# 成品回写 · 本机目录设置（gitignored；测试用通用目录名）
writeback:
  sandbox_subdir: "ai-sandbox/writeback"
  canonical_dirs:
  - "canon-a"
  - "canon-b"
  exclude_dirs:
  - "ai-sandbox"
  index_dir: "index-pages"
"""


def write_local_config(root: Path) -> Path:
    p = Path(root) / "config" / "writeback.local.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(LOCAL_CONFIG, encoding="utf-8")
    return p


def make_workspace(base: Path, with_broken: bool = False) -> Dict[str, Any]:
    root = base / "wf"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config").mkdir(exist_ok=True)
    prompts = root / "prompts"
    prompts.mkdir(exist_ok=True)
    # 提示词是代码仓库资产（真实工作区里由 seedWorkspace 铺）；测试临时根里复制两份。
    repo_prompts = Path(__file__).resolve().parents[2] / "prompts"
    for name in ("writeback_list.md", "writeback_fill.md"):
        src = repo_prompts / name
        if src.is_file() and not (prompts / name).exists():
            (prompts / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    write_local_config(root)
    templates = build_templates(base / "templates", include_broken=with_broken)
    vault = build_vault(base / "vault")
    docx_path = build_docx(base / "无名的网格.docx")
    return {"root": root, "templates": templates, "vault": vault, "docx": docx_path}


DEFAULT_LIST = [
    {"name": "塞尔·兰", "category": "角色", "action": "supplement",
     "basis": [{"chapter": "第一章 潮声", "paragraph": 2,
                "quote": "塞尔·兰站在雾港的码头上，手里握着一盏岚灯。"}],
     "template": "角色模板.md", "reason": "主要角色，库里已有词条"},
    {"name": "夏绾", "category": "角色", "action": "new",
     "basis": [{"chapter": "第一章 潮声", "paragraph": 3,
                "quote": "夏绾从鲸民密室走出来，她告诉塞尔·兰：灯要熄了。"}],
     "template": "角色模板.md", "reason": "重要配角，库里没有词条"},
    {"name": "鲸民密室", "category": "地点", "action": "new",
     "basis": [{"chapter": "第一章 潮声", "paragraph": 3,
                "quote": "夏绾从鲸民密室走出来，她告诉塞尔·兰：灯要熄了。"}],
     "template": "地点模板.md", "reason": "重要场景"},
    {"name": "卖鱼的路人", "category": "角色", "action": "skip",
     "basis": [{"chapter": "第二章 白蚀", "paragraph": 5,
                "quote": "一个卖鱼的路人小声嘀咕着今天的潮水。"}],
     "template": "角色模板.md", "reason": "一次性路人"},
]


class StubClient:
    """离线假客户端：按任务名写回合法 JSON（清单 / 槽位值）。"""

    def __init__(self, items: Optional[List[Dict[str, Any]]] = None,
                 omit_slots: int = 1, fail: bool = False):
        self.items = items if items is not None else [dict(x) for x in DEFAULT_LIST]
        self.omit_slots = omit_slots
        self.fail = fail
        self.calls: List[str] = []

    def write_task(self, task_dir, name, content):
        p = Path(task_dir) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def run_task(self, task_file, workdir=None, model=None, session_id=None):
        import json
        import re
        path = Path(task_file)
        name = path.name
        text = path.read_text(encoding="utf-8")
        self.calls.append(name)
        if self.fail:
            return {"exit_code": 1, "stdout_tail": "（stub）注入失败", "tokens": 10,
                    "tokens_out": 5}
        m = re.search(r"写入文件:\s*(\S+\.json)", text)
        if not m:
            return {"exit_code": 1, "stdout_tail": "（stub）找不到输出路径", "tokens": 1,
                    "tokens_out": 1}
        out = Path(m.group(1))
        if name.startswith("writeback_list"):
            out.write_text(json.dumps({"items": self.items}, ensure_ascii=False),
                           encoding="utf-8")
        elif name.startswith("writeback_fill"):
            slots = re.findall(
                r"^- id=(s\d+) \| kind=([a-z]+) \| label=(.*?) \| hint=(.*)$",
                text, re.M)
            name_m = re.search(r"^- 词条：(.+?)（", text, re.M)
            item_name = name_m.group(1).strip() if name_m else "（测试）词条"
            vals = {}
            for i, (sid, kind, label, _hint) in enumerate(slots):
                if i < self.omit_slots:
                    continue          # 故意漏填 → 程序应写“（待补充）”
                if kind in ("field", "fm"):
                    if label in ("正式名称", "名称", "书名", "词条名"):
                        vals[sid] = item_name
                    else:
                        vals[sid] = "（测试）" + label
                else:
                    vals[sid] = "（测试）由正文整理的内容。"
            out.write_text(json.dumps({"slots": vals}, ensure_ascii=False),
                           encoding="utf-8")
        else:
            out.write_text("{}", encoding="utf-8")
        return {"exit_code": 0, "stdout_tail": "（stub）ok", "tokens": 120,
                "tokens_out": 60, "provider": "stub", "model": "stub"}
