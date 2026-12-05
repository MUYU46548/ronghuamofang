// 视觉验收截图驱动（2026-12-03）：node 22 自带 WebSocket，不引第三方依赖。
//
// 用法：
//   node tests/e2e/ui_shot.js <steps.json>
//
// steps.json：
// {
//   "url":   "http://localhost:5180/",
//   "base":  "http://127.0.0.1:8798",      // 注入 window.__NF_API_BASE__
//   "width": 1440, "height": 1000,
//   "out":   "%TEMP%/nf_ui_shots",
//   "steps": [
//     { "name": "01_first", "wait": 3000, "js": null },
//     { "name": "02_x", "js": "…", "wait": 800 }
//   ]
// }
//
// 每步都截图；`js` 在截图前执行（返回 false 表示没点到，会打印 WARN）。
// 结束时打印控制台 error/warning 与非 2xx 请求 —— 有错不静默。
const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const CHROME = 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const cfgPath = process.argv[2];
if (!cfgPath) { console.error('usage: node ui_shot.js <steps.json>'); process.exit(2); }
const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8').replace(/^\uFEFF/, ''));
const OUT = cfg.out || path.join(require('os').tmpdir(), 'nf_ui_shots');
const PORT = 9444;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function getJson(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => {
      let b = '';
      res.on('data', (d) => (b += d));
      res.on('end', () => { try { resolve(JSON.parse(b)); } catch (e) { reject(e); } });
    }).on('error', reject);
  });
}

class CDP {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    this.events = [];
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
      } else if (msg.method) {
        this.events.push(msg);
      }
    });
  }
  static async connect(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => {
      ws.addEventListener('open', res, { once: true });
      ws.addEventListener('error', rej, { once: true });
    });
    return new CDP(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      setTimeout(() => {
        if (this.pending.has(id)) { this.pending.delete(id); reject(new Error('timeout: ' + method)); }
      }, 30000);
    });
  }
  async evalJS(expr) {
    const r = await this.send('Runtime.evaluate', {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.exceptionDetails) throw new Error('JS error: ' + JSON.stringify(r.exceptionDetails).slice(0, 400));
    return r.result.value;
  }
  async shot(file) {
    const r = await this.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    fs.writeFileSync(file, Buffer.from(r.data, 'base64'));
  }
  problems() {
    const out = [];
    for (const e of this.events) {
      if (e.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(e.params.type)) {
        out.push('[console.' + e.params.type + '] '
          + e.params.args.map((a) => a.value ?? a.description ?? a.type).join(' '));
      }
      if (e.method === 'Runtime.exceptionThrown') {
        out.push('[exception] ' + String(e.params.exceptionDetails.exception?.description
          || e.params.exceptionDetails.text || '').split('\n')[0]);
      }
      if (e.method === 'Network.responseReceived') {
        const st = e.params.response.status;
        if (st >= 400) out.push('[http ' + st + '] ' + e.params.response.url);
      }
    }
    return out;
  }
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const profile = fs.mkdtempSync(path.join(require('os').tmpdir(), 'nf_ui_prof_'));
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--no-proxy-server', '--hide-scrollbars=false',
    `--window-size=${cfg.width || 1440},${cfg.height || 1000}`,
    '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile, 'about:blank',
  ], { stdio: 'ignore' });

  let pageWs = null;
  try {
    for (let i = 0; i < 60 && !pageWs; i++) {
      await sleep(300);
      try {
        const list = await getJson('http://127.0.0.1:' + PORT + '/json/list');
        const page = list.find((t) => t.type === 'page');
        if (page?.webSocketDebuggerUrl) pageWs = page.webSocketDebuggerUrl;
      } catch (e) { /* chrome 还没起来 */ }
    }
    if (!pageWs) { console.log('FAIL: 无法连接 Chrome 调试端口'); process.exit(1); }

    const cdp = await CDP.connect(pageWs);
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    await cdp.send('Log.enable');
    if (cfg.base) {
      await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
        source: 'window.__NF_API_BASE__ = ' + JSON.stringify(cfg.base) + ';',
      });
    }
    await cdp.send('Page.navigate', { url: cfg.url });
    await sleep(cfg.bootWait || 4000);

    for (const step of cfg.steps || []) {
      if (step.js) {
        try {
          const v = await cdp.evalJS(step.js);
          console.log('STEP', step.name, '→', JSON.stringify(v)?.slice(0, 300));
        } catch (e) {
          console.log('STEP', step.name, 'FAILED:', String(e).slice(0, 300));
        }
      }
      if (step.wait) await sleep(step.wait);
      const f = path.join(OUT, step.name + '.png');
      await cdp.shot(f);
      console.log('SHOT', f, fs.statSync(f).size, 'bytes');
    }

    const probs = cdp.problems();
    const seen = new Set();
    const uniq = probs.filter((x) => (seen.has(x) ? false : (seen.add(x), true)));
    console.log('\n=== 控制台/网络问题（' + uniq.length + ' 条）===');
    for (const p of uniq.slice(0, 40)) console.log('  ' + p.slice(0, 300));
    console.log(uniq.length ? 'RESULT: 有问题' : 'RESULT: 干净');
    cdp.ws.close();
  } finally {
    chrome.kill();
  }
})().catch((e) => { console.error('FAIL', e); process.exit(1); });
