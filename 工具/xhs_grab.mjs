// 只抓 JSON 接口响应，找 doc_id / download_url
// 用法: node xhs_grab.mjs "<预览页或笔记页 URL>" [WAIT_MS] [--verbose]
//   预览页（URL 带 doc_id）：命中 download_url / preview_pdf_url 即返回
//   笔记页（/explore/）：命中 web_related_file（内含 doc_id）即返回
const PORT = 9333;
const TARGET = process.argv[2];
// 笔记页要先等 widget 接口（还要页面渲染），比预览页慢；不传第三个参数时按 URL 类型给默认值
const IS_NOTE = /\/(explore|discovery\/item)\//.test(TARGET || '');
const WAIT = Number(process.argv[3] || (IS_NOTE ? 12000 : 6000));
const VERBOSE = process.argv.includes('--verbose');
const t0 = Date.now();
const mark = (tag) => { if (VERBOSE) console.error(`[${((Date.now() - t0) / 1000).toFixed(2)}s] ${tag}`); };

// 先开空白页：Network.enable 之后再导航，页面只加载一次
const r = await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' });
const tab = await r.json();
mark('open_tab');

const ws = new WebSocket(tab.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
const send = (method, params = {}) => new Promise((res) => {
  const i = ++id; pending.set(i, res);
  ws.send(JSON.stringify({ id: i, method, params }));
});
const reqs = [];
ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) { pending.get(msg.id)(msg.result); pending.delete(msg.id); return; }
  if (msg.method === 'Network.responseReceived') {
    const { url, status, mimeType } = msg.params.response;
    if (/\/api\//.test(url) && /json/.test(mimeType || '')) reqs.push({ url, rid: msg.params.requestId, status });
  }
});
await new Promise((res) => ws.addEventListener('open', res));
await send('Network.enable');
await send('Page.enable');
await send('Emulation.setUserAgentOverride', { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' });
mark('cdp_ready');

await send('Page.navigate', { url: TARGET });
mark('navigate');

// 边收边查：命中目标接口立即返回，不睡满 WAIT
const deadline = Date.now() + WAIT;
const out = [];
const done = new Set();
// 判据分级：预览页要 download_url / preview_pdf_url；笔记页要 web_related_file
const HIT = /"download_url"\s*:|"preview_pdf_url"\s*:|web_related_file/;
while (Date.now() < deadline) {
  await new Promise((res) => setTimeout(res, 400));
  for (const q of reqs) {
    if (done.has(q.rid)) continue;
    let b = null;
    try { b = await send('Network.getResponseBody', { requestId: q.rid }); } catch (e) { }
    if (!b || !b.body) continue;
    done.add(q.rid);
    if (HIT.test(b.body)) {
      out.push({ url: q.url, body: b.body.slice(0, 6000) });
      mark('hit_api');
    }
  }
  if (out.length) break;
}
mark('done');

console.log(JSON.stringify({
  elapsed: +((Date.now() - t0) / 1000).toFixed(2),
  apiCount: reqs.length,
  hits: out.length,
  out,
}, null, 1));
ws.close();
