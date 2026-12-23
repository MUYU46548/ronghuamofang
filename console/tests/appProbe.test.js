// appProbe 单测（2026-12-23 · 卡 9997f63c）
// 钉住：按环境根探测 + 存在性判断；找不到 detected:false + checked 列表（不猜路径）。
const assert = require("assert");
const probe = require("../main/appProbe");

let pass = 0, fail = 0;
function check(name, cond, detail = "") {
  if (cond) { pass++; console.log("PASS  " + name); }
  else { fail++; console.log("FAIL  " + name + (detail ? "  → " + detail : "")); }
}

const ENV = {
  USERPROFILE: "D:/Users/tester",
  LOCALAPPDATA: "D:/Users/tester/AppData/Local",
  APPDATA: "D:/Users/tester/AppData/Roaming",
};

// ① 本地 AppData 下找到 Hermes → 用找到的那条
{
  const found = "D:\\Users\\tester\\AppData\\Local\\hermes\\config.yaml";
  const t = probe.probeConnectTargets({
    env: ENV,
    exists: (p) => p.replace(/\//g, "\\").toLowerCase() === found.toLowerCase(),
  });
  check("Hermes 找到 LOCALAPPDATA 下 config.yaml", t.hermes.detected === true && t.hermes.configPath === found, JSON.stringify(t.hermes));
  check("未命中的目标 detected=false 且 configPath 为空", t.claude.detected === false && t.claude.configPath === "", JSON.stringify(t.claude));
  check("checked 列出实际探测过的候选", t.claude.checked.length >= 2, JSON.stringify(t.claude.checked));
}

// ② Hermes 不在本地但在 APPDATA → 回落找到第二条
{
  const found = "D:\\Users\\tester\\AppData\\Roaming\\hermes\\config.yaml";
  const t = probe.probeConnectTargets({
    env: ENV,
    exists: (p) => p.replace(/\//g, "\\").toLowerCase() === found.toLowerCase(),
  });
  check("Hermes 回落到 APPDATA 下的 config.yaml", t.hermes.detected === true && t.hermes.configPath === found, JSON.stringify(t.hermes));
}

// ③ 显式环境变量覆盖优先（HERMES_HOME / CLAUDE_CONFIG_DIR）
{
  const hermes = "E:\\custom-hermes\\config.yaml";
  const claude = "E:\\custom-claude\\.claude.json";
  const env = { ...ENV, HERMES_HOME: "E:\\custom-hermes", CLAUDE_CONFIG_DIR: "E:\\custom-claude" };
  const t = probe.probeConnectTargets({
    env,
    exists: (p) => p === hermes || p === claude,
  });
  check("HERMES_HOME 覆盖优先", t.hermes.detected && t.hermes.configPath === hermes, JSON.stringify(t.hermes));
  check("CLAUDE_CONFIG_DIR 覆盖优先", t.claude.detected && t.claude.configPath === claude, JSON.stringify(t.claude));
}

// ④ Cline 在 Cursor / Insiders 下也能探到（不是只认 VS Code 一条）
{
  const cursor = "D:\\Users\\tester\\AppData\\Roaming\\Cursor\\User\\globalStorage\\cline.vscode-cline\\cline_mcp_settings.json";
  const t = probe.probeConnectTargets({ env: ENV, exists: (p) => p.replace(/\//g, "\\") === cursor });
  check("Cline 在 Cursor 目录下也能探到", t.cline.detected && t.cline.configPath === cursor, JSON.stringify(t.cline));
}

// ⑤ 都没有 → 全 detected=false，且不返回任何拼出来的假路径
{
  const t = probe.probeConnectTargets({ env: ENV, exists: () => false });
  check("全未检测到", !t.hermes.detected && !t.claude.detected && !t.cline.detected);
  check("未检测到时 configPath 一律为空（不冒充已找到）",
    t.hermes.configPath === "" && t.claude.configPath === "" && t.cline.configPath === "");
  check("未检测到时仍列出已查位置（用户可核对）",
    t.hermes.checked.length >= 3 && t.cline.checked.length >= 4,
    JSON.stringify({ h: t.hermes.checked.length, c: t.cline.checked.length }));
}

// ⑥ 环境根全部缺失也不崩（空 env）
{
  const t = probe.probeConnectTargets({ env: {}, homedir: "", exists: () => false });
  check("空环境不崩且全未检测到", !t.hermes.detected && !t.claude.detected && !t.cline.detected);
}

console.log(`RESULT ${pass} / ${fail}`);
if (fail) process.exit(1);
