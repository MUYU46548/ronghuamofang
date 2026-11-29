// 绒花墨坊 — 判定口径与写作区间的一次性对齐（纯函数，node 可直测）
//
// 为什么需要它（2026-11-29，作者在 nfctl check 里对这条提醒追问过两次）：
//
// `nfctl check` 有一条“判定口径与写作区间同源”，报的是同一章被两套尺判出相反结论：
//   · 判定页那套尺 = data/judge/caliber.json 的 J01/J02
//   · 写作/合格门那套 = config/system.yaml 的 chapter.target_words
//
// 2026-11-29 已落“双向联动”：在界面改字数 → 同步 J01/J02；在判定页改标准 → 同步 config。
// 但**联动只在有人动手时才触发**。老工作区（作者这台就是）的 caliber.json 是
// 2026-10-29 按**当时的出厂值 5000/9000** 生成的，而今天的出厂值已经是 4000/7200
// （2026-11-05 改成只计汉字时折算过）。作者从来没在界面上改过字数，所以联动一次都没跑过，
// caliber 就永远停在旧出厂值 —— 这条提醒靠 `caliber.upgrade()` 也消不掉
// （upgrade 只补 producer/settled_by，**不改数值**）。
//
// 这与 gateMigrate.js（阶段 4 审批门）、promptRefresh.js（提示词跟随版本）是同一族问题：
// **工作区文件不会被升级覆盖 → 出厂值改了，老工作区拿不到。**
//
// 这里只做一件事，且只在**确认作者没动过**时做：
//   caliber.json 的 calibrated 为 false 且 history 为空（= 从未被作者改过任何一条）
//   → 把 J01/J02 对齐到 config 的 chapter.target_words。
// 作者只要改过一次口径（calibrated=true 或有 history），**一个字都不动** ——
// 那是作者的创作决定，不是漏配。

/**
 * 判断这份 caliber 文档是不是“出厂原封未动”。
 * 三个条件同时成立才算：
 *   · calibrated 不为 true（作者没在判定页点过“我按这本书校准过”）
 *   · history 为空（没产生过新版本）
 *   · 有 criteria 数组
 * @param {object} doc caliber.json 解析后的对象
 * @returns {boolean}
 */
function isUntouchedCaliber(doc) {
  if (!doc || typeof doc !== "object") return false;
  if (doc.calibrated === true) return false;
  const hist = doc.history;
  if (Array.isArray(hist) && hist.length > 0) return false;
  if (!Array.isArray(doc.criteria) || doc.criteria.length === 0) return false;
  return true;
}

/**
 * 计算需要把 J01/J02 改成什么。不改就返回 null。
 * @param {object} doc caliber.json 解析后的对象
 * @param {number[]} targetWords config 的 chapter.target_words（[low, high]）
 * @returns {{J01:number, J02:number}|null}
 */
function planCaliberAlign(doc, targetWords) {
  if (!isUntouchedCaliber(doc)) return null;
  const tw = Array.isArray(targetWords) ? targetWords.slice(0, 2).map(Number) : [];
  if (tw.length < 2 || !Number.isFinite(tw[0]) || !Number.isFinite(tw[1])) return null;
  if (tw[0] <= 0 || tw[1] <= 0 || tw[0] > tw[1]) return null;
  const byId = {};
  for (const c of doc.criteria) byId[c && c.id] = c;
  const j1 = byId.J01, j2 = byId.J02;
  if (!j1 || !j2) return null;
  const same = Number(j1.value) === tw[0] && Number(j2.value) === tw[1];
  if (same) return null;
  return { J01: tw[0], J02: tw[1] };
}

/**
 * 对齐文本（保留原文件的缩进与键序 —— 不整份 dump，只改这两个 value）。
 * 只在 JSON 结构里精确定位 `"id": "J01"` 之后最近的 `"value": N`。
 * @param {string} text caliber.json 原文
 * @param {{J01:number, J02:number}} plan planCaliberAlign 的返回值
 * @returns {{changed:boolean, text:string, reason:string}}
 */
function alignCaliberText(text, plan) {
  const src = String(text == null ? "" : text);
  if (!plan) return { changed: false, text: src, reason: "nothing-to-do" };
  let out = src;
  for (const id of ["J01", "J02"]) {
    const want = plan[id];
    if (want == null) continue;
    // 从 "id": "J01" 开始，往后 400 字符内找第一个 "value": 数字
    const idIdx = out.indexOf('"id"' + ": " + JSON.stringify(id));
    if (idIdx < 0) return { changed: false, text: src, reason: "id-not-found-" + id };
    const tail = out.slice(idIdx, idIdx + 400);
    const m = tail.match(/"value"\s*:\s*(-?\d+(?:\.\d+)?)/);
    if (!m) return { changed: false, text: src, reason: "value-not-found-" + id };
    if (Number(m[1]) === Number(want)) continue;
    const abs = idIdx + m.index;
    out = out.slice(0, abs) + m[0].replace(/-?\d+(?:\.\d+)?/, String(want)) + out.slice(abs + m[0].length);
  }
  if (out === src) return { changed: false, text: src, reason: "already-aligned" };
  return { changed: true, text: out, reason: "aligned" };
}

module.exports = { isUntouchedCaliber, planCaliberAlign, alignCaliberText };
