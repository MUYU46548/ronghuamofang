// 绒花墨坊 — 判定口径对齐迁移判据单测（node 直跑，不需 electron）
//
// 运行：node console/tests/caliberMigrate.test.js   （退出码 0 = 全过）
//
// 为什么单测这个：迁移是**改写作者数据**的动作，两种错都很贵 ——
//   改多了（作者已经在判定页校准过自己的尺）→ 悄悄推翻他的创作决定；
//   该改没改（口径还停在旧出厂值 5000/9000）→ `nfctl check` 那条
//   “判定口径与写作区间同源”永远消不掉，而且判定页与合格门对同一章给相反结论。
const {
  isUntouchedCaliber, planCaliberAlign, alignCaliberText,
} = require("../main/caliberMigrate.js");

let pass = 0;
const fails = [];
function ok(name, cond, extra) {
  if (cond) { pass += 1; console.log("  [PASS] " + name); }
  else { fails.push(name); console.log("  [FAIL] " + name + (extra ? "  -> " + extra : "")); }
}

// 真机 caliber.json 的形状（2026-10-29 老工作区，未被动过）
const UNTOUCHED = {
  version: 1,
  calibrated: false,
  updated_at: "2026-10-29T15:49:48",
  criteria: [
    { id: "J01", name: "每章最少字数", kind: "阈值", value: 5000, consumer: "rules.body_metrics" },
    { id: "J02", name: "每章最多字数", kind: "阈值", value: 9000, consumer: "rules.body_metrics" },
    { id: "J10", name: "对话占比下限", kind: "阈值", value: 0.2 },
  ],
};
const UNTOUCHED_TEXT = JSON.stringify(UNTOUCHED, null, 2);

console.log("=== 1. “未被动过”的三道闸 ===");
ok("calibrated=false 且 history 空 → 判定为未动过", isUntouchedCaliber(UNTOUCHED) === true);
ok("calibrated=true → 不算未动过（作者校准过）",
   isUntouchedCaliber({ ...UNTOUCHED, calibrated: true }) === false);
ok("history 非空 → 不算未动过（产出过新版本）",
   isUntouchedCaliber({ ...UNTOUCHED, history: [{ version: 1 }] }) === false);
ok("没有 criteria → 不算（空文件不该被当成可迁）",
   isUntouchedCaliber({ version: 1, calibrated: false, criteria: [] }) === false);
ok("null / undefined 不抛错", isUntouchedCaliber(null) === false && isUntouchedCaliber(undefined) === false);

console.log("\n=== 2. 该不该迁 ===");
const plan = planCaliberAlign(UNTOUCHED, [4000, 7200]);
ok("5000/9000 对 4000-7200 → 要迁，目标是 4000/7200",
   plan && plan.J01 === 4000 && plan.J02 === 7200, plan);
ok("已经一致 → 不迁", planCaliberAlign(
  { ...UNTOUCHED, criteria: [
    { id: "J01", value: 4000 }, { id: "J02", value: 7200 }] }, [4000, 7200]) === null);
ok("作者改过（calibrated）→ 绝不迁，即使数值不符",
   planCaliberAlign({ ...UNTOUCHED, calibrated: true }, [4000, 7200]) === null);
ok("target_words 非法（缺项/负/倒置）→ 不迁",
   planCaliberAlign(UNTOUCHED, [4000]) === null
   && planCaliberAlign(UNTOUCHED, [-1, 7200]) === null
   && planCaliberAlign(UNTOUCHED, [9000, 4000]) === null);
ok("口径里没有 J01/J02 → 不迁", planCaliberAlign(
  { version: 1, calibrated: false, criteria: [{ id: "J10", value: 0.2 }] }, [4000, 7200]) === null);

console.log("\n=== 3. 文本改写只动那两个 value ===");
const r = alignCaliberText(UNTOUCHED_TEXT, plan);
ok("changed=true", r.changed === true, r.reason);
const after = JSON.parse(r.text);
const v = {};
after.criteria.forEach((c) => { v[c.id] = c.value; });
ok("J01 变成 4000", v.J01 === 4000, v.J01);
ok("J02 变成 7200", v.J02 === 7200, v.J02);
ok("J10 一个字没动（不在迁移范围）", v.J10 === 0.2, v.J10);
ok("version / updated_at 未被改写（迁移不是“改口径”，不产新版本）",
   after.version === UNTOUCHED.version && after.updated_at === UNTOUCHED.updated_at,
   after.version + " / " + after.updated_at);
ok("键序保留（criteria 顺序不变）",
   after.criteria.map((c) => c.id).join(",") === "J01,J02,J10",
   after.criteria.map((c) => c.id).join(","));
ok("文本里仍能搜到研究用的注记字段", r.text.indexOf("rules.body_metrics") >= 0);

console.log("\n=== 4. 幂等与拒绝 ===");
const again = alignCaliberText(r.text, plan);
ok("迁过的文本再迁一次 = 不动（reason=already-aligned）",
   again.changed === false, again.reason);
ok("plan 为 null → 原样返回", alignCaliberText(UNTOUCHED_TEXT, null).changed === false);
ok("坏 JSON → 不抛错、不改", (() => {
  try {
    const bad = alignCaliberText("{ not json", plan);
    return bad.changed === false;
  } catch (e) { return false; }
})());

console.log("\n=== 5. 反证：把闸拆掉必须能被抓出来 ===");
// 若有人图省事删掉 calibrated 那道闸，这一条会红（说明判据真的盯着它）
const naivePlan = { J01: 4000, J02: 7200 };
const wouldChangeIfNoGate =
  alignCaliberText(JSON.stringify({ ...UNTOUCHED, calibrated: true }, null, 2), naivePlan).changed;
ok("反证：不设闸的话“作者校准过”的也会被改（所以闸必需）", wouldChangeIfNoGate === true,
   "若这里为 false，说明反证样本构造有误");
ok("反证成立的前提：真的走 planCaliberAlign 时它被拦住",
   planCaliberAlign({ ...UNTOUCHED, calibrated: true }, [4000, 7200]) === null);

console.log("");
if (fails.length) {
  console.log("caliberMigrate.test: " + pass + " passed, " + fails.length + " FAILED");
  fails.forEach((f) => console.log("  - " + f));
  process.exit(1);
}
console.log("caliberMigrate.test: " + pass + " passed, 0 failed");
