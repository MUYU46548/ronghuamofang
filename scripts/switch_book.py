# -*- coding: utf-8 -*-
"""多书目录隔离（P0.7 #10，归档式切换）。

NovelForge 是单书工作区：data/ 只存当前一本书。换书时必须清空 data/，
旧书产物直接丢失。本脚本把每本书的数据归档到 data/books/{书名}/，
切书 = 归档当前 + 恢复目标，保留全部产物，可随时切回。

用法：
  python scripts/switch_book.py --list                    # 列出已归档书 + 当前书
  python scripts/switch_book.py --archive                 # 归档当前工作区（书名取 progress/project.yaml）
  python scripts/switch_book.py --archive "书名"           # 归档到指定书名
  python scripts/switch_book.py --restore "书名"           # 恢复指定书（自动先归档当前）
  python scripts/switch_book.py --init                    # 初始化空工作区（保留 data/tmp 缓存）

归档范围（2026-10-01 起）：
- `data/` 下 8 项产物（progress/setting/outline/chapters/summaries/merged/state/素材清单）
- **外加 `config/` 与 `materials/`** —— 此前不归档，于是“换书 = 丢配置与素材卡”
  （书名/类型/章节数在 `config/project.yaml`，素材与素材卡在 `materials/`）。
- `config/system.yaml` / `system.local.yaml` 是**应用级**配置（引擎/模型/预算/vault 路径），
  归档时会一并存进书档（便于回溯当时的配置），但**立刻复制一份回工作区** ——
  否则归档一完成工作区就缺 `config/system.yaml`，界面起不来。

设计约束：
- 归档用 shutil.move（先复制目标就绪再移），失败时工作区保持原样
- data/tmp/（模板缓存）不归档，跨书复用
- 恢复是**逐项合并**而非整体替换：书档里没有的文件不会删掉工作区现有那份
- 破坏性动作前打印清单，需 --yes 确认
- **Agent 模式守卫**（P2，2026-10-16）：`gates.agent_mode=true` 时 --archive/
  --restore/--init 拒绝执行（判据单源 utils/agent_guard，与 HTTP 侧
  /project/archive|restore|init 同族）；--list 只读不受限。
"""
import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 项目根目录：脚本在 scripts/ 下，项目根是其父目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = PROJECT_ROOT / "data" / "books"
DATA_DIR = PROJECT_ROOT / "data"
ITEMS = ["progress.json", "setting", "outline", "chapters", "summaries",
         "merged", "state", "materials_manifest.json",
         # 作品级写作约束（M12，2026-11-04）：每本书一份 —— 不归档就等于换书即丢。
         "writing_rules.md",
         # 三本账（2026-12-22，问卷 critique-ledger-20261222）：都是这本书的
         # 作者判断，换书若不搬走，旧书的已否/已定会注进新书提示词。
         "critique", "rejects", "discuss",
         # 写作讨论问答（2026-12-30，问卷 1230 D2=A）：书内答卷随书走；
         # 跨书总则 data/preferences/ **不在** ITEMS 里（换书不搬，跨书常驻）。
         "qa",
         # 写前问询台规格书（2026-12-30，卡 a488391e）：`briefing.py:42` 自述
         # “书内数据，随书归档”，但 ITEMS 漏了它 —— 换书后旧书的规格书留在
         # 工作区，会串到新书。补进 ITEMS，随书走。
         "spec",
         # 作者声纹（P1-1，2026-12-30）：本书作者已确认文本的统计与凡例，
         # 换书必须随书走，否则旧书声纹会注进新书，新书却无画像。
         "style"]

# 书档级内容（在项目根下，不在 data/ 里）：换书就该跟着走。
# 2026-10-01 之前只归档 data/ 的 8 项 → **换书会丢配置与素材卡**
# （`config/project.yaml` 里的书名/类型/章节数，`materials/` 里的素材与素材卡）。
# 2026-11-04 补 `output`：成品 docx / 分卷 markdown 是**这本书的交付物**，
#   不归档就永久留在 output/ 里 —— 换书后界面的“Word 成品”会指着上一本书
#   （作者实测：新建《测试用书1104》后点开成品，看到的是《潮汐档案》的
#   “第9章划号”，而产物速览写的是新书路径）。换书即搬走，成品跟书走。
ROOT_ITEMS = ["config", "materials", "output"]

# 应用级配置：描述"这台机器怎么跑"（引擎/模型/预算/vault 路径），本质**不随书变**。
# 归档时仍存进书档（便于回溯"当时用的哪套配置"），但会立刻复制一份回工作区 ——
# 不复制的话，归档动作一完成工作区就缺 config/system.yaml，界面直接起不来。
#
# `license_ack.json`（2026-12-07，作者第 6 条：“每次建项目都弹免责声明”）：
# 许可确认记录以前跟着 config/ 一起被归档走，于是**每新建一本书就丢一次同意**，
# 免责声明再弹一遍 —— 而作者的原话是“世界上所有软件都是第一次启动或者有更新才弹一次”。
# 它是“这台机器上这个人同意了”，不是“这本书同意了”，所以必须留在工作区。
APP_LEVEL_KEEP = ("system.yaml", "system.local.yaml", "license_ack.json")

# `data/state/` 下的**工作区级**文件：随工作区走、不随书走（API 审计台账 /
# 数据迁移版本戳 / 模型列表缓存 / 出厂标记）。全新工作区里它们就已存在 ——
# 若参与 has_work 判定，空工作区会被判成“有数据”：新建项目逼用户勾归档、
# 铺设与创建各多归档一次，堆出空壳归档条目（2026-10-24 实测）。书稿进度看
# `data/state/progress.json` 与 `data/state/tasks/`，它们不在此名单内。
STATE_APP_FILES = frozenset({"agent_audit.jsonl", "workspace_schema.json",
                             "fetched_models.json", "factory_project.json"})

UNSAFE = re.compile(r"[\\/:*?\"<>|]")

# 占位书名：归档后工作区骨架 project.yaml 的 book.name 就是它（见 _archive_root_items）。
# 它的含义是“还没有书”，不是一本书 —— init_empty 等自动路径若拿它当归档对象，
# 每次操作都会多出一个空壳归档条目“示例书名（待填写）”（2026-10-24 用户实测：
# 新建项目后归档列表凭空多出这一项，且同一次操作在 import_guard 台账里记两条 archive）。
PLACEHOLDER_BOOK = "示例书名（待填写）"


def sanitize(name):
    return UNSAFE.sub("_", (name or "").strip()) or "未命名"


def current_book_name(proj_path=None):
    """当前工作区数据属于哪本书：progress.json 优先，project.yaml 兜底。

    ⚠️ project.yaml 必须用**带重复键检测**的 loader（`utils.project_config.
    load_project_yaml`），不能用裸 safe_load（2026-10-03 修，P2）：

    PyYAML 对重复键**静默取后值**，不报错不告警 —— 于是 `book.name` 写了两遍时，
    换书拿到的是**后一个**（历史上踩到过 `user_outline` 重复 → 真实大纲被空值覆盖）。
    对建书工具而言后果更硬：可能把内容归档到**错误书名**的目录下。
    这类“看起来配好了、实际没生效”的坑必须能被机器一眼看出来。

    两个刻意的语义（别当成 bug 改掉）：
    1. **只要 project.yaml 存在就一定解析校验**（哪怕 progress.json 已经给出书名）——
       坏配置不该因为"这次恰好没读到它"而静默通过；同一份配置在有的机器上报错、
       有的机器上不报错，排查全靠运气，正是本项目最忌讳的失败形态。
    2. 解析失败**抛 ValueError**（不吞成空书名）：换书是破坏性操作（移动用户全部产物），
       配置不可信时**拒绝动手**比猜一个名字安全。CLI 层（`_dispatch`）会收敛成一行话。
    """
    path = Path(proj_path) if proj_path else (PROJECT_ROOT / "config" / "project.yaml")
    proj = None
    if path.exists():
        # 延迟导入：switch_book 在 scripts/ 不在 sys.path 时也要能 import
        from utils.project_config import load_project_yaml
        try:
            proj = load_project_yaml(path) or {}
        except Exception as e:                              # noqa: BLE001
            raise ValueError(
                "读取 " + str(path) + " 失败：" + str(e)[:200] +
                "　—— project.yaml 有重复键或格式错误时**不能**靠“取后一个值”猜书名"
                "（会把数据归档到错误书名下）。请修掉重复键后重试；"
                "体检：python scripts/nfctl.py check") from e
    # 书名：progress.json（真实位置 data/state/，旧布局在 data/ 下）优先，project.yaml 兜底。
    # ⚠️ 原先只读 `data/progress.json` —— 那是**旧布局**，现网 progress.json 在
    # data/state/ 下 → 该分支恒走不到，"progress 优先"的文档语义从未生效（一并修）。
    for cand in (DATA_DIR / "state" / "progress.json", DATA_DIR / "progress.json"):
        try:
            prog = json.loads(cand.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError, OSError):
            continue
        if isinstance(prog, dict) and prog.get("project"):
            return prog["project"]
    return ((proj or {}).get("book") or {}).get("name", "") or ""


def _list_dir_items(root):
    return [p for p in Path(root).iterdir() if p.name in ITEMS]


def _item_files(root):
    """ITEMS 项里**实际存在的书稿内容文件**（空目录与工作区级文件不算）。"""
    files = []
    for p in _list_dir_items(root):
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for f in p.rglob("*"):
                if not f.is_file():
                    continue
                if p.name == "state" and f.name in STATE_APP_FILES:
                    continue
                files.append(f)
    return files


def has_work(root=None):
    """工作区是否有**实际内容**（只有空目录不算有数据）。

    2026-10-24 改判据：此前只看 ITEMS 目录存在与否，而 `init_empty()` 刚建出来的
    骨架全是空目录 —— 于是“全新工作区”被判成“有数据”：新建项目向导第 2 步显示
    “工作区有数据”、逼用户勾归档（不勾创建就被拒），还会触发一次纯属空转的
    快照 + 归档。空目录里没有任何可丢的东西，那不是数据。
    """
    if root is None:
        root = DATA_DIR
    if not Path(root).exists():
        # 新鲜工作区（全新克隆 / 出厂未播种，data/ 还没建）= 没数据，不是错误。
        # 这里抛 FileNotFoundError 会让 GET /state 直接 500 —— 而“工作区有没有
        # 数据”恰恰是新建项目向导在**最空的时刻**要问的问题（2026-10-10 CI 实测）。
        return False
    return bool(_item_files(root))


def _move_items(src_root, dest_root):
    moved = []
    dest_root.mkdir(parents=True, exist_ok=True)
    for item in ITEMS:
        s = Path(src_root) / item
        if s.exists():
            d = Path(dest_root) / item
            if d.exists():
                shutil.rmtree(d) if d.is_dir() else d.unlink()
            shutil.move(str(s), str(d))
            moved.append(item)
    return moved


def _materials_have_files():
    """materials/ 里是否有文件（素材是“要保的东西”，归档判据要看它）。"""
    d = PROJECT_ROOT / "materials"
    return d.is_dir() and any(x.is_file() for x in d.rglob("*"))


def _has_root_items():
    """config/ 或 materials/ 里是否有“随书走”的内容。

    只补了应用级配置（归档后复制回来的 system.yaml / system.local.yaml）不算 ——
    否则一次归档之后就会永远认为"工作区还有数据"。
    """
    for item in ROOT_ITEMS:
        d = PROJECT_ROOT / item
        if not d.is_dir():
            continue
        for child in d.iterdir():
            if item == "config" and child.name in APP_LEVEL_KEEP:
                continue
            return True
    return False


def _archive_root_items(dest):
    """把 config/ 与 materials/ 归入书档。返回 (moved, kept)。

    kept = 复制回工作区的应用级配置文件名（见 APP_LEVEL_KEEP 的说明）。
    """
    moved, kept = [], []
    for item in ROOT_ITEMS:
        src = PROJECT_ROOT / item
        if not src.exists():
            continue
        d = dest / item
        if d.exists():
            shutil.rmtree(str(d)) if d.is_dir() else d.unlink()
        shutil.move(str(src), str(d))
        moved.append(item)
    # ⚠️ 保证工作区 `config/` 目录始终存在，且有一份**可被改写的** `project.yaml`：
    # “新建项目”走的是**定向改写**（`set_book_fields` 读原文件再改），文件不在
    # 就直接 FileNotFoundError（实测：归档过的空工作区上 POST /project/create → 500）。
    (PROJECT_ROOT / "config").mkdir(parents=True, exist_ok=True)
    for name in APP_LEVEL_KEEP:
        back = dest / "config" / name
        if not back.exists():
            continue
        shutil.copy2(str(back), str(PROJECT_ROOT / "config" / name))
        kept.append(name)
    back_proj = dest / "config" / "project.yaml"
    if back_proj.exists():
        shutil.copy2(str(back_proj), str(PROJECT_ROOT / "config" / "project.yaml"))
        try:
            from utils import project_config as pcfg
            # 结构留、**书内容字段清空**；技术参数（word_template / target_words /
            # language / style_reference）不动 —— 那些描述"怎么写"，不是"写哪本"。
            pcfg.set_book_fields({"name": PLACEHOLDER_BOOK, "genre": "",
                                  "chapters": 3, "author": "", "user_outline": "",
                                  "style_notes": "", "style": ""},
                                 allow_placeholder=True)
            kept.append("project.yaml（骨架：book 值已清空）")
        except Exception as e:                            # noqa: BLE001
            kept.append("project.yaml（骨架清空失败，保留原值：" + str(e)[:40] + "）")
    return moved, kept


def _restore_root_items(src):
    """把书档里的 config/ 与 materials/ 并回工作区（**逐项合并**，不是整体替换）。

    合并而非替换是刻意的：书档里没有的文件（例如老归档根本没有 system.yaml）
    不该把工作区现有的那份删掉 —— 那会让工作区失去可运行的前提。
    """
    moved = []
    for item in ROOT_ITEMS:
        d = src / item
        if not d.exists():
            continue
        tgt = PROJECT_ROOT / item
        tgt.mkdir(parents=True, exist_ok=True)
        for child in d.iterdir():
            final = tgt / child.name
            if final.exists():
                shutil.rmtree(str(final)) if final.is_dir() else final.unlink()
            shutil.move(str(child), str(final))
        try:
            d.rmdir()
        except OSError:
            pass
        moved.append(item)
    return moved


def archive(book_name=None, yes=False, force=False, guard_snapshot=True, reason=""):
    """归档当前工作区。返回 (success: bool, message: str)。

    force=True 时覆盖同名归档（用于 restore 路径的自动归档）。
    guard_snapshot=False 仅供**已经打过 before-import 快照**的上层调用方
    （restore）使用 —— 契约要求"操作前一次快照"，不是"每层都来一次"。
    reason=归档原因（2026-10-31 加）：写进 `_meta.json` 的 `why`。
        从“整本否掉”一键归档时传作者的理由，半年后翻归档列表能看见
        “这本当初为什么被放进来”，而不是只有一个书名和日期。
        ⚠️ 参数名**不能叫 note**：函数体里 `note` 已被用来存快照提示
        （`；回退点 xxx`），同名会被覆盖 —— 第一版就这么把"理由"写成了回退点。
    """
    if not yes:
        return False, "归档将移动 data/ 下产物与 config/、materials/ 到 data/books/，确认请加 --yes"
    name = book_name or current_book_name()
    if not name:
        return False, "无法确定当前书名（progress.json 与 project.yaml 均无）"
    if not has_work() and not _has_root_items():
        return True, "工作区无数据，无需归档"
    # 占位名 + 零内容 = 没有可归档的书：归档后骨架 project.yaml 的 book.name 恒为
    # PLACEHOLDER_BOOK，拿它当书名建目录只会往归档列表里塞空壳条目
    # （2026-10-24 用户实测：新建项目后多出“示例书名（待填写）”，items=[]）。
    # 有书稿内容或有素材时照常归档 —— 那是要保的东西，名字再怪也不能丢。
    if name == PLACEHOLDER_BOOK and not has_work() and not _materials_have_files():
        return True, "工作区只有占位骨架（未起过书名），无需归档"
    # 丙3 before-import 契约：data/ 一旦被搬走，工作区就不再自洽 ——
    # 必须**先**留下可回退点。放在任何 shutil.move 之前（含下面的同名归档临时改名）。
    note = ""
    if guard_snapshot:
        from utils.import_guard import ImportGuardError, preimport
        try:
            entry = preimport("switch_book.archive", root=PROJECT_ROOT)
        except ImportGuardError as e:
            return False, str(e)
        note = f"；回退点 {entry.get('snapshot_id')}"
    dest = BOOKS_DIR / sanitize(name)
    if dest.exists() and not force:
        return False, f"{dest} 已存在同名归档。如需覆盖请加 --force，或先用 --restore 恢复"
    # 原子化归档：若目标已存在，先移为临时名，新归档成功后再删旧归档
    tmp_dest = None
    if dest.exists():
        ts_tmp = datetime.now().strftime("%Y%m%d_%H%M%S")
        tmp_dest = dest.with_name(dest.name + "_old_" + ts_tmp)
        shutil.move(str(dest), str(tmp_dest))

    try:
        # 先搬“书档级”的 config/ 与 materials/，再搬 data/ 产物。
        # 顺序有意为之：root 项挪动失败时 data/ 还没动，回退面最小。
        root_moved, kept = _archive_root_items(dest)
        moved = _move_items(DATA_DIR, dest)
        meta = {"book": name, "archived_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "items": moved, "root_items": root_moved,
                "kept_in_workspace": kept, "format": 2}
        if str(reason or "").strip():
            meta["why"] = str(reason).strip()[:500]
        (dest / "_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        # 成功后再删旧归档
        if tmp_dest and tmp_dest.exists():
            shutil.rmtree(tmp_dest)
        extra = ("，含 " + "、".join(root_moved)) if root_moved else ""
        keep_note = ("；应用级配置已复制回工作区（" + "、".join(kept) + "）") if kept else ""
        # 出厂标记随书走或清掉：工作区换书后，还原按钮不得指向已归档的那本
        # （data/state 一般已整体搬走，这里的显式清除是兜底，幂等无害）。
        try:
            from utils import factory_reset as fr
            fr.clear_marker(PROJECT_ROOT)
        except Exception:                                 # noqa: BLE001
            pass
        return True, f"已归档“{name}”→ {dest}（{len(moved)} 项{extra}）{keep_note}{note}"
    except Exception as e:
        # 失败：先把已挪进书档的 config/ materials/ 并回工作区，再恢复旧归档。
        #
        # ⚠️ 回退本身失败时**绝不许删 dest**（2026-10-25 加固）：materials/ 已经被
        # `_archive_root_items` 搬进 dest 了，若 `_restore_root_items` 半路抛错，
        # 原来的 `shutil.rmtree(dest)` 会把用户的素材卡连同书档一起删掉 ——
        # “归档失败”不该以“素材消失”收场。留下 dest 并明说放在哪，人还能捞回来。
        restored = True
        restore_err = None
        try:
            _restore_root_items(dest)
        except Exception as e2:                                # noqa: BLE001
            restored, restore_err = False, e2
        if restored:
            if tmp_dest and tmp_dest.exists() and dest.exists():
                shutil.rmtree(dest)
                shutil.move(str(tmp_dest), str(dest))
            return False, f"归档失败（已尽力回退）{note}: {e}"
        return False, (
            "归档失败，且**回退未能完成** —— 已保留 %s 未删除（config/ 与 materials/ "
            "可能在它下面，请先人工确认再处理）；归档错误: %s；回退错误: %s"
            % (dest, e, restore_err))


def restore(book_name, yes=False):
    """恢复指定书到工作区。返回 (success: bool, message: str)。"""
    if not yes:
        return False, "恢复将移动 data/books/ 产物到 data/（含 config/、materials/），确认请加 --yes"
    src = BOOKS_DIR / sanitize(book_name)
    if not src.exists():
        return False, f"未找到归档: {src}（用 --list 查看）"
    # 丙3 before-import 契约：把归档书**导进**工作区之前，先给当前工作区留回退点。
    # 下面的自动归档因此关掉自己的快照（guard_snapshot=False）——
    # 契约是"操作前一次快照"，不是"调用链每层各来一次"。
    from utils.import_guard import ImportGuardError, preimport
    try:
        entry = preimport("switch_book.restore", root=PROJECT_ROOT)
    except ImportGuardError as e:
        return False, str(e)
    # 先自动归档当前工作区（若不同书）
    cur = current_book_name()
    # 判据含 _has_root_items()：只靠 data/ 判断的话，“data 空但 config/materials
    # 有内容”的工作区会被直接覆盖掉，且没有任何归档留底。
    if cur and sanitize(cur) != sanitize(book_name) and (has_work() or _has_root_items()):
        print(f"[switch_book] 当前工作区有“{cur}”数据，先自动归档")
        ok, msg = archive(cur, yes=True, force=True, guard_snapshot=False)
        if not ok:
            return False, f"自动归档失败: {msg}"
    moved = _move_items(src, DATA_DIR)
    root_moved = _restore_root_items(src)
    extra = ("，含 " + "、".join(root_moved)) if root_moved else ""
    return True, (f"已恢复“{book_name}”→ data/（{len(moved)} 项{extra}）"
                  f"；回退点 {entry.get('snapshot_id')}")


def init_empty():
    """初始化空工作区（保留 data/tmp 缓存）。返回 (success: bool, message: str)。"""
    if has_work():
        return False, "工作区有数据，请先 --archive"
    # 自动归档当前工作区（防止误操作丢失）。
    # ⚠️ 占位名（PLACEHOLDER_BOOK）不是一本书：归档后骨架 project.yaml 的 book.name
    # 就是它，拿它再归档一次只会堆出空壳归档条目（且把 materials/ 里用户为新书
    # 准备的素材搬走 → 新书阶段1 必报“materials/raw 无素材”）。没有书就没有可
    # 归档的归属，根项留在工作区原地。
    cur = current_book_name()
    if cur and cur != PLACEHOLDER_BOOK:
        print(f"[switch_book] 自动归档当前工作区“{cur}”")
        ok, msg = archive(cur, yes=True, force=True)
        if not ok:
            return False, f"自动归档失败: {msg}"
    for d in ("setting", "outline/chapters", "chapters/raw", "chapters/checked",
              "chapters/refined", "summaries", "merged", "state/tasks"):
        (DATA_DIR / d).mkdir(parents=True, exist_ok=True)
    # config/ 同理要保证存在（新建书要写 project.yaml；system.yaml 由归档/模板提供）
    (PROJECT_ROOT / "config").mkdir(parents=True, exist_ok=True)
    # 出厂标记清除：空工作区 = 新书开始，还原按钮不得指向刚被初始化掉的旧书
    try:
        from utils import factory_reset as fr
        fr.clear_marker(PROJECT_ROOT)
    except Exception:                                       # noqa: BLE001
        pass
    return True, "空工作区骨架已初始化"


def list_books():
    """列出已归档书。返回 {"current": str, "archived": [...]}。"""
    cur = current_book_name()
    archived = []
    if BOOKS_DIR.exists():
        for d in sorted(BOOKS_DIR.iterdir()):
            if not d.is_dir():
                continue
            # _trash = 删除归档的回收站（POST /project/archive/delete 的默认落点）。
            # 不跳过的话它会以“一本叫 _trash 的书”出现在归档列表里。
            # 只认这一个名字：宽到 `_` 开头会连真叫“_某某”的书一起藏掉。
            if d.name == "_trash":
                continue
            meta = {}
            if (d / "_meta.json").exists():
                try:
                    meta = json.loads((d / "_meta.json").read_text(encoding="utf-8"))
                except (json.JSONDecodeError, ValueError):
                    pass
            n_items = len([p for p in d.iterdir() if p.name in (ITEMS + ROOT_ITEMS)])
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            archived.append({
                "name": d.name,
                "display_name": meta.get("book", d.name),
                "items": n_items,
                "size_kb": round(size / 1024),
                "archived_at": meta.get("archived_at", ""),
            })
    return {"current": cur or "", "archived": archived}


def main():
    # 控制台安全网：本脚本**只在函数内**延迟 import utils（PROJECT_ROOT 与模块级 import 要
    # 保持轻量），所以模块导入时的包级挂钩此时还没生效 —— 必须在这里显式调一次。
    # 实测（2026-10-03）：换了目录 + 管道 stdout（cp936）跑本脚本，横幅里一个非 GBK 字符
    # 就 `UnicodeEncodeError` 把命令打死；而这是**破坏性操作**的入口，最不该在打印阶段崩。
    try:
        from utils.console import ensure_utf8_stdout
        ensure_utf8_stdout()
    except Exception:                                       # noqa: BLE001
        pass
    parser = argparse.ArgumentParser(description="NovelForge 多书目录隔离（归档式切换）")
    parser.add_argument("--list", action="store_true", help="列出归档")
    parser.add_argument("--archive", nargs="?", const="__auto__", default=None,
                        help="归档当前工作区（可带书名）")
    parser.add_argument("--restore", default=None, metavar="书名", help="恢复指定书")
    parser.add_argument("--init", action="store_true", help="初始化空工作区")
    parser.add_argument("--yes", action="store_true", help="跳过确认")
    parser.add_argument("--force", action="store_true", help="归档时覆盖同名归档（restore 自动归档默认启用）")
    args = parser.parse_args()

    try:
        return _dispatch(args)
    except ValueError as e:
        # current_book_name 对“project.yaml 重复键 / 格式错误”**报错不吞**（P2）。
        # 这里把它收敛成**可行动的一行话**而不是 traceback：换书是破坏性操作，
        # 用户需要知道该去改哪个文件，而不是读一段栈。
        print("[switch_book] 拒绝执行（配置有问题，先修它再换书）：")
        print("  " + str(e).replace("\n", "\n  "))
        return 1


def _dispatch(args):
    # “要动哪个项目”必须**每次都说清**（2026-10-03 事故后加的）。
    # PROJECT_ROOT 取自 `__file__`，**不是 CWD** —— 从别的目录敲 `python 某路径/switch_book.py`
    # 时，它动的是**脚本所在的那个仓库**，不是你现在所在的目录。这个差别很致命：
    # 归档 = 把当前书的产物搬走并重置工作区。实测就有一次"以为在临时目录里跑，结果归档了
    # 真实工作区"（已完整恢复）。所以这里在**任何写操作之前**把将要操作的根打出来，
    # 并显式提示“与 CWD 不同”这一情形。
    if not args.list:
        try:
            cwd = Path.cwd().resolve()
        except OSError:
            cwd = None
        print("[switch_book] 将操作的项目根: %s" % PROJECT_ROOT)
        if cwd is not None and cwd != PROJECT_ROOT:
            print("[switch_book] 注意：当前目录是 %s，**与项目根不同** ——" % cwd)
            print("              PROJECT_ROOT 取自脚本位置（不是 CWD），"
                  "本次操作只影响上面那个根。")
    # Agent 模式守卫（P2，2026-10-16，与 HTTP 侧同族）：/project/archive|restore|init
    # 早在 FORBIDDEN_IN_AGENT_MODE 里，CLI 这三个旗标此前**零守卫** —— Agent 一条
    # 命令就能搬空/覆盖工作区。gates.agent_mode=true 下无条件拒（方案A 口径，判据
    # 单源 agent_guard.cli_approval_gate），位于任何搬移/写盘之前；--list 只读不受限。
    # 判据读**两份**配置取“或”：CWD 项目（配置解析惯例）+ PROJECT_ROOT（本脚本真正
    # 操作的根）—— 本脚本数据根不随 CWD 走，只读 CWD 就出现“按 A 根的配置放行、
    # 动的却是 B 根”的分叉。延迟 import（本脚本 utils 一律函数内导入，见 main 顶部）。
    if args.init or args.archive is not None or args.restore:
        from utils import agent_guard
        from utils.config_io import load_config_yaml
        cfgs = [agent_guard.load_project_config()]
        try:
            if Path.cwd().resolve() != PROJECT_ROOT:
                cfgs.append(load_config_yaml(
                    str(PROJECT_ROOT / "config" / "system.yaml")))
        except Exception:                                   # noqa: BLE001
            # 读不到/读坏了按关闭处理（与 load_project_config 容错口径一致）；
            # CWD 侧那份判据仍在，不因这一份异常而整体失效。
            pass
        if any(agent_guard.agent_mode_enabled(c) for c in cfgs):
            _allowed, evidence = agent_guard.cli_approval_gate()
            action = "/project/archive"
            print(agent_guard.refusal_message(action, evidence,
                                              entry="switch_book.py CLI"))
            agent_guard.log_audit(action, method="CLI", status=403,
                                  source=agent_guard.normalize_source(
                                      os.environ.get("MOFANG_SOURCE")) or "unknown",
                                  detail="blocked: " + evidence)
            return 1
    if args.list:
        books = list_books()
        print("===== 当前书 =====")
        print(f"  工作区: {books['current'] or '（未初始化）'}")
        print("===== 已归档书 =====")
        if not books["archived"]:
            print("  （无）")
            return 0
        for b in books["archived"]:
            print(f"  {b['name']}  [{b['display_name']}]  "
                  f"{b['items']} 项 / {b['size_kb']} KB  {b['archived_at']}")
        return 0
    if args.init:
        ok, msg = init_empty()
        print(msg)
        return 0 if ok else 1
    if args.archive is not None:
        name = None if args.archive == "__auto__" else args.archive
        ok, msg = archive(name, yes=args.yes, force=args.force)
        print(f"[switch_book] {msg}")
        return 0 if ok else 1
    if args.restore:
        ok, msg = restore(args.restore, yes=args.yes)
        print(f"[switch_book] {msg}")
        return 0 if ok else 1
    # 默认列出
    books = list_books()
    print("===== 当前书 =====")
    print(f"  工作区: {books['current'] or '（未初始化）'}")
    print("===== 已归档书 =====")
    if not books["archived"]:
        print("  （无）")
        return 0
    for b in books["archived"]:
        print(f"  {b['name']}  [{b['display_name']}]  "
              f"{b['items']} 项 / {b['size_kb']} KB  {b['archived_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
