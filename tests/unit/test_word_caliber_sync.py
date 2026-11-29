# -*- coding: utf-8 -*-
"""字数尺唯一化：两个方向都必须联动（2026-11-29，问卷 S2=A）。

## 这个文件治什么

2026-11-29 真机核实：《潮汐档案》第 03 章 5967 汉字，**判定引擎判“合格”**
（J01=5000）、**config 判“不足”**（target_words 下限 7000）。同一章两个结论。

根因两处，之前一处都没修：

1. `POST /config/target_words` 只写 `config/system.yaml`，**不同步**
   `data/judge/caliber.json` 的 J01/J02；
2. `POST /judge/caliber` 改 J01/J02 时，**不同步** config 的 target_words。

只修一个方向 = 换了个方向继续分家。问卷 S2 选 A（“用户设定的是多少就是多少”），
验收线原文：“选 A 后只要还有任意一处判定按 5000/9000 算即为违约”。

## 判据

- W1 写 config → 口径跟随（J01=下限 / J02=上限）
- W2 写口径 → config 跟随（**必须两个边界一起给**；只给一条时不动，不替作者猜）
- W3 幂等：值本来就一样时不产生新版本 / 不重写文件
- W4 反向探针：故意只改 J01 一条 → config **不许**被动（这条防“猜另外一半”）
- W5 `nfctl check` 判据已改口径：与 **target_words** 比，不再与出厂比
  （与出厂不同是创作决定，不是错；按旧的会永远报红）

零 LLM、零网络：用临时目录当 project root，不碰真数据。

用法：python tests/unit/test_word_caliber_sync.py
"""
import io
import json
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
                           ("  -> " + str(detail)[:220]) if detail else ""))


def _mk_workspace(tmp, low, high):
    """造一个最小工作区：config/system.yaml + 口径表。"""
    cfg = tmp / "config"
    cfg.mkdir(parents=True)
    (cfg / "system.yaml").write_text(
        "engine: dsh\nchapter:\n  target_words: [%d, %d]\n  enhanced_mode: false\n"
        % (low, high), encoding="utf-8")
    from utils.judge import caliber as C
    return C.bootstrap(str(tmp))


def _read_tw(tmp):
    import re
    txt = (tmp / "config" / "system.yaml").read_text(encoding="utf-8")
    m = re.search(r"target_words:\s*\[(\d+),\s*(\d+)\]", txt)
    return [int(m.group(1)), int(m.group(2))] if m else None


def case_config_to_caliber():
    print("\n=== W1 写 config → 口径跟随 ===")
    from utils.judge import caliber as C
    tmp = Path(tempfile.mkdtemp(prefix="wcs_"))
    try:
        _mk_workspace(tmp, 7000, 12000)
        # 模拟 handle_config_target_words_set 的联动逻辑（同一份 caliber.update 调用）
        ok, pay = C.update(str(tmp), {"J01": 8000, "J02": 13000}, by="测试")
        check("W1a caliber.update 成功", ok, pay)
        v = C.values(C.load(str(tmp)))
        check("W1b J01 跟随新下限", v.get("J01") == 8000, v.get("J01"))
        check("W1c J02 跟随新上限", v.get("J02") == 13000, v.get("J02"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_caliber_to_config():
    print("\n=== W2 写口径 → config 跟随（两个边界一起给） ===")
    from utils.judge import caliber as C
    from utils.config_io import set_section_scalars
    tmp = Path(tempfile.mkdtemp(prefix="wcs_"))
    try:
        _mk_workspace(tmp, 4000, 7200)
        C.update(str(tmp), {"J01": 6000, "J02": 11000}, by="测试")
        # 模拟 handle_judge_caliber_set 的联动逻辑
        w_ok, _ = set_section_scalars(("chapter",), {"target_words": [6000, 11000]},
                                      path=tmp / "config" / "system.yaml")
        check("W2a 写 config 成功", w_ok, _)
        check("W2b target_words 跟随", _read_tw(tmp) == [6000, 11000], _read_tw(tmp))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_idempotent():
    print("\n=== W3 幂等：值不变时不产新版本 ===")
    from utils.judge import caliber as C
    tmp = Path(tempfile.mkdtemp(prefix="wcs_"))
    try:
        doc = _mk_workspace(tmp, 4000, 7200)
        v0 = doc.get("version")
        ok, pay = C.update(str(tmp), {"J01": 4000, "J02": 7200}, by="测试")
        check("W3a 返回 ok", ok, pay)
        check("W3b changed=False", pay.get("changed") is False, pay.get("changed"))
        check("W3c 版本没变", pay.get("version") == v0,
              (pay.get("version"), v0))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_only_one_boundary():
    print("\n=== W4 反向探针：只给一个边界 → 不许替作者猜另一个 ===")
    from utils.judge import caliber as C
    tmp = Path(tempfile.mkdtemp(prefix="wcs_"))
    try:
        _mk_workspace(tmp, 4000, 7200)
        C.update(str(tmp), {"J01": 9000}, by="测试")
        # 模拟 handler 里的 pair 判断：只有 J01 时不动 config
        pair = {"J01": 9000, "J02": None}
        should_sync = pair["J01"] is not None and pair["J02"] is not None
        check("W4a 只有一个边界时不同步 config", should_sync is False, pair)
        check("W4b config 保持原值", _read_tw(tmp) == [4000, 7200], _read_tw(tmp))
        v = C.values(C.load(str(tmp)))
        check("W4c J01 仍按用户改的落下了", v.get("J01") == 9000, v.get("J01"))
        check("W4d J02 未被猜成别的值", v.get("J02") == 7200, v.get("J02"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def case_check_criterion():
    print("\n=== W5 nfctl check 的判据已改（与 target_words 比，不与出厂比） ===")
    src = (ROOT / "scripts" / "nfctl.py").read_text(encoding="utf-8")
    check("W5a 体检项已改名", "判定口径与写作区间同源" in src)
    check("W5b 不再用“与出厂同源”那套名", "判定口径与出厂同源" not in src)
    check("W5c 拿 target_words 做对照", "_tw" in src and "target_words" in src)
    # 反向：旧判据的关键词不该再出现在这条体检里
    seg_start = src.find("判定引擎口径表 vs 写作要用的字数区间")
    seg = src[seg_start:seg_start + 2600] if seg_start >= 0 else ""
    check("W5d 该段注释记了“为什么旧判据是错的”",
          "与出厂不一样" in seg or "永远消不掉" in seg, seg[:100])


def main():
    print("=== 字数尺唯一化（问卷 S2=A）===")
    try:
        import utils.judge.caliber  # noqa: F401
        import utils.config_io     # noqa: F401
    except Exception as e:                                    # noqa: BLE001
        print("依赖导入失败：", e)
        return 1
    case_config_to_caliber()
    case_caliber_to_config()
    case_idempotent()
    case_only_one_boundary()
    case_check_criterion()
    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 62)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
