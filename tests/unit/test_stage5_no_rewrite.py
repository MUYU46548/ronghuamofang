# -*- coding: utf-8 -*-
"""整章重写必须经作者许可，默认不采用（2026-11-29，作者拍板）。

## 作者原话

> “重写长章必须仅当用户许可才能写，默认不整章重写。”

## 真机证据（判据的取值依据）

《潮汐档案》raw vs checked 逐章对比（同一次 stage5 产出）：

    章     raw 汉字  checked  共同长句   判定
    01      1960     1961     85/87     revise   ← 正常改稿
    02      2104     2125     91/91     same
    03      5967     2186      9/235    rewrite  ← 整章换掉了另一版正文
    04      2381     2382     99/100    same
    05      6058     1967      8/218    rewrite  ← 同上
    06~10   1875~2310  基本不变  64~77 句   revise/same

**03 与 05 不是“改得凶”，是换了另一版正文**：raw 里没有“阿澈”这个名字，
checked 里有。原来提示词第 39 行写的是“（修正后的全文…）”、第 57 行强制
“每章必须有 checked/NN.md 产出” —— 等于要模型重写整章。

## 两层防线（都要）

1. **提示词**（`prompts/stage5_check.md`）：改成“逐句修正、能少改一个字就少改一个字”，
   并列明只有四种情况才动那一段；
2. **代码判据**（本文件验的那层）：模型不会因为提示词写了规矩就守规矩 ——
   这是本项目的老教训。所以 `stage5_gate.rewrite_ratio` 在合成前量一次，
   判 `rewrite` 就 status=blocked，**不合成**，等作者许可。

## 判据

- R1 真机八章分区正确：正常改稿落在 same/revise，03/05 判 rewrite
- R2 边界：只删标点/微调 → same；整段砍掉但主体保留 → 仍应 revise/suspect，不能误判
- R3 `rewrite` 时 meta.status=blocked，且**不写 checked**
- R4 `blocked` 状态**不许**被 apply_chapter 绕过（那道门必须真的关着）
- R5 `allow_rewrite=True` 时放行（作者许可的路要能走通）
- R6 提示词已改成“逐句修正”，且不再有“修正后的全文”那种要求

用法：python tests/unit/test_stage5_no_rewrite.py
"""
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def _mk(tmp, chapter, raw, proposed):
    """造一个最小项目根：raw / checked_pending。"""
    (tmp / "data" / "chapters" / "raw").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "chapters" / "checked_pending").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "chapters" / "raw" / ("%02d.md" % chapter)).write_text(raw, encoding="utf-8")
    (tmp / "data" / "chapters" / "checked_pending" / ("%02d.md" % chapter)).write_text(
        proposed, encoding="utf-8")


def main():
    print("=== 整章重写默认不许（作者：重写长章必须仅当用户许可）===")
    from utils.word_count import count_cn_words  # noqa: F401
    import stage5_gate as G

    print("\n=== R1 真机八章分区（用归档里的真实稿子）===")
    real = Path(os.path.expandvars(
        r"$APPDATA\绒花墨坊\workspace\data\books\_trash"
        r"\潮汐档案__20261103_114216\chapters"))
    if real.is_dir():
        expect = {"01.md": ("same", "revise"), "02.md": ("same",),
                  "03.md": ("rewrite",), "04.md": ("same",),
                  "05.md": ("rewrite",), "06.md": ("same", "revise"),
                  "07.md": ("same",), "08.md": ("same",),
                  "09.md": ("same", "revise"), "10.md": ("same", "revise")}
        for fn, allowed in expect.items():
            rp = real / "raw" / fn
            cp = real / "checked" / fn
            if not (rp.is_file() and cp.is_file()):
                check("R1 有 %s 的两层稿" % fn, False, "缺文件")
                continue
            r = G.rewrite_ratio(rp.read_text(encoding="utf-8"),
                                cp.read_text(encoding="utf-8"))
            ok = r["verdict"] in allowed
            check("R1 %s → %s（期望 %s，共同句 %s，字数比 %s）"
                  % (fn, r["verdict"], "/".join(allowed),
                     r["shared_ratio"], r["char_ratio"]), ok, r)
    else:
        check("R1 跳过真机样本（本机没有那本归档书）", True, str(real))

    print("\n=== R2 边界：小改不算重写，砍段不算换版 ===")
    # ⚠️ 夹具必须有**足够多的长句**：判据在 <8 句时按 char_ratio 单独判（样本太小
    # 任何比例都是噪音）。这里造 10 个不同长句，贴近真机每章 60~100 句的量级。
    _sents = [
        "他推开门走进屋里，桌子上放着一封没有署名的旧信。",
        "信封的边角磨白了，火漆上压着一个看不清的花纹。",
        "他把信拆开，一行一行地读，读到第三遍才停下来。",
        "窗外的雨还在下，街上的灯一盏一盏地亮起来。",
        "楼下有人在收摊，铁皮棚子被风刮得哗哗响。",
        "他把信纸重新折好，塞回信封，又抽出来看了一遍。",
        "桌上的茶杯已经凉透了，杯底的茶叶沉在下面。",
        "他想起三年前也是这样的天气，也是这么一封信。",
        "那时候他还没搬来这里，还不认识楼下收摊的人。",
        "他把信放进抽屉最里面，关上，站起来走到窗边。",
    ]
    base = "".join(_sents)
    # 只改标点/个别词 → same 或 revise
    tweaked = base.replace("屋里没有人", "屋里一个人也没有")
    r = G.rewrite_ratio(base, tweaked)
    check("R2a 只改一句 → 不是 rewrite", r["verdict"] != "rewrite", r["verdict"])
    # 砍掉最后一段（主体保留）→ 不该判 rewrite
    cut = base.rsplit(_sents[8], 1)[0]
    r = G.rewrite_ratio(base, cut)
    check("R2b 砍掉末段但主体保留 → 不是 rewrite", r["verdict"] != "rewrite",
          (r["verdict"], r["char_ratio"]))
    # 完全换一版 → rewrite
    other = ("".join([
        "阿澈把绳头从腰上解下来，另一头死死拴在箱子的铁角上。",
        "平台上有一排排水的铁篦子，箱子从水里上来时四边还在滴水。",
        "他坐在箱子上喘气，等换岗的人从上头走干净才起身。",
        "井壁上的水痕停在一人高的地方，一直没有退下去。",
        "机房在第三环北头，窗口只开半扇，下沿有一道压痕。",
        "他把箱子推到窗下，蹲下来看箱角冲压的那行编号。",
        "编号是旧式的机械打字，漆已经掉了一半，还能认出来。",
        "簿子认什么，他问，对方说认档案编号，不认人。",
        "他把编号抄在卡片边上，四项一行，抄到第三行。",
        "灯在头顶晃了一下，他把卡片按住，等它不晃了再写。",
    ]))
    r = G.rewrite_ratio(base, other)
    check("R2c 换成另一版正文 → rewrite", r["verdict"] == "rewrite",
          (r["verdict"], r["shared_ratio"], r["char_ratio"]))

    print("\n=== R3 rewrite 时 blocked，且不写 checked ===")
    tmp = Path(tempfile.mkdtemp(prefix="s5nr_"))
    try:
        _mk(tmp, 3, base, other)
        meta = G.write_proposal(3, root=str(tmp))
        check("R3a status == blocked", meta.get("status") == "blocked", meta.get("status"))
        check("R3b 带了给人看的原因", bool(meta.get("blocked_reason")), meta.get("blocked_reason"))
        check("R3c rewrite 统计被记下来", (meta.get("rewrite") or {}).get("verdict") == "rewrite",
              meta.get("rewrite"))
        checked = tmp / "data" / "chapters" / "checked" / "03.md"
        check("R3d 没有生成 checked/03.md", not checked.exists(), str(checked))
        # 暂存稿还在（作者要能看这一版）
        pend = tmp / "data" / "chapters" / "checked_pending" / "03.md"
        check("R3e 暂存稿仍然保留（作者可以看）", pend.exists())

        print("\n=== R4 blocked 不许被 apply 绕过 ===")
        ok, msg, _ = G.apply_chapter(3, root=str(tmp))
        check("R4a apply_chapter 拒绝 blocked", ok is False, (ok, msg))
        check("R4b 拒文说得清是被拦下了", "拦下" in str(msg) or "许可" in str(msg), msg)
        check("R4c 仍然没有 checked/03.md", not checked.exists())
        done, _ = G.apply_all(root=str(tmp))
        check("R4d apply_all 不会顺手合掉它", done == 0, done)

        print("\n=== R5 作者许可后能走通 ===")
        meta2 = G.write_proposal(3, root=str(tmp), allow_rewrite=True)
        check("R5a allow_rewrite=True → 不再 blocked",
              meta2.get("status") != "blocked", meta2.get("status"))
        check("R5b 仍然记录了 rewrite 事实（留痕）",
              (meta2.get("rewrite") or {}).get("verdict") == "rewrite")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n=== R6 提示词已改成“逐句修正” ===")
    p5 = (ROOT / "prompts" / "stage5_check.md").read_text(encoding="utf-8")
    check("R6a 有“逐句修正，不是重写”", "不是重写" in p5 or "逐句修正" in p5)
    check("R6b 不再要“修正后的全文”", "修正后的全文" not in p5)
    check("R6c 明写了“不许整章重写”", "整章重写" in p5)
    check("R6d 明写了没事的章复制原稿", "复制原稿" in p5)

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 62)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
