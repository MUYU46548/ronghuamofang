# -*- coding: utf-8 -*-
"""DSH（DeepSeek Harness）引擎客户端 —— 换内核用的第三个引擎（2026-11-17）。

## 用哪套配置：默认 `desktop`（2026-11-20 作者定案）

作者原话："headless 不需要用，不存在都行。绒花墨坊现在只调用 DSH。"

所以墨坊借的是 **DSH 桌面端那套配置**（第三方渠道 + 已登录凭据 + 已配模型），
只是用它的 CLI 跑任务，**不碰 headless**。headless 那套账号是另一份
（默认 deepseek-official），2026-11-20 曾因为它产生 ¥0.13 的官方扣费 —— 见
`headless_patch_guard()` 的说明。`dsh.profile` 可改回 "headless"，但默认不。

## 为什么单开文件（不塞进 llm_client.py）

`llm_client.py` 已经 1,900 多行（直连 + hermes 两个引擎）。第三个引擎的差异集中在
**协议**（`dsh --profile <p> --json` 的 NDJSON 事件流）与**进程语义**
（启动器 → cmd.exe → Electron-as-node 三层进程树），与两个老引擎几乎不共享代码。
同目录单开文件，谁改谁读，不把主文件再堆厚一层。

## 契约（与 HermesClient 同构，调用点零改动）

    run_task(task_file, workdir=None, model=None, session_id=None) -> dict
    run_task_stream(task_file, on_piece, stop_flag, ...)          -> dict
    _post_chat(messages, temperature=None, max_tokens=None)       -> (text, usage, model, finish)
    _post_chat_stream(messages, ..., on_chunk=None, stop_flag=None)
    write_task(task_dir, name, content) -> Path
    writes_files = True     # 正文由子进程自己的文件工具落盘（与 hermes 同语义）

## 协议要点（真源：`dsh headless --help` 与 DSH 自带的 dsh-headless 说明）

- 命令：`dsh --profile headless --json -` —— 任务从 **stdin** 读（不经 shell 解释，
  引号/换行/中文标点原样保留，也不受 Windows 命令行长度上限约束）。
- stdout = 按行 JSON 事件；stderr = `dsh:` 诊断；**退出码是权威判据**
  （0 = 最终 turn/end 完成；其他 = 中止/出错/没有轮次）。
- 事件词汇：`session`（首，带 sessionId/cwd）、`status`（turn/step 边界，`step_end`
  带 usage）、`text` / `thinking`（提交后的正文/思考块）、`tool_call` / `tool_result`、
  `final`（尾，带无损答案 + `reason.kind`）、`error`（轮次外失败，此时**没有** final）。
- `final.reason.kind`：`completed` / `aborted` / `blocked` / `error` / `max-tokens`
  以及崩溃类扩展值。**`max-tokens` 必须映射成 `finish_reason="length"`** —— 与直连引擎
  同语义（输出被截断 = 正文不完整 = 不许当成品落盘）。
- 凭据：headless profile 默认**禁用** DSH GUI 的登录态存储，按“启动环境 → 工作目录
  `.env` → `$DSH_HOME/.env`”找 provider key。`make_client()` 会先把项目 `.env` 灌进
  `os.environ`，`Popen` 继承环境 → 作者填在本文件里的 Key 就到得了子进程手上。
- ⛔ **禁止**为了“让 headless 用 GUI 登录态”去改
  `$DSH_HOME/profiles/headless/cordis.patch.yml`（把 credentials / authorization /
  deepseek-account 打开）。2026-11-20 我这么干过：headless 随即挂到官方账户，
  之后每次 `--dump-config` 都加载那三个插件去打官方鉴权接口，27 次调用记了 ¥0.13。
  那个文件必须保持 `[]` —— 它空着，headless 才是“只吃你明确给的 Key”。
- 模型：headless **没有** `--model` 旋钮，模型由 profile 决定；`model` 参数照旧收下但
  不拼进命令（与 hermes 的“用 agent 内部模型”同口径），结果里的 `model` 如实标
  `dsh-default`，不冒充具体模型名。

## 三条硬判据（会变红的那几条）

1. **dsh 不存在 → 明确失败**（exit 127 + 可行动报错），绝不静默、绝不假 exit 0。
2. 超时 → `exit_code=124` 结构化失败（不抛 TimeoutExpired 穿透 run_stage 打崩整轮）。
3. 杀掉时不留孤儿进程（Windows 上 dsh.cmd 孵 cmd.exe 再孵 Electron，必须整树杀）。

## 已知边界（如实声明，不假装没有）

- headless **每次调用只跑一个任务**，没有交互式后续；多步工作靠多次调用 + `--session-id`。
- `--json` 事件是被投影过的（单条 32 KiB、字符串 8 KiB 上限，`final` 除外），
  所以“事件流里没有某段工具输出”不等于没发生；判成败只看退出码 + `reason.kind`。
- `text` 事件是**提交后**的助手文本，不是逐 token 流；它在步骤提交时到达，
  因此流式回放是“一段一段”而非“一个字一个字”（与 hermes 的 text 事件同级）。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from utils.console import ensure_utf8_stdout
from utils.file_io import read_text, write_text
from utils.app_probe import dsh_cli_candidates

ensure_utf8_stdout()

#: 显式指定 dsh 可执行文件的环境变量（优先于安装位置探测）
DSH_BIN_ENV = "NF_DSH_BIN"

#: 2026-12-23（卡 9997f63c）：CLI 落点不写死 —— 候选由 utils.app_probe 按环境根
#: （LOCALAPPDATA / ProgramFiles / ProgramFiles(x86) / APPDATA / 显式 env 覆盖）生成，
#: 再加 PATH。旧常量 _WIN_CLI_REL 删掉；不要再把它加回来。

#: 子会话执行边界（与 hermes 同口径，只换掉“谁的目录不该翻”）
DSH_SCOPE_RULE = (
    chr(10) + chr(10) + "【执行边界】" + chr(10)
    + "· 该读的：任务文件里**列出的**输入路径（包括作者配置的设定库 / 参考书 / 范文目录，"
    "它们可能在工作区之外，照读）+ 当前工作区内的文件。" + chr(10)
    + "· 不该翻的：DeepSeek Harness 自己的安装目录与配置目录（%LOCALAPPDATA%/Programs/"
    "DeepSeek Harness、~/.dsh 下的会话与插件）—— 那不是你的资料。" + chr(10)
    + "· 不要安装依赖、不要联网、不要改 .git。"
)

#: 阶段 1–4 的生成任务（P0-B，2026-11-27）。任务书正文直接内联进 stdin，
#: 并加写作边界 —— 这些任务只需要“读列出的输入 → 一次写出产物”，
#: 不该像代码助手那样逛仓库、读 prompts/scripts、用 shell 数字数自检。
#: 只按任务文件名认：GUI 精修 / 校对 / 审查的任务名前缀不同，行为不变。
WRITING_TASK_PREFIXES = ("stage1_setting", "stage2_global_outline",
                         "stage3_batch", "stage4_ch",
                         # 成品回写（2026-12-27）：模型只填槽 / 只出清单 JSON，不需要
                         # 逛代码库或跑命令。曾经没登记 → 真模型花 25+ 步读 scripts、
                         # 算模板哈希自检（10 分钟才填一条），浪费大量 token。
                         "writeback_list", "writeback_fill")

#: 写作调用禁用清单（保留 tool-fs 读写；agent 路径用）
WRITING_DISABLED_TOOLS = ("tool-pwsh", "tool-bash", "tool-fs-search",
                          "tool-jobs", "tool-skill", "tool-agent-team",
                          "tool-web")

#: 纯文本写作模式（2026-11-27，对齐 ainovel-cli 的 `draft_chapter` / Sudowrite Draft）：
#: 正文由**一次 completion** 产出，墨坊 Python 落盘。这条路一个工具都不给，
#: 连 tool-fs 也禁 —— 模型只剩“回复正文”这一条路，不可能逛目录/改文件/自检。
TEXT_DISABLED_TOOLS = WRITING_DISABLED_TOOLS + ("tool-fs",)

#: 纯文本写作的任务边界（与 WRITING_BOUNDARY 二选一）。
TEXT_WRITING_BOUNDARY = (
    chr(10) + "【纯文本写作任务 · 必须遵守】" + chr(10)
    + "这是写作生成，不是改代码。任务书正文和输入文件都在下面。" + chr(10)
    + "1. 不要调用任何工具，不要写文件，不要运行命令。" + chr(10)
    + "2. 不要把正文写成 ===FILE: ...=== 协议块；直接输出正文。" + chr(10)
    + "3. 任务书里“写入文件”的那一步由墨坊代做；你只负责正文。" + chr(10)
    + "4. 不要输出“已写入 / 完成”之类的汇报；只输出正文。" + chr(10)
)
#: 追加在纯文本任务末尾的一句；和 ONE_SHOT_PREFIX 一起，明确“正文在回复里”。
TEXT_WRITING_NOTE = (chr(10) + chr(10)
                     + "【本次是纯文本模式】把完整正文直接放在回复里；墨坊会落盘。")

#: 写作调用前置边界（P0-B）。校验归墨坊（确定性、零 token），
#: 模型不需要在写完之后自己再数一遍字数、改一遍标点。
WRITING_BOUNDARY = (
    chr(10) + "【写作任务边界 · 必须遵守】" + chr(10)
    + "这是一次写作生成，不是改代码，也不是仓库维护。" + chr(10)
    + "1. 任务书正文就在下面，不要再读任务文件本身。" + chr(10)
    + "2. 只读任务书“输入文件”里明确列出的路径；不要浏览目录，"
      "不要读 prompts/、scripts/、tests/、docs/，不要读别的章节。" + chr(10)
    + "3. 不要运行命令统计字数、检查标点或自检 —— 墨坊会用确定性校验复核，"
      "你自检的那一遍是重复劳动。" + chr(10)
    + "4. 一次 write 直接写出产物；不要 edit 已写好的文件，"
      "不要写临时文件、草稿或备忘录。" + chr(10)
    + "5. 产物写完后立即结束，用一两句话说明写到哪个文件即可。" + chr(10)
)

#: 单轮直答前置说明（与 hermes 的 ONE_SHOT_PREFIX 同语义：答案必须在回复里）
ONE_SHOT_PREFIX = (
    "这是一次**单轮直答**调用：请直接在这条回复里输出最终结果（正文 / JSON）。" + chr(10)
    + "不要调用任何工具，不要写文件，不要解释你的思考过程。" + chr(10)
    + "你用写文件工具写出来的东西不会被读取 —— 那等于没有回答。" + chr(10)
    + "本次需要的材料已经全部在下面，不需要去翻任何本地文件。" + chr(10)
    + "------------------------------------------------------------"
)


def resolve_dsh_bin(explicit=None):
    """定位 dsh 启动器。顺序：显式参数 → NF_DSH_BIN → Windows 安装位置 → PATH。

    找不到时**返回 "dsh"**（而不是抛异常）：真正的失败留给 Popen 的 OSError，
    由 `_finish` 统一收敛成 `exit_code=127` + 可行动报错 —— 这样“没装 DSH”
    与“DSH 起不来”走同一条可见路径，不会有人在这里静默吞掉。

    `nfctl check` 也调本函数（判据单源：谁都用同一套定位规则）。
    """
    cand = str(explicit or os.environ.get(DSH_BIN_ENV) or "").strip().strip('"')
    if cand:
        return cand
    for p in dsh_cli_candidates():
        try:
            if p.exists():
                return str(p)
        except OSError:
            continue
    for name in ("dsh", "dsh.cmd", "dsh.exe", "dsh.bat"):
        found = shutil.which(name)
        if found:
            return found
    return "dsh"


def dsh_available(bin_path=None):
    """dsh 是否可用（供 `nfctl check` 用）。返回 (ok, 说明)。

    说明里必须是**可行动**的一句话：装什么、或把路径写进哪。
    """
    b = resolve_dsh_bin(bin_path)
    p = Path(b)
    if p.is_absolute():
        if p.exists():
            return True, "dsh 可用：" + str(p)
        return False, ("dsh 不在预期位置：" + str(p) + "。装 DeepSeek Harness，"
                       "或在 config/system.yaml 的 dsh.bin 写绝对路径（也认环境变量 NF_DSH_BIN）")
    found = shutil.which(b)
    if found:
        return True, "dsh 可用：" + found
    return False, ("未检测到 dsh：已按环境根（LOCALAPPDATA / ProgramFiles / ProgramFiles(x86) / "
                   "APPDATA）和 PATH 探测，都没找到。要用 engine: dsh 请先装 DeepSeek Harness，"
                   "或在 config/system.yaml 的 dsh.bin 写启动器绝对路径（也认环境变量 NF_DSH_BIN）；"
                   "不用 DSH 就把 engine 设为 self（零 token 只出任务书）。")


# headless 一旦被打开这三条，就会去读 DSH 桌面端的登录态 —— 也就是作者的官方账户。
_PATCH_RISK_IDS = ("authorization", "credentials", "deepseek-account")


def headless_patch_guard(home=None):
    """headless 的补丁层有没有被打开成“吃桌面登录态”。返回 (ok, 说明)。

    为什么要有这条：2026-11-20 我为让 headless 拿到凭据，把这个文件改成了
    `disabled: false` 三条。结果 headless 挂到官方账户，之后每次 `--dump-config`
    都加载那三个插件去打官方鉴权接口，27 次调用记了 ¥0.13 —— 而我一直以为
    “--dump-config 是零成本”。作者在官网后台看到这笔账，是对的。
    正确路径是**把 Key 写进项目 .env**（`make_client` 会灌进子进程环境）。

    判据必须是“会红”的：打开三条就 (False, ...)，空补丁层/全 disabled 才 (True, ...)。
    """
    base = Path(home) if home else Path(os.environ.get("DSH_HOME") or (Path.home() / ".dsh"))
    p = base / "profiles" / "headless" / "cordis.patch.yml"
    if not p.exists():
        return True, "headless 补丁层不存在（等同于空）= 只吃明确给的 Key"
    try:
        raw = p.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return True, "补丁层读不到（%s），按未改动处理" % type(e).__name__
    risky = []
    try:
        import yaml
        data = yaml.safe_load(raw)
        for ent in (data or []) if isinstance(data, list) else []:
            if not isinstance(ent, dict):
                continue
            if str(ent.get("id") or "") in _PATCH_RISK_IDS and not ent.get("disabled"):
                risky.append(str(ent.get("id")))
    except Exception:                                   # noqa: BLE001
        # `!!js` 之类解析不了：退化成文本判定，宁可多报也不漏报
        for rid in _PATCH_RISK_IDS:
            if ("id: " + rid) in raw and "disabled: false" in raw:
                risky.append(rid)
    if risky:
        return False, ("headless 补丁层打开了 %s —— 这会让墨坊的调用走你 DSH 桌面端的"
                       "登录态（官方账户）。改回 [] 或 disabled: true；Key 请填项目 .env"
                       "（文件：%s）" % ("、".join(sorted(set(risky))), str(p)))
    return True, "headless 补丁层干净（%s）" % str(p)


class DshClient:
    """DSH 执行层（与 HermesClient 同契约）。

    `profile` 决定用 DSH 的哪套配置：

    - `headless`（**默认**）：无人值守档。provider 与默认模型已从桌面端搬过来
      （commandcode / 基元律动 / opencode-go），key 从 `~/.dsh/.env` 读；
      **不打开** authorization / deepseek-account（那两条会接官方账户并按量计费）。
    - `desktop`：**命令行调不通**（DSH 拒绝：managed exclusively by the Electron
      application），填它等于跑不起来。留着这个名字只是为了让老配置能被识别并报警。
    """

    #: 无人值守默认：没有实时审批通道，需要审批的调用一律拒绝（DSH 文档明确）
    DEFAULT_APPROVAL_POLICY = "never"

    #: 正文由子进程自己用文件工具落盘（stage4 据此按产物字数判进度）
    writes_files = True

    #: DSH 命令行**没有 max_tokens 旋钮**（headless/desktop 都没有）。
    #: stage4 的“目标字数装不下输出上限”容量闸门据此跳过 —— 那个闸门比的是
    #: “我们能设的上限”，而这里根本设不了，比出来的失败是假的（2026-11-24）。
    max_tokens_knob = False

    #: 默认档 = `headless`（2026-11-24 改）。
    #: 原默认是 `desktop`，但那是**跑不起来的**：DSH 明确拒绝
    #: `profile "desktop" is managed exclusively by the Electron application`，
    #: 命令行连 `--dump-config` 都被拒 —— 墨坊走的正是命令行。
    #: 现在 headless 的 provider 与默认模型已从桌面端搬过来（见
    #: `~/.dsh/profiles/headless/cordis.patch.yml`），key 在 `~/.dsh/.env`。
    DEFAULT_PROFILE = "headless"

    #: 与 OpenAICompatClient / HermesClient 同名的自报字段。
    #: **不是装饰**（2026-11-24 修）：`enhanced_chapter.py` / `discuss_ai.py` 用
    #: `getattr(client, "provider", ...)` 记账，缺这个属性会让 dsh 记成 "unknown"
    #: → `CostTracker.estimate_cost_yuan` 的 `provider in ("hermes","dsh")` 归零分支
    #: 不命中 → 明明走订阅（不花钱）却在 log 里记出一条非零金额。
    provider = "dsh"
    display_name = "DSH"

    #: 传输层断连的特征串（小写比对）。
    #: 2026-11-24 真机实测：长任务跑到中途，DSH 侧打 `dsh: TRANSPORT: Connection error.`
    #: 后退出非零，而**段群已经落盘** —— 这时重发同一份任务书就是接着跑，
    #: DSH 自己的报错也是这个意思（"重启后从断点续跑"）。
    #: **只认这一类**：模型报错 / 权限拒绝 / 输出截断都不重试 —— 重试只会再错一次，
    #: 还把订阅额度白烧一遍。
    TRANSPORT_HINTS = ("transport: connection error", "econnreset",
                       "socket hang up", "other side closed", "connection reset by peer")

    #: 默认的命令形状。**换内核只改这一处默认值或配置里的 `dsh.args`**（2026-11-25，方案 B）。
    #: 为什么要有这一层：作者定案“哪怕 DSH 官方不更新，也是把 DSH 搬过来当内核”，
    #: 换内核是预期事件。写死 `--profile headless --json -` 会让每次换壳都得改代码。
    #: 纪律：这一层**不在界面上露出**（只认 system.yaml 的 `dsh.args`），否则就退化成
    #: “第二种配置方式”，等于把当初 hermes / self 那两个坑重新挖一遍。
    DEFAULT_BASE_ARGS = ("--profile", "{profile}", "--json")

    def __init__(self, dsh_bin=None, timeout=1800, model=None, permission_mode=None,
                 approval_policy=None, session_continuation=False,
                 request_max_tokens=None, add_dirs=None, profile=None,
                 transport_retries=2, transport_backoff_sec=5, base_args=None,
                 writing_boundary=True, text_writing=False,
                 follow_dsh_default_model=False):
        self.dsh_bin = resolve_dsh_bin(dsh_bin)
        # 允许配置覆盖：`{profile}` 会被替换成实际 profile 名。
        args = [str(a) for a in (base_args or self.DEFAULT_BASE_ARGS)]
        self.base_args = args if args else list(self.DEFAULT_BASE_ARGS)
        self.timeout = int(timeout or 1800)
        self.profile = str(profile or "").strip() or self.DEFAULT_PROFILE
        # 写作任务边界（P0-B，2026-11-27）：阶段 1–4 的生成任务书正文直接内联，
        # 并禁用 shell / 搜索 / 子代理工具（保留文件读写）。关掉即回到旧行为。
        self.writing_boundary = bool(writing_boundary)
        self._writing_patch_path = None
        # 纯文本写作（2026-11-27）：stage4 正文走一次 completion，Python 落盘；
        # 这是对齐 ainovel-cli / Sudowrite 的结构。默认 False = 旧 agent 路径，
        # make_client 按 config 的 dsh.text_writing 显式打开。
        self.text_writing = bool(text_writing)
        self._text_patch_path = None
        # 模型：DSH 命令行没有 --model，只能看 profile；但 headless 是独立 profile，
        # 11-25 抄进它的 provider/默认模型会随桌面改模型而失效（2026-12-31 opencode-go 401）。
        # follow_dsh_default_model=True 时只读不写：每次调用从 DSH 桌面 profile 的
        # agent-default-model + 所选 provider 定义生成 --patch 覆盖层交给 headless
        # （utils/dsh_model_overlay.py）；不改 DSH profile，不写死 provider。
        self.model = model
        self.follow_dsh_default_model = bool(follow_dsh_default_model)
        self._model_overlay_path = None
        # None → 不传 --permission-mode，用 profile 自带的 sandbox 模式
        # （headless patch 的默认是 workspace-write，工作区 = 进程 cwd）
        self.permission_mode = str(permission_mode or "").strip() or None
        self.approval_policy = self.DEFAULT_APPROVAL_POLICY if approval_policy is None \
            else (str(approval_policy).strip() or "")
        # 会话续接默认关（与 hermes 同：这是行为变更，要有实测收益才开）
        self.session_continuation = bool(session_continuation)
        # headless 同样没有 max_tokens 旋钮 → 只做事后比对+告警（见 note_request_tokens）
        try:
            self.request_max_tokens = int(request_max_tokens or 0) or None
        except (TypeError, ValueError):
            self.request_max_tokens = None
        self.add_dirs = [str(d) for d in (add_dirs or []) if str(d).strip()]
        # 传输断连重试（2026-11-24）：只对 TRANSPORT_HINTS 命中**且退出非零**的那次重发，
        # 间隔 5s / 10s 线性递增；0 = 关掉，回到"一次失败就交上去"的旧行为。
        try:
            self.transport_retries = max(0, int(transport_retries or 0))
        except (TypeError, ValueError):
            self.transport_retries = 0
        try:
            self.transport_backoff = max(0.0, float(transport_backoff_sec or 0))
        except (TypeError, ValueError):
            self.transport_backoff = 0.0
        self._sleep = time.sleep        # 测试替换成空操作，免得真等 5 秒

    # ------------------------------------------------------------ 传输断连重试

    def _is_transport_error(self, res):
        """这次失败是不是传输层断连（可重发）—— 其余一律不重试。"""
        if not isinstance(res, dict) or res.get("stopped"):
            return False
        if not res.get("exit_code"):
            return False
        blob = (str(res.get("stderr_tail") or "") + " " + str(res.get("error") or "")).lower()
        return any(h in blob for h in self.TRANSPORT_HINTS)

    def _retry_transport(self, once):
        """`once(attempt_index)` 跑一次；命中传输断连就重发，最多 transport_retries 次。

        重试**不丢账**：失败那次消耗的 token 也真花了（订阅照记），所以逐次累加到
        最终结果上，否则 `budget.token_limit` 会少算掉重试那一截。
        """
        res = once(0)
        used = 0
        while used < self.transport_retries and self._is_transport_error(res):
            used += 1
            wait = self.transport_backoff * used
            print("[dsh_client] WARN 传输断连（exit=%s）：%s → 第 %d/%d 次重发（等 %.0fs）"
                  % (res.get("exit_code"),
                     str(res.get("stderr_tail") or res.get("error") or "")[:120],
                     used, self.transport_retries, wait))
            if wait:
                self._sleep(wait)
            nxt = once(used)
            for k in ("tokens", "tokens_out", "cache_read", "requests"):
                nxt[k] = int(nxt.get(k) or 0) + int(res.get(k) or 0)
            nxt["transport_retries"] = used
            res = nxt
        return res

    # ------------------------------------------------------------ 自检/告警

    def note_request_tokens(self, tokens_out):
        """单次子会话输出与配置上限比对：超了**大声告警**（不阻断、不丢产物）。

        与 HermesClient 同一理由：headless 无 max_tokens 旋钮，拦不住“这一次写太多”，
        但使用者必须看得见；要不要停机由 CostTracker（唯一判据）决定。
        """
        if not self.request_max_tokens:
            return False
        try:
            n = int(tokens_out or 0)
        except (TypeError, ValueError):
            n = 0
        if n <= self.request_max_tokens:
            return False
        print("[dsh_client] WARN 单次子会话输出 %d token > 单请求上限 %d"
              "（config/system.yaml 的 budget.token_limit.per_request_max_tokens）。"
              "DSH 无 max_tokens 旋钮 → 本次**只记录不阻断**；"
              "止烧看 budget.token_limit.chapter_max_tokens（单章）/ max_total_tokens（累计）"
              % (n, self.request_max_tokens))
        return True

    # ------------------------------------------------------------ 命令构造

    def _build_cmd(self, session_id=None, patch=None, extra_patches=None):
        """`<dsh> <base_args> [选项] -`（任务走 stdin）。

        `base_args` 默认就是 `--profile <profile> --json`，与旧行为逐字一致；
        换内核时（DSH 停更 / 换别的 CLI）通过配置改它，调用方不动。
        `patch` 只在写作边界调用里传（禁 shell/搜索等工具），默认 None = 不拼。
        """
        base = [a.replace("{profile}", self.profile) for a in self.base_args]
        if base and base[-1] == "-":
            base = base[:-1]        # 配置里自带的任务占位符，统一由函数末尾补，别重复
        cmd = [self.dsh_bin]
        if patch:
            # launcher 级选项必须排在 app 参数之前（2026-11-27 实测可组合）。
            cmd += ["--patch", str(patch)]
        for extra in (extra_patches or []):
            if extra:
                # --patch 可重复（CLI --help：repeatable）；模型镜像与写作工具边界分开传，
                # 不把两种职责揉进同一份文件（2026-12-31）。
                cmd += ["--patch", str(extra)]
        cmd += base
        if self.approval_policy:
            cmd += ["--approval-policy", self.approval_policy]
        if self.permission_mode:
            cmd += ["--permission-mode", self.permission_mode]
        for d in self.add_dirs:
            cmd += ["--add-dir", d]
        if session_id and self.session_continuation:
            cmd += ["--session-id", str(session_id)]
        # 任务走 stdin，结尾必须有 "-"，且必须在所有选项之后
        cmd.append("-")
        return cmd

    @staticmethod
    def _task_prompt(task_path, inline=False, text_mode=False):
        """任务书的 stdin 提示：默认给绝对路径 + 执行边界；写作任务把正文内联。

        路径必须绝对化（同 hermes 的 2026-10-17 根因）：子进程 cwd 由调用方决定，
        相对路径任务书在“从别的目录拉起”时会找不到，什么都没写却 exit 0。

        `inline=True`（P0-B，2026-11-27）：阶段 1–4 的生成任务不再让模型先花一步
        去读任务文件，直接把正文放进提示词；读不到文件时退回旧行为（不吞错）。
        `text_mode=True`：纯文本写作，用“不许用工具、正文放回复里”的边界。
        """
        p = Path(task_path).resolve()
        if inline:
            try:
                body = read_text(p)
            except Exception:                       # noqa: BLE001
                body = ""
            if body.strip():
                # P0-B 第二步（2026-11-27）：任务书列出的输入文件也内联。
                # 旧路径是“给路径 → 模型一页页 read”，一次段群光 read 就占几十步；
                # 内联后模型手上有全文，提示词明确“不要再读”，只留一次 write。
                if "## 内联输入" not in body:
                    try:
                        from utils import llm_client as _lc
                        body, missing = _lc.inline_inputs(
                            body, task_path=str(p),
                            note=("（这些文件的内容已经内联在下方；**不要再读取它们**，"
                                  "直接写产物）"))
                        if missing:
                            print("[dsh_client] WARN 输入文件缺失 %d 个（任务书仍带原路径）：%s"
                                  % (len(missing),
                                     "、".join(str(x) for x in missing[:3])))
                    except Exception as e:          # noqa: BLE001
                        # 内联失败不阻断：任务书里还有原路径，模型仍能按边界去读。
                        print("[dsh_client] WARN 输入内联失败（保留任务书原样）："
                              + type(e).__name__ + ": " + str(e)[:160])
                boundary = TEXT_WRITING_BOUNDARY if text_mode else WRITING_BOUNDARY
                if text_mode:
                    # 任务书里的“将正文写入文件: <path>”在纯文本模式下由墨坊代做；
                    # 留着会让模型在回复里写“已写入…”或试图改文件。路径已经由
                    # _task_output_path 提前取走，这里只留一句代做说明。
                    body = re.sub(
                        r"(?m)^将[^\n]*(?:写入|写回)文件[：:][^\n]*\.md[^\n]*$",
                        "（正文由墨坊落盘；你只输出正文，不要写文件。）",
                        body)
                return (boundary
                        + chr(10) + "===== 任务书正文开始 =====" + chr(10)
                        + body.strip() + chr(10)
                        + "===== 任务书正文结束 =====" + chr(10))
        return ("阅读并严格按 " + str(p) + " 中的指示执行全部步骤。"
                "完成后简要汇报：产物路径、校验结果、遇到的问题。"
                + DSH_SCOPE_RULE)

    @staticmethod
    def _is_writing_task(task_path):
        """阶段 1–4 的生成任务（按任务文件名认，不按调用方角色认）。

        为什么按文件名：同一个 `make_client(cfg, "outliner")` 既跑阶段 2/3 的生成，
        也跑 GUI 的大纲精修；按角色一刀切会把精修也锁进写作边界。任务文件名是
        调用点已经给准的事实（`stage4_chNN_gN.md` 等），不需要新增参数。
        """
        try:
            stem = Path(task_path).stem.lower()
        except Exception:                           # noqa: BLE001
            return False
        return any(stem.startswith(p) for p in WRITING_TASK_PREFIXES)

    def _writing_patch(self):
        """生成/复用写作调用的 DSH 覆盖层（禁工具）。失败只告警，不阻断写作。"""
        if self._writing_patch_path and Path(self._writing_patch_path).exists():
            return self._writing_patch_path
        p = Path(tempfile.gettempdir()) / "nf_dsh_writing_patch.yml"
        lines = ["# 绒花墨坊写作调用边界（自动生成，勿手改）",
                 "# 只保留文件读写；shell / 搜索 / 子代理 / 联网在写作里没有用处。"]
        for pid in WRITING_DISABLED_TOOLS:
            lines.append("- id: " + pid)
            lines.append("  disabled: true")
        try:
            write_text(p, chr(10).join(lines) + chr(10))
        except OSError as e:
            print("[dsh_client] WARN 写作边界补丁写不出来（本次不禁工具）："
                  + type(e).__name__ + ": " + str(e))
            return None
        self._writing_patch_path = str(p)
        return self._writing_patch_path

    def _model_overlay(self):
        """DSH 桌面当前默认模型的 --patch 文件（只读生成；不写 DSH profile）。

        2026-12-31：headless profile 里的旧副本会随桌面换模型过期（opencode-go 401）。
        开启 follow_dsh_default_model 时，从桌面 profile 的 agent-default-model
        + 所选 provider 定义生成覆盖层；读不到只告警一次，退回 headless 自己的配置。
        """
        if not self.follow_dsh_default_model:
            return None
        if self._model_overlay_path is not None:
            return self._model_overlay_path or None
        try:
            from utils.dsh_model_overlay import write_model_overlay
            self._model_overlay_path = str(write_model_overlay())
        except Exception as e:                          # noqa: BLE001
            self._model_overlay_path = ""
            print("[dsh_client] WARN 读不到 DSH 桌面当前默认模型（%s）→ "
                  "本次沿用 headless profile 自己的模型配置" % str(e)[:220])
        return self._model_overlay_path or None

    def _text_patch(self):
        """纯文本写作的覆盖层：**连 tool-fs 也禁**，模型只能回复正文。"""
        if self._text_patch_path and Path(self._text_patch_path).exists():
            return self._text_patch_path
        p = Path(tempfile.gettempdir()) / "nf_dsh_text_patch.yml"
        lines = ["# 绒花墨坊纯文本写作（自动生成，勿手改）",
                 "# 一个工具都不给：正文走回复，由墨坊 Python 落盘。"]
        for pid in TEXT_DISABLED_TOOLS:
            lines.append("- id: " + pid)
            lines.append("  disabled: true")
        try:
            write_text(p, chr(10).join(lines) + chr(10))
        except OSError as e:
            print("[dsh_client] WARN 纯文本补丁写不出来（本次不禁工具）："
                  + type(e).__name__ + ": " + str(e))
            return None
        self._text_patch_path = str(p)
        return self._text_patch_path

    @staticmethod
    def _task_output_path(task_path):
        """从任务书里取“写入文件: <path>.md”的输出路径（纯文本模式用）。

        段群任务写“将本群正文写入文件: …”，整章任务写“将正文写入文件: …”；
        两处都是“写入文件 + 路径”的同一形态。取不到就抛错 —— 纯文本模式没有
        输出路径就没有意义，不能猜一个目录写下去。
        """
        p = Path(task_path).resolve()
        body = read_text(p)
        for line in body.splitlines():
            if ("写入" not in line and "写回" not in line) or ".md" not in line:
                continue
            cand = re.split(r"[:：]\s+", line, maxsplit=1)[-1].strip()
            m = re.search(r"(.+?\.md)", cand)
            if not m:
                continue
            out = m.group(1).strip().strip("`\"'")
            q = Path(out)
            if not q.is_absolute():
                root = DshClient._infer_workdir(p)
                if not root:
                    raise ValueError("纯文本写作模式的输出路径是相对的，"
                                     "且无法从任务书反推项目根：" + out)
                q = Path(root) / q
            return q
        raise ValueError("纯文本写作模式找不到输出路径"
                         "（任务书里没有“...写入文件: <path>.md”或“...写回文件: <path>.md”）")

    @staticmethod
    def _clean_product_text(text):
        """把模型回复清成可落盘的正文：剥协议块、代码围栏、首尾空白。"""
        from utils.llm_client import strip_protocol_markers
        t = strip_protocol_markers(text or "")
        t = t.strip()
        if t.startswith("```"):
            lines = t.splitlines()
            lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            t = chr(10).join(lines).strip()
        return (t + chr(10)) if t else ""

    def _text_prompt(self, task_path):
        """纯文本写作的完整提示：单轮直答前缀 + 纯文本边界 + 内联任务书。"""
        return (ONE_SHOT_PREFIX + chr(10) + chr(10)
                + self._task_prompt(task_path, inline=True, text_mode=True)
                + TEXT_WRITING_NOTE)

    def _finish_text(self, res, output_path):
        """把纯文本结果收敛成 run_task 同构 dict，并把正文写到 output_path。"""
        if res.get("stopped") or res.get("exit_code"):
            return res
        text = self._clean_product_text(res.get("stdout_tail") or "")
        if not text.strip():
            out = dict(res)
            out["exit_code"] = 1
            out["error"] = ("纯文本写作返回为空（模型可能把正文写进了文件而不是回复；"
                            "检查 DSH profile 的工具配置）")
            return out
        try:
            write_text(output_path, text)
        except Exception as e:                            # noqa: BLE001
            out = dict(res)
            out["exit_code"] = 1
            out["error"] = ("纯文本写作落盘失败：" + type(e).__name__ + ": "
                            + str(e)[:200])
            return out
        out = dict(res)
        out["output_path"] = str(output_path)
        out["stdout_tail"] = text
        return out

    @staticmethod
    def _infer_workdir(task_path):
        """从任务书路径反推项目根（`<root>/data/state/tasks/x.md` → `<root>`）。

        为什么必须这么做：headless 的 sandbox 工作区 = **进程 cwd**
        （patch 里 `workspaceRoot: process.cwd()`），而调用点大多不传 workdir。
        一旦 nf_api 用 `--root` 指向另一本书、cwd 却是启动目录，子进程的
        工作区就跟项目根不是同一个 —— 写产物会被 sandbox 拒绝（可见失败，
        但排查起来像“DSH 坏了”）。任务书路径是调用点已经给准的事实，
        从它推根不需要额外配置，也骗不了人。
        推不出来（临时目录里的任务书）返回 None = 用进程 cwd。
        """
        try:
            p = Path(task_path).resolve()
        except Exception:                               # noqa: BLE001
            return None
        for parent in p.parents:
            if parent.name.lower() == "data":
                return str(parent.parent)
        return None

    @staticmethod
    def _render_query(messages):
        """把 chat 消息压成一段提示词（system 在前，user 标角色）。"""
        parts = []
        for m in messages or []:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "user").lower()
            content = str(m.get("content") or "")
            if role == "system":
                parts.append(content)
            else:
                parts.append("【" + ("作者" if role == "user" else role) + "】" + content)
        return ONE_SHOT_PREFIX + chr(10) + chr(10) + (chr(10) * 2).join(parts)

    # ------------------------------------------------------------ 事件流解析

    @staticmethod
    def parse_events(raw):
        """NDJSON → dict。解析永不抛（非 JSON 行直接跳过）。

        返回：
          final       : 终止事件 dict 或 None（`error` 事件时没有 final）
          session_id  : 本次运行/续接的 Session 标识
          texts       : 已提交的 text 事件片段（按序）
          usage       : {input, output, cache_read, reported} —— reported=False 表示
                        事件流里没有可靠的 usage（调用方要标 estimated）
          error       : `error` 事件的 message（轮次外失败）
          step_usage  : 每个 step_end 的原始 usage（诊断用）
        """
        out = {"final": None, "session_id": None, "texts": [], "usage": None,
               "error": None, "step_usage": []}
        t_in = t_out = t_cache = 0
        reported = False
        for line in (raw or "").splitlines():
            s = line.strip()
            if not s.startswith("{"):
                continue
            try:
                ev = json.loads(s)
            except Exception:                            # noqa: BLE001
                continue
            if not isinstance(ev, dict):
                continue
            kind = ev.get("type")
            if kind == "session":
                sid = ev.get("sessionId")
                if isinstance(sid, str) and sid.strip():
                    out["session_id"] = sid.strip()
            elif kind == "text":
                piece = ev.get("text")
                if isinstance(piece, str) and piece:
                    out["texts"].append(piece)
            elif kind == "status":
                if ev.get("phase") != "step_end":
                    continue
                u = ev.get("usage")
                if not isinstance(u, dict):
                    continue
                reported = True
                out["step_usage"].append(u)
                t_in += int(u.get("inputTokens") or 0)
                t_out += int(u.get("outputTokens") or 0)
                t_cache += int(u.get("cacheReadTokens") or 0)
            elif kind == "final":
                out["final"] = ev
                sid = ev.get("sessionId")
                if isinstance(sid, str) and sid.strip():
                    out["session_id"] = sid.strip()
            elif kind == "error":
                msg = ev.get("message")
                if isinstance(msg, str) and msg.strip():
                    out["error"] = msg.strip()
        if reported:
            out["usage"] = {"input": t_in, "output": t_out,
                            "cache_read": t_cache, "reported": True}
        return out

    @staticmethod
    def _reason_kind(final):
        reason = (final or {}).get("reason")
        if isinstance(reason, dict):
            return str(reason.get("kind") or "")
        return ""

    # ------------------------------------------------------------ 收尾收敛

    def _finish(self, task_path, rc, raw, stderr="", error=None, stopped=False,
                guard=None):
        """把一次 headless 运行收敛为 run_task 同构 dict（永不抛异常）。

        判成功只认两条：进程退出码 0 **且** `final.reason.kind == "completed"`。
        `max-tokens` 单独映射成 `finish_reason="length"` + exit 2 —— 与直连引擎
        的截断语义对齐（正文不完整不许当成品），这条是 2026-11-17 特意补的：
        DSH 把“撞输出上限”记在 reason 里，不读它就会把半截正文当成功。
        """
        parsed = self.parse_events(raw)
        final = parsed["final"]
        kind = self._reason_kind(final)

        if stopped:
            exit_code = 0                    # 用户主动停 ≠ 失败（与 direct/hermes 同语义）
        elif rc:
            exit_code = int(rc)              # 进程非零必失败（final 可能没来得及写）
        elif kind == "max-tokens":
            exit_code = 2                    # 与直连引擎的“截断不落盘”同码
            error = error or ("输出被模型输出上限截断（final.reason.kind=max-tokens）"
                              "→ 正文不完整，按失败处理")
        elif final is None:
            exit_code = 1                    # 没有 final 却退出 0 = 事件流不完整，fail-closed
            if parsed.get("error"):
                error = error or ("DSH 报告错误：" + parsed["error"])
            else:
                error = error or ("headless 进程退出 0，但事件流里没有 final 事件"
                                  "（DSH 版本不匹配或输出被截）→ 不能当成功")
        elif kind and kind != "completed":
            exit_code = 1
            detail = ""
            if isinstance(final.get("reason"), dict):
                detail = str(final["reason"].get("error") or "")
            error = error or ("这次运行没有完成（final.reason.kind=" + kind + "）"
                              + ("：" + detail[:200] if detail else ""))
        else:
            exit_code = 0

        # stdout_tail：final.text 是无损最终答案；没有 final 就拼已提交的 text 片段；
        # 再退原始尾部（stderr 已单独给出，不混进来）。
        tail = ""
        if isinstance((final or {}).get("text"), str):
            tail = final["text"]
        elif parsed["texts"]:
            tail = "".join(parsed["texts"])
        else:
            tail = (raw or "")[-2000:]
        # 事件流里只有一条 error、没有任何正文时，把 error 原文当 tail：
        # 原始 JSON 行除了噪声什么都不多给（真机实测：空任务被拒时 tail 就是那行 JSON）。
        if final is None and not parsed["texts"] and parsed.get("error"):
            tail = parsed["error"]

        usage = parsed["usage"]
        if usage and usage.get("reported"):
            t_in, t_out, t_cache, estimated = (usage["input"], usage["output"],
                                              usage["cache_read"], False)
        else:
            # 事件流没有 usage（旧版本/异常退出）→ 按任务文件保守估算并标注 estimated，
            # 不冒充真实用量（同 hermes 的兜底口径）。
            from utils.api_client import estimate_tokens as est
            t_in, t_out = est(task_path)
            t_cache, estimated = 0, True

        out = {
            "exit_code": exit_code,
            "stdout_tail": tail,
            "tokens": int(t_in),
            "tokens_out": int(t_out),
            "cache_read": int(t_cache),
            "cost_yuan": 0.0,       # engine: dsh 走订阅执行（金額闸门无效，token 照记）
            "estimated": estimated,
            "provider": "dsh",
            "model": self.model or "dsh-default",
            "requests": 1,
            "stopped": bool(stopped),
            "session_id": parsed["session_id"],
            "finish_reason": ("length" if kind == "max-tokens"
                              else "stopped" if kind == "aborted"
                              else ""),
        }
        if error:
            out["error"] = str(error)
        elif parsed.get("error"):
            out["error"] = parsed["error"]
        if stderr and exit_code != 0:
            out["stderr_tail"] = stderr[-600:]
        if self.note_request_tokens(t_out):
            out["request_tokens_over"] = True
        # 输入量预警结论（2026-11-29）：**只在真的预警时**挂上去。
        # 之前 `_guard` 拿了结果就丢掉（`_guard = self._guard_input(...)` 之后再没人读），
        # 于是注释里承诺的“界面/账本能看到”是假的 —— 现在挂进结果 dict，
        # 调用点愿意读就 `res.get("input_warn")`，不读也不影响任何事情。
        # 不预警时不挂键：正常调用不该多出一个字段让下游以为“有过异常”。
        if guard and guard.get("warn"):
            out["input_warn"] = guard
        return out

    # ------------------------------------------------------------ 进程管理

    @staticmethod
    def _kill_tree(proc):
        """杀整棵进程树。

        Windows 上 `dsh` 是 .cmd → cmd.exe → Electron（ELECTRON_RUN_AS_NODE）三层，
        只 kill 直接子进程会留下孤儿持有 stdout 管道：`communicate()` 等不到 EOF，
        “停止”形同虚设（hermes 2026-10-01 的同款坑）。必须 taskkill /F /T。
        """
        try:
            if proc.poll() is not None:
                return          # 已退出：按 PID 再杀有 PID 复用误杀风险
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                               capture_output=True, timeout=15)
            else:
                proc.kill()
        except Exception:                               # noqa: BLE001
            pass
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:                               # noqa: BLE001
            pass

    def _spawn(self, cmd, workdir=None):
        """起子进程：stdout/stderr 分开读（--json 的 stdout 是纯事件流）。"""
        return subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace",
                                bufsize=1, cwd=workdir)

    @staticmethod
    def _feed_stdin(proc, text):
        """把任务写进 stdin 并关闭（headless 读到 EOF 才开始跑）。"""
        try:
            if proc.stdin is not None:
                proc.stdin.write(text)
                proc.stdin.close()
        except Exception:                               # noqa: BLE001
            pass    # 子进程提前退出（用法错误/凭据缺失）→ 由退出码与 stderr 说话

    # ------------------------------------------------------------ run_task

    def run_task(self, task_file, workdir=None, model=None, session_id=None):
        """执行任务书。`session_id` 非空**且**开了续接时用 `--session-id`。

        续接失败（非零退出）自动降级为全新会话重试一次 —— 续接是优化，
        不该成为新的失败源（与 hermes 同处置），结果带 `resumed_fallback`。
        """
        res = self._retry_transport(
            lambda _i: self._run_once(task_file, workdir, model, session_id))
        if (session_id and self.session_continuation
                and not res.get("stopped") and res.get("exit_code")):
            why = str(res.get("error") or res.get("stderr_tail") or "")[:140]
            print("[dsh_client] WARN 续接会话失败（exit=%s）：%s → 降级为全新会话重试"
                  % (res.get("exit_code"), why))
            res = self._retry_transport(
                lambda _i: self._run_once(task_file, workdir, model, None))
            res["resumed_fallback"] = True
        return res

    # ------------------------------------------------------------ 纯文本写作

    def _text_context(self, task_file):
        """准备纯文本写作的 (output_path, prompt, patch)；失败时抛错。"""
        task_path = Path(task_file)
        output = self._task_output_path(task_path)
        prompt = self._text_prompt(task_path)
        return task_path, output, prompt, self._text_patch()

    def run_text_task(self, task_file, workdir=None, session_id=None):
        """一次 completion 写完整章/段群，Python 落盘（对齐 draft_chapter）。

        与 `run_task` 返回同构 dict；区别是**模型不碰文件系统**：所有工具都禁，
        正文在回复里，`_finish_text` 负责剥协议块并写 output_path。失败可见：
        截断（finish_reason=length）不落盘，空回复不落盘。
        """
        try:
            task_path, output, prompt, patch = self._text_context(task_file)
        except Exception as e:                            # noqa: BLE001
            return self._text_prepare_error(e)
        res = self._retry_transport(
            lambda _i: self._run_once(task_path, workdir, session_id=session_id,
                                      prompt=prompt, patch=patch))
        return self._finish_text(res, output)

    def run_text_task_stream(self, task_file, on_piece, stop_flag, workdir=None,
                             session_id=None):
        """纯文本写作的流式版：逐 text 事件回放；停止/超时按 `_stream_once` 语义。"""
        if on_piece is None:
            on_piece = lambda p: None          # noqa: E731
        try:
            task_path, output, prompt, patch = self._text_context(task_file)
        except Exception as e:                            # noqa: BLE001
            return self._text_prepare_error(e)

        def _attempt(i):
            if i == 0:
                return self._stream_once(task_path, prompt, on_piece, stop_flag,
                                         workdir=workdir, session_id=session_id,
                                         prompt=prompt, patch=patch)
            # 重发不回放片段：同一章会在界面上叠两遍。
            return self._stream_once(task_path, prompt, lambda p: None, stop_flag,
                                     workdir=workdir, session_id=session_id,
                                     prompt=prompt, patch=patch)

        res = self._retry_transport(_attempt)
        return self._finish_text(res, output)

    @staticmethod
    def _text_prepare_error(exc):
        return {"exit_code": 1, "stdout_tail": "", "tokens": 0, "tokens_out": 0,
                "cache_read": 0, "cost_yuan": 0.0, "estimated": False,
                "provider": "dsh", "model": "dsh-default", "requests": 1,
                "stopped": False, "session_id": None, "finish_reason": "",
                "error": ("纯文本写作准备失败：" + type(exc).__name__ + ": "
                          + str(exc)[:200])}

    def _guard_input(self, text, task_path=None):
        """发请求前量一量输入，超历史中位 5 倍就 WARN（不阻断）。见 utils/input_guard。"""
        try:
            from utils import input_guard as _ig
            stage = self._stage_of_task(task_path) if task_path else None
            est = _ig.estimate_input_tokens(len(text or ""))
            db = self._ledger()
            res = _ig.check_input_size(stage, est, db)
            if res.get("warn"):
                print("[dsh_client] WARN 输入量异常（stage=%s）：%s" % (stage, res["reason"]))
            return res
        except Exception as e:                           # noqa: BLE001
            return {"ok": True, "warn": False,
                    "reason": "预警跳过：%s: %s" % (type(e).__name__, str(e)[:100])}

    @staticmethod
    def _stage_of_task(task_path):
        """从任务书文件名猜阶段号（stage4_ch03.md → 4）；猜不出就 None。"""
        try:
            import re as _re
            m = _re.match(r"stage(\d)", Path(str(task_path)).name or "")
            return int(m.group(1)) if m else None
        except Exception:                                # noqa: BLE001
            return None

    def _ledger(self):
        """拿一个**只读**账本（取历史输入中位用）；拿不到就返回 None（不预警）。

        ⚠ 刻意**不**用 `RunDB(...)`：那个构造会 mkdir + executescript（建表），
        而预警是纯读的旁路设施 —— 它不该在客户端的构造路径上留下任何写副作用。
        直接用 sqlite3 只读连接，路径与流水线同一处派生（`utils.db` 的 DB_REL）。
        """
        try:
            if getattr(self, "_db", None) is None:
                import sqlite3
                from utils.db import DB_REL, _ReadOnlyLedger
                p = Path(DB_REL)
                if not p.is_file():
                    return None
                con = sqlite3.connect("file:%s?mode=ro" % p.as_posix(), uri=True)
                self._db = _ReadOnlyLedger(con)
            return self._db
        except Exception:                                # noqa: BLE001
            return None

    def _run_once(self, task_file, workdir=None, model=None, session_id=None,
                  prompt=None, patch=None):
        task_path = Path(task_file)
        # 写作边界只作用于“真的走任务书”的调用：_post_chat 传 prompt=，不算。
        writing = (prompt is None and self.writing_boundary
                   and self._is_writing_task(task_path))
        use_patch = patch if patch is not None else (
            self._writing_patch() if writing else None)
        cmd = self._build_cmd(session_id, patch=use_patch,
                              extra_patches=[self._model_overlay()])
        text = prompt if prompt is not None else self._task_prompt(task_path, inline=writing)
        wd = workdir or self._infer_workdir(task_path)
        # 输入量异常预警（2026-11-29，作者拍板 A+A）：**在 spawn 之前**比一比——“发完再拦”
        # 只是把钱扔了（作者原话：“定了半路卡死反而更亏，钱回不来，东西拿不到”）。
        # 这里**只记录、只告警，绝不阻断**：预估值超该阶段历史中位 5 倍时打一行 WARN
        # 并把结论挂到 results 上，界面/账本能看到。判据全在 utils/input_guard.py。
        _guard = self._guard_input(text, task_path)
        try:
            proc = self._spawn(cmd, wd)
        except OSError as e:
            return self._finish(task_path, 127, "", error=self._spawn_error(e),
                                guard=_guard)
        self._feed_stdin(proc, text)
        try:
            stdout, stderr = proc.communicate(timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            # 超时不抛异常：先杀整棵树，再有限等待管道收尾，最后给结构化 124。
            self._kill_tree(proc)
            partial = e.output or ""
            if isinstance(partial, bytes):
                partial = partial.decode("utf-8", "replace")
            err_tail = e.stderr or ""
            if isinstance(err_tail, bytes):
                err_tail = err_tail.decode("utf-8", "replace")
            try:
                out2, err2 = proc.communicate(timeout=10)
                partial = out2 or partial
                err_tail = err2 or err_tail
            except Exception:                           # noqa: BLE001
                pass
            return self._finish(task_path, 124, partial, stderr=err_tail or "",
                                error="DSH headless 超时（%ss）被中止 → 结构化失败，"
                                      "交给自动重试 / 止损" % self.timeout,
                                guard=_guard)
        return self._finish(task_path, proc.returncode, stdout or "",
                            stderr=stderr or "", guard=_guard)

    @staticmethod
    def _spawn_error(exc):
        b = str(exc)
        # ⚠ 不要把 hermes / direct 写成“退路”：两者 2026-11-25 已随 F8 删除，
        # `make_client` 遇到它们直接 RuntimeError。旧的这句提示会让用户去改一个
        # 改了就跑不起来的配置（真·死路），修法只有 dsh 或 self 两种。
        return ("无法启动 dsh（找不到启动器或不可执行）：" + b[:200]
                + "。修法：装 DeepSeek Harness，或在 config/system.yaml 的 dsh.bin "
                  "写启动器绝对路径（也认环境变量 NF_DSH_BIN）。"
                  "只想先看任务书写了什么、不花 token，把 engine 改成 self。")

    # ------------------------------------------------------------ 单轮直答

    def _post_chat(self, messages, temperature=None, max_tokens=None):
        """单轮直调：只回一段文本、不落盘（走向 / 方向样例 / 成败讨论都走它）。

        契约与两个老引擎一致：返回 4 元组 `(text, usage, model, finish_reason)`，
        usage 键名 `prompt_tokens` / `completion_tokens`，`finish_reason=="length"`
        表示输出不完整、调用方必须判失败。

        ⚠️ 边界：headless 没有“回合上限”旋钮，agent 仍可能调用工具 ——
        靠 ONE_SHOT_PREFIX 的提示词约束（"不要调用任何工具"），不是机制约束。
        """
        import tempfile as _tempfile

        query = self._render_query(messages)
        tmp = Path(_tempfile.mkdtemp(prefix="nf_dsh_oneshot_")) / "q.md"
        try:
            write_text(tmp, query)
            res = self._run_once(tmp, None, None, None, prompt=query)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
            try:
                tmp.parent.rmdir()
            except OSError:
                pass

        if int(res.get("exit_code") or 0) not in (0, 2):
            detail = (res.get("error") or res.get("stderr_tail")
                      or res.get("stdout_tail") or "")
            raise RuntimeError("[dsh_client] DSH 单轮调用失败（exit=%s）：%s"
                               % (res.get("exit_code"), str(detail)[:300]))
        return self._chat_result(res)

    @staticmethod
    def _chat_result(res):
        """run_task 同构 dict → 单轮直答 4 元组（两个 _post_chat* 共用一份口径）。"""
        text = res.get("stdout_tail") or ""
        if not text.strip():
            raise RuntimeError(
                "[dsh_client] DSH 单轮调用没有返回文本（agent 可能把答案写进了文件"
                "而没有回复）。检查 profile 的工具配置，或改用 run_task。")
        usage = {"prompt_tokens": int(res.get("tokens") or 0),
                 "completion_tokens": int(res.get("tokens_out") or 0)}
        fr = str(res.get("finish_reason") or "")
        if res.get("stopped"):
            finish = "stopped"
        elif fr == "length":
            finish = "length"
        else:
            finish = "stop"
        return text, usage, res.get("model") or "dsh-default", finish

    def _post_chat_stream(self, messages, temperature=None, max_tokens=None,
                          on_chunk=None, stop_flag=None):
        """单轮直答的流式版：stop_flag 置位即杀整棵进程树。

        `finish == "stopped"` 表示被停下 —— 已收到的文本照样返回，
        落不落盘由调用方决定（讨论轮不落盘）。
        """
        import tempfile as _tempfile

        query = self._render_query(messages)
        tmp = Path(_tempfile.mkdtemp(prefix="nf_dsh_oneshot_stream_")) / "q.md"
        try:
            write_text(tmp, query)
            res = self._stream_once(tmp, query, on_chunk, stop_flag, prompt=query)
            if not res.get("stopped") and int(res.get("exit_code") or 0) not in (0, 2):
                detail = (res.get("error") or res.get("stderr_tail")
                          or res.get("stdout_tail") or "")
                raise RuntimeError("[dsh_client] DSH 单轮流式调用失败（exit=%s）：%s"
                                   % (res.get("exit_code"), str(detail)[:300]))
            return self._chat_result(res)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
            try:
                tmp.parent.rmdir()
            except OSError:
                pass

    # ------------------------------------------------------------ 流式执行

    def _stream_once(self, task_path, task_text, on_piece, stop_flag, workdir=None,
                     session_id=None, prompt=None, patch=None):
        """流式跑一次（run_task_stream 与 _post_chat_stream 共用）。

        ⚠ 输入量预警必须在这里也做一份（2026-11-29 补）：`_run_once` 是**非流式**
        入口，而 stage4 正文在 `dsh.text_writing=true` 下走的是
        `run_text_task_stream` → 本方法 —— 只挂在 `_run_once` 上等于永远量不到
        真机最贵的那条路径（stage4 占全部输入 token 的 80%）。
        """
        import queue as _queue

        cmd = self._build_cmd(session_id, patch=patch,
                              extra_patches=[self._model_overlay()])
        text = prompt if prompt is not None else task_text
        wd = workdir or self._infer_workdir(task_path)
        # 与 _run_once 同一条判据、同一个模块（utils/input_guard）；**spawn 之前**量。
        _guard = self._guard_input(text, task_path)
        try:
            proc = self._spawn(cmd, wd)
        except OSError as e:
            return self._finish(task_path, 127, "", error=self._spawn_error(e),
                                guard=_guard)
        self._feed_stdin(proc, text)

        line_q = _queue.Queue()

        def _reader(stream, q):
            try:
                for line in stream:
                    q.put(line)
            except Exception:                           # noqa: BLE001
                pass
            q.put(None)                                 # EOF 哨兵

        threading.Thread(target=_reader, args=(proc.stdout, line_q),
                         daemon=True).start()
        # stderr 单独收（--json 下它是纯诊断），避免管道写满把子进程卡死
        err_parts = []

        def _err_reader():
            try:
                for line in proc.stderr:
                    err_parts.append(line)
                    if len(err_parts) > 500:
                        del err_parts[:200]
            except Exception:                           # noqa: BLE001
                pass

        threading.Thread(target=_err_reader, daemon=True).start()

        raw_parts = []
        stopped = timed_out = False
        deadline = time.time() + self.timeout
        while True:
            if stop_flag and stop_flag():
                stopped = True
                break
            if time.time() > deadline:
                timed_out = True
                break
            try:
                line = line_q.get(timeout=0.5)
            except _queue.Empty:
                continue
            if line is None:
                break
            raw_parts.append(line)
            s = line.lstrip()
            if not s.startswith("{"):
                continue
            try:
                ev = json.loads(s)
            except Exception:                           # noqa: BLE001
                continue
            if isinstance(ev, dict) and ev.get("type") == "text":
                piece = ev.get("text") or ""
                if piece and on_piece:
                    try:
                        on_piece(piece)
                    except Exception:                   # noqa: BLE001
                        pass
            else:
                # 非 text 事件（tool_call / status …）也算活动心跳：
                # 写长章时可能几分钟没有一个 text 事件，只按 text 计心跳会误报“卡死”。
                if on_piece:
                    try:
                        on_piece("")
                    except Exception:                   # noqa: BLE001
                        pass

        if stopped or timed_out:
            self._kill_tree(proc)
            try:
                proc.wait(timeout=5)
            except Exception:                           # noqa: BLE001
                pass
            rc = 124 if timed_out else 0
        else:
            try:
                rc = proc.wait(timeout=30)
            except Exception:                           # noqa: BLE001
                self._kill_tree(proc)
                rc = 124
                timed_out = True

        raw = "".join(raw_parts)
        stderr = "".join(err_parts)
        if timed_out:
            return self._finish(Path(task_path), 124, raw, stderr=stderr,
                                error="DSH headless 流式超时（%ss）被中止" % self.timeout,
                                guard=_guard)
        if stopped:
            return self._finish(Path(task_path), 0, raw, stopped=True, guard=_guard)
        return self._finish(Path(task_path), rc, raw, stderr=stderr, guard=_guard)

    # ------------------------------------------------------------ 其它契约

    def write_task(self, task_dir, name, content):
        task_dir = Path(task_dir)
        task_dir.mkdir(parents=True, exist_ok=True)
        path = task_dir / name
        write_text(path, content)
        return path

    def run_task_stream(self, task_file, on_piece, stop_flag, workdir=None, model=None,
                        session_id=None):
        """真流式：逐 text 事件回放；stop_flag 置位即杀整棵进程树。"""
        task_path = Path(task_file)
        writing = self.writing_boundary and self._is_writing_task(task_path)
        prompt = self._task_prompt(task_path, inline=writing)
        patch = self._writing_patch() if writing else None

        def _attempt(i, session):
            if i == 0:
                return self._stream_once(task_path, prompt, on_piece, stop_flag,
                                         workdir=workdir, session_id=session,
                                         patch=patch)
            # 重发不再回放片段：同一章会在界面上叠两遍，字数进度也会虚高。
            # 流里只留一句“中断重发”，正文以 final / 落盘文件为准。
            try:
                if on_piece:
                    on_piece("\n\n（连接中断，已重发本段；正文以最终结果为准）\n\n")
            except Exception:                           # noqa: BLE001
                pass
            return self._stream_once(task_path, prompt, lambda p: None, stop_flag,
                                     workdir=workdir, session_id=session,
                                     patch=patch)

        res = self._retry_transport(lambda i: _attempt(i, session_id))
        # 续接失败自动降级一次（与 run_task 同处置）
        if (session_id and self.session_continuation
                and not res.get("stopped") and res.get("exit_code")):
            why = str(res.get("error") or res.get("stderr_tail") or "")[:140]
            print("[dsh_client] WARN 流式续接会话失败（exit=%s）：%s → 降级为全新会话重试"
                  % (res.get("exit_code"), why))
            res = self._retry_transport(lambda i: _attempt(i, None))
            res["resumed_fallback"] = True
        return res
