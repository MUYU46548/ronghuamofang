# -*- coding: utf-8 -*-
"""写作上下文匹配规则（2026-12-23，从 stage4_writing 抽出的单一实现）。

stage4 的旧上下文块（角色卡 / 设定条目 / 时间线 / 情节碎片）与白名单组装器
（`utils.writing_context`）现在共用这一份匹配规则，避免“切到白名单后选中的条目
和旧块不一样”。这里只做纯函数匹配，不读写文件、不调模型。

- `involved_names(outline_text)`：从章大纲的“涉及角色”解析名字（兼容多行列表、
  单行顿号、括号里的 id 候选）；
- `iter_setting_entries(setting)`：设定集里所有条目对象（角色 / 世界观四类 / 时间线）；
- `expand_links(setting, names, limit)`：一跳扩散（`links` 直接指向的条目名）；
- `name_matches(nc, involved)`：角色是否落在大纲“涉及角色”名单里（容忍别名、
  id、括号描述与包含关系）。
"""
from __future__ import annotations

import re

from utils.setting_schema import base_name


def involved_names(outline_text):
    """从逐章大纲的“涉及角色”解析角色名列表。

    ## 支持两种真实格式（2026-10-18 修正）

    1. **多行列表**（当前流水线产出的真实形态）::

           - 涉及角色：
             - 沈砚（c015）：主角，落魄机关术师；被读数图与七锁摹痕一步步推出废屋。
             - 程砧（c016）：边城守卫队长；以军令与读数图促成同行。

    2. 单行顿号：`- 涉及角色：苏芷、观澜`
    3. 混合：`luxi 苏芷（写病历）、小林（夜班护士）`

    ⚠️ **旧实现只取“涉及角色”那一行**，多行格式下后续两行被整行丢掉，
    于是只剩 `- 沈砚（c015）：主角…` 一句，再按顿号切就得到
    `['-', '沈砚：主角', '落魄机关术师', …]` —— 真正的角色名 `沈砚` 反而不在里面，
    带括号的描述文字全成了"名字"。后果：角色卡恒空、设定条目恒空，
    而上层不报错（匹配不到就返回空串）——**静默失效**。
    """
    m = re.search(r"涉及角色[：:]", outline_text)
    if not m:
        return []
    tail = outline_text[m.end():]
    lines = tail.split("\n")
    chunks = []
    first = lines[0].strip() if lines else ""
    if first:
        chunks.append(first)                       # 单行格式：冒号后的内容在本行
    for ln in lines[1:]:                           # 多行列表：缩进的 `- xxx` 项
        s = ln.strip()
        if not s:
            if chunks:                             # 空行后若已有内容则结束（段落边界）
                break
            continue
        if s.startswith(("-", "*", "·")):
            chunks.append(s.lstrip("-*· ").strip())
            continue
        if chunks:                                 # 非列表行 → 本节结束
            break

    # 逐项两段法（2026-10-18 第四次修正）。
    #
    # ⚠️ 教训记录：这条函数改了四版，前三版都是“按顿号切整行”，每修好一种格式
    # 又漏另一种 —— `沈砚（c015）：主角，落魄机关术师；…` 一切就是
    # `['沈砚（c015）', '主角', '落魄机关术师', …]`，描述碎片全成了"名字"；
    # `玄翎卫统领（本章新登场，无设定集编号）` 的括号内含逗号，剥括号后残出
    # `无设定集编号）`。
    #
    # 现在的口径（**先砍描述，再切名字**）：
    #   1. 每一项先按 `：` 砍一刀 —— 冒号后全是描述，直接丢
    #   2. 剩下的名字区按顿号/逗号切
    #   3. 每个 token 里，括号内的 ASCII 串**单独收为 id 候选**
    #      （⚠️ 不能丢：`_name_matches` 会拿 `nc["id"]` 比对，`c001` 是功能性匹配键，
    #       不是噪音 —— 2026-10-18 就是把它误删导致 test_setting_schema 红了一条）
    #   4. 中文名：剥括号后按空白切，只收 2-8 个汉字
    names = []
    for item in chunks:
        s = item.strip()
        if not s:
            continue
        # 1. 冒号后是描述，砍掉（`沈砚（c015）：主角，落魄机关术师` → `沈砚（c015）`）
        name_zone = re.split(r"[：:]", s, 1)[0]
        # 2. 名字区按顿号/逗号/斜杠/分号切
        for tok in re.split(r"[,，、/；;]+", name_zone):
            tok = tok.strip().strip("-*·").strip()
            if not tok:
                continue
            # 3. 括号内的 ASCII 串收为 id 候选（`c001 苏芷（写病历）` 的 c001、写病历里若含 id）
            for cid in re.findall(r"[（(]\s*([A-Za-z][A-Za-z0-9_\-]{1,15})\s*[)）]", tok):
                names.append(cid)
            # 剥括号，剩下的空白切分（`c001 苏芷` → ['c001', '苏芷']）
            bare = re.sub(r"[（(][^）)]*[)）]", "", tok).strip()
            for piece in bare.split():
                piece = piece.strip().strip("-*·").strip()
                if not piece:
                    continue
                # 纯 ASCII token 就是 id 前缀（`c001`），收为 id 候选
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-]{1,15}", piece):
                    names.append(piece)
                # 中文名：2-8 个汉字，不含任何非汉字
                elif 2 <= len(piece) <= 8 and not re.search(r"[^\u4e00-\u9fff]", piece):
                    names.append(piece)
    out, seen = [], set()
    for n in names:
        n = n.strip()
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def iter_setting_entries(setting):
    """设定集里所有“条目”对象（角色 / 世界观四类 / 时间线），只出 dict。"""
    chars = setting.get("characters") or []
    if isinstance(chars, list):
        for e in chars:
            if isinstance(e, dict):
                yield e
    world = setting.get("world") or {}
    if isinstance(world, dict):
        for k in ("locations", "factions", "concepts", "magic_system", "items"):
            for e in (world.get(k) or []):
                if isinstance(e, dict):
                    yield e
    elif isinstance(world, list):
        for e in world:
            if isinstance(e, dict):
                yield e
    for e in (setting.get("timeline") or []):
        if isinstance(e, dict):
            yield e


def expand_links(setting, names, limit=60):
    """一跳扩散：命中条目在 vault 里用 `[[链接]]` 直接指向的条目名。

    2026-11-11：作者问“模型是不是根本不会举一反三”。不是不会 —— 是**没人告诉它“三”是什么**：
    vault 的双向链接在清洗正文时被删掉（`re.sub(r'[#*`\\[\\]]', '', body)`），注入时又只判
    “条目名有没有出现在本章大纲”。现在把直接关联的一跳带上，并标注“未必在本章出场”。

    只跳**一跳**：两跳会迅速滑成“整个设定集都相关”（那等于没筛），也会把预算吃光。
    """
    hit = {str(n).strip() for n in (names or []) if str(n).strip()}
    out = []
    seen = set()
    for ent in iter_setting_entries(setting):
        nm = str(ent.get("name") or "").strip()
        if not nm or nm not in hit:
            continue
        for lk in (ent.get("links") or []):
            lk = str(lk).strip()
            if not lk or lk in hit or lk in seen:
                continue
            seen.add(lk)
            out.append(lk)
            if len(out) >= limit:
                return out
    return out


def name_matches(nc, involved):
    """角色是否落在大纲“涉及角色”名单里（容忍别名与括号描述）。"""
    names = {nc["name"], nc.get("id", "")}
    base = base_name(nc["name"])
    if base:
        names.add(base)
    for inv in involved:
        if not inv:
            continue
        if inv in names or base_name(inv) == base and base:
            return True
        # 描述性括注：`苏芷（写病历）` 已在上层拆出，这里再容忍一次包含关系
        if len(inv) >= 2 and (inv in nc["name"] or nc["name"] in inv):
            return True
    return False
