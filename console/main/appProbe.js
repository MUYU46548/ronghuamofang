// 外部应用落点探测（2026-12-23 · 卡 9997f63c）
//
// 绒花墨坊是公开应用：外部 Agent / DSH 的配置与安装落点一律**按环境根动态探测**，
// 不写死任何本机路径，也不假定用户装在某一个盘。找到就用找到的那条；
// 找不到返回 detected:false + checked 列表 —— 页面如实显示“未检测到”，不猜、不造目录。
//
// 纯函数模块：env / exists / homedir 全部可注入，node 可直接单测（console/tests/appProbe.test.js）。
const path = require("path");

function uniqPaths(list) {
  const out = [];
  const seen = new Set();
  for (const p of list) {
    const s = String(p || "").trim();
    if (!s) continue;
    const key = s.replace(/\\/g, "/").toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(s);
  }
  return out;
}

/** 只从环境根算路径；不拼盘符、不猜用户名。 */
function envRoots(env, homedir) {
  const e = env || {};
  const home = String(e.USERPROFILE || e.HOME || homedir || "").trim();
  const localAppData = String(e.LOCALAPPDATA || (home ? path.join(home, "AppData", "Local") : "")).trim();
  const appData = String(e.APPDATA || (home ? path.join(home, "AppData", "Roaming") : "")).trim();
  return { home, localAppData, appData };
}

function probeOne(id, name, candidates, exists) {
  const checked = [];
  for (const p of uniqPaths(candidates)) {
    checked.push(p);
    try {
      if (exists(p)) return { id, name, detected: true, configPath: p, checked };
    } catch { /* 读不到 = 这一条不算命中 */ }
  }
  return { id, name, detected: false, configPath: "", checked };
}

/**
 * 探测当前三个 MCP 接入目标的配置文件落点。
 * 每个目标返回 { id, name, detected, configPath, checked }。
 */
function probeConnectTargets(opts = {}) {
  const env = opts.env || {};
  const exists = typeof opts.exists === "function" ? opts.exists : () => false;
  const roots = envRoots(env, opts.homedir || "");
  const hermesHome = String(env.HERMES_HOME || "").trim();
  const claudeDir = String(env.CLAUDE_CONFIG_DIR || "").trim();
  const hermesCandidates = [
    hermesHome ? path.join(hermesHome, "config.yaml") : "",
    roots.localAppData ? path.join(roots.localAppData, "hermes", "config.yaml") : "",
    roots.appData ? path.join(roots.appData, "hermes", "config.yaml") : "",
    roots.home ? path.join(roots.home, ".hermes", "config.yaml") : "",
  ];
  const claudeCandidates = [
    claudeDir ? path.join(claudeDir, ".claude.json") : "",
    claudeDir ? path.join(claudeDir, "claude_desktop_config.json") : "",
    roots.home ? path.join(roots.home, ".claude.json") : "",
    roots.appData ? path.join(roots.appData, "Claude", "claude_desktop_config.json") : "",
  ];
  const clineGlobal = ["User", "globalStorage", "cline.vscode-cline", "cline_mcp_settings.json"];
  const clineCandidates = [
    roots.appData ? path.join(roots.appData, "Code", ...clineGlobal) : "",
    roots.appData ? path.join(roots.appData, "Code - Insiders", ...clineGlobal) : "",
    roots.appData ? path.join(roots.appData, "Cursor", ...clineGlobal) : "",
    roots.home ? path.join(roots.home, ".vscode-server", "data", ...clineGlobal) : "",
  ];
  return {
    hermes: probeOne("hermes", "Hermes", hermesCandidates, exists),
    claude: probeOne("claude", "Claude Code", claudeCandidates, exists),
    cline: probeOne("cline", "Cline", clineCandidates, exists),
  };
}

module.exports = { envRoots, probeOne, probeConnectTargets };
