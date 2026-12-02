# -*- coding: utf-8 -*-
"""事实常识注入（`materials/facts/`）。**零 token、只读文本**。

## 要治的病

作者 2026-12-02 原话：“‘事实根据’除了本章大纲 / 已有素材设定外，还有各类事实常识和
写作技法，这是防止乱写出低质量文的保下限措施。**模型的训练数据不一定覆盖到**。”

技法那一半已有出口（`utils/writing_skills.py` → `materials/skills/`，注入 stage4 的
`writing_rules`）。**事实这一半此前没有任何位置** —— 模型只能靠训练数据猜：
- 时代细节（某个年代有没有这个东西 / 这么叫对不对）
- 行业常识（医院流程、衙门程序、枪械结构、法律程序）
- 地理与距离（走几天、多远、什么气候）
- 单位与换算（一石是多少、一里是多少米）

这些猜错的代价是**读者一眼出戏**，而且模型自己不会承认不知道。

## 与 adjacent 模块的边界（别混）

| 模块 | 管什么 | 谁写 |
|---|---|---|
| `data/setting/setting.json` | **这本书的世界**（角色/地点/势力/物品） | 用户 + 流水线 |
| `data/judge/caliber.json` | **判定阈值**（多少算超标） | 用户裁决 |
| `glossary.yaml` | **跨章数字口径**（第 3 章说他 30 岁，第 9 章不能变 28） | 用户 |
| `materials/skills/` | **怎么写**（技法、语感、规矩） | 用户导入 |
| **`materials/facts/`（本模块）** | **世界之外的事实**（现实常识、专业知识） | 用户手写 |

一句话：setting 是“我们的世界”，facts 是“真实世界的规矩”，skills 是“怎么下笔”。

## 文件格式

    materials/facts/<任意名>.md      # 一份一个主题，标题即主题名

没有 frontmatter、没有 `enabled` 开关 —— **放进去就生效**，删掉就失效。
理由：事实清单是纯文本知识，没有执行风险（不像 SKILL.md 那套要防脚本），
再加确认流程只会让人懒得用。

## 三条纪律

1. **只读，永不写**。本模块不往 `materials/` 写任何东西。
2. **字数硬预算**：单份 ≤ `MAX_FILE_CHARS`，合计 ≤ `MAX_TOTAL_CHARS`。
   超了就截断并**明确说出来**（静默少注入 = 作者以为生效了，其实没带）。
3. **不编内容**：目录为空 / 文件读不出来 → 返回空串，**不补默认值**。
   没有事实清单就是没有，不许拿内置常识冒充“这本书的事实”。

## 只注入 stage4，不注 stage2 / stage3（2026-12-02 的判断）

- **stage2（整体大纲）/ stage3（分章）**：这两步产的是**结构** —— 卷弧、章节切分、
  每章要推进什么事。事实清单对结构没有约束力（“青霉素哪年进中国”不影响
  大纲怎么分章），塞进去只会挤占本来就紧张的篇幅预算。
- **stage4（写正文）**：这才是"细节会不会露馅"的地方 —— 具体到“这一句写他
  拿青霉素救人”时才需要知道那年头这东西稀罕。

如果将来发现大纲犯常识错（比如规划了“主角 1940 年用青霉素”，这在结构上就错了），
那是**设定/大纲审查**该管的事，应当由人来指出并改大纲，
**而不是**指望把事实清单灌进大纲提示词就能避免。这条不做，是判断，不是遗漏。
"""
from __future__ import annotations

from pathlib import Path

from utils.file_io import read_text

#: 相对于项目根
FACTS_DIR = Path("materials") / "facts"

#: 单份上限（字）。一份事实清单超过这个数，说明它该拆了。
MAX_FILE_CHARS = 6000
#: 一次注入合计上限。事实是"保下限"，不是"把百科塞进去"——
#: 塞太满反而挤掉本章大纲与设定，得不偿失。
MAX_TOTAL_CHARS = 12000

#: 会被当成"正文"的后缀
_EXTS = (".md", ".txt")

#: **不注入**的文件名（大小写不敏感）。
#: README 是给人看的使用说明，不是事实清单 —— 但它躺在这个目录里，
#: 按后缀规则会被当成事实注入，于是每章提示词里都会多出一段
#: "怎么用这个目录"的废话（2026-12-02 实测：体检报 `1 份 · 1134 字`，
#: 那 1134 字正是我自己写的 README）。
_SKIP_NAMES = ("readme", "readme.md", "readme.txt", "说明", "index")


def _files(root):
    d = (Path(root) if root else Path(".")) / FACTS_DIR
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.suffix.lower() not in _EXTS:
            continue
        # README / 说明 这类是给人看的文档，不是事实清单
        if p.stem.strip().lower() in _SKIP_NAMES or p.name.strip().lower() in _SKIP_NAMES:
            continue
        out.append(p)
    return out


def scan(root=None):
    """→ [{name, path, chars, text, truncated}]，给界面与自检用。"""
    base = Path(root) if root else Path(".")
    items = []
    for p in _files(base):
        try:
            text = read_text(p) or ""
        except Exception as e:                                 # noqa: BLE001
            items.append({"name": p.stem, "path": str(p), "chars": 0,
                          "text": "", "truncated": False,
                          "error": "%s: %s" % (type(e).__name__, str(e)[:80])})
            continue
        text = text.strip()
        truncated = len(text) > MAX_FILE_CHARS
        items.append({
            "name": p.stem,
            "path": str(p),
            "chars": len(text),
            "text": text[:MAX_FILE_CHARS] if truncated else text,
            "truncated": truncated,
        })
    return items


def block(root=None):
    """提示词片段。没有事实清单时返回空串 —— 不占一个字的上下文。

    返回 `(text, stats)`。stats 供日志与界面复用：injected / chars / truncated。
    """
    items = scan(root)
    usable = [it for it in items if it.get("text")]
    stats = {"injected": [], "chars": 0, "truncated": [], "files": len(items)}
    if not usable:
        return "", stats

    parts, used = [], 0
    for it in usable:
        piece = "### %s\n%s" % (it["name"], it["text"])
        if used + len(piece) > MAX_TOTAL_CHARS:
            # 装不下就停，并记下来 —— 让作者知道不是全部带进去了
            stats["truncated"].append({"name": it["name"], "why": "合计超预算"})
            continue
        parts.append(piece)
        used += len(piece)
        stats["injected"].append(it["name"])
        if it.get("truncated"):
            stats["truncated"].append({
                "name": it["name"],
                "why": "单份超 %d 字，已截断" % MAX_FILE_CHARS})
    if not parts:
        return "", stats

    stats["chars"] = used
    head = ("### 事实依据（作者提供，写的时候必须照它，不许按训练印象改）\n"
            "下面每一条都是这本书成立的前提。如果正文与它冲突，以它为准；\n"
            "如果它没覆盖到的地方，宁可写得含糊，也不要编一个像真的细节。")
    return head + "\n\n" + "\n\n".join(parts), stats
