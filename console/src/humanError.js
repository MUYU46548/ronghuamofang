/**
 * 错误话术统一入口（2026-11-29，总账 F6 第二批）。
 *
 * ## 为什么需要它
 *
 * 界面上有 **41 处**写成 `(r.data && r.data.error) || ("HTTP " + r.status)`：
 * 后端没给理由时，用户看到的就是 `HTTP 500`。作者对文案的要求很明确 ——
 * “一堆不说人话，像哪个小孩随便填的文案”。`HTTP 500` 正是那种东西：
 * 它说明的是“我怎么失败的”，不是“你该怎么办”。
 *
 * 这个模块只干一件事：把“状态码 + 后端理由”翻成一句**用户能行动**的话。
 * 它不掩盖后端给的真相 —— 后端有 `error` 字段就原样用，那是具体原因；
 * 只有在后端没给理由时，才按状态码给一句人话。
 *
 * ## 用法
 *
 *   import { humanError } from "./chatError.js";
 *   err.value = humanError(r, "读取正文");
 *   // → “读取正文失败：服务器出错了，不是你操作的问题。稍等十秒再点一次。”
 *
 * 判据：tests/unit/test_human_error.py（含反证：塞回裸 HTTP 码必须变红）
 */

/** 状态码 → 给用户的一句话（只说“能做什么”，不复述技术细节）。 */
const BY_STATUS = {
  400: "这次请求的内容有问题（多半是某一项填得不对），检查后重试",
  401: "没有登录或身份已过期，重新打开程序再试",
  403: "这一步被权限挡下了（常见原因：外部程序不能代替你做审批类操作）",
  404: "要找的东西不在那儿了 —— 可能已被删除或换了位置，刷新一下看看",
  408: "等太久了，服务器没响应；网络恢复后重试",
  409: "有别的地方正在改同一份东西，等它完成再试",
  413: "内容太大了，服务器装不下；把要处理的范围缩小一些",
  429: "操作太频繁，被服务器挡了一下；等一分钟再试",
  500: "服务器出错了，不是你操作的问题。稍等十秒再点一次",
  502: "服务暂时连不上（可能正在重启）。等一下再试",
  503: "服务还没准备好（可能刚启动）。等几秒再试",
  504: "服务器处理超时了。这一步可能太重，缩小范围再试",
};

/** 网络层失败（根本没连上）时的话术。 */
const OFFLINE = "连不上本机服务 —— 它可能没启动或刚崩了。重开程序即可恢复";

/**
 * 把一次失败翻译成一句人话。
 * @param {{status?:number, data?:{error?:string}}} res 请求返回（fetch 包装后的形状）
 * @param {string} what 正在做什么（“读取正文”“保存批注”），会拼成“XX 失败：…”
 * @param {string} [fallback] 连状态都没有时的兜底原因
 * @returns {string}
 */
export function humanError(res, what = "", fallback = "") {
  const st = res && typeof res.status === "number" ? res.status : 0;
  const fromServer = res && res.data && typeof res.data.error === "string"
    ? res.data.error.trim() : "";
  // 后端给了理由就用它 —— 那是具体原因，比按状态码猜准得多。
  let detail = fromServer;
  if (!detail) {
    if (!st) detail = fallback || OFFLINE;
    else detail = BY_STATUS[st] || ("服务返回了一个没预料到的结果（" + st + "），刷新后重试");
  }
  const head = what ? (what + "失败：") : "";
  return head + detail;
}

/**
 * 判断一段话里有没有“裸技术码”（给判据用）。
 * 单独导出，是为了让用例能直接验这个判断，而不是复制一份正则。
 * @param {string} text
 * @returns {boolean}
 */
export function looksTechnical(text) {
  const t = String(text || "");
  // 裸 HTTP 状态码：HTTP 500 / http 404 / 状态码 500
  if (/(?:HTTP|http|状态码)\s*\d{3}/.test(t)) return true;
  // 裸异常类名（TypeError: … / ValueError: …）
  if (/[A-Z][A-Za-z]*(?:Error|Exception)\s*:/.test(t)) return true;
  // 裸字段名味道（{"ok": false ...}）
  if (/"ok"\s*:\s*false/.test(t)) return true;
  return false;
}
