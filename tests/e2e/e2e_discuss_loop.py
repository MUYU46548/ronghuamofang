# -*- coding: utf-8 -*-
"""写作讨论闭环真机验收：开题 → 定稿 → 并进规格书 → 写进设定集。

**这是本轮新接的路**（2026-12-02）—— 此前讨论只能聊，聊完就断了。

## 为什么要自己起后端（不用 run_all 提供的那个）

这条链上的三个动作**都是 GUI-only**（`/discuss/decide`、`/briefing/merge-discuss`、
`/briefing/apply` 都走 `is_trusted_gui` 双因子）。run_all 起的真后端没注入
`NF_GUI_TOKEN`，所以定稿会被**正确地**拒成 403 —— 那验的是闸门，不是功能。

要验功能必须复刻双因子（与 `e2e_factory_reset.py` 同一手法）：
  后端 `NF_GUI_TOKEN=<tok>` + 前端 `window.mofangAPI.getGuiToken()` 桩。

## 判据（模拟真用户动作，不走内部接口抄近路）

  C1 开题 → 列表出现
  C2 点“定稿”→ 表单出现（不是点了没反应）
  C3 填约束 → 提交 → 状态变“已定稿”
  C4 定稿后出现“并进规格书”，点了不报错
  C5 抽屉里能看到规格书 + 定稿内容真的在里面
  C6 “写进设定集”→ setting.json 真的落盘（闭环到底）
  C7 全程无 pageerror
  C8 服务端复核讨论状态文件（不靠界面自述）

    python tests/e2e/e2e_discuss_loop.py
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("NF_E2E_OUT", ROOT / "Temp" / "gui_verify" / "discuss_loop"))
OUT.mkdir(parents=True, exist_ok=True)
SITE = (os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091").rstrip("/")

OK, BAD, FAILS = 0, 0, []


def check(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_scratch():
    """最小工作区：项目配置 + 空设定集/规格书目录。规格书由流程自己造。"""
    d = Path(tempfile.mkdtemp(prefix="nf_dloop_"))
    (d / "config").mkdir(parents=True)
    (d / "data" / "setting").mkdir(parents=True)
    (d / "data" / "spec").mkdir(parents=True)
    (d / "materials" / "raw").mkdir(parents=True)
    # ⚠️ 必须用 `book:` 嵌套 —— App.vue 的 checkInitWizard 读
    # `cfg.data.config.book.{name,chapters}`；写成顶层 name/chapters 会被判定
    # “还没初始化”，于是**弹项目初始化向导**（.drawer-mask + dialog），
    # 而遮罩会把 .topbar 设成 pointer-events:none → 导航点不动、整条链跑不了。
    # 2026-12-02 实测踩到：报错是 "div#app intercepts pointer events"，
    # 看着像导航坏了，其实是夹具缺字段。
    (d / "config" / "project.yaml").write_text(
        "book:\n"
        '  name: "e2e 闭环验收书"\n'
        '  genre: "历史"\n'
        "  chapters: 3\n"
        '  language: "zh-CN"\n', encoding="utf-8")
    return d


def main():
    scratch = build_scratch()
    port = free_port()
    token = "e2e-discuss-loop-token"
    env = dict(os.environ, NF_GUI_TOKEN=token, NF_LICENSE_ACK="1",
               PYTHONIOENCODING="utf-8")
    srv = subprocess.Popen(
        [str(ROOT / ".venv" / "Scripts" / "python.exe"),
         str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(port), "--root", str(scratch)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    api = "http://127.0.0.1:%d" % port
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(api + "/health", timeout=2).read()
                break
            except Exception:                                   # noqa: BLE001
                time.sleep(0.5)
        else:
            print("[SKIP] 后端起不来")
            return 2
        print("  后端就绪 %s（root=%s）" % (api, scratch))

        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--disable-gpu"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 940})
            # 双因子复刻：API 指向本轮后端 + 提供 GUI 令牌
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = new Proxy({ getGuiToken: async () => %s },"
                " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
                % json.dumps(token))
            page = ctx.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))

            topic = "闭环验收-写什么"

            print("\n[C1] 进“写作讨论”，开题")
            page.goto(SITE, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            btn = page.locator(".tabs button", has_text="写作讨论")
            check("C1 导航里有“写作讨论”", btn.count() >= 1, btn.count())
            if not btn.count():
                browser.close()
                return _summary()
            # ⚠️ 用 force=True：新工作区会叠一层上手卡/引导层，普通 click 会被
            # `<div id="app">` 判成 "intercepts pointer events" 而 30 秒超时
            # （2026-12-02 实测）。导航页签本身是真的可点的（`ux` 套件同款页签能点），
            # 这里只是绕开"层叠判定"这种工具层噪音。
            btn.first.click()
            page.wait_for_timeout(1800)

            page.locator(".db-new input").fill(topic)
            page.locator(".db-new button").first.click()
            page.wait_for_timeout(1800)
            check("C1 开题后列表里有这条",
                  topic in (page.locator(".db-list").inner_text() or ""),
                  (page.locator(".db-list").inner_text() or "")[:120])
            sub = page.locator(".db-sub").inner_text() if page.locator(".db-sub").count() else ""
            check("C1b 写前副标题明说引不了原文",
                  "引不了原文" in sub and "开写之前没有正文，所以不许引原文" not in sub, sub[:160])

            print("\n[C2] 点“定稿”应出现表单")
            dec = page.locator("button", has_text="定稿")
            check("C2 有“定稿”按钮", dec.count() >= 1, dec.count())
            if not dec.count():
                browser.close()
                return _summary()
            dec.first.click()
            page.wait_for_timeout(700)
            has_form = page.locator(".db-decide").count() >= 1
            check("C2 定稿表单出现了（点了有反应）", has_form,
                  f".db-decide={page.locator('.db-decide').count()}")
            check("C2 定稿表单有裁判源（第 6 维）",
                  has_form and "裁判源" in page.locator(".db-decide").inner_text(),
                  page.locator(".db-decide").inner_text()[:200] if has_form else "")
            page.screenshot(path=str(OUT / "1_decide_form.png"))
            if not has_form:
                browser.close()
                return _summary()

            print("\n[C3] 填约束并定稿")
            rows = page.locator(".db-decide-row")
            n_rows = rows.count()
            check("C3 表单五栏齐（含裁判源）", n_rows >= 5, n_rows)
            if n_rows >= 5:
                rows.nth(0).locator("input").fill("一个人回到故乡却发现家没了")
                rows.nth(1).locator("textarea").fill(
                    "每章推进一件具体的事\n主角每次选择都要付代价")
                rows.nth(2).locator("textarea").fill("不写超自然设定")
                rows.nth(3).locator("textarea").fill("短句为主")
                rows.nth(4).locator("textarea").fill("已发表正文优先于设定与旧稿")
            submit = page.locator(".db-decide-foot button").first
            check("C3 有提交按钮", submit.count() == 1, submit.count())
            if submit.count():
                submit.click()
                page.wait_for_timeout(2200)
            li2 = page.locator(".db-list li", has_text=topic)
            txt = li2.inner_text() if li2.count() else ""
            check("C3 定稿成功（列表显示已定稿）", "已定稿" in txt, txt[:120])
            check("C3 定稿表单已收起（提交成功会关掉）",
                  page.locator(".db-decide").count() == 0,
                  page.locator(".db-decide").count())
            page.screenshot(path=str(OUT / "2_decided.png"))

            print("\n[C4] 定稿后出现“并进规格书”")
            merge = page.locator("button", has_text="并进规格书")
            check("C4 出现“并进规格书”", merge.count() >= 1, merge.count())
            if merge.count():
                merge.first.click()
                page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT / "3_merged.png"))

            print("\n[C5] 规格书里真的有定稿内容")
            # 2026-12-03：结论区从覆盖式抽屉改成右栏卡片，容器类名同步改为
            # `.db-spec-body` / `.db-spec-foot`（判据不变：展开着、内容非空）。
            body = page.locator(".db-spec-body")
            check("C5 结论卡是开着的（定稿时已展开）", body.count() >= 1, body.count())
            spec_txt = body.inner_text() if body.count() else ""
            check("C5 规格书已生成（不是空态）",
                  "还没有规格书" not in spec_txt and len(spec_txt.strip()) > 20,
                  spec_txt[:160])
            check("C5 定稿的约束真的进了规格书",
                  "主角每次选择都要付代价" in spec_txt
                  or "每章推进一件具体的事" in spec_txt,
                  spec_txt[:300])
            page.screenshot(path=str(OUT / "4_spec_in_drawer.png"))

            print("\n[C6] “写进设定集”→ setting.json 落盘")
            apply_btn = page.locator(".db-spec-foot button", has_text="写进设定集")
            check("C6 有“写进设定集”", apply_btn.count() >= 1, apply_btn.count())
            if apply_btn.count():
                apply_btn.first.click()
                page.wait_for_timeout(2800)
            setting = scratch / "data" / "setting" / "setting.json"
            check("C6 setting.json 真的生成了（闭环到底）", setting.is_file(),
                  str(setting))
            page.screenshot(path=str(OUT / "5_apply.png"))

            print("\n[C6b] 全书成稿后副标题切到成稿期")
            raw_dir = scratch / "data" / "chapters" / "raw"
            raw_dir.mkdir(parents=True, exist_ok=True)
            for n in (1, 2, 3):
                (raw_dir / ("%02d.md" % n)).write_text("正文（成稿期二态夹具）", encoding="utf-8")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2200)
            tab2 = page.locator(".tabs button", has_text="写作讨论")
            if tab2.count():
                tab2.first.click()
                page.wait_for_timeout(2000)
            sub2 = page.locator(".db-sub").inner_text() if page.locator(".db-sub").count() else ""
            check("C6b 成稿期副标题说可以跨章引原文",
                  "可以跨章引原文" in sub2, sub2[:160])

            print("\n[C7] 全程无前端异常")
            check("C7 没有 pageerror", not errs, errs[:3])

            browser.close()

        # 服务端复核：定稿状态真的写进文件了
        print("\n[C8] 服务端复核（不靠界面自述）")
        d = scratch / "data" / "discuss" / "book"
        found = list(d.glob("*.json")) if d.is_dir() else []
        check("C8 讨论状态文件存在", bool(found), [p.name for p in found])
        if found:
            st = json.loads(found[0].read_text(encoding="utf-8"))
            check("C8 状态是 decided", st.get("status") == "decided", st.get("status"))
            cons = st.get("constraints") or {}
            check("C8 constraints.must 有两条",
                  len(cons.get("must") or []) == 2, cons.get("must"))
            check("C8 constraints.authority 有一条",
                  len(cons.get("authority") or []) == 1, cons.get("authority"))

        return _summary()
    finally:
        try:
            srv.terminate()
            srv.wait(timeout=8)
        except Exception:                                       # noqa: BLE001
            try:
                srv.kill()
            except Exception:                                   # noqa: BLE001
                pass
        shutil.rmtree(scratch, ignore_errors=True)


def _summary():
    print("\n" + "=" * 68)
    print(f"合计: {OK} 通过 / {BAD} 失败")
    if FAILS:
        print("未通过：" + "、".join(FAILS))
    print(f"截图目录: {OUT}")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError as e:
        print(f"[SKIP] 缺依赖（不算失败）：{e}")
        raise SystemExit(2)
