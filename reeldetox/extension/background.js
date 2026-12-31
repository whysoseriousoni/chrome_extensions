// Carries reel chunks from Instagram tabs to the engine on this PC, and results back.
importScripts('settings.js');
const ENGINE = 'ws://127.0.0.1:8765';
const ports = new Map();
const asked = new Map(); let nextAsk = 1;
let ws = null, hello = null, retry = null, delay = 1000, nextPort = 1, settings = rdMerge();

chrome.storage.local.get('settings').then((r) => { settings = rdMerge(r.settings); sendSettings(); });
chrome.storage.onChanged.addListener((c) => {
  if (c.settings) { settings = rdMerge(c.settings.newValue); sendSettings(); }
});

const open = () => ws?.readyState === WebSocket.OPEN;
function sendSettings() { if (open()) ws.send(JSON.stringify({ op: 'settings', sensitivity: settings.sensitivity })); }
function status() { return { t: 'status', connected: open() && !!hello, hello }; }
function tell(msg) { for (const p of ports.values()) p.postMessage(msg); }

function connect() {
  if (ws && ws.readyState <= WebSocket.OPEN) return;
  clearTimeout(retry);
  ws = new WebSocket(ENGINE);
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { delay = 1000; sendSettings(); };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.op === 'hello' || m.op === 'pong') { hello = m; tell(status()); return; }
    if (m.op === 'reply') {
      if (m.look) applyLook(m.look);
      asked.get(m.req)?.(m); asked.delete(m.req);
      return;
    }
    if (m.op === 'analysis') {
      const [port, ...rest] = m.stream.split('|');
      ports.get(port)?.postMessage({ ...m, t: 'analysis', stream: rest.join('|') });
    }
  };
  ws.onclose = () => {
    const was = !!hello; ws = null; hello = null;
    for (const f of asked.values()) f({ error: 'The engine stopped.' });
    asked.clear();
    if (was) tell(status());
    if (ports.size) { retry = setTimeout(connect, delay); delay = Math.min(delay * 1.6, 10000); }
  };
  ws.onerror = () => {};
}
setInterval(() => { if (open()) ws.send('{"op":"ping"}'); }, 20000);   // also keeps this worker alive

// Review requests from the mark panel and the review page.
function studio(msg) {
  return new Promise((done) => {
    if (!open()) { connect(); done({ error: 'Engine not running. Open start.bat first.' }); return; }
    const req = nextAsk++; asked.set(req, done);
    ws.send(JSON.stringify({ op: 'studio', req, ...msg }));
  });
}
// Strength sliders and Allow/Soften/Block live in Chrome, so accepted changes to them land here.
function applyLook(l) {
  if (l.kind === 'mode') settings = { ...settings, modes: { ...settings.modes, [l.effect]: l.to } };
  else settings = { ...settings, look: { ...settings.look, [l.key]: l.to } };
  chrome.storage.local.set({ settings });
}
const openReview = () => chrome.tabs.create({ url: chrome.runtime.getURL('review.html') });
chrome.commands.onCommand.addListener(async (c, tab) => {
  if (c === 'mark' && tab?.id) chrome.tabs.sendMessage(tab.id, { t: 'mark' }, { frameId: 0 }).catch(() => {});
});

function sendBinary(head, bytes) {
  if (!open()) return false;
  const h = new TextEncoder().encode(JSON.stringify(head));
  const out = new Uint8Array(4 + h.length + bytes.length);
  new DataView(out.buffer).setUint32(0, h.length);
  out.set(h, 4); out.set(bytes, 4 + h.length);
  ws.send(out);
  return true;
}
function decode(b64) {
  if (Uint8Array.fromBase64) return Uint8Array.fromBase64(b64);
  const s = atob(b64), a = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
  return a;
}

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'reel') return;
  const id = String(nextPort++);
  ports.set(id, port);
  connect();
  port.postMessage(status());
  port.onMessage.addListener(async (m) => {
    if (m.t === 'openReview') { openReview(); return; }
    if (m.t === 'studio') {
      const msg = m.msg.stream ? { ...m.msg, stream: `${id}|${m.msg.stream}` } : m.msg;
      const r = await studio(msg);
      ports.get(id)?.postMessage({ t: 'studio', n: m.n, data: r.data, error: r.error });
      return;
    }
    const head = { op: m.t, stream: `${id}|${m.stream}`, track: m.track, mime: m.mime, offset: m.offset, abort: m.abort };
    if (m.t === 'chunk') sendBinary(head, decode(m.b64));
    else if (m.t === 'end' || m.t === 'drop') sendBinary(head, new Uint8Array());
    else if (m.t === 'file') {
      // Reel served as one plain file: read the same address the page already uses.
      const u = new URL(m.url);
      if (!/(^|\.)(cdninstagram\.com|fbcdn\.net|instagram\.com)$/.test(u.hostname)) return;
      try {
        const r = await fetch(m.url);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        sendBinary(head, new Uint8Array(await r.arrayBuffer()));
      } catch (e) { port.postMessage({ t: 'fileError', stream: m.stream, error: String(e.message || e) }); }
    }
  });
  port.onDisconnect.addListener(() => ports.delete(id));
});
chrome.runtime.onMessage.addListener((m, _s, reply) => {
  if (m.t === 'studio') { studio(m.msg).then(reply); return true; }
  if (m.t === 'openReview') { openReview(); return; }
  if (m.t !== 'status') return;
  connect();
  setTimeout(() => reply(status()), open() && hello ? 0 : 400);
  return true;
});
