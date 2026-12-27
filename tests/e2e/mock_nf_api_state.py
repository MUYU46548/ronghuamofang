# -*- coding: utf-8 -*-
"""UX 验收用的假后端：给前端喂确定性的 /state（含失败阶段、跳过标记、待重写章节）。

**这是正式测试资产**（`tests/e2e/e2e_ux_verify.py` 的两个后端之一），必须进 Git ——
否则干净克隆上跑不了这个\u300c发版前必跑\u300d的视觉验收闸门。
（2026-09-29 之前它只躺在 `Temp/mock_nf_api_state.py`，而 `Temp/` 被 .gitignore 忽略，
  AGENTS.md 却早已把路径写成 `tests/e2e/` —— 文档与现实不一致，闸门实际不可复现。）

用法（另需 8091 静态服务 + 8799 真后端，见 e2e_ux_verify.py 的文件头）：
    python tests/e2e/mock_nf_api_state.py --port 8798
    python tests/e2e/mock_nf_api_state.py --port 8797 --cold   # 冷启动状态
"""
import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

# Agent 模式开关的 mock 回显（权限面板会显示当前开关状态）
AGENT_MODE = True

# ---- Agent 权限面板：名单直接消费后端真源，不再手打 ----
# 为什么这么做：此前 mock 手列 6 条 forbidden，而真源是 20 条 —— 就地校验当场
# 抓到“界面承诺 /project/restore 不许 Agent 碰，后端名单却查无此项”的真漂移。
# 手打 mock 必然与真源分叉（改一处漏一处），所以这里从 utils.agent_guard 取全量，
# 人话表（AGENT_WHY）只负责**展示文案**，缺项给通用兜底。真源加条目 → mock 自动跟上。
from utils.agent_guard import FORBIDDEN_IN_AGENT_MODE  # noqa: E402

# 展示文案：只列需要解释"为什么归用户"的条目；真源新增条目走下方通用兜底，
# 不会因为这里漏写就消失（消失才是事故，文案平庸不是）。
AGENT_WHY = {
    "/approve": "审批放行 —— 判定权归用户，Agent 不得代批",
    "/reject": "打回重跑 —— 同审批族，会清掉后面阶段生成的文件",
    "/project/create": "新建项目 —— 会归档当前项目并清空工作区",
    "/project/archive": "归档当前项目 —— 搬空工作区到书库",
    "/project/restore": "恢复归档书 —— 覆盖当前工作区",
    "/project/init": "首启初始化 —— 写入工作区的基础文件",
    "/project/archive/delete": "删除归档 —— 抹掉成书数据（进回收站）",
    "/config/agent_mode": "Agent 不得开关自己的模式",
    "/config/token_limit": "花超就停的上限 —— Agent 不得抬高它",
    "/factory/clean": "清理出厂样例 —— 移动用户素材文件",
    "/factory/preset/apply": "铺设出厂预设 —— 快照+归档+铺素材，同新建项目",
    "/factory/project/reset": "出厂项目还原 —— 清书状态+重铺素材",
    "/stage/skip": "跳过阶段 —— 会把该阶段标成已审批（写进 progress.json）",
    "/import/docx": "导入整本 Word 稿 —— 批量覆盖章节文件",
    "/outline/segments/set": "分段审批标记 —— 勾一段等于替用户读一段",
    "/outline/discussion/review": "讨论提案审批 —— 会写回章大纲",
    "/plan/select": "规划拍板四态 —— AI 可提案，拍板归用户",
    "/plan/write": "规划拍板四态 —— 同上",
    "/plan/drop": "规划拍板四态 —— 同上",
    "/plan/revive": "规划拍板四态 —— 同上",
    "/materials/decision": "素材判定 —— 采用/否决决定它进不进下一轮素材归并，判否归作者",
}


def agent_forbidden():
    """[{path, why}]：全量取自真源，文案查 AGENT_WHY，缺项兜底。"""
    return [{"path": p, "why": AGENT_WHY.get(p, "用户拍板类操作 —— 判定权归用户")}
            for p in sorted(FORBIDDEN_IN_AGENT_MODE)]


# ---- 设定引用过期（M10）：确定性喂“两条待核 + 一条新引用” ----
# review / link 都会改这份状态，好让 e2e 能验到"点完之后界面确实变了"。
STALE_STATE = {"linked": False, "reviewed": []}


def stale_payload():
    """GET /setting/stale 的 mock 回包（形状与 utils/setting_stale.status 一致）。"""
    items = []
    if "周砚清" not in STALE_STATE["reviewed"]:
        items.append({
            "kind": "characters", "group": "characters", "label": "角色",
            "name": "周砚清", "state": "stale", "excerpt": "青石站巡道工，认刻度不认人",
            "sources": [{
                "chapter": 3, "state": "changed",
                "recorded_version": "aa11bb22cc33", "recorded_layer": "refined",
                "current_version": "dd44ee55ff66", "current_layer": "refined",
                "mentioned_now": True, "mtime": 1793766000.0,
                "reason": "第 3 章的正文改过（润色稿）",
            }],
            "new_chapters": [],
        })
    items.append({
        "kind": "world.locations", "group": "locations", "label": "世界观",
        "name": "青石站", "state": "stale", "excerpt": "两站台，二站台已封闭",
        "sources": [{
            "chapter": 7, "state": "missing",
            "recorded_version": "0123456789ab", "recorded_layer": "checked",
            "current_version": "", "current_layer": "",
            "mentioned_now": False, "reason": "第 7 章已不存在",
        }],
        "new_chapters": [],
    })
    if not STALE_STATE["linked"]:
        items.append({
            "kind": "world.items", "group": "items", "label": "世界观",
            "name": "停了的怀表", "state": "new", "excerpt": "停在 03:20 的怀表",
            "sources": [], "new_chapters": [5],
        })
    stale = sum(1 for i in items if i["state"] == "stale")
    new = sum(1 for i in items if i["state"] == "new")
    return {
        "ok": True, "checked": True, "reason": "", "chapters": 12,
        "setting_path": "data/setting/setting.json", "setting_mtime": 1793766100.0,
        "items": items,
        "counts": {"entries": 26, "quoted": 9, "stale": stale, "new": new,
                   "ok": 9 - stale, "absent": 16, "unlocatable": 1, "unnamed": 0},
        "hint": ("有 %d 条设定的引用章改过了：逐条看一遍，确认还成立就点“已核对”；"
                 "不成立的去改设定集本身。" % stale) if stale else "引用全部对得上当前正文。",
    }

# 设定集 mock：**必须用真实字段结构**，否则这两处修复等于没验：
#   1. 角色真实字段是 traits[]/relations[]/experience，不是 snippet；
#   2. 世界观众是 locations/items 等**分组数组**，真书的 world 下**没有 all 键** ——
#      旧前端读 world.all 会恒显示“暂无条目”（用户截图里那本 2 地点 3 物品全看不见）。
MOCK_SETTING = {
    "characters": [
        {
            "id": "c_zhou_yanqing", "name": "周砚清",
            "role": "青石站巡道工（主角线索人物）",
            "traits": ["不多问也不多答", "认刻度不认人", "对\u300c补写\u300d有执念"],
            "relations": [
                {"target": "韩拙", "type": "上下级", "note": "知道韩拙有事瞒他，二十年没问"},
                {"target": "林小满", "type": "陌生到同盟", "note": "因同一件旧事站到一边"},
            ],
            "experience": "四十五岁（2018年），工龄十七年。不带手机，带一块停了的表。"
                          "能凭听觉判断轨距偏差（误差半毫米以内）。",
            # records（2026-10-24）：多行证词体，验空行分条不切碎内部换行
            "records": [
                "我到现在也没搞懂，一首诗怎么就能变成安防指令。\n但自从他接手，"
                "青石站再没丢过一卷巡查簿。",
                "那个小姑娘看上去很乖。\n——不愿透露姓名的老站工",
            ],
            "source": "周砚清_角色卡", "status": "adopted", "status_reason": "无分歧",
        },
    ],
    "world": {
        "locations": [
            {"id": "loc_qingshizhan", "name": "青石站", "type": "四等小站",
             "detail": "县城往北十二公里。两站台，一条地下通道，候车室冬天烧煤炉。",
             "locked": True,
             "locked_facts": ["站牌是水泥的", "二站台已封闭", "铁栏杆锈死"],
             "source": "青石站_场景卡", "status": "adopted", "status_reason": "无分歧"},
        ],
        "items": [
            {"id": "item_watch", "name": "停了的怀表", "detail": "事故后被登记为遗失物品。",
             "locked": False, "source": "1998年调车事故_概念卡",
             "status": "adopted", "status_reason": "无分歧"},
        ],
        "factions": [],
    },
    "plot_fragments": [],
    "timeline": [],
}

# 关系编辑器（2026-12-20）：mock 也保一份覆盖层，让“设定 → 关系图”能真的读/写。
MOCK_RELATION_OVERRIDES = {"version": 1, "kind": "relation-overrides",
                           "links": [], "extra_links": [], "nodes": []}
MOCK_RELATION_OVERRIDES_MTIME = None
MOCK_APPEARANCES = {
    "alias": {},
    "characters": {
        "周砚清": {"total": 20, "level": "major", "chapters": 3, "first": 1},
        "韩拙": {"total": 12, "level": "minor", "chapters": 2, "first": 1},
        "林小满": {"total": 8, "level": "minor", "chapters": 2, "first": 2},
    },
    "new_candidates": [],
}

STATE = {
    "book": "验收用书",
    "form": "source",
    "runtime_python": "C:/fake/venv/Scripts/python.exe",
    "current_job": None,
    "has_work": True,
    "archived": ["旧书", "试稿"],
    "stages": [
        {"stage": 1, "status": "done", "approved": True},
        {"stage": 2, "status": "done", "approved": True},
        {"stage": 3, "status": "failed", "approved": None, "rejected": None},
        {"stage": 4, "status": "done", "approved": True, "skipped": True,
         "needs_rewrite": [2, 5]},
        {"stage": 5, "status": "pending", "approved": None},
        {"stage": 6, "status": "done", "approved": False},
        {"stage": 7, "status": "pending", "approved": None},
    ],
    "cost": {"spent_yuan": 12.3456, "limit_yuan": 50.0, "calls": 42, "estimated_entries": 3},
    # 有效审批门（2026-11-05）：前端只认这个字段；阶段 3 有产物但**没有门**，
    # mock 里保留这个组合，验收时才能看出“阶段 3 不会长出确认按钮”。
    "approval_stages": [2, 6],
    "gates": {"agent_mode": False, "require_approval": [2, 6], "material_autonomy": True},
    "budget": {"paused": False,
               # token 闸门观测面（2026-10-03）：真后端 /state 也带这几个字段，
               # mock 不补的话流水线条上的“token 闸门”一行在视觉验收里恒不渲染。
               "tokens_used": 116599, "tokens_run_id": 7,
               "token_limit": {"enabled": True, "per_request_max_tokens": 200000,
                               "per_request_pause_hermes": False,
                               "chapter_max_tokens": 3000000,
                               "max_total_tokens": 500000000, "warn_ratio": 0.7},
               "token_pct": 1.17},
    # 会话账本（P2，2026-11-27）：只读展示 stage4 的会话水位与接力点。
    "writing_session": {"id": "sess-mock-0001", "last_chapter": 3,
                        "tokens_in": 122000, "rotations": 1,
                        "at": "2026-01-01T00:00:00", "budget": 250000,
                        "pct": 48.8, "relay_count": 1, "relay_latest": "ch03.md"},
}

ESTIMATE = {
    "totals": {"calls": 12, "tokens_in": 26544, "tokens_out": 58380, "cost_yuan": 0.2717},
    "stages": [{"stage": 5, "name": "逻辑检查", "calls": 12, "tokens_in": 26544,
                "tokens_out": 58380, "cost_yuan": 0.2717, "rate_known": True, "basis": ["历史实测均值"]}],
    "basis_source": "history",
    "budget": {"projected_yuan": 12.62, "limit_yuan": 50.0, "projected_pct": 25.2, "exceeds": False},
    "unknown_rate_models": [],
    "disclaimer": "预估仅供参考。",
}

LOGS = {"ok": True, "exists": True,
        "path": "C:/Users/<user>/AppData/Local/Temp/nf_api_child.log",
        "total_lines": 936,
        "lines": ["[orchestrator] ==== 开始阶段 3 ====",
                  "[orchestrator] 阶段3 结果: 逐章大纲生成失败",
                  "[orchestrator] 阶段3 结果: exit=1",
                  "Traceback (most recent call last):",
                  "  File \"scripts/stage3_outline.py\", line 88, in run",
                  "ValueError: 缺少角色\u300c苏芷\u300d的设定"]}


DISCUSS = {"items": [], "stats": {"pending": 1, "approved": 0, "rejected": 0}}

# 章节讨论（/discuss/*）：审稿页之外唯一带“草稿”的一处（P1-3 验收用）。
# 有状态是必须的 —— 验的是“说出去才进讨论”，无状态下发了和没发一样。
DISCUSS_THREADS = [
    {"chapter": 1, "topic": "结局要不要开信", "status": "open", "rounds": 2},
    {"chapter": 1, "topic": "第二场戏的节奏", "status": "open", "rounds": 1},
]
DISCUSS_TEXT = {
    "结局要不要开信": "# 结局要不要开信\n\n第 1 轮（作者）：结局里她拆开那封信。\n\n第 2 轮（AI）：拆开但不读完，留半句。\n",
    "第二场戏的节奏": "# 第二场戏的节奏\n\n第 1 轮（作者）：第二场太赶，要慢下来。\n",
}
DISCUSS_SAYS = []      # 真的发出去了的发言（e2e 回查“显式发送才进对话”）
REVIEW_COMMENTS = []   # 真的发出去的审稿评论（同上）

# 规划四态（2026-11-04，task-20261104-004）：画布视图的验收要有真数据。
# **有状态**：POST select/drop/write/revive 改这里，GET /plan/list 读同一份 ——
# 这样“在画布上点采用 → 卡片真的换列”才是真链路，而不是静态截图。
PLAN_ITEMS = [
    {"id": "idea-a1", "title": "让主角在第三章前拿到旧信", "status": "idea",
     "summary": "把线索前置，避免到第五十章才解释这封信是谁留下的。",
     "source": "ashi", "kind": "proposal", "updated_at": "2026-11-04 13:10", "ref_path": ""},
    {"id": "idea-a2", "title": "把反派动机改成“保全妹妹”", "status": "idea",
     "summary": "现在的动机太单薄；改成亲情动机后，第三卷的对峙才有重量。",
     "source": "hermes", "kind": "proposal", "updated_at": "2026-11-04 13:20", "ref_path": ""},
    {"id": "idea-b1", "title": "第一章结尾加一次夜巡", "status": "selected",
     "summary": "为第三章的失踪案先埋一个目击者。",
     "source": "ashi", "kind": "proposal", "updated_at": "2026-11-04 12:40", "ref_path": ""},
    {"id": "idea-c1", "title": "让师父在第二卷就退场", "status": "written",
     "summary": "已写进第二章结尾。",
     "source": "hermes", "kind": "proposal", "updated_at": "2026-11-03 09:05",
     "ref_path": "data/chapters/raw/02.md"},
    {"id": "idea-d1", "title": "加入一段双线并叙", "status": "dropped",
     "summary": "试写后节奏散了，先放弃。",
     "source": "ashi", "kind": "proposal", "updated_at": "2026-11-02 18:30", "ref_path": ""},
]
PLAN_STATUS = ["idea", "selected", "written", "dropped"]


def plan_payload():
    stats = {k: 0 for k in PLAN_STATUS}
    for it in PLAN_ITEMS:
        stats[it["status"]] = stats.get(it["status"], 0) + 1
    return {"ok": True,
            "items": sorted(PLAN_ITEMS, key=lambda x: x.get("updated_at") or "", reverse=True),
            "stats": stats}


def plan_move(pid, new_status, ref_path=""):
    """按状态机改一条；不在允许来源态 → None（调用方回 400，与真后端同一语义）。"""
    allow = {"selected": ("idea",), "written": ("selected",),
             "dropped": ("idea", "selected"), "idea": ("dropped",)}
    for it in PLAN_ITEMS:
        if it["id"] != pid:
            continue
        if it["status"] not in allow.get(new_status, ()):
            return None
        it["status"] = new_status
        if ref_path:
            it["ref_path"] = ref_path
        it["updated_at"] = "2026-11-04 14:50"
        return it
    return None
# 换行常量：demo 提案文案里拼真实换行用（对齐真后端的多行 markdown）
NL = "\n"
COLD = False   # --cold：全新工作区（所有阶段 pending + has_work=false）→ 冷启动引导
# 许可协议闸（2026-11-18）：e2e 的浏览器上下文每次都是干净的 localStorage，
# 但签字必须落在服务端 —— mock 也照这个语义：进程内一个开关，签过之后所有
# 新上下文都不再弹首启弹窗。不实现它，settle_disclaimer 点“同意”会 404 卡住。
LICENSE_ACKED = False
ENGINE = "direct"   # --engine：视觉验收要拍“自任务模式”提示条时传 self

# ---- 章节正文（B7，2026-11-06）----
# 审阅台“一行多少字”只能靠真渲染量出来。假后端没有工作区目录，只能给确定性的中文正文；
# 与 e2e 垫片 `_nfChapterText` 同形（左栏章列表来自 IPC 假桥、中栏正文来自 /chapters/content，
# 两边内容一致才不会让人怀疑“打开的不是同一章”）。
_MOCK_PARA = ("他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。"
              "她停下脚步，侧过脸朝窗外的天色看了一眼，随即收回视线。")


def chapter_text(n):
    """第 n 章的假正文：一个章标题 + 40 个自然段（每段 66 个汉字，足够量行宽）。"""
    return "## 第%d章 验收章\n\n%s" % (n, "\n\n".join([_MOCK_PARA] * 40))
MULTI_STARTED = {}   # 多方案 mock job 的起始时刻（逐版进度按秒推进）
REMG_REQUESTS = []   # 素材页“重新归并/清理”收到的请求（e2e 用 _mock 回查）

# Word 成品模板面板（件五）的**有状态**当前值：POST 改、GET 读，
# 这样“选模板 → 应用 → 下拉回读新值”在视觉验收里是真链路而不是静态截图。
DEFAULT_WT = "templates/出厂预设模板.docx"
WT = {"current": DEFAULT_WT}

# 词表（B1，2026-11-06）：**有状态** mock —— “保存 → 回读生效档位”必须是真链路。
# 无状态的话界面永远显示“内置 20 条”，保存了也看不出来，视觉验收等于没验。
WL = {"cliche": "", "compliance": ""}
_WL_BUILTIN = 20

# Best-of-N（B2，2026-11-06）：有状态，才能验“三栏并排 → 用这版 → 已采用”是活链路。
CAND = {"applied": ""}
BON = {"value": 0}

# 审核队列（沙盒产物，2026-11-18）：三套冲突预检各给一条 —— 有冲突 / 没发现 /
# 预检不了。此前 mock 恒回空队列，这一页的界面从未进过真机验收（源码级断言看不到
# “冲突标签和备注挤在一起”“驳回对话框能不能开”）。有状态：通过/驳回要能回读出变化。
SANDBOX = {"items": [
    {"path": "人物/沈砚.md", "status": "pending", "kind": "character",
     "source": "stage2 大纲", "updated_at": "2026-11-18 09:20:00", "note": "",
     "conflict": {"checked": True, "level": "warn", "why": "", "items": [
         {"level": "warn", "detail": "与已有词条“沈砚”同名：年龄 30 vs 32"},
         {"level": "info", "detail": "与已有词条“沈砚之”近名（差 1 字），可能是同一人"},
     ]}},
    {"path": "地点/潮汐井.md", "status": "pending", "kind": "place",
     "source": "stage4 第 3 章", "updated_at": "2026-11-18 10:05:00", "note": "",
     "conflict": {"checked": True, "level": "ok", "why": "", "items": []}},
    {"path": "物件/怀表.md", "status": "pending", "kind": "item",
     "source": "手工放入", "updated_at": "2026-11-18 10:40:00", "note": "",
     "conflict": {"checked": False, "level": "na", "items": [],
                  "why": "还没有设定库（data/setting/setting.json 不存在）"}},
]}

# 段落批注（B5）：一条正常、一条“原句已改”（漂移）、一条“已失效”（标红）——
# 三种状态同时在场，界面才验证得了“红/黄/正常”分得开。
# 批注 → 改稿（P0-2，2026-11-14）：这条链要**有状态**才验得出真东西 ——
# “点了改这一处”有没有真的按批注发出去、候选有没有带 annotation_id、
# 批注是不是 open→addressed、采用之后正文有没有动。
ANN_FLOW = {"previews": [], "applied": [], "pending": {}, "conflicts": [],
            "conflict_next": False}

# 写作账本（/chapters/write_log）：有状态 —— 采用候选之后列表要真的多出一条，
# 无状态下“记没记账”在界面上看不出来。
WRITE_LOG = [
    {"at": "2026-11-15 09:10:00", "chapter": 1, "paragraph": 0, "kind": "paragraph",
     "note": "手改", "before_chars": 118, "after_chars": 120},
    {"at": "2026-11-15 09:12:30", "chapter": 1, "paragraph": 2, "kind": "paragraph",
     "note": "AI 段落改写（采用）", "before_chars": 118, "after_chars": 96},
]

ANN = {"items": [
    {"id": "a1", "note": "开头要再慢一点", "para_index": 0, "current_index": 0,
     "status": "open", "created_at": "2026-11-06 10:00", "quote": "他推门进来的时候",
     "drift": False, "current_text": "他推门进来的时候，屋檐上的水线正连成了串。"},
    {"id": "a2", "note": "这段收尾太急", "para_index": 2, "current_index": 3,
     "status": "open", "created_at": "2026-11-06 10:05", "quote": "她停下脚步",
     "drift": True, "why": "段落位置变了（从第 3 段移到第 4 段）",
     "current_text": "她停下脚步，侧过脸朝窗外的天色看了一眼。"},
    {"id": "a3", "note": "这句话我删了，别再提", "para_index": 5, "status": "missing",
     "created_at": "2026-11-06 10:09", "quote": "早已删掉的一句", "drift": False,
     "why": "引用的原句在这一层里找不到（已被改写或删除）", "current_text": ""},
    # 已收口那条（2026-11-17，P1-9）：分组必须真的分得开 —— 只有 open/missing 时
    # “已收口”永远空着，界面折几行都验不出来。
    {"id": "a4", "note": "这里已经改好了", "para_index": 1, "current_index": 1,
     "status": "resolved", "created_at": "2026-11-06 10:12", "quote": "阶前的积水",
     "drift": False, "current_text": "阶前积出一小滩暗色的水。"},
]}


def stage5_items():
    """一处一格：三种 kind 都在场（新增 / 改写 / 删除），8 处待定 + 1 处并入的标点。

    有状态是必须的 —— 验收的是“定一处 → 自动跳到下一处没定的”；
    无状态的话界面永远停在第 1 处，截图看着对、其实一条逻辑都没跑。

    第 9 项是**只改了标点/空白**的那一项（P1-2，2026-11-15）：后端会把它并到
    最近的实质改动（第 2 处）上，`folded_into` 就是那条线。留一项在夹具里，
    才能验“界面不为它多给一格、也不让它算进未定数”。
    """
    out = []
    for i in range(1, 9):
        kind = "insert" if i == 3 else ("delete" if i == 6 else "replace")
        old = ("他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。" if kind != "insert" else "")
        new = ("他推开门，檐上的水线连成了串，阶前积出一小滩暗色。" if kind != "delete" else "")
        out.append({"id": i, "kind": kind, "old": old, "new": new, "accepted": None})
    out.append({"id": 9, "kind": "replace", "folded_into": 2,
                "old": "她停下脚步，侧过脸看了他一眼。",
                "new": "她停下脚步，侧过脸看了他一眼！",
                "accepted": None})
    out[1]["folds"] = [9]
    return out


STAGE5 = {"chapter": 1, "status": "ready", "raw_sha": "9f2c1ab7",
          "items": stage5_items()}
# 第 2 章：给 P2-1（阅读态版面）另留一份干净状态。
# 为什么另开一章而不是共用第 1 章：J 段会把第 1 章一路定完并合成（status=approved，
# 列表里就查不到它了），L 段再想从“还没定”开始就没戏 —— 一条用例把下一条的环境吃掉，
# 是这类有状态夹具最常见的假红来源。
STAGE5B = {"chapter": 2, "status": "ready", "raw_sha": "1a2b3c4d",
           "items": stage5_items()}


def _stage5_by(n):
    return STAGE5B if int(n) == STAGE5B["chapter"] else STAGE5


def _live_items(items):
    """待裁定的项（并入标点项不算）—— 与 stage5_gate.actionable 同口径。"""
    return [it for it in items if not it.get("folded_into")]


def stage5_layout(state):
    """阅读态版面（P2-1）：两栏段落 + 改过的段带 item 号。

    与真后端同一套规则：新增项在原文栏没有段落、删除项在改后栏没有段落、
    没有变化的那一段两栏都在且 item=None。
    """
    items = state["items"]
    raw_col = [{"item": None, "text": "这一段模型没动。"}]
    prop_col = [{"item": None, "text": "这一段模型没动。"}]
    for it in items:
        if it.get("folded_into"):
            continue
        if it["kind"] != "insert":
            raw_col.append({"item": it["id"], "text": it["old"]})
        if it["kind"] != "delete":
            prop_col.append({"item": it["id"], "text": it["new"]})
    return {"raw": raw_col, "proposed": prop_col}


def stage5_chapter_payload(n):
    state = _stage5_by(n)
    live = _live_items(state["items"])
    return {"ok": True, "chapter": state["chapter"], "status": state["status"],
            "raw_sha": state["raw_sha"], "updated_at": "2026-11-14 15:30:00",
            "can_apply": all(it["accepted"] is not None for it in live),
            "layout": stage5_layout(state),
            "items": state["items"]}


def _stage5_row(state):
    items = state["items"]
    live = _live_items(items)
    return {"chapter": state["chapter"], "status": state["status"],
            "items": len(live),
            "decided": sum(1 for it in live if it["accepted"] is not None),
            "pending": [it["id"] for it in live if it["accepted"] is None],
            "folded": len(items) - len(live)}


def stage5_list_payload():
    rows = [_stage5_row(STAGE5), _stage5_row(STAGE5B)]
    return {"ok": True, "chapters": rows,
            "pending": [r["chapter"] for r in rows if r["pending"]]}


def stage5_decide(n, decisions):
    state = _stage5_by(n)
    items = state["items"]
    known = {it["id"]: it for it in items}
    for k, v in (decisions or {}).items():
        try:
            kid = int(k)
        except (TypeError, ValueError):
            return None, "裁定项号必须是整数：%r" % (k,)
        if kid not in known:
            return None, "第 %d 处不存在" % kid
        if known[kid].get("folded_into"):
            host = int(known[kid]["folded_into"])
            return None, "第 %d 处只改了标点/空白，已并入第 %d 处；改判请定第 %d 处" % (kid, host, host)
        known[kid]["accepted"] = bool(v)
    live = _live_items(items)
    done = sum(1 for it in live if it["accepted"] is not None)
    state["status"] = "decided" if done == len(live) else ("pending" if done else "ready")
    return {"chapter": state["chapter"], "status": state["status"],
            "items": len(live), "decided": done,
            "pending": [it["id"] for it in live if it["accepted"] is None]}, ""


def _cand_text(tag, chars):
    para = ("他推门进来的时候，屋檐上的水线正连成了串，地上积了一小滩暗色的水。"
            "她停下脚步，侧过脸朝窗外的天色看了一眼，随即收回视线。")
    body = "\n\n".join([para] * max(1, chars // 66))
    return "## 第1章 验收章（%s）\n\n%s" % (tag, body)


def candidates_payload(n):
    if int(n) != 1:
        return {"ok": True, "exists": False, "n": int(n), "candidates": [],
                "note": "第 %s 章还没做过“多写几版再挑”" % n}
    return {
        "ok": True, "exists": True, "n": 1, "chosen": "cand2", "chosen_score": 84.5,
        "target_words": [4000, 7200],
        "applied_by_author": CAND["applied"],
        # 结构证据（2026-11-17）：三种分支各给一版 —— 都在标准内 / 越线需抽样 / 没算出来。
        "structure_criteria_missing": [],
        "needs_manual": ["cand1"],
        # 判定依据预览（2026-11-18）：只产依据不给档位；三种分支同样各给一版。
        "judge_available": True,
        "judge_reason": "",
        "judge_defaulted": ["J05"],
        "judge_outline_missing": True,
        "candidates": [
            {"id": "cand1", "status": "ok", "score": 71.0, "words": 3180,
             "reasons": ["字数低于区间 4,000 汉字（3,180 汉字，差 20.5%）",
                         "病灶词 6 次（1.9 次/千字）", "复读偏高（12-gram 重复覆盖 18.0%，上限 35%）"],
             "structure": {"metrics": {"question_ratio": 0.05, "single_turn_streak": 6,
                                       "speaker_spread": 3.1, "aphorism_density": 0.42,
                                       "dialogue_cover": 0.08, "avg_para_len": 61.0},
                            "triggered": [{"code": "aphorism_density", "label": "格言式单句密度",
                                           "value": 0.42, "limit": 0.25, "direction": "max",
                                           "hint": "独立成段的短警句太多 —— 说教味"}],
                            "na": [], "needs_manual": True},
             "judge": {"total": 11, "outline_used": False, "by_rule": [
                 {"criterion": "J03", "name": "长句上限", "hits": 3, "count": 3,
                  "why": "这句 78 字，超过口径 60 字 —— 一句里塞了多个动作/多段信息",
                  "fix": "拆句", "para": 4},
                 {"criterion": "J04", "name": "复读句", "hits": 2, "count": 8,
                  "why": "同一句重复 4 次 —— 读者第二次就跳过，等于没写",
                  "fix": "删重复/换说法", "para": 9}]},
             "text": _cand_text("cand1", 3180)},
            {"id": "cand2", "status": "ok", "score": 84.5, "words": 4260,
             "reasons": ["字数在区间内（4,260 汉字，区间 4,000–7,200）",
                         "没命中病灶词", "平均段长偏短（62 汉字/段，舒适区 80–250）"],
             "structure": {"metrics": {"question_ratio": 0.22, "single_turn_streak": 1,
                                       "speaker_spread": 9.5, "aphorism_density": 0.05,
                                       "dialogue_cover": 0.31, "avg_para_len": 62.0},
                            "triggered": [], "na": [], "needs_manual": False},
             "judge": {"total": 0, "outline_used": False, "by_rule": []},
             "text": _cand_text("cand2", 4260)},
            {"id": "cand3", "status": "ok", "score": 66.5, "words": 5240,
             "reasons": ["字数在区间内（5,240 汉字，区间 4,000–7,200）",
                         "病灶词 14 次（2.7 次/千字）", "离目标中值（5,600 汉字）6%"],
             "structure": {},
             "judge": {},
             "text": _cand_text("cand3", 5240)},
        ],
    }


# 保存词表时后端回的中文标签（与 scripts/utils/wordlists.py 的 save() 同源）。
# 夹具不许自己拼英文键名，否则截图里会长出产品根本没有的黑话。
WL_LABELS = {"cliche": "病灶词表", "compliance": "合规词表"}


def wordlists_payload():
    cl_terms = len([l for l in WL["cliche"].splitlines()
                    if l.strip() and not l.strip().startswith("#")])
    co_terms = len([l for l in WL["compliance"].splitlines()
                    if l.strip() and not l.strip().startswith("#")])
    if cl_terms:
        cl_src, cl_label, cl_warn = "gui", "界面词表", ""
    else:
        cl_src, cl_label = "builtin", "内置 20 条"
        cl_warn = "已回落内置 %d 条病灶词" % _WL_BUILTIN
    return {
        "ok": True,
        "cliche": {"text": WL["cliche"], "path": "data/wordlists/cliche.txt",
                   "exists": True, "terms": cl_terms or _WL_BUILTIN,
                   "source": cl_src, "source_label": cl_label, "warning": cl_warn,
                   "error": ""},
        "compliance": {"text": WL["compliance"], "path": "data/wordlists/compliance.txt",
                       "exists": True, "terms": co_terms,
                       "source": "gui" if co_terms else "unconfigured",
                       "source_label": "界面词表" if co_terms else "未配置（不检查）",
                       "warning": "", "error": ""},
        "format_note": "一行一条；# 开头是注释；regex: 前缀表示正则。",
        "limits": {"max_chars": 200000, "max_line_chars": 200},
    }

# 知识库扫描面（2026-10-24）：**有状态** mock —— “勾掉目录 → 保存 → 列表状态变化”
# 必须是真链路。排除态由 exclude 现算（与真后端同构），不写死在条目里，
# 否则保存后界面不变，视觉验收看到的是假绿。
VAULT_DIRS = [
    {"name": "设定集", "files": 12},
    {"name": "参考书架", "files": 5},
    {"name": "草稿箱", "files": 3},
]
VAULT = {"exclude": ["草稿箱"], "defaults": [".obsidian"]}
#: 口径表升级状态（2026-12-07）：结构指标块的“补齐口径表”按钮写这里，
#: 让 `/review/structure` 能在补齐后换成正常六项 —— 否则那条判据只是点到没反应。
CALIBER = {"upgraded": False}


def vault_scan_payload():
    skip = set(VAULT["defaults"]) | set(VAULT["exclude"])
    dirs = [dict(d, excluded=(d["name"] in skip)) for d in VAULT_DIRS]
    total = sum(d["files"] for d in dirs)
    scanned = sum(d["files"] for d in dirs if not d["excluded"])
    return {
        "ok": True, "configured": True, "vault_path": "C:/fake/知识库",
        "top_dirs": dirs, "root_files": 1,
        "scanned": scanned, "total": total,
        "skip_dirs": sorted(skip),
        "user_skip_dirs": sorted(VAULT["exclude"]),
        "default_skip_dirs": sorted(VAULT["defaults"]),
    }
# 第 3 件（C 兜底定向改写）：候选生成走 job 轮询（与真后端同构）。
# 这里按 job_id 记住候选，/jobs/<id> 才能回 state=ok + result ——
# mock 的 /jobs/ 默认恒回 failed，会让候选流程走失败分支。
FIELD_JOBS = {}
# 第 4 件（选项可视化）：分支样例同样走 job 轮询，理由同 FIELD_JOBS。
SAMPLE_JOBS = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _cors(self):
        # 前端从静态服务（8091）跨源访问，必须放行 CORS + 预检（与 nf_api._cors 同口径）。
        # ⚠️ Allow-Headers 必须含 `X-Mofang-Source` —— 前端 api() 每次都发这个头，
        # 漏了它预检必失败、所有请求被浏览器拦掉，页面只剩骨架（2026-09-29 实测踩到）。
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Mofang-Source")
        self.send_header("Access-Control-Max-Age", "600")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _query(self):
        """解析 query string 成 {key: [values]}（对齐 nf_api.Handler._query 契约）。

        新端点的 mock 分支若要读 ?status= / ?path= 这类查询参数，用这个方法 ——
        直接调 self._query() 在这里曾经 AttributeError（真后端才有该方法），
        do_GET 中途崩掉 → 浏览器只见 ERR_EMPTY_RESPONSE，前端 console 报错成片。
        """
        from urllib.parse import parse_qs, urlparse
        return parse_qs(urlparse(self.path).query)

    def do_GET(self):
        p = self.path.split("?")[0].rstrip("/") or "/"
        if p == "/health":
            return self._send(200, {"ok": True, "current_job": None, "allow_fake": False})
        if p == "/license":
            # 前端启动先问这一条；acked=false 才会拉首启强制弹窗。
            return self._send(200, {
                "ok": True, "acked": LICENSE_ACKED, "bypass": False, "stale": False,
                "ack": ({"version": "1.1", "sha": "7e2e1bd3f529",
                         "at": "2026-11-18T21:00:00+08:00", "source": "gui"}
                        if LICENSE_ACKED else None),
                "required": {"version": "1.1", "sha": "7e2e1bd3f529"},
            })
        if p == "/intervene":
            # App.vue loadIntervene()：有没有待用的插话（零 token，只读一个 json）。
            return self._send(200, {"ok": True, "pending": {}, "has_pending": False})
        if p == "/lock":
            # 施工权状态（L-5）：界面必须自己说出"锁在谁手里"。
            # 形状照 nf_api.py 的 /lock 分支：locked / owner / can_takeover …
            return self._send(200, {
                "ok": True, "locked": False, "owner": None, "age_seconds": None,
                "stale": False, "can_takeover": False, "note": "（mock：无锁）",
            })
        if p == "/pipeline/finish_chapter":
            # “写完这章就停”的登记状态（只读）。
            return self._send(200, {"ok": True, "on": False})
        if p == "/ask/pending":
            # 界面轮询“有没有待作者回答的问题”。空清单 = 没有。
            return self._send(200, {"ok": True, "items": [], "count": 0})
        if p == "/exports/history":
            # 读 output/ 目录的实际内容 —— mock 没有工作区，给空清单（前端显示“暂无导出记录”）。
            return self._send(200, {"ok": True, "items": [], "count": 0,
                                    "note": "（mock：空清单）"})
        if p == "/config/agent_spend":
            # 外部 Agent 花销授权状态（读侧永不拦）。
            return self._send(200, {
                "ok": True, "engine": ENGINE, "guarded_endpoints": ["/stage/<1-8>/run"],
                "status": {"enabled": False, "left": 0, "until": None},
                "hint": ("self 引擎：不调模型，不花钱，闸不生效" if ENGINE == "self"
                         else "其他引擎下外部 Agent 跑阶段需要作者在桌面端授权"),
            })
        if p == "/selftest/preflight":
            # 自检体检（零 token）：5 件事一次说清。app 启动后会拉一次。
            # 形状照 nf_api_domains/selftest.build_preflight。
            return self._send(200, {
                "ok": True, "can_run": True, "next_chapter": 3,
                "items": [
                    {"key": "license", "label": "许可协议", "ok": True,
                     "level": "block", "detail": "已确认"},
                    {"key": "engine", "label": "运行引擎", "ok": True,
                     "level": "block", "detail": "%s（mock）" % ENGINE},
                    {"key": "dsh", "label": "DSH 启动器", "ok": True,
                     "level": "block", "detail": "可用（mock）"},
                    {"key": "book", "label": "书与素材", "ok": True,
                     "level": "block", "detail": "书名 / 素材齐（mock）"},
                    {"key": "stages", "label": "前置阶段", "ok": True,
                     "level": "block", "detail": "阶段 1-3 已完成（mock）"},
                ],
                "hint": "",
            })
        if p == "/review/products/pending":
            # 产物待批清单（真后端：nf_api_domains/products.py handle_products_list）。
            # 没有它 → 审稿页那块“等你点头的版本”永远只剩空态，
            # 而“批准要二次确认”这条路根本走不到（也就没人验得到）。
            return self._send(200, {
                "ok": True,
                "items": [
                    {"stage": 2, "label": "全局大纲", "rel": "data/outline/global.md",
                     "state": "pending", "candidate": "data/outline/global.md.cand",
                     "sha256": "abc123", "why": "（mock）大纲有一版新候选"},
                    {"stage": 4, "label": "章节正文", "rel": "data/chapters/raw/03.md",
                     "state": "pending", "candidate": "data/chapters/raw/03.md.cand",
                     "sha256": "def456", "why": "（mock）第 3 章有一版新候选"},
                ],
                "counts": {"pending": 2},
            })
        if p == "/review/products/content":
            # “批准前先看一眼”的候选正文（只读）。
            return self._send(200, {
                "ok": True, "rel": "data/outline/global.md",
                "text": "（mock 候选正文）\n\n这是执行方写的一版新大纲，还没进你的稿子。",
                "stage": 2, "changed": 0,
            })
        if p == "/judge/events":
            # 作者勾选记录（`?chapter=n&outline=1` 附带章纲事件）。
            # 分章页（ChapterBlueprint）与判定页共用这条轻读；mock 缺它 →
            # 分章页一渲染就 404，套件报 console error 看着像产品坏了。
            # 形状照 handle_judge_events_get（nf_api_domains/judge.py）。
            return self._send(200, {
                "ok": True, "chapter": 1, "events": {},
                "outline_events": [
                    {"n": 1, "text": "主角甲与主角乙争论出征规模",
                     "checked": False, "rejected": False, "class": None,
                     "evidence": "", "counted": False},
                    {"n": 2, "text": "以旧创案例说服主角乙",
                     "checked": False, "rejected": False, "class": None,
                     "evidence": "", "counted": False},
                ],
                "judged": 0, "total_events": 2, "event_hint": "",
                "event_min": 2, "event_classes": [], "event_class_source": "caliber",
            })
        if p == "/config/form":
            # 文体（project.yaml 的 book.form）。App.vue 的 loadForm() 每轮都拉一次；
            # mock 缺它 → 每次刷新多一条 404。形状照 handle_config_form
            # （nf_api_domains/project.py）：form / effective / options / describe。
            return self._send(200, {
                "ok": True, "form": "narrative", "effective": "narrative",
                "default": "narrative", "path": "config/project.yaml",
                "field": "book.form",
                "options": [
                    {"code": "narrative", "label": "叙事小说", "style_wired": True,
                     "desc": "有主线、有冲突、连续推进（默认）"},
                    {"code": "letter", "label": "书信 / 日记体", "style_wired": True,
                     "desc": "以信件或日记推进；时间跨度可跳跃，语气比情节重要"},
                    {"code": "episodic", "label": "单元 / 日常流", "style_wired": True,
                     "desc": "每章一件独立小事，弱主线；靠氛围与人物日常撑住"},
                    {"code": "essay", "label": "散文 / 随笔集", "style_wired": True,
                     "desc": "篇与篇独立；重感受与思辨，没有主线人物"},
                ],
                "warning": None,
                "describe": "叙事小说：有主线、有冲突、连续推进（默认）",
            })
        if p == "/engine/check":
            # 引擎自检（2026-11-25）：真后端有这条（nf_api_domains/project.py），
            # App.vue onMounted 无条件拉一次 —— mock 缺它 = 每个面板套件都多一条 404。
            # 形状照 handler：configured / resolved / valid / dsh_ok。
            return self._send(200, {
                "ok": True, "configured": ENGINE, "resolved": ENGINE,
                "retired": "", "valid": ["dsh", "self"],
                "dsh_ok": True, "dsh_bin": "(mock)",
            })
        if p == "/activity":
            # 前端 refresh() 每 2.5 秒拉一次（App.vue 的 activityText / 卡住提醒）。
            # 真后端有这条（nf_api_domains/activity.py）；mock 缺它 → 每个面板套件都会
            # 冒一条 404，被“全程无 console error”判成失败，看着像产品坏了。
            # 形状照 utils.activity.status()：current 为 None = 还没有执行方报过进度。
            return self._send(200, {
                "ok": True, "current": None, "idle_seconds": None, "stale": False,
                "warn_seconds": 180, "kind_label": "",
                "summary": "还没有执行方报过进度", "recent": [],
            })
        # ---- 结构指标闭环（2026-12-07）：定位到段 + 口径补齐 ----
        # 为什么要 mock 这一段：审稿页的“结构指标”块在**老口径**下会显示
        # “口径表缺 J16–J21”并露出“补齐口径表”按钮；定位按钮才出现。
        # 形状照 `nf_api_domains/runtime.py` 的 handle_review_structure_locate。
        # ---- 2026-12-07：补两块**一直被 404 挡住**的端点 ----
        # 它们不是这轮新加的，而是 ux 验收里 `/setting/impact` 与 `/config/vault`
        # 一直在 404；浏览器把每次非 2xx 记成 console error，
        # 于是“条目来源无 console 报错”那条判据**随机变红**（实测 8 次里红 1 次）。
        # 修在 mock 里，而不是继续往判据里加排除条件 —— 排除条件只是在掩埋证据。
        if p == "/config/vault":
            # 形状照 nf_api_domains/project.py 的 _vault_info()
            return self._send(200, {
                "ok": True, "path": "", "configured": False, "source": "none",
                "default": "", "local_override": "", "system_value": "",
                "field": "obsidian.vault_path",
                "exists": False, "is_dir": False, "md_count": 0,
                "truncated": False, "looks_like_obsidian": False,
                "note": "mock：没绑库（这一段只看形状，不看有没有库）",
            })
        if p == "/setting/impact":
            # 形状照 utils/setting_impact.status()：checked=False 表示**没算过**，
            # 不是“全都对得上”（这个区别是那块面板的整个意义）。
            return self._send(200, {
                "checked": False,
                "reason": "mock：还没有基线（阶段 5 没跑过）",
                "baseline_at": None, "stale": [], "missing": [], "chapters": 0,
            })
        if p == "/review/structure/locate":
            return self._send(200, {
                "ok": True, "exists": True, "caliber_version": 3,
                "missing_criteria": [],
                "chapters": [{
                    "chapter": 1,
                    "located": [{
                        "code": "dialogue_cover", "label": "对话段占比", "unit": "比例",
                        "value": 0.18, "limit": 0.35, "direction": "min",
                        "hint": "几乎没有对话段 —— 通篇叙述，节奏容易发闷",
                        "items_kind": "paragraphs",
                        "items": [
                            {"para": 3, "hanzi": 260,
                             "text": "雾从港口爬上来，停在窗棂上，窗外那盏灯一直亮着…"},
                            {"para": 7, "hanzi": 180,
                             "text": "他把箱子推到墙角，坐下来，听见楼下有人在搬东西…"},
                        ],
                    }],
                }],
                "note": "只把越线项拆到段级；改不改、怎么改是作者的判断",
            })
        if p == "/judge/caliber/upgrade":
            # POST 也走这里（mock 的 do_POST 会转发到同一处理器）
            CALIBER["upgraded"] = True
            return self._send(200, {"ok": True, "changed": True, "version": 4,
                                    "added": ["J16", "J17", "J18", "J19", "J20", "J21", "J22"],
                                    "filled": []})
        if p == "/review/structure":
            # 结构指标（2026-12-07）：默认给**老口径**状态（缺 J16–J21），
            # 这样界面必须显示“补齐口径表”按钮；补完之后（CALIBER.upgraded）
            # 才给正常的六项，用来验“按钮真的起作用”。
            up = bool(CALIBER.get("upgraded"))
            return self._send(200, {
                "ok": True, "exists": True,
                "caliber_version": 4 if up else 3,
                "dimensions": [
                    {"code": "question_ratio", "label": "问号占对白", "unit": "比例",
                     "direction": "min", "criterion": "J16",
                     "hint": "对白全是陈述句"},
                    {"code": "single_turn_streak", "label": "连续单回合问答", "unit": "组",
                     "direction": "max", "criterion": "J17", "hint": "一问一答连续太多"},
                    {"code": "speaker_spread", "label": "角色间平均句长差", "unit": "字",
                     "direction": "min", "criterion": "J18", "hint": "声音没有区分度"},
                    {"code": "aphorism_density", "label": "格言式单句密度", "unit": "比例",
                     "direction": "max", "criterion": "J19", "hint": "说教味"},
                    {"code": "dialogue_cover", "label": "对话段占比", "unit": "比例",
                     "direction": "min", "criterion": "J20", "hint": "通篇叙述"},
                    {"code": "avg_para_len", "label": "平均段长", "unit": "字",
                     "direction": "max", "criterion": "J21", "hint": "段落太长"},
                ],
                "missing_criteria": [] if up else ["J16", "J17", "J18", "J19", "J20", "J21"],
                "chapters": [
                    {"chapter": 1,
                     "metrics": {"question_ratio": 0.04, "single_turn_streak": 14,
                                 "speaker_spread": None, "aphorism_density": 0.09,
                                 "dialogue_cover": 0.18, "avg_para_len": 96.0},
                     "triggered": ([{"code": "dialogue_cover", "label": "对话段占比",
                                     "value": 0.18, "limit": 0.35, "direction": "min",
                                     "hint": "几乎没有对话段 —— 通篇叙述，节奏容易发闷"}]
                                   if up else []),
                     "na": [], "needs_sampling": up},
                ],
                "summary": {"chapters": 1, "needs_sampling": [1] if up else [],
                            "over_dialogue_max": [], "dialogue_max": 0.35,
                            "triggered_count": {"dialogue_cover": 1 if up else 0},
                            "metrics_mean": {"question_ratio": 0.04,
                                             "single_turn_streak": 14,
                                             "speaker_spread": None,
                                             "aphorism_density": 0.09,
                                             "dialogue_cover": 0.18,
                                             "avg_para_len": 96.0}},
                "note": "只提示人工抽样，不判合格、不合成总分",
                "warnings": [],
            })
        if p == "/whoami":
            return self._send(200, {"ok": True, "trusted_gui": False,
                                    "refusal_code": "NOT_GUI",
                                    "refusal_reason": "（mock：e2e 不看文案）",
                                    "source_claim": "", "token_present": False,
                                    "agent_mode": False, "engine": "direct",
                                    "project_root": "<mock>", "note": "mock"})
        if p == "/state":
            if COLD:
                st = json.loads(json.dumps(STATE))
                st["book"] = ""
                st["has_work"] = False
                st["archived"] = []
                for s in st["stages"]:
                    s.clear()
                st["stages"] = [{"stage": n, "status": "pending", "approved": None} for n in range(1, 8)]
                return self._send(200, dict(st, engine=ENGINE))
            # 2026-11-25：engine 由 /state 提供（/models 已下线）
            return self._send(200, dict(STATE, engine=ENGINE))
        if p == "/review/three_state":
            # 三份稿对照（2026-11-14）：字段与真 handler 的返回同形。
            # 缺这条时审稿页那块点开只剩“读不到对照”，面板等于没被验收过。
            return self._send(200, {
                "ok": True, "exists": True,
                "summary": {
                    "chapters": 2,
                    "pairs": {"raw→checked": 3, "checked→refined": 1},
                    "removed_chars": {"raw→checked": 214, "checked→refined": 18},
                    "by_clue": {"long_narration": 1, "dialogue": 1, "unclassified": 2},
                    "layer_chars": {"raw": 4820, "checked": 3606, "refined": 3588},
                },
                "chapters": [
                    {"chapter": 1, "layers": {"raw": 9, "checked": 6, "refined": 6},
                     "pairs": [
                         {"from": "raw", "to": "checked", "removed": [
                             {"index": 2, "clues": ["long_narration"],
                              "text": "窗外的雨一直没停，他把窗关严，屋里反倒更闷了，"
                                      "桌面上的茶从烫口放到温，一口也没动过。"},
                             {"index": 5, "clues": ["dialogue"],
                              "text": "“我明天再过来。”"},
                             {"index": 7, "clues": ["unclassified"],
                              "text": "三天后，档案室的锁换了。"},
                         ], "added": []},
                         {"from": "checked", "to": "refined", "removed": [], "added": []},
                     ]},
                    {"chapter": 2, "layers": {"raw": 4, "checked": 3, "refined": 3},
                     "pairs": [
                         {"from": "raw", "to": "checked", "removed": [], "added": []},
                         {"from": "checked", "to": "refined", "removed": [
                             {"index": 1, "clues": ["unclassified"],
                              "text": "他忽然明白了什么。"},
                         ], "added": []},
                     ]},
                ],
            })
        if p == "/review/unreadable":
            # 读不通的句子（2026-11-14）：字段与真 handler 同形。
            return self._send(200, {
                "ok": True, "total": 2,
                "chapters": [
                    {"chapter": 1, "file": "data/chapters/refined/01.md", "layer": "refined",
                     "chars": 3606, "count": 2,
                     "hits": [
                         {"code": "fragment_sentence", "label": "碎句（没头没尾）", "count": 1,
                          "samples": ["睡"],
                          "hint": "这句单独成句，但读不出谁做了什么；补出主语和动作，或并回上一句"},
                         {"code": "dangling_connector", "label": "半句话（引介语之后没有主句）",
                          "count": 1, "samples": ["包括这条在内，也是话"],
                          "hint": "“包括 / 除了 / 对于……”后面要跟一个完整的主句，别让它悬着"},
                     ]},
                    {"chapter": 2, "file": "data/chapters/refined/02.md", "layer": "refined",
                     "chars": 1800, "count": 0, "hits": []},
                ],
                "boundary": "只抓结构缺件（没头没尾、半句话）。语义上讲不通的句子要读懂上下文，机器判不了。",
            })
        if p == "/setting/conflicts":
            # 素材裁决（2026-11-14）：自动检出 0 张卡 + 两条人工整理的分歧 ——
            # 正好覆盖“0 张卡警告分支”与“选一版”两个新界面状态。
            return self._send(200, {
                "ok": True, "checked": True, "reason": "",
                "card_count": 0, "review_count": 2,
                "counts": {"adopted": 12, "rejected": 1, "uncertain": 0},
                "tombstones": ["旧写法"],
                "manual_stats": {"total": 2, "pending": 2, "decided": 0},
                "hint": "一份素材卡都没认出来（0 张）—— 卡片要写成“# 角色：名字”这样的标题，"
                        "字段写在“## 基本信息”下面的“- 字段：值”。"
                        "下面 2 条是人工整理的分歧，照样要你裁；“没有待裁决”不等于素材之间没矛盾，"
                        "它只说明这两条路都没找到。",
                "review_conflicts": [
                    {"id": "A1", "source": "manual", "name": "柯砚", "field": "姓名",
                     "severity": "review", "question": "主角姓什么？", "current": "柯砚",
                     "suggestion": "柯砚。4-4 修订稿给了改姓的制度理由。",
                     "values": [
                         {"value": "岑砚", "file": "角色设定2031-1-30.md", "excerpt": "名称：岑砚"},
                         {"value": "柯砚", "file": "角色设定2031-4-4.md", "excerpt": "以本稿为准"},
                     ], "decided": None},
                    {"id": "B1", "source": "manual", "name": "糜生", "field": "年龄",
                     "severity": "review", "question": "糜生多大？", "current": "四十七岁",
                     "suggestion": "四十七。正文那句话带场景。",
                     "origin": "ai-screen",
                     "values": [
                         {"value": "四十七岁", "file": "白鹭线设定2.md", "excerpt": "四十七岁"},
                         {"value": "42 岁", "file": "角色名册_草.md", "excerpt": "42 岁"},
                     ], "decided": None},
                ],
            })
        if p == "/pool/stats":
            return self._send(200, {"ok": True, "exists": True, "books": 7, "chapters": 34,
                                    "paragraphs": 1013, "skipped_short": 3158,
                                    "skipped_long": 0, "built_at": "2026-11-14T11:20:00"})
        if p == "/pool/facets":
            return self._send(200, {"ok": True,
                                    "people": [["岑砚", 60], ["糜生", 29], ["矢车", 26]],
                                    "places": [["盐埕", 32], ["拾穗厅", 15]]})
        if p == "/pool/search":
            q = (self._query().get("q") or [""])[0]
            if not q:
                return self._send(200, {"ok": True, "items": [], "total": 0,
                                        "hint": "给一个关键词，或选一个人物/地名 —— "
                                                "池子不会一次性把全部段落吐出来"})
            return self._send(200, {
                "ok": True, "total": 2, "offset": 0, "limit": 20,
                "items": [
                    {"id": "潮汐档案#01#3", "book": "潮汐档案__20261103_114216",
                     "layer": "refined", "chapter": 1, "index": 3, "chars": 72,
                     "tags": {"people": ["岑砚"], "places": ["盐埕"]},
                     "text": "岑砚把手插进袖子里。他指腹上有几处旧茧，常年按石头按出来的，"
                             "硬得像另外长了一层皮。"},
                    {"id": "潮汐档案#09#1", "book": "潮汐档案__20261103_114216",
                     "layer": "refined", "chapter": 9, "index": 1, "chars": 33,
                     "tags": {"people": [], "places": ["盐埕"]},
                     "text": "船在第五天早上起锚。回程逆风，走了四天半。到盐埕那天下了雨。"},
                ],
            })
        if p == "/review/chapter_function":
            # 章职能核查（2026-11-14）：一章通过、一章需过目 —— 两个界面状态都覆盖。
            return self._send(200, {
                "ok": True, "checked_at": "2026-11-14T12:30:00",
                "stats": {"chapters": 2, "with_body": 2, "need_attention": 1},
                "chapters": [
                    {"chapter": 1, "title": "最后一班不载客", "body": "data/chapters/refined/01.md",
                     "layer": "refined", "chars": 5682, "notes": [], "needs_attention": [],
                     "checks": [
                         {"field": "涉及角色", "level": "strong", "verdict": "全部出现", "required": ["柯砚", "矢车"], "hit": ["柯砚", "矢车"], "partial": [], "miss": []},
                         {"field": "场景", "level": "strong", "verdict": "全部出现（含部分写法）", "required": ["盐埕夜航船码头"], "hit": [], "partial": ["盐埕夜航船码头"], "miss": []},
                         {"field": "核心事件", "level": "weak", "verdict": "点到的 柯砚、老太太 都在正文里", "required": ["柯砚", "老太太"], "hit": ["柯砚", "老太太"], "partial": [], "miss": []},
                         {"field": "悬念钩子", "level": "na", "verdict": "不可判定（这一段里没有已知的人名 / 地名）", "required": [], "hit": [], "partial": [], "miss": []},
                     ]},
                    {"chapter": 11, "title": "归还", "body": "data/chapters/refined/11.md",
                     "layer": "refined", "chars": 5900, "notes": [],
                     "needs_attention": ["涉及角色：祁雉 大纲点名了，正文里没出现（也可能是换了写法，你自己看一眼）"],
                     "checks": [
                         {"field": "涉及角色", "level": "strong", "verdict": "缺 1 个：祁雉", "required": ["柯砚", "祁雉"], "hit": ["柯砚"], "partial": [], "miss": ["祁雉"]},
                         {"field": "场景", "level": "strong", "verdict": "全部出现", "required": ["第七号封声堤"], "hit": ["第七号封声堤"], "partial": [], "miss": []},
                         {"field": "核心事件", "level": "weak", "verdict": "点到的 柯砚 都在正文里", "required": ["柯砚"], "hit": ["柯砚"], "partial": [], "miss": []},
                     ]},
                ],
            })
        # /models 与 /models/available 已于 2026-11-25 F8 下线（前端改读 /state.engine），
        # mock 不再提供这两个分支。
        if p == "/costs":
            return self._send(200, {"entries": []})
        if p == "/costs/summary":
            # totals 必须带真实字段：前端 estimatedRemainingCost 读 totals.cost_yuan，
            # 空 totals 会让它走“数据缺失不显示”分支 —— 那样 NaN 修复等于没被验到。
            return self._send(200, {"by_stage": [], "by_model": [], "totals": {
                "cost_yuan": 3.75, "tokens_in": 128000, "tokens_out": 41000,
                "calls": 26, "run_id": 20261024,
                # 计价口径（F-4）：缺这一段，成本页就只剩一个数字，
                # 看不出“这是按量计价还是订阅流量”
                "billing": {
                    "engine": "direct", "money_metered": True,
                    "note": "费用按官方价目表估算（价目表里没有的模型记 0）。"
                            "token 用量按实际发生的记账。",
                    "io_ratio": 3.1,
                    "io_note": "输入:输出 比值偏大是正常的 —— 每次请求都要重发设定、大纲与前文；这个数不是产出效率。",
                },
            }})
        if p == "/costs/rates":
            # 定价编辑器需要这个端点；空表 = 全部走源码刊例价
            return self._send(200, {"rates": {}, "source": "mock"})
        if p == "/costs/streaming":
            # 形状与真后端一致（2026-11-05）：token 合计 / 占闸门比例 / 单次最大输入 /
            # 上下文来源 —— 少一个，成本页的“用量”视图在验收截图里就是空白。
            return self._send(200, {
                "ok": True, "running": False, "spent_yuan": 12.3456, "limit_yuan": 50.0,
                "pct": 24.7, "warn_ratio": 0.7,
                "tokens_in": 412345, "tokens_out": 98765, "cache_read": 301122,
                "tokens_total": 511110, "max_call_tokens_in": 48211,
                "token_limit": {"enabled": True, "max_total_tokens": 500000000,
                                "per_request_max_tokens": 200000,
                                "chapter_max_tokens": 3000000},
                "token_pct": 5.11, "engine": "hermes",
                "context": {
                    "sources": [
                        {"name": "设定集", "path": "data/setting/setting.json", "chars": 43984, "exists": True},
                        {"name": "整体大纲", "path": "data/outline/global.md", "chars": 3030, "exists": True},
                        {"name": "滚动摘要", "path": "data/summaries/rolling.md", "chars": 3531, "exists": True},
                        {"name": "一致性记录", "path": "data/state/story_state.json", "chars": 0, "exists": False},
                    ],
                    "total_chars": 50545,
                    "task_book": {"files": 32, "bytes": 816298},
                    "note": "上面这些是文件里原有的字数（不是一次请求实际送进模型的量）。",
                },
                "calls": 12, "estimated_calls": 0,
                # budget_left 必须给：真后端用 `budget_left = limit_yuan - spent_yuan`
                # 算出来（nf_api.build_streaming_cost）。mock 少了它，界面上
                # “预算剩余”显示 ¥0.00 而“本次花费”显示 ¥12.35 —— 看图像 bug，
                # 实则是夹具缺字段。验收要能反映真后端的行为，就得照真后端的算术补。
                "budget_left": round(50.0 - 12.3456, 6),
            })
        if p == "/chapters/context":
            # 上下文包（2026-11-05）：审阅台右栏的读数（形状与 /chapters/context 一致）
            return self._send(200, {
                "ok": True, "chapter": int((self._query().get("n") or ["1"])[0]),
                "outline_chars": 455, "hint": "",
                "summary": {
                    "recalled": 6, "candidates": 25, "dropped": 19,
                    "by_dim": {"foreshadow": 5, "character": 1},
                    "rolling_chapters": 4, "rolling_omitted": 0,
                    "chars": 2105,
                    "budget": {"rolling_chars": 2600, "recall_chars": 2400,
                               "rolling_window": 8, "recall_top_k": 6},
                    "allocated": {"rolling": 971, "recall": 1109},
                    "open_foreshadows": 4, "stale_foreshadows": 0,
                },
                "foreshadow": {"total": 12, "open": 4, "stale": 0, "items": [], "note": ""},
                "recalled": [
                    {"dim": "foreshadow", "text": "结局三案：岑砚把自己的声音存进叠景", "why": "命中：岑砚"},
                    {"dim": "character", "chapter": 1, "text": "第1章：岑砚夜里在渡口接到第三只沉木箱", "why": "命中：岑砚"},
                ],
            })
        if p == "/chapters/dispatch":
            # 派单候选（2026-11-25，总账 F7）：这章还没派过单就是 exists:false ——
            # **不是错误**。e2e 有“章节链路无 4xx”的断言，缺这一条会被算成接口坏了
            # （真后端 nf_api_domains/chapters.py 的 handle_chapters_dispatch 同形）。
            try:
                n = int((self._query().get("n") or ["1"])[0])
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "n 必填且为章节号"})
            return self._send(200, {"ok": True, "exists": False, "n": n, "items": []})
        if p in ("/chapters/layers", "/chapters/content", "/chapters/paragraphs",
                 "/judge/inline_marks"):
            # 三层正文 / 单层全文 / 段落列表（B7，2026-11-06）：缺这三条时审阅台中栏
            # 恒停在“读取中”或直接报错，**列宽与行宽在 e2e 里根本量不到**。
            try:
                n = int((self._query().get("n") or ["1"])[0])
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "n 必填且为章节号"})
            if n < 1:
                return self._send(400, {"ok": False, "error": "n 必填且为章节号"})
            text = chapter_text(n)
            words = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
            if p == "/chapters/paragraphs":
                paras = [{"index": i, "text": _MOCK_PARA, "chars": len(_MOCK_PARA)}
                         for i in range(40)]
                return self._send(200, {"ok": True, "chapter": n, "layer": "refined",
                                        "count": len(paras), "paragraphs": paras})
            meta = {"exists": True, "chars": len(text),
                    "bytes": len(text.encode("utf-8")), "words": words,
                    "title": "第%d章 验收章" % n,
                    "mtime": 1762300000.0, "mtime_text": "2026-11-06 10:00"}
            if p == "/chapters/content":
                want = ((self._query().get("layer") or ["refined"])[0] or "refined").strip()
                if want not in ("raw", "checked", "refined"):
                    return self._send(400, {"ok": False,
                                            "error": "layer 须为 raw / checked / refined"})
                body = dict(meta, ok=True, n=n, layer=want, content=text)
                return self._send(200, body)
            if p == "/judge/inline_marks":
                # 阅读态行内标记（F2，2026-11-29）：段号 0 起，与阅读态数组下标同源。
                # 夹具里固定命中第 0 段与第 2 段 —— 这样几何判据与“两类可分辨”
                # 都能真的量到东西（零命中的夹具会让判据空转）。
                want = ((self._query().get("layer") or ["refined"])[0] or "refined").strip()
                if want not in ("raw", "checked", "refined"):
                    return self._send(400, {"ok": False,
                                            "error": "layer 须为 raw / checked / refined"})
                marks = [
                    {"para_index": 0, "para_no": 1, "rule_id": "J02",
                     "rule_name": "伪具体·纯动作句",
                     "sentence": "他推门进来。",
                     "why": "这句只有动作，不改变处境/不揭示信息", "fix_type": "删/补功能"},
                    {"para_index": 2, "para_no": 3, "rule_id": "J03",
                     "rule_name": "长句上限",
                     "sentence": "她把那三行标准念了一遍。",
                     "why": "这句 40 字，超过口径 32 字", "fix_type": "拆句"},
                ]
                return self._send(200, {"ok": True, "chapter": n, "layer": want,
                                        "marks": marks, "ready": True, "base": 0,
                                        "total": len(marks),
                                        "hint": "这些是机器判据在正文里命中的位置；是否要改由你定。"})
            layers = {}
            for lay in ("raw", "checked", "refined"):
                layers[lay] = dict(meta, layer=lay,
                                   path="data/chapters/%s/%02d.md" % (lay, n))
            return self._send(200, {
                "ok": True, "n": n, "layers": layers, "current_layer": "refined",
                "last_modified_layer": "refined", "target_words": [4000, 7200],
                "note": "raw=原稿 · checked=逻辑检查后 · refined=润色后（成品层，编辑器默认打开）",
            })
        if p == "/config/project":
            return self._send(200, {"ok": True, "config": {"book": {"name": "验收用书", "chapters": 12}}})
        if p == "/outline/compass":
            # 指南针（roadmap 7.3）：形状与 nf_api_domains/outline.handle_compass_get 一致。
            # 有内容（不是 exists:false），否则面板只显示空态，看不出表单/提示条的渲染。
            return self._send(200, {
                "ok": True, "exists": True,
                "compass": {
                    "ending_direction": "主角放弃封印，让核心的力量流散到世间各处去",
                    "active_threads": [
                        {"text": "沈砚与程砧的信任裂痕", "planted": 2},
                        {"text": "暗卫的真实目的"},
                    ],
                    "scale_estimate": 120, "volume_at_update": 3,
                    "updated_at": "2026-11-20 10:12",
                },
                "valid": True, "problems": [],
                "warnings": ["指南针未更新（已过 2 卷）：写到新一卷时建议回头校准一次"],
                "history_note": "终局方向变更自动存 data/outline/history/compass_v*.json",
            })
        if p == "/setting/stale":
            # 设定引用过期（M10）：两条待核 + 一条新引用（形状与真后端一致）
            return self._send(200, stale_payload())
        if p == "/plan/list":
            # 规划四态（丙0/丙1）：清单版与画布版读同一份（2026-11-04 画布验收）
            return self._send(200, plan_payload())
        if p == "/writing_rules":
            # 作品写作约束（M12）：有内容（让界面渲染出真文本与字数）
            txt = ("必须：全篇第三人称限知，跟随主视角\n"
                   "禁止：现代科技名词\n"
                   "禁止：解释人物心理（用动作与对白代替）")
            return self._send(200, {"ok": True, "exists": True, "text": txt,
                                    "chars": len(txt), "max_chars": 6000,
                                    "mtime": 1793766000.0,
                                    "path": "data/writing_rules.md",
                                    "note": "作品级写作约束（mock）"})
        if p == "/costs/overview":
            # 用量总览（2026-11-28）：形状与 nf_api_domains.misc.handle_costs_overview
            # 逐字段一致。刻意喂两件事：① 21 天连续数据（含一天为零，验补零不跳空）；
            # ② 5.4% 的极低占用 + 3 个活跃日 —— 预测分支必须走 status="ok"
            # （样本 <2 天时走 insufficient，那个分支由 COLD 之外的独立夹具覆盖）。
            _days = []
            _base = 90000
            for _i in range(21):
                _t = 0 if _i == 9 else _base + (_i % 5) * 18000   # 第 10 天为零
                _days.append({
                    "date": "2026-11-%02d" % (6 + _i),
                    "tokens_in": int(_t * 0.82), "tokens_out": int(_t * 0.18),
                    "cache_read": int(_t * 0.5), "cost_yuan": 0.0,
                    "calls": 0 if _t == 0 else 3, "tokens_total": _t,
                })
            _active = sum(1 for d in _days if d["tokens_total"] > 0)
            _total = sum(d["tokens_total"] for d in _days)
            _rate = _total // max(1, _active)
            return self._send(200, {
                "ok": True,
                "daily": _days,
                "period": {
                    "days": 21, "start": "2026-11-06", "end": "2026-11-26",
                    "tokens_total": _total, "calls": sum(d["calls"] for d in _days),
                    "active_days": _active,
                    "token_limit": 500000000,
                    "used_pct": round(_total / 500000000 * 100, 2),
                    "money_metered": False,
                    "note": "滚动窗口（最近 21 天），不是自然月 —— 账期由 DSH 订阅侧管，"
                            "墨坊只记实际发生的用量。",
                },
                "forecast": {
                    "window_days": 21, "rate_per_active_day": _rate,
                    "active_days": _active, "status": "ok",
                    "projected_tokens": _rate * 21,
                    "hits_limit_on": "2027-02-14",
                    "note": "按本期的日均速度线性外推（有数据的日子取平均，不是日历天数）。",
                },
                "by_model": [
                    {"model": "DeepSeek V4.1 Flash", "tokens": int(_total * 0.72), "calls": 41},
                    {"model": "kimi-k2.6", "tokens": int(_total * 0.21), "calls": 12},
                    {"model": "LongCat-2.0", "tokens": int(_total * 0.07), "calls": 4},
                ],
            })
        if p == "/truncated":
            # 残稿清单（2026-11-28）：形状与 truncated_store.list_items() 逐字段一致。
            # 三份刻意覆盖三个分支：可采纳（字数过线）/ 太短（不给采纳按钮）/
            # 已采纳（状态列变成“第 N 章 · 残稿”+ 已补齐）。
            # 少了后两条，面板的禁用与“已补齐”分支永远走不到，等于没验收。
            return self._send(200, {
                "ok": True, "count": 3,
                "min_chars": 300,
                "dir": "data/state/truncated",
                "adopted": {"1": {"from": "ch05_停在_20261120_101010.txt",
                                  "at": "2026-11-21 09:00"}},
                "items": [
                    {"name": "ch07_停在_20261127_141414.txt", "chars": 2841,
                     "at": "2026-11-27 14:14", "chapter_hint": "7",
                     "preview": "雨在子时停了。他把最后一盏灯捻小，听见院墙外面有人敲门，"
                                "三下，停一停，又三下——跟灵堂里报时辰的板子一个节奏。",
                     "adoptable": True, "adopted_as": None},
                    {"name": "ch05_停在_20261120_101010.txt", "chars": 3120,
                     "at": "2026-11-20 10:10", "chapter_hint": "5",
                     "preview": "他在档案室坐到天亮，把那本册子翻到背面，看见一行不是他写的字。",
                     "adoptable": True, "adopted_as": 5},
                    {"name": "ch09_停在_20261126_090909.txt", "chars": 78,
                     "at": "2026-11-26 09:09", "chapter_hint": "9",
                     "preview": "风从门缝灌进来，他还没",
                     "adoptable": False, "adopted_as": None},
                ],
            })
        if p == "/foreshadow":
            # 伏笔台账（2026-11-28）：四档状态各一条 + 一条超期。
            # 为什么不给空清单：面板的 statusLabel / stale 底色 / 三条操作按钮的禁用态
            # 全靠数据驱动，空 items 时以上分支一个都走不到。
            return self._send(200, {
                "ok": True,
                "summary": {"total": 4, "open": 1, "advanced": 1,
                            "closed": 1, "abandoned": 1, "stale": 1},
                "stale_after": 8, "latest_chapter": 12,
                "notes": ["有 1 条线索超过 8 章没推进 —— 要么回收，要么明确标“已放弃”，悬着最伤人"],
                "items": [
                    {"id": "ch02-1", "text": "沈砚与程砧之间的信任裂痕",
                     "planted": 2, "advanced": [], "last": 2, "status": "open",
                     "source": "auto", "stale": True, "idle": 10},
                    {"id": "ch04-1", "text": "暗卫的真实目的",
                     "planted": 4, "advanced": [7, 9], "last": 9, "status": "advanced",
                     "source": "auto", "stale": False, "idle": 3},
                    {"id": "ch05-1", "text": "那本册子背面的一行字",
                     "planted": 5, "advanced": [6], "last": 6, "status": "closed",
                     "source": "human", "reason": "第 12 章当着程砧的面念出来了",
                     "at": "2026-11-22 10:00", "stale": False, "idle": 6},
                    {"id": "ch08-1", "text": "西市那位不肯露脸的铜匠",
                     "planted": 8, "advanced": [], "last": 8, "status": "abandoned",
                     "source": "human", "reason": "这一段连同整条支线砍掉，铜匠不再出现",
                     "at": "2026-11-24 16:20", "stale": False, "idle": 4},
                ],
            })
        if p == "/consistency/report":
            # 一致性检查（2026-12-22）：mock 只给最小真实形状，够面板渲染三条分支：
            # 发现列表（错误/警告/提示）、出场分布（4 角色 × 12 章）、从未同章一对。
            cols = [{"no": i, "title": "第%d章" % i} for i in range(1, 13)]
            rows = []
            for name, per in (
                ("沈砚", {i: (i % 3) + 1 for i in range(1, 13)}),
                ("主角甲", {i: 1 for i in range(1, 11)}),
                ("主角乙", {i: 1 for i in range(2, 12)}),
                ("程砧", {1: 2, 4: 1, 7: 3, 10: 1}),
            ):
                cells = [per.get(i, 0) for i in range(1, 13)]
                rows.append({
                    "name": name, "cells": cells, "total": sum(cells),
                    "span": sum(1 for c in cells if c), "first": min(per),
                    "last": max(per), "max": max(cells) or 1,
                    "per_chapter": {str(k): v for k, v in per.items()},
                })
            return self._send(200, {
                "ok": True, "generated_at": "2026-12-22T10:00:00", "chapter_count": 12,
                "chapters": [{"no": c["no"], "file": "%02d.md" % c["no"],
                              "layer": "raw", "title": c["title"]} for c in cols],
                "lore": {"character_count": 4, "known_name_count": 4, "alias_count": 0},
                "findings": [
                    {"rule": "name-drift", "rule_label": "名字变体", "severity": "error",
                     "chapter": 1, "title": "疑似名字变体：沈言",
                     "message": "“沈言”出现 3 次，“沈砚”出现 30 次。与“沈砚”仅一字之差，疑为笔误，但设定集未登记。",
                     "file": "01.md", "line": 4, "snippet": "沈言说：“我明天再来。”",
                     "hint": "若两者本就是两个不同的人，补进设定集即可消除本条。"},
                    {"rule": "repeated-sentence", "rule_label": "重复句", "severity": "warn",
                     "chapter": 3, "title": "第 3 章有 2 处完全相同的句子",
                     "message": "“窗外的雨落了一夜，院墙上的青苔全被打湿了。”出现 2 次，相隔 8 行。多半是改稿时旧的没删干净。",
                     "file": "03.md", "line": 12, "snippet": "窗外的雨落了一夜，院墙上的青苔全被打湿了。",
                     "hint": "若是有意复沓（如咒语、口号），可忽略；否则检查是否重复粘贴。"},
                    {"rule": "character-dropout", "rule_label": "角色断线", "severity": "info",
                     "chapter": 5, "title": "“程砧”在第 10 章之后再未出现",
                     "message": "它出现过 4 章、共 7 次，最后 2 章彻底缺席（全书 12 章）。",
                     "file": "10.md", "line": 1, "snippet": "",
                     "hint": "阶段性角色正常退场可忽略；若是主要角色，检查是否漏写或忘了收线。"},
                ],
                "summary": {"total": 3, "error": 1, "warn": 1, "info": 1},
                "matrix": {"cols": cols, "rows": rows},
                "never_met": [["主角甲", "主角乙"]],
                "foreshadow": {"stats": {"total": 4, "with_planted": 2, "no_planted": 2,
                                         "evidence_checked": 1, "evidence_ok": 1,
                                         "evidence_missing": 1, "paid": 0, "broken": 0}},
                "notes": ["伏笔记录里有 1 条没有“埋点原句”，未做原文回验 —— 不从章大纲钩子猜原句。"],
                "baseline_diff": None,
            })
        if p == "/config/writing_presets":
            # 写作预设（2026-11-28）：两套好预设 + 一套解析失败的 + 当前生效值 + 两条历史。
            # current 必须有值 —— 面板顶部那排 chip 只在非空时渲染；
            # presets 里留一条 error —— table 里那个 err-line 分支否则永远走不到。
            return self._send(200, {
                "ok": True,
                "keys": ["style", "style_notes", "target_words", "form", "language", "genre"],
                "current": {"style": "冷峻克制，多短句", "target_words": [4000, 7200],
                            "form": "narrative", "language": "zh"},
                "presets": [
                    {"id": "noir", "keys": ["style", "style_notes", "target_words"],
                     "form": "narrative", "mtime": "2026-11-20 11:02"},
                    {"id": "shuxin", "keys": ["style", "form", "language"],
                     "form": "epistolary", "mtime": "2026-11-23 09:41"},
                    {"id": "broken", "keys": [], "form": "",
                     "error": "preset 文件解析失败：Expecting value: line 1 column 1"},
                ],
                "history": [
                    {"at": "2026-11-23T09:41:00", "preset": "shuxin",
                     "prev": {"style": "冷峻克制，多短句"}},
                    {"at": "2026-11-20T11:02:00", "preset": "noir", "prev": {}},
                ],
                "note": "只收写作要求；书名/章数/作者是作品身份，不进预设",
            })
        if p == "/onboarding/status":
            # 新手序列引导（I-1）：真后端按盘上事实算，mock 按固定剧本喂同一形状。
            # 关键：COLD 下必须只有 project 是 current（序列严格），
            # 非 cold 下模拟 stage6 done 未审批 → gate 抢 current（审批门优先于继续烧 token）。
            steps = []

            def _step(sid, title, how, action, state, evidence=""):
                steps.append({"id": sid, "title": title, "done": state == "done",
                              "state": state, "evidence": evidence, "how": how,
                              "action": action})

            if COLD:
                _step("project", "建项目", "“项目”页签 → ＋ 新建项目；填书名 / 类型 / 章数",
                      {"kind": "new_project"}, "current", "还没有项目")
                _step("materials", "放素材", "“素材”页签 → 放素材卡到 materials/raw/",
                      {"kind": "tab", "tab": "materials"}, "todo", "素材卡 0 张 / 碎片 0 条")
                for sid, title, how, action in (
                        ("model", "配模型", "“设置”→ 模型与引擎", {"kind": "tab", "tab": "settings", "settings_tab": "models"}),
                        ("stage1", "阶段 1 · 素材 → 设定集", "“流水线”→ 执行下一步", {"kind": "tab", "tab": "pipeline", "spot": "flow-run"}),
                        ("stage2", "阶段 2 · 整体大纲", "“大纲”", {"kind": "tab", "tab": "outline"}),
                        ("gate", "审批放行", "“收件箱”→ 通过", {"kind": "tab", "tab": "inbox", "spot": "gate-list"}),
                        ("stage4", "阶段 4 · 逐章写作", "“流水线”", {"kind": "tab", "tab": "pipeline", "spot": "flow-run"}),
                        ("export", "导出成品", "“导出”页签", {"kind": "tab", "tab": "export"})):
                    _step(sid, title, how, action, "todo",
                          "阶段 2 / 6 完成时会在这里停一次（阶段 3 不设门）" if sid == "gate" else "")
                done_n = 0
            else:
                _step("project", "建项目", "“项目”页签 → ＋ 新建项目", {"kind": "new_project"},
                      "done", "书名：验收用书")
                _step("materials", "放素材", "“素材”页签", {"kind": "tab", "tab": "materials"},
                      "done", "素材卡 6 张 / 碎片 2 条")
                _step("model", "配模型", "“设置”→ 模型与引擎",
                      {"kind": "tab", "tab": "settings", "settings_tab": "models"},
                      "done", "direct / glm-5.3")
                _step("stage1", "阶段 1 · 素材 → 设定集", "“流水线”→ 执行下一步",
                      {"kind": "tab", "tab": "pipeline", "spot": "flow-run"}, "done", "设定集已生成")
                _step("stage2", "阶段 2 · 整体大纲", "“大纲”",
                      {"kind": "tab", "tab": "outline"}, "done", "大纲已生成")
                _step("gate", "审批放行", "“收件箱”→ 逐个点“确认放行”；不满意就“打回”并写原因",
                      {"kind": "tab", "tab": "inbox", "spot": "gate-list"},
                      "current", "有 1 处等你审：阶段 6（阶段 3 不设门）")
                _step("stage4", "阶段 4 · 逐章写作", "“流水线”",
                      {"kind": "tab", "tab": "pipeline", "spot": "flow-run"}, "done", "已落盘 12 章")
                _step("export", "导出成品", "“导出”页签", {"kind": "tab", "tab": "export"},
                      "todo", "还没有 Word 成品")
                done_n = 6
            return self._send(200, {"ok": True, "book": "" if COLD else "验收用书",
                                    "steps": steps,
                                    "next": next((s for s in steps if s["state"] == "current"), None),
                                    "progress": {"done": done_n, "total": len(steps)},
                                    "gates": [{"stage": 6}] if not COLD else [],
                                    "has_progress": not COLD, "target_chapters": 12})
        if p == "/config/target_words":
            # 单章字数区间（2026-11-03）：流水线页现在常驻一行“每章字数”，
            # 缺这条就在验收里显示“读取失败”，把新入口误判成坏入口。
            return self._send(200, {"ok": True, "current": [5000, 9000],
                                    "preset": [5000, 9000],
                                    "bounds": {"low": [500, 20000], "high": [500, 30000]}})
        if p == "/config/approval_gates":
            # 审批门（2026-11-08）：设置页新增的勾选表。回一份与出厂默认一致的形状，
            # 让视觉验收能真读到值（缺这条会显示“读取失败”，把新面板误判成坏面板）。
            return self._send(200, {"ok": True, "stages": [2, 6], "factory": [2, 6],
                                    "names": {"1": "素材归并", "2": "整体大纲", "3": "逐章大纲",
                                              "4": "逐章写作", "5": "逻辑检查", "6": "润色"},
                                    "path": "config/system.yaml",
                                    "field": "gates.require_approval",
                                    "material_autonomy": False,
                                    "note": "mock：勾上的阶段跑完停下来等你确认。"})
        if p == "/config/token_limit":
            # 止烧阈值面板（设置页）：回一份**与出厂预设一致**的数据，
            # 让视觉验收能真读到值，而不是只看到"读取失败"。
            preset = {"enabled": True, "per_request_max_tokens": 200000,
                      "per_request_pause_hermes": False,
                      "chapter_max_tokens": 3000000, "max_total_tokens": 500000000,
                      "warn_ratio": 0.7}
            return self._send(200, {
                "ok": True, "current": preset, "preset": preset,
                "bounds": {"per_request_max_tokens": [1000, 500000],
                           "chapter_max_tokens": [1000, 10000000],
                           "max_total_tokens": [100000, 1000000000],
                           "warn_ratio": [0.1, 1.0]},
                "path": "config/system.yaml", "field": "budget.token_limit",
                "note": "mock：engine: hermes 下金额阈值无效；止烧靠 token 上限。",
            })
        if p == "/chapters/quality":
            # 确定性质量数据（验收用）
            return self._send(200, {"ok": True, "total": 12, "chapters": [
                {"n": 1, "quality": 7.5}, {"n": 2, "quality": 4.0},
                {"n": 3, "quality": 8.0}, {"n": 4, "quality": 6.5},
                {"n": 5, "quality": 3.0}, {"n": 6, "quality": 7.0},
                {"n": 7, "quality": 8.5}, {"n": 8, "quality": 5.5},
                {"n": 9, "quality": 7.0}, {"n": 10, "quality": 6.0},
                {"n": 11, "quality": 4.5}, {"n": 12, "quality": 8.0},
            ]})
        if p == "/gate/artifacts":
            # 审批门产物概况（2026-10-24 加，配 utils.stage_artifacts.summarize_artifacts）。
            # 故意喂**混合形态**：stage 6 的产物是目录（润色稿），必须走 kind="dir"
            # 的渲染分支显示“N 篇 · M 字”—— 若 mock 只给文件，验收就永远看不到
            # 目录分支，等于没验（前端正是因目录数不出来才加的这个端点）。
            stage = str((self._query().get("stage") or ["6"])[0])
            table = {
                "1": [{"path": "data/setting/setting.json", "exists": True,
                       "kind": "file", "lines": 214, "files": 0, "chars": 8932}],
                "2": [{"path": "data/outline/global.md", "exists": True,
                       "kind": "file", "lines": 388, "files": 0, "chars": 15204},
                      {"path": "data/outline/review_report.md", "exists": True,
                       "kind": "file", "lines": 96, "files": 0, "chars": 3120}],
                "6": [{"path": "data/chapters/refined", "exists": True,
                       "kind": "dir", "lines": 0, "files": 12, "chars": 148930}],
            }
            if stage not in table:
                return self._send(400, {"ok": False, "error": "stage 须为 1-8"})
            return self._send(200, {"ok": True, "stage": int(stage),
                                    "artifacts": table[stage]})
        if p == "/materials/list":
            # 2026-11-28：清单与 /materials/scan 必须说同一件事 —— 原来这里 items 为空、
            # scan 却说“会读 2 篇”，截图一放出来就是“0 个素材 / 会读 2 篇”自相矛盾
            # （作者刚为“界面必改”驳回，别让验收证据本身先打架）。
            # 2026-12-27（素材台账 P0）：四个状态各一条 + 回执（零产出 / 已否决
            # 仍在设定集引用）。界面截图要能看见“状态列、筛选、上次归并”。
            items = [
                {"name": "角色卡_阿岚.md", "size": 2048,
                 "modified": "2026-01-01 00:00:00", "kind": "text", "ext": ".md",
                 "sha256": "a" * 64, "editable": True,
                 "state": "adopted", "state_label": "采用",
                 "state_reason": "作者定稿，保留", "state_at": "2026-01-01T00:00:00",
                 "state_history": 1, "conflict_count": 0,
                "receipt": {"status": "incremental",
                            "reason": "已在上一轮并入（增量，不重读原文）",
                            "in_model": False,
                            "reused": False, "entries": 2,
                            "samples": ["characters: 阿岚"],
                            "zero_output": False}},
                {"name": "场景_渡口.md", "size": 1024,
                 "modified": "2026-01-01 00:00:00", "kind": "text", "ext": ".md",
                 "sha256": "b" * 64, "editable": True,
                 "state": "uncertain", "state_label": "存疑",
                 "state_reason": "与后文说法待核", "state_at": "2026-01-01T00:00:00",
                 "state_history": 1, "conflict_count": 1,
                 "receipt": {"status": "pending", "reason": "", "in_model": True,
                             "reused": False, "entries": 0, "samples": [],
                             "zero_output": True}},
                {"name": "旧设定_废弃.md", "size": 512,
                 "modified": "2026-01-01 00:00:00", "kind": "text", "ext": ".md",
                 "sha256": "c" * 64, "editable": True,
                 "state": "rejected", "state_label": "否决",
                 "state_reason": "与正典冲突，不用", "state_at": "2026-01-01T00:00:00",
                 "state_history": 2, "conflict_count": 0,
                 "receipt": {"status": "rejected",
                             "reason": "作者已否决：与正典冲突，不用",
                             "in_model": False, "reused": False, "entries": 1,
                             "samples": ["characters: 旧名"], "zero_output": False}},
                {"name": "README.md", "size": 256,
                 "modified": "2026-01-01 00:00:00", "kind": "text", "ext": ".md",
                 "sha256": "d" * 64, "editable": True,
                 "state": "undecided", "state_label": "未判",
                 "state_reason": "", "state_at": "", "state_history": 0,
                 "conflict_count": 0,
                 "receipt": {"status": "meta",
                             "reason": "元文件（登记 / 说明 / 索引类，不参与归并）",
                             "in_model": False, "reused": False, "entries": 0,
                             "samples": [], "zero_output": False}},
            ]
            return self._send(200, {
                "count": 4, "dir": "materials/raw", "items": items,
                "ledger": {
                    "states": {"undecided": 1, "adopted": 1, "uncertain": 1,
                               "rejected": 1},
                    "updated_at": "2026-01-01T00:00:00",
                },
                "receipt": {
                    "available": True, "ok": True, "error": "", "reused": False,
                    "mode": "incremental", "incremental": True,
                    "batches": 2, "reuse_reason": "",
                    "generated_at": "2026-01-01 00:00:00",
                    "updated_at": "2026-01-01 00:00:00", "run_id": "mock",
                    "counts": {"total": 4, "pending": 1, "incremental": 1,
                               "rejected": 1, "meta": 1},
                    "output_available": True, "zero_output": 1,
                    "rejected_still_referenced": 1, "untraced_entries": 1,
                    "skipped": [
                        {"name": "角色卡_阿岚.md", "status": "incremental",
                         "reason": "已在上一轮并入（增量，不重读原文）"},
                        {"name": "README.md", "status": "meta",
                         "reason": "元文件（登记 / 说明 / 索引类，不参与归并）"},
                        {"name": "旧设定_废弃.md", "status": "rejected",
                         "reason": "作者已否决：与正典冲突，不用"},
                    ],
                    "skipped_total": 3,
                },
            })
        if p == "/materials/scan":
            # 阶段 1 读入预览（2026-11-27）：界面不该让用户猜“我这篇算不算卡片”。
            return self._send(200, {
                "ok": True, "dir": "materials/raw",
                "read_count": 2,
                "read": ["角色卡_阿岚.md", "场景_渡口.md"],
                "skip_count": 2,
                "skipped": [
                    {"name": "README.md",
                     "reason": "元文件（登记 / 说明 / 索引类，不参与归并）"},
                    {"name": "旧设定_废弃.md",
                     "reason": "作者已判否（不进阶段 1）"},
                ],
                "warnings": [],
                "hint": ("阶段 1 只读这里列出的 .md / .txt / .markdown / .docx，"
                         "不要求模板格式；原始碎片不会直接进归并。"),
            })
        if p == "/materials/screen":
            # P1（2026-12-27）：AI 初筛展示用。只读候选：冲突进了设定页待裁，
            # 噪音挂在“场景_渡口”（存疑）上，给界面一个可见的“AI 疑似噪音”筛选。
            return self._send(200, {
                "ok": True, "available": True,
                "generated_at": "2026-01-01 00:00:00",
                "counts": {"materials": 2, "screened": 2, "batches": 1,
                           "conflicts": 1, "noise": 1, "queued_conflicts": 1,
                           "dropped": 0, "over_limit": 0, "oversize_skipped": 0,
                           "rejected": 1, "meta": 1, "unsupported": 0, "failed": 0},
                "conflicts": [{
                    "id": "ai-mock-1", "name": "渡口", "field": "船靠岸的时辰",
                    "question": "渡口的船每天什么时候靠岸？",
                    "values": [
                        {"value": "酉时", "file": "角色卡_阿岚.md",
                         "excerpt": "渡口的船每天酉时靠岸。"},
                        {"value": "卯时", "file": "场景_渡口.md",
                         "excerpt": "渡口的船每天卯时靠岸。"}],
                    "suggestion": "偏向酉时", "reason": "两份素材说法不同",
                    "batch": 1}],
                "noise": [{
                    "sha256": "b" * 64, "rel": "场景_渡口.md",
                    "reason": "只有一句场景描述，缺少能推进故事的设定",
                    "quote": "渡口在傍晚起雾。", "batch": 1}],
                "batches": [{"index": 1,
                             "files": ["角色卡_阿岚.md", "场景_渡口.md"],
                             "chars": 3072, "conflicts": 1, "noise": 1}],
                "skipped": [],
                "scope": {"materials": [
                    {"rel": "角色卡_阿岚.md", "sha256": "a" * 64, "words": 900},
                    {"rel": "场景_渡口.md", "sha256": "b" * 64, "words": 400}],
                    "rejected": ["旧设定_废弃.md"]},
                "tokens": {"input": 2000, "output": 300},
                "cost_yuan": 0,
            })
        if p == "/materials/reconcile":
            # 素材页顶部横幅的数据源（零 token 对账）。mock 环境没有登记表 →
            # no_meta，前端按设计不显示横幅。缺它会让每次切素材页都留一条 404。
            return self._send(200, {"ok": True, "verdict": "no_meta",
                                    "consistent": False,
                                    "summary": "素材目录里没有登记表（索引/清单），无需对账",
                                    "checked_at": "2026-01-01 00:00:00",
                                    "actual": {"posts": {"raw": 0, "scraps": 0},
                                               "dates": {}, "dates_total": 0},
                                    "meta_files": [], "warnings": []})
        if p == "/book_extract/status":
            # 成书提炼：假后端直接给“已完成”，界面不用等轮询就能进合并预览。
            return self._send(200, {"ok": True, "name": "old", "chapters": 3,
                                    "summarized": 3, "state": {"state": "done",
                                                               "stage_name": "完成"}})
        if p == "/sandbox/queue":
            # 有状态：默认只回待审（与真后端同口径，`?all=1` 才含已审）。
            all_ = (self._query().get("all") or ["0"])[0] in ("1", "true", "yes")
            items = [dict(it) for it in SANDBOX["items"]
                     if all_ or it["status"] == "pending"]
            stats = {"pending": sum(1 for it in SANDBOX["items"] if it["status"] == "pending"),
                     "approved": sum(1 for it in SANDBOX["items"]
                                     if it["status"] == "approved"),
                     "rejected": sum(1 for it in SANDBOX["items"]
                                     if it["status"] == "rejected")}
            return self._send(200, {"ok": True, "items": items, "stats": stats,
                                    "orphans": ["地点/无名渡口.md"],
                                    "sandbox_dir": "D:/Obsidian/Sandbox/Inbox"})
        if p == "/estimate":
            return self._send(200, ESTIMATE)
        if p == "/logs/tail":
            return self._send(200, LOGS)
        if p == "/about":
            return self._send(200, {
                "ok": True, "app": "绒花墨坊", "internal_name": "NovelForge",
                "version": "0.1.0-mock", "python": "3.11.16", "platform": "win32",
                "project_root": "C:/mock/NovelForge", "data_dir": "C:/mock/NovelForge/data",
                "books_dir": "C:/mock/NovelForge/data/books", "output_dir": "C:/mock/NovelForge/output",
                "config": {"name": "验收用书", "chapters": 12},
                "repo": "https://github.com/MYU46548/ronghuamofang",
            })
        if p == "/factory/presets":
            # 首跑向导“选预设”（v0.20）：回两套可见预设，让第 0 步有真卡片可点。
            # 与真实端点同构：hidden 用例不出现在清单里。
            return self._send(200, {"ok": True, "presets": [
                {"id": "rail-end", "name": "铁轨尽头", "genre": "悬疑", "chapters": 6,
                 "summary": "巡道工与一块还在走的怀表", "caps": [], "hidden": False},
                {"id": "salt-town", "name": "盐镇纪事", "genre": "奇幻", "chapters": 10,
                 "summary": "mock 第二套预设", "caps": [], "hidden": False},
            ], "note": ""})
        if p == "/project/list":
            return self._send(200, {"current": "验收用书",
                                    "archived": [{"name": "旧书", "display_name": "旧书",
                                                  "items": 6, "size_kb": 320.5,
                                                  "archived_at": "2026-09-14 18:20:00"}]})
        if p == "/factory/list":
            # 出厂内容面板（设置 → 诊断与调试）：回一份“有命中”的确定性数据，
            # 让视觉验收能真读到清单文件数 / 匹配数 / 前 20 条路径，
            # 而不是停在“读取中…”（mock 不给 fixture，面板就恒为空壳）。
            return self._send(200, {
                "ok": True,
                "manifest": {"seed_version": 22, "count": 214,
                             "generated_at": "2026-10-07T09:00:00"},
                "matches": [
                    {"path": "materials/raw/潮神_角色卡.md",
                     "sample_rel": "materials/潮神_角色卡.md", "sha256": "a" * 64},
                    {"path": "materials/raw/回声_角色卡.md",
                     "sample_rel": "materials/回声_角色卡.md", "sha256": "b" * 64},
                ],
                "match_count": 2,
                "sample_root": "C:/mock/NovelForge/examples",
                "sample_root_exists": True,
                # 出厂样例徽标（项目页“当前项目”旁，2026-10-11）：mock 书名与样例书名
                # 刻意相同 → 徽标必须点亮；书名不同的反例由 tests/http 的 HTTP 自检覆盖。
                "current": {"title": "验收用书", "sample_title": "验收用书",
                            "is_sample": True},
            })
        if p == "/config/vault_dirs":
            # 设定目录面板（2026-11-08 起还要显示“其他库的目录”）
            return self._send(200, {"ok": True,
                                    "current": {"characters": "设定/人物", "locations": "设定/地点",
                                                "factions": "", "concepts": "", "timeline": ""},
                                    "candidates": [{"path": ""}, {"path": "设定/人物", "md": 12},
                                                   {"path": "设定/地点", "md": 7}],
                                    "note": "mock：每行选这一类条目在库里的目录。"})
        if p == "/config/vaults":
            return self._send(200, {"ok": True, "model": "multi",
                                    "current": "C:/mock/甲库", "count": 3,
                                    "active_count": 2,
                                    "items": [
                                        {"path": "C:/mock/甲库", "name": "甲库", "exists": True,
                                         "enabled": True, "active": True, "current": True,
                                         "dirs": {"characters": "设定/人物", "locations": "设定/地点",
                                                  "factions": "", "concepts": "", "timeline": ""},
                                         "dirs_configured": True, "dirs_source": "local"},
                                        # 乙库：自己没配目录 → 沿用当前库那一套（界面显示 info 徽标）
                                        {"path": "C:/mock/乙库", "name": "乙库", "exists": True,
                                         "enabled": True, "active": True, "current": False,
                                         "dirs": {"characters": "设定/人物", "locations": "设定/地点",
                                                  "factions": "", "concepts": "", "timeline": ""},
                                         "dirs_configured": True, "dirs_source": "inherited"},
                                        # 丙库：停了（不参与扫描），用来看“配了也不读”的提示
                                        {"path": "C:/mock/丙库", "name": "丙库", "exists": True,
                                         "enabled": False, "active": False, "current": False,
                                         "dirs": {"characters": "角色", "locations": "", "factions": "",
                                                  "concepts": "", "timeline": ""},
                                         "dirs_configured": True, "dirs_source": "bookmark"},
                                    ],
                                    "note": "mock：当前库永远参与，其余库按启用开关一起读。"})
        if p == "/config/vault_scan":
            # 知识库扫描面（设置 → 风格与提示词）：目录名取自用户库本身，
            # 排除态现算 —— 保存后必须看到列表变化，否则视觉验收是假绿。
            return self._send(200, vault_scan_payload())

        if p == "/chapters/candidates":
            n = (self._query().get("n") or ["1"])[0]
            return self._send(200, candidates_payload(n))

        if p == "/review/report":
            # 审稿报告（P1-3 验收用）：1 章 2 条发现 —— 评论框才点得到，
            # 才验得了“写在框里是草稿、点发送才进对话”。
            return self._send(200, {
                "chapters": [{
                    "n": 1,
                    "findings": [
                        {"id": "f1", "type": "logic", "severity": "high",
                         "detail": "第二段的因果链断了：她先拒绝，后文却说她已经答应。"},
                        {"id": "f2", "type": "style", "severity": "low",
                         "detail": "这一段连续四句以“他”开头。"},
                    ],
                }],
                "deterministic": {"1": {"title": "验收章", "word_count": 4200,
                                        "word_ok": True, "quality": 7,
                                        "style_issues": []}},
                "generated_at": "2026-11-15 10:00:00",
            })

        if p == "/review/decisions":
            return self._send(200, {"ok": True, "decisions": []})

        if p == "/_mock/review_comments":
            return self._send(200, {"ok": True, "comments": REVIEW_COMMENTS})

        if p == "/_mock/material_remerges":
            return self._send(200, {"ok": True, "remerges": REMG_REQUESTS})

        if p == "/_mock/discuss_says":
            # 只给 e2e 用：回查“说出去的那几轮”到底有没有到后端 ——
            # 前端只看 DOM 断不出“发出去了”和“只改了本地草稿”。
            return self._send(200, {"ok": True, "says": DISCUSS_SAYS})

        if p == "/discuss/actions":
            # AI 说的“该改哪里”（C5，2026-11-16）。假后端只回空清单 ——
            # 这一页的验收关心的是“草稿链路没有 4xx”，不是建议本身的渲染
            # （建议区有专门的界面用例 e2e_chapter_metrics_ui.py / discuss UI）。
            return self._send(200, {"ok": True, "count": 0, "items": [],
                                    "note": "假后端：这一版不造建议"})

        if p == "/discuss/list":
            try:
                ch = int((self._query().get("chapter") or ["0"])[0]) or None
            except (TypeError, ValueError):
                ch = None
            rows = [t for t in DISCUSS_THREADS if ch is None or t["chapter"] == ch]
            return self._send(200, {"ok": True, "count": len(rows), "threads": rows})

        if p == "/discuss/read":
            ch = (self._query().get("chapter") or ["1"])[0]
            topic = (self._query().get("topic") or [""])[0]
            if topic not in DISCUSS_TEXT:
                return self._send(404, {"ok": False, "error": "没有这个讨论：%s" % topic})
            return self._send(200, {"ok": True, "chapter": int(ch), "topic": topic,
                                    "state": {"status": "open"},
                                    "text": DISCUSS_TEXT[topic]})

        if p == "/review/stage5/list":
            return self._send(200, stage5_list_payload())

        if p == "/review/stage5/chapter":
            n = int((self._query().get("n") or ["1"])[0])
            if n not in (STAGE5["chapter"], STAGE5B["chapter"]):
                return self._send(404, {"ok": False,
                                        "error": "第 %d 章没有待裁定的改稿" % n})
            return self._send(200, stage5_chapter_payload(n))

        if p == "/_mock/ann_flow":
            # 只给 e2e 用：回查“批注驱动改稿”这条链到底发生了什么。
            # 只看 DOM 断不出“候选是不是按这条批注生成的”。
            return self._send(200, {"ok": True, "previews": ANN_FLOW["previews"],
                                    "applied": ANN_FLOW["applied"],
                                    "conflicts": ANN_FLOW["conflicts"],
                                    "pending": len(ANN_FLOW["pending"])})

        if p == "/chapters/write_log":
            q = self._query()
            try:
                n = int((q.get("n") or ["0"])[0]) or None
            except (TypeError, ValueError):
                n = None
            rows = [e for e in reversed(WRITE_LOG) if n is None or e["chapter"] == n]
            return self._send(200, {"ok": True, "n": n, "count": len(rows), "entries": rows})

        if p == "/chapters/paragraph/pending":
            q = self._query()
            key = (str((q.get("chapter") or ["1"])[0]), str((q.get("index") or ["0"])[0]))
            rec = ANN_FLOW["pending"].get(key)
            if not rec:
                return self._send(200, {"ok": True, "exists": False,
                                        "message": "没有待采用的候选（正文就是原样）"})
            # 一次调用出 1 主 + 2 备选（P0-1）：三条文本必须真的不同，
            # 否则“切换候选”验的是同一个字符串 —— 那是假绿。
            # 最新那条（c3）等于 rec.after，这样没点过候选的用例看到的还是原来那句。
            return self._send(200, {"ok": True, "exists": True, "rec": rec,
                                    "candidates": [
                                        {"cid": "c1",
                                         "after": "候选一：他推门进来，屋里没人。",
                                         "feedback": rec["feedback"],
                                         "intent": rec.get("intent") or "",
                                         "at": "2026-11-15 10:58", "context": []},
                                        {"cid": "c2",
                                         "after": "候选二：他推开门，阶前积着水。",
                                         "feedback": rec["feedback"],
                                         "intent": rec.get("intent") or "",
                                         "at": "2026-11-15 10:59", "context": []},
                                        {"cid": "c3", "after": rec["after"],
                                         "feedback": rec["feedback"],
                                         "intent": rec.get("intent") or "",
                                         "at": "2026-11-15 11:00", "context": []},
                                    ]})

        if p == "/chapters/annotations":
            # 段落批注（B5）：三种状态同时给（正常 / 位置变了 / 已失效），
            # 界面才验得出“红黄分得开、失效的确实标红”。
            return self._send(200, {"ok": True,
                                    "chapter": int((self._query().get("n") or ["1"])[0]),
                                    "total": len(ANN["items"]),
                                    "open": len([a for a in ANN["items"]
                                                 if a["status"] == "open"]),
                                    "drifted": len([a for a in ANN["items"] if a.get("drift")]),
                                    "missing": len([a for a in ANN["items"]
                                                    if a["status"] == "missing"]),
                                    "annotations": ANN["items"], "relocated": True})

        if p == "/config/best_of_n":
            # Best-of-N 开关（B2）：有状态 —— 改完再读必须看到新值。
            return self._send(200, {"ok": True, "current": BON["value"], "presets": [0, 2, 3, 5],
                                    "bounds": {"min": 0, "max": 5},
                                    "path": "config/system.yaml", "field": "gates.best_of_n",
                                    "note": "0 = 关闭；N = 低分章重写时多写 N 版再挑。"})

        if p == "/config/wordlists":
            # 词表（B1）：有状态回显，保存后“生效档位”必须真的变。
            return self._send(200, wordlists_payload())

        if p == "/config/word_template":
            # Word 成品模板面板（设置 → Word 模板，件五）：确定性清单，
            # 让视觉验收能真读到“下拉有几项 / 当前是哪份 / 默认是哪份”。
            return self._send(200, {
                "ok": True,
                "current": WT["current"],
                "default": DEFAULT_WT,
                "current_exists": True,
                "files": [
                    {"name": "出厂预设模板.docx", "size": 36780,
                     "mtime": "2026-11-07 15:43", "path": "templates/出厂预设模板.docx"},
                    {"name": "备用模板.docx", "size": 14336,
                     "mtime": "2026-10-11 08:00", "path": "templates/备用模板.docx"},
                ],
                "dir": "templates",
                "path": "config/project.yaml", "field": "book.word_template",
            })
        if p == "/outline/discussions":
            # 讨论提案队列（P0-1 落地协议）：mock 喂 1 条待审，让视觉验收能
            # 真点到“读提案 / 批准并写回 / 驳回”三个动作。
            if not DISCUSS["items"]:
                DISCUSS["items"] = [{
                    "path": "data/outline/drafts/ch03_20261018_101010.md",
                    "kind": "outline_discussion", "source": "agent 讨论",
                    "status": "pending",
                    "created_at": "2026-10-18 10:10:10",
                    "updated_at": "2026-10-18 10:10:10", "reviewed_at": "", "note": "",
                }]
            return self._send(200, {
                "ok": True,
                "items": DISCUSS["items"] if str(
                    (self._query().get("status") or ["pending"])[0]) != "pending"
                    else [i for i in DISCUSS["items"] if i["status"] == "pending"],
                "status": str((self._query().get("status") or ["pending"])[0]),
                "stats": DISCUSS["stats"],
            })
        if p == "/agent/permissions":
            # Agent 模式权限面板（2026-10-24）：mock 回一份**与后端真源同形状**的
            # 数据，让视觉验收能真渲染两列 + 运行锁说明，而不是只看到"读取中"。
            return self._send(200, {
                "ok": True,
                "agent_mode_enabled": AGENT_MODE,
                # 名单 = 后端真源全量（agent_forbidden()），不是手打子集
                "forbidden": agent_forbidden(),
                "internal": [
                    {"path": "/stage/{n}/run", "why": "跑阶段 —— 生成类，Agent 可驱动"},
                    {"path": "/outline/save", "why": "保存大纲 —— 落草稿/沙盒，可回退"},
                    {"path": "/refine/*", "why": "AI 精修 —— 改前自动备份 + 可撤销"},
                ],
                "run_locked": [
                    {"what": "全自动 / 流式全自动 / Word 成品 / 快速运行",
                     "why": "运行入口统一锁：Agent 模式下运行由外部 Agent 驱动，"
                            "GUI 再点一次会双跑（两条流水线各烧一倍 token）"},
                    {"what": "审批 / 打回 / 停止 / 跳过",
                     "why": "不受影响 —— 这几件事本来就只归桌面端"},
                ],
                "note": "判据唯一来源 utils.agent_guard.FORBIDDEN_IN_AGENT_MODE；"
                        "本端点只做展示，不改判据。",
            })
        if p == "/setting/current":
            # 喂**真实字段结构**（2026-10-24）：角色用 traits/relations/experience，
            # 世界观用 locations.items 等**分组数组**（真书的 world 下没有 all 键，
            # 旧前端读 world.all 会恒显示"暂无条目"）。空骨架验不到这两个修复。
            return self._send(200, {"ok": True, "path": "data/setting/setting.json",
                                    "setting": MOCK_SETTING})
        if p == "/setting/appearances":
            # 关系图节点大小 / 分级 + 别名；mock 给最小真实形状。
            return self._send(200, {"ok": True, **MOCK_APPEARANCES})
        if p == "/setting/relation_overrides":
            # 2026-12-20：关系覆盖层（relationOverrides.json 的 mock 镜像）。
            return self._send(200, {"ok": True, "mtime": MOCK_RELATION_OVERRIDES_MTIME,
                                    "overrides": MOCK_RELATION_OVERRIDES})
        if p == "/setting/names":
            # F21：条目名（界面补全）
            return self._send(200, {"ok": True, "exists": True,
                                    "characters": ["主角甲", "主角乙", "沈砚", "程砧"],
                                    "world": ["雾港", "风神城"]})
        if p == "/setting/versions":
            # F21 展示需要：给两版历史，让“版本历史”能说清“从哪版起”
            return self._send(200, {"ok": True,
                                    "live": {"exists": True,
                                             "counts": {"characters": 4, "world": 2}},
                                    "items": [
                                        {"v": 2, "file": "setting_v2.json",
                                         "at": "2026-11-03 10:12", "size": 4096,
                                         "counts": {"characters": 4, "world": 2},
                                         "readable": True},
                                        {"v": 1, "file": "setting_v1.json",
                                         "at": "2026-11-02 18:40", "size": 3900,
                                         "counts": {"characters": 3, "world": 2},
                                         "readable": True},
                                    ]})
        if p == "/setting/diff":
            return self._send(200, {"from": "v2", "to": "当前",
                                    "added": ["沈砚"], "removed": [],
                                    "changed": [], "world": {"added": [], "removed": [], "changed": []},
                                    "counts": {"character": {"added": 1, "removed": 0,
                                                             "changed": 0, "same": 3},
                                               "world": {"added": 0, "removed": 0,
                                                         "changed": 0, "same": 2}}})
        if p == "/setting/provenance":
            nm = str((self._query().get("name") or ["主角甲"])[0])
            return self._send(200, {
                "ok": True, "name": nm, "found": True, "traceable": True,
                "kind": "characters",
                "current": {"fields": {"角色定位": "机关术师", "性格": ["寡言", "手稳"],
                                       "关系": "与主角乙同门", "简介": "边城出身的机关术师",
                                       "锁定": False},
                            "source": "materials/raw/主角甲_角色卡.md", "status": ""},
                "first_seen": {"v": 1, "label": "v1", "at": "2026-11-02 18:40"},
                "field_since": [
                    {"field": "角色定位", "value": "机关术师", "since": "v1", "since_v": 1},
                    {"field": "性格", "value": ["寡言", "手稳"], "since": "v2", "since_v": 2},
                    {"field": "关系", "value": "与主角乙同门", "since": "v1", "since_v": 1},
                    {"field": "简介", "value": "边城出身的机关术师", "since": "v2", "since_v": 2},
                    {"field": "锁定", "value": False, "since": "v1", "since_v": 1},
                ],
                "changed_in": [
                    {"v": 2, "label": "v2", "at": "2026-11-03 10:12",
                     "fields": ["性格", "简介"]},
                ],
                "imports": [{"source": "materials/raw/主角甲_角色卡.md",
                             "note": "设定集条目的 source 字段"}],
                "versions": [{"v": 1, "label": "v1", "at": "2026-11-02 18:40"},
                             {"v": 2, "label": "v2", "at": "2026-11-03 10:12"},
                             {"v": None, "label": "当前", "at": ""}],
                "why": "",
            })
        if p == "/setting/interaction":
            q = self._query()
            a = str((q.get("a") or ["主角甲"])[0])
            b = str((q.get("b") or ["主角乙"])[0])
            return self._send(200, {
                "ok": True, "a": a, "b": b, "found": True, "tone": "亲近",
                "evidence": ["与主角乙是同门师兄弟，称其为“师兄”",
                             "与主角甲同门，遇事挡在前面"],
                "basis": [{"who": a, "text": "与主角乙是同门师兄弟，称其为“师兄”"},
                          {"who": b, "text": "与主角甲同门，遇事挡在前面"}],
                "guide": {
                    "address": "用亲称或省姓（“师兄”），正式场合才连名带姓",
                    "avoid": "全程敬语、生硬的“您”；也避免腻到失真",
                    "writing": ["允许打断、抢话、把话说半句；",
                                "关心落在具体动作（塞干粮、披衣），不宣言；",
                                "吵架也不撤掉称呼的亲近。"],
                },
                "missing": [], "note": "",
            })
        if p == "/remedy":
            # 诊断抽屉（C 组）：运行态 + 全量体检 + 建议。旧版只有建议，
            # 新结构缺一块，界面上就会出现“体检 0/0 通过”的假空。
            return self._send(200, {
                "ok": True,
                "doctor": {
                    "items": [
                        {"name": "全局大纲", "ok": True, "detail": "8,000 字"},
                        {"name": "逐章大纲", "ok": True, "detail": "12 个文件"},
                        {"name": "raw 章节文件", "ok": True, "detail": "12 个文件"},
                        {"name": "checked 章节文件", "ok": True, "detail": "raw 12 / checked 12"},
                        {"name": "refined 章节文件", "ok": False, "detail": "raw 12 / refined 10"},
                    ],
                    "blocking": [], "warnings": ["refined 章节文件"], "checked": 5,
                },
                "runner": {"alive": True, "stale": False, "pid": 4242,
                           "since": "2026-11-03T20:12:00", "stage": 4,
                           "why": "正在跑（pid 4242）"},
                "facts": {"engine": "direct",
                          "python": "C:/fake/venv/Scripts/python.exe",
                          "root": "C:/fake/repo",
                          "logs": "C:/fake/repo/logs/runs.db",
                          "progress": "C:/fake/repo/data/state/progress.json",
                          "progress_exists": True},
                "issues": [{"name": "refined 章节文件",
                            "detail": "raw 12 / refined 10", "blocking": False}],
                "remedies": [{"issue": "refined 章节文件",
                              "action": "重新运行对应阶段",
                              "command": "python scripts/orchestrator.py --from 6"}],
            })
        if p == "/outline/chapters/list":
            # 分章页签（章节蓝图编辑器）的章节清单：喂两章，让视觉验收能真选中
            # 一章再点“讨论此章”（currentN 为空时 openDiscuss 直接 return）。
            return self._send(200, {"ok": True, "chapters": [
                {"n": 1, "title": "相聚风神城", "path": "data/outline/chapters/01.md"},
                {"n": 2, "title": "兵棋展巧思", "path": "data/outline/chapters/02.md"},
            ]})
        if p == "/outline/chapters/get":
            n = str((self._query().get("n") or ["1"])[0])
            demo = ("## 第 " + n + " 章 相聚风神城" + NL + NL +
                    "- 核心事件：" + NL +
                    "  1. 主角甲与主角乙争论出征规模" + NL +
                    "  2. 以旧创案例说服主角乙" + NL +
                    "- 涉及角色：主角甲；主角乙" + NL +
                    "- 功能：转折" + NL +
                    "- 衔接：承接第二章；钩子——远征队异常信号" + NL)
            return self._send(200, {"ok": True, "n": int(n) if n.isdigit() else 1,
                                    "content": demo})
        if p == "/outline/discussion/draft":
            # 提案全文预览：mock 喂一段带待审声明的提案，让视觉验收能真读到
            # 抬头（“这是待审提案”）与正文结构。
            demo = ("# 讨论提案：第3章优化点" + NL + NL +
                    "> **这是待审提案，不是成品。** 批准后优化点会追加进 "
                    "data/outline/chapters/03.md，不改正文。" + NL + NL +
                    "## 理由" + NL + NL + "关键段缺可感知的代价" + NL + NL +
                    "## 提案正文" + NL + NL + "说服力不足，补故人旧创案例" + NL)
            return self._send(200, {
                "ok": True,
                "path": str((self._query().get("path") or [""])[0]),
                "content": demo,
                "chars": len(demo),
            })
        if p == "/outline/drafts":
            # 多方案清单（I-2）：三份可比方案 —— 字数 / 节点数 / 章规划 / 推荐。
            def _nd(txt, lv):
                return {"text": txt, "level": lv}

            demo = [
                {"id": 1, "name": "global_draft_1.md",
                 "summary": {"verdict": "可开工", "ok": 6, "warn": 1, "thin": 1},
                 "expected_chapters": 12, "chars": 5820, "node_count": 6,
                 "plan_count": 12, "created_at": "2026-11-03 11:20", "score": 17,
                 "nodes": [_nd("第1-2章 沈砚在边城营地被程砧找上门", "OK"),
                           _nd("第3-4章 两人前往雾港遗址", "OK"),
                           _nd("第5-6章 遗址深处异常封印", "WARN")],
                 "plan": [_nd("第1章 边城营地", "OK"), _nd("第2章 冲突起", "OK"),
                          _nd("第3章 出发", "THIN")],
                 "acts": [{"name": "起", "text": "边城营地相识"},
                          {"name": "承", "text": "雾港遗址探查"},
                          {"name": "转", "text": "暗卫围杀"},
                          {"name": "合", "text": "追查真相"}]},
                {"id": 2, "name": "global_draft_2.md",
                 "summary": {"verdict": "可开工", "ok": 9, "warn": 0, "thin": 0},
                 "expected_chapters": 14, "chars": 7420, "node_count": 9,
                 "plan_count": 14, "created_at": "2026-11-03 11:26", "score": 27,
                 "nodes": [_nd("第1-2章 沈砚被程砧找上门", "OK"),
                           _nd("第3-5章 雾港遗址封印", "OK"),
                           _nd("第6-8章 暗卫围杀与援手", "OK")],
                 "plan": [_nd("第1章 边城营地", "OK"), _nd("第2章 冲突", "OK"),
                          _nd("第3章 出发", "OK")],
                 "acts": [{"name": "起", "text": "营地相识"},
                          {"name": "承", "text": "遗址探查"},
                          {"name": "转", "text": "围杀与援手"},
                          {"name": "合", "text": "真相初现"}]},
                {"id": 3, "name": "global_draft_3.md",
                 "summary": {"verdict": "需修订", "ok": 3, "warn": 2, "thin": 2},
                 "expected_chapters": 9, "chars": 3100, "node_count": 3,
                 "plan_count": 9, "created_at": "2026-11-03 11:31", "score": 7,
                 "nodes": [_nd("第1-2章 出发", "WARN"),
                           _nd("第3-4章 遗址", "THIN")],
                 "plan": [_nd("第1章 出发", "WARN"), _nd("第2章 遗址", "THIN")],
                 "acts": [{"name": "起", "text": "营地"},
                          {"name": "承", "text": "出发"},
                          {"name": "转", "text": "遗址"},
                          {"name": "合", "text": "归来"}]},
            ]
            return self._send(200, {"drafts": demo,
                                    "files": [d["name"] for d in demo],
                                    "recommended": 2})
        if p.startswith("/jobs/"):
            jid = p.split("/")[-1]
            if jid.startswith("mock_multi"):
                # 逐版进度（I-2）：每 2 秒推进一版，永远 running —— 前端轮询
                # 只能靠 progress 说话（state 全程不变），这正是要验的东西。
                el = time.time() - MULTI_STARTED.get(jid, time.time())
                idx = min(3, int(el // 2) + 1)
                return self._send(200, {
                    "id": jid, "kind": "stage2_multi", "state": "running",
                    "progress": {"phase": "running", "index": idx, "count": 3,
                                 "done": list(range(1, idx)),
                                 "latest": ({"id": idx - 1, "chars": 5000}
                                            if idx > 1 else None),
                                 "message": "正在生成第 %d / 3 版" % idx},
                })
            if jid.startswith("mock_remerge_"):
                # 素材页的重新归并/清理是长任务；e2e 只看“按钮发出正确请求”，
                # 让它保持 running，避免测试继续期间后台刷新把表格换掉。
                return self._send(200, {"id": jid, "kind": "remerge",
                                        "state": "running",
                                        "result": "（mock）重新归并运行中"})
            if jid in FIELD_JOBS:
                return self._send(200, {"id": jid, "kind": "field_refine",
                                        "state": "ok", "result": FIELD_JOBS[jid]})
            if jid.startswith("job_ann"):
                return self._send(200, {"id": jid, "kind": "paragraph_refine",
                                        "state": "ok", "result": {"ok": True}})
            if jid in SAMPLE_JOBS:
                return self._send(200, {"id": jid, "kind": "branch_sample",
                                        "state": "ok", "result": SAMPLE_JOBS[jid]})
            return self._send(200, {"id": jid, "kind": "stage3", "state": "failed",
                                    "result": "exit=1"})
        if p == "/outline/discussion/brief":
            # 讨论任务书打包（P0-1 简报投递）：mock 喂一份自包含任务书，
            # 让视觉验收能真点“讨论此章 → 打包并复制”并读到内容。
            n = str((self._query().get("n") or ["3"])[0])
            note = str((self._query().get("note") or [""])[0])
            demo = ("# 讨论任务：第 " + n + " 章" + NL + NL +
                    "- 项目根：C:/mock/NovelForge" + NL +
                    "- 讨论对象：data/outline/chapters/" + n.zfill(2) + ".md（单章大纲）" + NL + NL +
                    "## 用户意见" + NL + NL + (note or "（用户未填具体意见）") + NL + NL +
                    "## 要做的事" + NL + NL +
                    "1. 读上面那份章大纲（相对项目根）。" + NL +
                    "2. 结合下方材料，就用户意见展开**多轮讨论**。" + NL +
                    "3. 讨论收敛后，把结论整理成一条**优化点提案**提交。" + NL + NL +
                    "## 提交方式" + NL + NL +
                    "POST http://127.0.0.1:8765/outline/discussion/apply" + NL + NL +
                    "## 红线" + NL + NL +
                    "- **不要直接写** data/outline/chapters/*.md。" + NL +
                    "- **不要代替用户批准**。" + NL)
            return self._send(200, {
                "ok": True, "message": "已打包第 " + n + " 章讨论任务书",
                "n": int(n) if n.isdigit() else 3,
                "brief": demo, "chars": len(demo),
            })

        return self._send(404, {"ok": False, "error": "mock: 未实现的 " + p})


    def do_POST(self):
        p = self.path.split("?")[0].rstrip("/") or "/"
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if p == "/setting/relation_overrides":
            global MOCK_RELATION_OVERRIDES, MOCK_RELATION_OVERRIDES_MTIME
            expected = body.get("expected_mtime")
            if expected is not None:
                if (MOCK_RELATION_OVERRIDES_MTIME is None
                        or abs(float(expected) - float(MOCK_RELATION_OVERRIDES_MTIME)) > 0.001):
                    return self._send(409, {
                        "ok": False,
                        "error": "盘上关系覆盖层已被改过（mock），本次未写入",
                        "mtime": MOCK_RELATION_OVERRIDES_MTIME,
                        "hint": "点“重新读取”拿到盘上版本",
                    })
            ov = body.get("overrides")
            if not isinstance(ov, dict):
                return self._send(400, {"ok": False, "error": "overrides 必须是对象"})
            if not isinstance(ov.get("links"), list):
                return self._send(400, {"ok": False, "error": "overrides.links 必须是数组"})
            MOCK_RELATION_OVERRIDES = {
                "version": 1, "kind": "relation-overrides", "links": ov["links"],
                "extra_links": ov.get("extra_links") if isinstance(ov.get("extra_links"), list) else [],
                "nodes": ov.get("nodes") if isinstance(ov.get("nodes"), list) else [],
            }
            MOCK_RELATION_OVERRIDES_MTIME = time.time()
            return self._send(200, {"ok": True, "mtime": MOCK_RELATION_OVERRIDES_MTIME})
        if p == "/license/ack":
            # 与真后端同语义：签一次，进程内记住；后续新上下文不再弹首启弹窗。
            global LICENSE_ACKED
            if not (body or {}).get("agree"):
                return self._send(400, {"ok": False,
                                        "error": "需要显式同意（请求体带 agree: true）"})
            LICENSE_ACKED = True
            return self._send(200, {"ok": True,
                                    "message": "已记录同意（mock · 许可协议 v1.1）"})
        if p == "/judge/caliber/upgrade":
            # 结构指标块的“补齐口径表”（2026-12-07）。真后端的 `caliber.upgrade()`
            # 会产新版本、旧版进 history；mock 只翻转一个开关，让 `/review/structure`
            # 之后返回正常六项 —— 判据验的是“按钮真的让状态变了”，不是“文案出现了”。
            CALIBER["upgraded"] = True
            return self._send(200, {"ok": True, "changed": True, "version": 4,
                                    "added": ["J16", "J17", "J18", "J19", "J20", "J21", "J22"],
                                    "filled": []})
        if p == "/_mock/conflict_next":
            # 只给 e2e 用：下一次 apply 撞一次“这一段变过”，验界面摊不摊开、覆不覆盖。
            ANN_FLOW["conflict_next"] = True
            return self._send(200, {"ok": True})

        if p == "/handoff/export":
            # 交接稿导出（v0.10）：形状与 runtime.handle_handoff_export 一致。
            # 故意带一条 problems —— 缺料那条提示条只有非空时才渲染，喂空的等于没验。
            n = int(body.get("chapter") or 7)
            txt = ("# 交接稿：第 %d 章后" % n + NL + NL +
                   "## 作品身份" + NL + "验收用书 / 悬疑" + NL + NL +
                   "## 下一章大纲" + NL + "第 %d 章 归还" % (n + 1) + NL)
            return self._send(200, {
                "ok": True, "chapter": n, "next_chapter": n + 1,
                "path": "data/handoff/第%d章后.md" % n,
                "problems": ["下一章的滚动摘要尚未生成（补写摘要后可重导）"],
                "text": txt,
            })
        if p == "/review/comment":
            body = body or {}
            txt = str(body.get("comment") or "").strip()
            if not txt:
                return self._send(400, {"ok": False, "error": "comment 必填"})
            REVIEW_COMMENTS.append({"chapter": body.get("chapter"),
                                    "finding_id": body.get("finding_id"),
                                    "text": txt})
            return self._send(200, {"ok": True, "count": len(REVIEW_COMMENTS)})

        if p == "/discuss/open":
            body = body or {}
            ch = int(body.get("chapter") or 1)
            topic = str(body.get("topic") or "").strip()
            if not topic:
                return self._send(400, {"ok": False, "error": "topic 必填"})
            if not any(t["topic"] == topic for t in DISCUSS_THREADS):
                DISCUSS_THREADS.append({"chapter": ch, "topic": topic,
                                        "status": "open", "rounds": 0})
                DISCUSS_TEXT[topic] = "# %s\n" % topic
            return self._send(200, {"ok": True, "chapter": ch, "topic": topic})

        if p == "/discuss/say":
            body = body or {}
            topic = str(body.get("topic") or "").strip()
            text = str(body.get("text") or "").strip()
            role = str(body.get("role") or "author")
            if topic not in DISCUSS_TEXT:
                return self._send(404, {"ok": False, "error": "没有这个讨论：%s" % topic})
            if not text:
                return self._send(400, {"ok": False, "error": "text 必填"})
            DISCUSS_SAYS.append({"chapter": body.get("chapter"), "topic": topic,
                                 "role": role, "text": text})
            DISCUSS_TEXT[topic] += "\n第 %d 轮（%s）：%s\n" % (
                len([s for s in DISCUSS_SAYS if s["topic"] == topic]) + 2,
                "AI" if role == "ai" else "作者", text)
            for t in DISCUSS_THREADS:
                if t["topic"] == topic:
                    t["rounds"] += 1
            return self._send(200, {"ok": True, "rounds": len(DISCUSS_SAYS)})

        if p == "/review/stage5/decide":
            try:
                n = int(body.get("chapter"))
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "chapter 必填（整数）"})
            if n not in (STAGE5["chapter"], STAGE5B["chapter"]):
                return self._send(400, {"ok": False, "error": "第 %d 章没有待裁定的改稿" % n})
            dec = body.get("decisions") or {}
            if not isinstance(dec, dict) or not dec:
                return self._send(400, {"ok": False,
                                        "error": "decisions 必填：{项号: true/false}"})
            summary, err = stage5_decide(n, dec)
            if err:
                return self._send(400, {"ok": False, "error": err})
            return self._send(200, {"ok": True, "message": "已记下（mock）", "chapter": summary})

        if p == "/review/stage5/apply":
            if body.get("all"):
                applied = sum(1 for st in (STAGE5, STAGE5B) if st["status"] == "decided")
                return self._send(200, {"ok": True, "applied": applied, "messages": []})
            try:
                n = int(body.get("chapter"))
            except (TypeError, ValueError):
                return self._send(400, {"ok": False,
                                        "error": "chapter 必填（整数），或传 all:true"})
            if n not in (STAGE5["chapter"], STAGE5B["chapter"]):
                return self._send(400, {"ok": False, "error": "第 %d 章没有待裁定的改稿" % n})
            state = _stage5_by(n)
            left = [it["id"] for it in _live_items(state["items"]) if it["accepted"] is None]
            if left:
                return self._send(400, {"ok": False,
                                        "error": "还有 %d 处没定：%s" % (len(left), left)})
            state["status"] = "approved"
            return self._send(200, {"ok": True,
                                    "message": "第 %d 章已合成（mock）" % n,
                                    "path": "data/chapters/checked/%02d.md" % n})

        if p == "/pool/build":
            # 旧段落池重建（2026-11-14）：e2e 只验按钮通路与回显。
            return self._send(200, {"ok": True, "path": "data/paragraph_pool/index.json",
                                    "stats": {"books": 7, "chapters": 34,
                                              "paragraphs": 1013,
                                              "skipped_short": 3158, "skipped_long": 0}})
        if p in ("/plan/select", "/plan/drop", "/plan/revive", "/plan/write", "/plan/back"):
            # 规划四态写侧（2026-11-04）：允许来源态与真后端同一套 ——
            # 清单与画布点按钮都走这里，“两个视图是否同源”在验收里看得见。
            target = {"/plan/select": "selected", "/plan/drop": "dropped",
                      "/plan/revive": "idea", "/plan/back": "idea",
                      "/plan/write": "written"}[p]
            pid = str(body.get("id") or "")
            ref = str(body.get("ref_path") or "")
            if target == "written" and not ref:
                return self._send(400, {"ok": False, "error": "写进正文必须给 ref_path"})
            it = plan_move(pid, target, ref)
            if not it:
                return self._send(400, {"ok": False,
                                        "error": "状态不允许：%s → %s（或 id 不存在）"
                                                 % (pid, target)})
            return self._send(200, {"ok": True, "item": it,
                                    "stats": plan_payload()["stats"]})

        if p == "/config/vaults/dirs":
            dirs = body.get("dirs") or {}
            if not isinstance(dirs, dict):
                return self._send(400, {"ok": False, "error": "dirs 必须是对象"})
            for k, v in dirs.items():
                if v and (str(v).startswith("/") or ".." in str(v)):
                    return self._send(400, {"ok": False, "error": "%s 只能是库内相对目录" % k})
            return self._send(200, {"ok": True, "current": body.get("path"),
                                    "items": [], "message": "已保存这个库的目录（mock）"})
        if p == "/config/approval_gates":
            stages = body.get("stages")
            if not isinstance(stages, list):
                return self._send(400, {"ok": False, "error": "stages 必须是整数列表"})
            clean = sorted({int(x) for x in stages})
            return self._send(200, {"ok": True, "stages": clean,
                                    "message": "已保存：审批门 %s" % clean})
        if p == "/config/target_words":
            # 保存单章字数区间（2026-11-03）：真实后端会校验区间并落列表，
            # mock 只回显 —— 但必须**回读同一份形状**，否则前端保存后回显空。
            lo = int(body.get("low") or 0)
            hi = int(body.get("high") or 0)
            if not (500 <= lo < hi <= 30000):
                return self._send(400, {"ok": False, "error": "区间不合法"})
            return self._send(200, {"ok": True, "current": [lo, hi],
                                    "message": "已保存：单章 %d–%d 字" % (lo, hi)})

        if p == "/writing_rules":
            txt = str(body.get("text") or "").strip()
            if len(txt) > 6000:
                return self._send(400, {"ok": False, "error": "太长：超过上限 6000 字"})
            if not txt:
                return self._send(200, {"ok": True, "message": "已清空作品写作约束", "cleared": True})
            return self._send(200, {"ok": True, "chars": len(txt),
                                    "message": "已保存（%d 字）" % len(txt)})

        if p == "/setting/stale/link":
            dry = bool(body.get("dry_run"))
            added = [{"kind": "world.items", "group": "items",
                      "name": "停了的怀表", "chapters": [5]}]
            if dry:
                return self._send(200, {"ok": True, "dry_run": True, "chapters": 12,
                                        "entries": 26, "added": added, "added_pairs": 1,
                                        "backup": "",
                                        "message": "预演：会新增 1 条引用登记（未写盘）"})
            STALE_STATE["linked"] = True
            return self._send(200, {"ok": True, "dry_run": False, "chapters": 12,
                                    "entries": 26, "added": added, "added_pairs": 1,
                                    "backup": "data/setting/history/setting_v9.json",
                                    "message": "已登记 1 条引用（涉及 1 个条目）"})

        if p == "/setting/stale/review":
            name = str(body.get("name") or "").strip()
            if not name:
                return self._send(400, {"ok": False, "error": "name 必填（要核对的条目名）"})
            action = str(body.get("action") or "confirm")
            if action == "confirm":
                if name not in STALE_STATE["reviewed"]:
                    STALE_STATE["reviewed"].append(name)
                return self._send(200, {"ok": True, "name": name, "action": "confirm",
                                        "chapters": [3], "skipped": [],
                                        "message": "已核对第 3 章（这条设定不再待核）"})
            return self._send(200, {"ok": True, "name": name, "action": "drop",
                                    "chapters": list(body.get("chapters") or []), "skipped": [],
                                    "message": "已移除该来源登记"})

        if p == "/stage/2/run-multi":
            # 多方案生成（I-2 视觉验收）：返回一个会递进的 mock job。
            jid = "mock_multi_1"
            MULTI_STARTED[jid] = time.time()
            return self._send(202, {"job_id": jid,
                                    "count": int(body.get("count") or 3)})

        if p == "/outline/field/current":
            # 定向改写（C 兜底）读当前字段值：喂一段固定字段，让 GUI 预填可见。
            # 复用 do_POST 开头已解析的 body —— rfile 是一次性流，二次读会挂死
            # （本项目记着的坑：请求体只能读一次）。
            fld = str(body.get("field") or "events")
            demo_val = {
                "events": ("1. 主角甲与主角乙争论出征规模" + NL +
                           "2. 以旧创案例说服主角乙"),
                "roles": "主角甲；主角乙",
                "function": "转折",
                "carryover": "承接第二章",
                "hook": "远征队异常信号",
                "title": "相聚风神城",
            }.get(fld, "（空）")
            return self._send(200, {"ok": True, "chapter": int(body.get("chapter") or 1),
                                    "field": fld, "value": demo_val})

        if p == "/outline/field/candidates":
            # 定向改写候选生成（C 兜底）：喂 3 个方向不同的候选，走 job 轮询。
            ch = int(body.get("chapter") or 1)
            jid = "fieldjob_" + str(ch) + "_" + str(body.get("field") or "events")
            FIELD_JOBS[jid] = {
                "field": str(body.get("field") or "events"),
                "candidates": [
                    {"text": "主角乙拿出星图指出航道风险", "why": "用具体物件代替抽象争论"},
                    {"text": "主角甲列举三场败绩说明必要", "why": "用往事支撑论点"},
                    {"text": "两人以兵棋推演验证规模差异", "why": "把争论落到可演算的行动"},
                ],
                "cost_yuan": 0.0035, "model": "mock-model",
                "tokens_in": 1200, "tokens_out": 300,
                "basis": {
                    "schema": 1, "workflow": "field_refine", "step": "generate",
                    "input_fingerprint": "mock-field",
                    "source_refs": [{
                        "resource_type": "outline_chapter", "id": "ch%02d" % ch,
                        "path": "data/outline/chapters/%02d.md" % ch,
                    }],
                },
            }
            return self._send(202, {"job_id": jid})

        if p == "/outline/field/submit":
            # 提交所选 → 落提案。空 text 拒绝（护栏照旧：mock 也验必填）。
            if not str(body.get("text") or "").strip():
                return self._send(400, {"ok": False, "error": "text 必填（选定的候选内容）"})
            if not isinstance(body.get("basis"), dict):
                return self._send(400, {"ok": False, "error": "basis 缺失（mock）：候选应带依据封条"})
            return self._send(200, {
                "ok": True,
                "proposal": "data/outline/drafts/ch%02d_mock.md" % int(body.get("chapter") or 1),
                "message": "提案已落盘待审 —— 去\u300c审核\u300d页签批准后才会写回章大纲"})

        if p == "/outline/sample/current":
            # 已选定的方向：mock 固定回一条，让“已选定”区在视觉验收里可见
            ch = int(body.get("chapter") or 1)
            return self._send(200, {"ok": True, "chapter": ch, "samples": [
                {"n": 1, "title": "克制隐忍", "kind": "tone",
                 "body": "主角甲没有立刻回答。他把星图推回去……"}]})

        if p == "/outline/sample/candidates":
            # 分支样例生成（选项可视化）：喂 3 个方向明显不同的样例，走 job 轮询。
            ch = int(body.get("chapter") or 1)
            kind = str(body.get("kind") or "tone")
            jid = "samplejob_%d_%s" % (ch, kind)
            SAMPLE_JOBS[jid] = {
                "kind": kind,
                "samples": [
                    {"label": "克制隐忍",
                     "text": "主角甲没有立刻回答。他把星图推回去，很久才开口："
                             "\u300c规模不是问题，补给才是。\u300d",
                     "why": "适合内敛主角、慢热铺陈的书"},
                    {"label": "外放热烈",
                     "text": "\u300c不行！\u300d主角甲一掌拍在桌上，星图跳了一下，"
                             "\u300c三倍兵力进去，回来的不到一半！\u300d",
                     "why": "适合冲突驱动、节奏明快的书"},
                    {"label": "冷峻疏离",
                     "text": "星图在两人之间发着冷光。主角甲看着它，"
                             "像在看一份与自己无关的报表。",
                     "why": "适合硬科幻、旁观视角的书"},
                ],
                "cost_yuan": 0.0043, "model": "mock-model",
                "tokens_in": 1500, "tokens_out": 900,
                "basis": {
                    "schema": 1, "workflow": "branch_samples", "step": "generate",
                    "input_fingerprint": "mock-sample",
                    "source_refs": [{
                        "resource_type": "outline_chapter", "id": "ch%02d" % ch,
                        "path": "data/outline/chapters/%02d.md" % ch,
                    }],
                },
            }
            return self._send(202, {"job_id": jid})

        if p == "/outline/sample/submit":
            # 提交所选方向 → 落样例类提案。空 text 拒绝（护栏照旧）。
            if not str(body.get("text") or "").strip():
                return self._send(400, {"ok": False,
                                        "error": "text 必填（选定方向的样例正文）"})
            if not isinstance(body.get("basis"), dict):
                return self._send(400, {"ok": False, "error": "basis 缺失（mock）：方向样例应带依据封条"})
            return self._send(200, {
                "ok": True,
                "proposal": "data/outline/drafts/ch%02d_sample_mock.md"
                            % int(body.get("chapter") or 1),
                "message": "方向样例已落盘待审 —— 去\u300c审核\u300d页签批准后才会进"
                           "第 %d 章的写作参照" % int(body.get("chapter") or 1)})

        if p == "/config/vault_skip_dirs":
            # 扫描排除项：判据与真后端 _validate_skip_dirs 同构 ——
            # 只收目录名，路径穿越一律 400（前端只回显错误，不自己写判据）
            raw = body.get("exclude")
            if not isinstance(raw, list):
                return self._send(400, {"ok": False, "error": "exclude 必须是目录名列表（数组）"})
            bad = [str(s) for s in raw
                   if any(c in str(s) for c in ("/", "\\", ".."))]
            if bad:
                return self._send(400, {"ok": False,
                                        "error": "只接受目录名、不接受路径（收到 %r）" % bad[0]})
            VAULT["exclude"] = sorted({str(s).strip() for s in raw if str(s).strip()})
            return self._send(200, {"ok": True, "exclude": VAULT["exclude"],
                                    "message": "已更新扫描排除项",
                                    "scan": vault_scan_payload(),
                                    "note": "对下一次检索生效。"})

        if p == "/config/best_of_n":
            # Best-of-N 开关：只收 0 / 2~5，与真后端同口径（越界 400，不静默截断）。
            try:
                v = int((body or {}).get("value"))
            except (TypeError, ValueError):
                return self._send(400, {"ok": False, "error": "value 必须是整数（0 或 2~5）"})
            if v != 0 and not (2 <= v <= 5):
                return self._send(400, {"ok": False,
                                        "error": "只能设 0（关）或 2~5 版；%d 超出范围" % v})
            BON["value"] = v
            return self._send(200, {"ok": True, "current": v,
                                    "message": "已设为 %s" % ("关闭" if v == 0 else "%d 版" % v)})

        if p == "/chapters/paragraph/preview":
            # 批注驱动改稿（P0-2）：真后端是 202 + job_id，再由前端轮询；
            # 这里同样回 202，候选在 /chapters/paragraph/pending 里给。
            b = body or {}
            ch = str(int(b.get("chapter") or 1))
            pi = str(int(b.get("paragraph_index") or 0))
            aid = str(b.get("annotation_id") or "")
            fb = str(b.get("feedback") or "")
            if not fb:
                return self._send(400, {"ok": False, "error": "feedback 必填"})
            after = ("他推开门的时候，屋檐上的水线正连成了串，"
                     "阶前积出一小滩暗色的水。")
            ANN_FLOW["previews"].append({"chapter": ch, "paragraph_index": pi,
                                         "annotation_id": aid, "feedback": fb})
            ANN_FLOW["pending"][(ch, pi)] = {
                "chapter": int(ch), "index": int(pi),
                "before": _MOCK_PARA, "after": after, "ok": True,
                "reasons": [], "feedback": fb, "annotation_id": aid,
                # 模型先复述“我理解为要改什么”（P1-6）：候选卡上直接显示这一行。
                "intent": "我理解为要改：把收尾从心里想改成门外的一个动作",
            }
            # 批注 open → addressed（不自动 resolved：改完不等于作者满意）
            for a in ANN["items"]:
                if aid and a.get("id") == aid:
                    a["status"] = "addressed"
                    a["addressed_at"] = "2026-11-15 11:00"
            return self._send(202, {"ok": True, "job_id": "job_ann_1", "mode": "direct"})

        if p == "/chapters/paragraph/apply":
            b = body or {}
            key = (str(int(b.get("chapter") or 1)), str(int(b.get("paragraph_index") or 0)))
            rec = ANN_FLOW["pending"].get(key)
            if not rec:
                return self._send(400, {"ok": False, "error": "没有待采用的候选"})
            if ANN_FLOW.get("conflict_next") and not b.get("force"):
                # 模拟“候选出来之后这一段被改过”：409 + 三份证据，不覆盖。
                ANN_FLOW["conflict_next"] = False
                ANN_FLOW["conflicts"].append({"chapter": key[0], "index": key[1],
                                              "forced": False})
                return self._send(409, {
                    "ok": False, "chapter": int(key[0]), "index": int(key[1]),
                    "error": "这一段在出候选之后变过 —— 没有覆盖",
                    "conflict": {"reason": "这一段在出候选之后变过",
                                 "current": "他推门进来，屋里坐着一个人。",
                                 "before": rec.get("before") or "",
                                 "after": rec.get("after") or "",
                                 "cid": "c1"}})
            if b.get("force") and ANN_FLOW["conflicts"]:
                ANN_FLOW["conflicts"][-1]["forced"] = True
            ANN_FLOW["applied"].append({"chapter": key[0], "index": key[1],
                                        "before": rec["before"], "after": rec["after"]})
            WRITE_LOG.append({"at": "2026-11-15 11:05:00", "chapter": int(key[0]),
                              "paragraph": int(key[1]), "kind": "paragraph",
                              "note": "AI 段落改写（采用）",
                              "before_chars": len(rec["before"]),
                              "after_chars": len(rec["after"])})
            ANN_FLOW["pending"].pop(key, None)
            return self._send(200, {"ok": True, "paragraph_index": int(key[1]),
                                    "path": "data/chapters/refined/01.md"})

        if p == "/chapters/paragraph/drop":
            b = body or {}
            key = (str(int(b.get("chapter") or 1)), str(int(b.get("paragraph_index") or 0)))
            ANN_FLOW["pending"].pop(key, None)
            return self._send(200, {"ok": True})

        if p == "/chapters/annotations":
            # 段落批注（B5）写入口：add / resolve / delete（与真后端同三种 action）。
            b = body or {}
            act = str(b.get("action") or "")
            if act == "add":
                note = str(b.get("note") or "").strip()
                if not note:
                    return self._send(400, {"ok": False, "error": "批注内容不能为空"})
                item = {"id": "a%d" % (len(ANN["items"]) + 1), "note": note,
                        "para_index": int(b.get("para_index") or 0), "status": "open",
                        "created_at": "2026-11-06 12:00", "quote": "（新增）", "drift": False,
                        "current_text": ""}
                ANN["items"].append(item)
                return self._send(200, {"ok": True, "annotation": item,
                                        "message": "已记下这条批注"})
            if act == "resolve":
                for a in ANN["items"]:
                    if a["id"] == str(b.get("id")):
                        a["status"] = "resolved"
                        return self._send(200, {"ok": True, "id": a["id"],
                                                "message": "已标记为处理完"})
                return self._send(404, {"ok": False, "error": "没有这条批注"})
            return self._send(400, {"ok": False, "error": "action 须为 add / resolve / delete"})

        if p == "/book_extract/preview":
            return self._send(200, {"ok": True, "chapter_count": 3, "total_chars": 9000,
                                    "est_calls": 3, "hint": ""})
        if p == "/book_extract/init":
            return self._send(200, {"ok": True, "name": "旧书", "camp": "E:/mock/be/旧书"})
        if p == "/book_extract/run":
            return self._send(202, {"ok": True, "job_id": "be-job-1", "name": "旧书",
                                    "message": "已开始提炼（假后端：立刻完成）"})
        if p == "/book_extract/merge":
            # 并库前冲突清单（2026-11-18）：三条 —— 可勾的 / 锁定的 / world 行。
            # 有状态：勾了哪条就回哪条被覆盖，界面据此显示“覆盖了 N 条”。
            take = [str(k) for k in ((body or {}).get("take") or [])]
            yes = bool((body or {}).get("yes"))
            conflicts = [
                {"key": "character:苏芷", "kind": "character", "name": "苏芷",
                 "locked": False, "taken": "character:苏芷" in take,
                 "note": "同名角色但内容不同",
                 "fields": [{"field": "身份", "existing": "药铺学徒", "incoming": "医女"},
                            {"field": "记录", "existing": "作者原话", "incoming": "病着"}]},
                {"key": "character:老周", "kind": "character", "name": "老周",
                 "locked": True, "taken": False,
                 "note": "同名角色且是锁定设定 —— 并库不能覆盖",
                 "fields": [{"field": "身份", "existing": "掌柜", "incoming": "江湖人"}]},
                {"key": "world:locations:客栈", "kind": "world", "name": "客栈",
                 "slot": "locations", "locked": False,
                 "taken": "world:locations:客栈" in take,
                 "note": "同名设定但内容不同",
                 "fields": [{"field": "内容", "existing": "青石巷口，两进院",
                             "incoming": "青石巷口，两进院，门朝东"}]},
            ]
            overwritten = [c["key"] for c in conflicts if c.get("taken") and not c["locked"]]
            return self._send(200, {
                "ok": True, "written": yes, "setting": "data/setting/setting.json",
                "added_characters": [] if not yes else ["潮汐井"], "added_world": [],
                "added_fragments": [], "added_timeline": 0,
                "conflicts": conflicts, "overwritten": overwritten,
                "skipped_same": [], "pending_conflicts": 3 - len(overwritten)})

        if p == "/sandbox/review":
            # 审核动作（2026-11-18）：只改状态、不动文件 —— 有状态，才能验
            # “点通过 → 统计变了 → 默认视图里消失”是真链路。
            path = str((body or {}).get("path") or "").strip()
            action = str((body or {}).get("action") or "").strip()
            if action not in ("approve", "reject", "reset"):
                return self._send(400, {"ok": False, "error": "action 只接受 approve/reject/reset"})
            target = next((it for it in SANDBOX["items"] if it["path"] == path), None)
            if not target:
                return self._send(404, {"ok": False, "error": "队列里没有 %s" % path})
            target["status"] = {"approve": "approved", "reject": "rejected",
                                "reset": "pending"}[action]
            target["reviewed_at"] = "2026-11-18 11:00:00"
            stats = {"pending": sum(1 for it in SANDBOX["items"] if it["status"] == "pending"),
                     "approved": sum(1 for it in SANDBOX["items"]
                                     if it["status"] == "approved"),
                     "rejected": sum(1 for it in SANDBOX["items"]
                                     if it["status"] == "rejected")}
            return self._send(200, {"ok": True, "item": dict(target), "stats": stats,
                                    "orphans": ["地点/无名渡口.md"],
                                    "message": "已通过 %s（只改审核状态，文件没动）" % path
                                    if action == "approve" else
                                    "已驳回 %s（原因已记进状态库）" % path})

        if p == "/chapters/candidates/apply":
            # Best-of-N（B2）：采用某一版 —— 有状态，回读要能看出“你在用哪版”。
            cid = str((body or {}).get("id") or "").strip()
            if not cid:
                return self._send(400, {"ok": False, "error": "id 必填（cand1 / cand2 / …）"})
            CAND["applied"] = cid
            return self._send(200, {"ok": True, "n": int((body or {}).get("n") or 1),
                                    "id": cid, "words": 4260,
                                    "message": "已采用 %s（旧稿备份：ch01_v3.md）" % cid})

        if p == "/config/wordlists":
            # 词表（B1）：收 cliche / compliance 两个字符串，未知字段 400（与真后端同口径）。
            unknown = [k for k in body if k not in ("cliche", "compliance")]
            if unknown:
                return self._send(400, {"ok": False,
                                        "error": "未知字段 %s（只接受 cliche / compliance）"
                                                 % "、".join(sorted(unknown))})
            if "cliche" not in body and "compliance" not in body:
                return self._send(400, {"ok": False, "error": "至少要传 cliche 或 compliance"})
            for k in ("cliche", "compliance"):
                if k in body:
                    WL[k] = str(body.get(k) or "")
            payload = wordlists_payload()
            # 2026-11-20：标签必须与真后端同源（utils/wordlists.save 用的是“病灶词表 /
            # 合规词表”）。此前 mock 直接拿英文键 k 拼中文句子，界面上就出现了
            # “cliche 3 条；compliance 0 条” —— 截图验收时被当成产品缺陷记进问题表，
            # 实际是夹具自己造的黑话。夹具可以简化，但不许造出产品没有的字。
            payload["saved"] = [{"label": WL_LABELS[k], "path": "data/wordlists/%s.txt" % k,
                                 "terms": payload[k]["terms"], "warning": ""}
                                for k in ("cliche", "compliance")]
            payload["message"] = "；".join("%s %d 条" % (WL_LABELS[k], payload[k]["terms"])
                                          for k in ("cliche", "compliance"))
            return self._send(200, payload)

        if p == "/config/word_template":
            # Word 模板面板（件五）：**有状态** mock —— 选完再读必须能看到新值，
            # 否则“应用 → 下拉回跳”这种真 bug 在视觉验收里测不出来。
            if not body.get("reset") and not str(body.get("template") or "").strip():
                return self._send(400, {"ok": False,
                                        "error": "未选择模板（要回到出厂模板请点\u300c恢复默认\u300d）"})
            WT["current"] = (DEFAULT_WT if body.get("reset")
                             else str(body.get("template")))
            return self._send(200, {"ok": True, "current": WT["current"],
                                    "message": "已更新 word_template（book.word_template，"
                                               "旧版已备份到 config/history/）",
                                    "path": "config/project.yaml",
                                    "field": "book.word_template"})
        if p in ("/export/markdown", "/export/word"):
            # 导出面板分流验收（2026-10-17 复盘修）：确定性回显收到的参数 ——
            # book_name 显式 null / include_frontmatter 未透传这类回归直接在 toast 里露馅。
            kind = "Markdown" if p.endswith("markdown") else "Word"
            name = body.get("book_name") or "夹具书"
            fm = bool(body.get("include_frontmatter"))
            return self._send(200, {
                "ok": True,
                "message": f"{kind} mock 导出 2 章（book_name={name}, frontmatter={fm}）",
                "path": f"output/{name}_{kind.lower()}_mock",
                "chapters": 2})
        if p == "/outline/discussion/review":
            # 讨论提案审批：mock 只改内存状态（有状态 —— 批准后队列要真变化，
            # 否则“批准 → 待审归零”这类闭环在视觉验收里测不出来）。
            action = str(body.get("action") or "")
            rel = str(body.get("path") or "")
            for it in DISCUSS["items"]:
                if it["path"] == rel:
                    if action == "approve":
                        it["status"] = "approved"
                        DISCUSS["stats"]["pending"] = max(
                            0, DISCUSS["stats"]["pending"] - 1)
                        DISCUSS["stats"]["approved"] += 1
                        return self._send(200, {
                            "ok": True,
                            "message": "已写回第 3 章（新增优化点，原稿备份 03_v2026.bak）",
                            "action": "approve", "status": "approved",
                            "stats": DISCUSS["stats"], "items": DISCUSS["items"]})
                    if action == "reject":
                        if not str(body.get("note") or "").strip():
                            return self._send(400, {"ok": False, "error": "驳回必须填原因"})
                        it["status"] = "rejected"
                        it["note"] = str(body.get("note"))
                        DISCUSS["stats"]["pending"] = max(
                            0, DISCUSS["stats"]["pending"] - 1)
                        DISCUSS["stats"]["rejected"] += 1
                        return self._send(200, {
                            "ok": True, "message": "已驳回", "action": "reject",
                            "status": "rejected",
                            "stats": DISCUSS["stats"], "items": DISCUSS["items"]})
            return self._send(400, {"ok": False, "error": "提案不存在: " + rel})
        if p == "/stage/skip":
            return self._send(200, {"ok": True,
                                    "message": "阶段%d 已标记完成（人工跳过，未生成产物）" % body.get("stage", 0),
                                    "missing": ["data/outline/chapters"]})
        if p == "/factory/preset/apply":
            # 向导第 0 步“铺设”：真端点会快照→归档→铺素材→写配置；mock 只回
            # 确定性成功，让视觉验收能走到“已铺设 → 第 2 步不再要求勾归档”这条链。
            if not body.get("id"):
                return self._send(400, {"ok": False, "error": "缺少 id"})
            return self._send(200, {"ok": True,
                                    "message": "预设\u300c%s\u300d已铺设" % body.get("id"),
                                    "log": "· 已快照\n· 已归档\n· 素材 6 张已铺入"})
        if p == "/project/create":
            # preset_applied=true（向导第 0 步已铺设预设）→ 真后端会跳过归档/初始化、
            # 保住刚铺的素材；mock 回同款文案，视觉验收据此断言前端真的带上了这个标志。
            if body.get("preset_applied"):
                return self._send(200, {
                    "ok": True,
                    "message": "沿用已铺设的预设工作区（素材保留）；已更新 name、genre、chapters"})
            return self._send(200, {"ok": True,
                                    "message": "已快照 current；已归档\u300c验收用书\u300d；空工作区骨架已初始化；"
                                               "已更新 name、genre、chapters"})
        if p == "/factory/clean":
            # 出厂样例清理：mock 只回确定性结果（不真动文件），但**护栏照旧**——
            # 缺 confirm 必须 400，否则确认框的勾选护栏在视觉验收里形同虚设。
            if not body.get("confirm"):
                return self._send(400, {"ok": False,
                                        "error": "清理出厂样例是破坏性操作，必须显式确认"
                                                 "（请求体需 confirm: true）。"})
            return self._send(200, {"ok": True, "count": 2, "moved": [
                "materials/raw/潮神_角色卡.md", "materials/raw/回声_角色卡.md"],
                "trash_dir": "C:/mock/NovelForge/data/books/_trash/factory__20261007_090000",
                "message": "已归档 2 个出厂样例文件到 "
                           "data/books/_trash/factory__20261007_090000（原相对路径保留，可手工捞回）"})
        if p == "/consistency/baseline":
            # 一致性检查：存对比起点（2026-12-22）。mock 只回确定性的落盘结果。
            return self._send(200, {
                "ok": True,
                "saved": {"saved_at": "2026-12-22T10:05:00", "chapter_count": 12,
                          "findings": 3},
                "baseline_diff": {"baseline_at": "2026-12-22T10:05:00",
                                  "baseline_chapters": 12, "added": [], "fixed": [],
                                  "unchanged": 3},
            })
        if p == "/costs/rates/import":
            # 定价批量导入：**复用真实解析器**（解析是纯函数、零状态），
            # mock 只负责补一个确定性的落盘语义，避免在这里复制一份解析判据。
            from utils.cost_tracker import parse_rates_text
            text = str(body.get("text") or "")
            confirm = bool(body.get("confirm"))
            parsed, errors, warnings, fmt = parse_rates_text(text)
            plan = [{"model": n, "action": "new", "from": None, "to": d}
                    for n, d in parsed.items()]
            rep = {"ok": not errors, "format": fmt, "count": len(plan), "plan": plan,
                   "errors": errors, "warnings": warnings, "custom_total": 0,
                   "applied": bool(confirm and not errors),
                   "saved": len(plan) if confirm and not errors else 0}
            if confirm and errors:
                return self._send(400, dict(rep, error="mock：有解析错误，拒绝写入"))
            return self._send(200, rep)
        if p == "/materials/remerge":
            cleanup = bool((body or {}).get("cleanup"))
            REMG_REQUESTS.append({"cleanup": cleanup})
            return self._send(202, {
                "job_id": "mock_remerge_%d" % len(REMG_REQUESTS),
                "cleanup": cleanup,
                "message": ("已开始重新归并清理（阶段1）" if cleanup
                            else "已触发素材重归并（阶段1）"),
            })
        return self._send(200, {"ok": True, "message": "mock", "job_id": "mockjob1"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8798)
    ap.add_argument("--cold", action="store_true", help="全新工作区状态（测冷启动引导）")
    # 2026-11-08：视觉验收要能看到“自任务模式”常驻提示条与禁用态，
    # 所以引擎可指定（默认 direct，与既有 e2e 基线一致）。
    ap.add_argument("--engine", default="direct", choices=["direct", "hermes", "self"])
    a = ap.parse_args()
    COLD = a.cold
    ENGINE = a.engine
    print("mock nf_api on 127.0.0.1:%d (cold=%s)" % (a.port, COLD), flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
