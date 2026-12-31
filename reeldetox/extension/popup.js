const $ = (id) => document.getElementById(id);
let settings;
const save = () => chrome.storage.local.set({ settings });

function drawEffects() {
  $('effects').replaceChildren(...RD_EFFECTS.map(([key, name, soften, block]) => {
    const row = document.createElement('div'); row.className = 'effect';
    const top = document.createElement('div'); top.className = 'top';
    const title = document.createElement('span'); title.textContent = name;
    const seg = document.createElement('div'); seg.className = 'seg'; seg.setAttribute('role', 'radiogroup'); seg.setAttribute('aria-label', name);
    const note = document.createElement('small');
    const say = () => { note.textContent = { allow: 'Left as it is', soften, block }[settings.modes[key]]; };
    for (const mode of ['allow', 'soften', 'block']) {
      const l = document.createElement('label'), i = document.createElement('input'), s = document.createElement('span');
      Object.assign(i, { type: 'radio', name: key, value: mode, checked: settings.modes[key] === mode });
      i.addEventListener('change', () => { settings.modes[key] = mode; say(); save(); });
      s.textContent = mode[0].toUpperCase() + mode.slice(1);
      l.append(i, s); seg.append(l);
    }
    say(); top.append(title, seg); row.append(top, note);
    return row;
  }));
}
function drawControls() {
  for (const id of ['enabled', 'waitForCheck', 'stopReplay', 'showLabel', 'showMark']) {
    $(id).checked = settings[id];
    $(id).addEventListener('change', () => { settings[id] = $(id).checked; save(); });
  }
  $('sensitivity').value = settings.sensitivity;
  $('sensitivity').addEventListener('change', () => { settings.sensitivity = $('sensitivity').value; save(); });
  for (const id of ['lookAhead', 'breakEvery']) {
    $(id).value = settings[id];
    $(id).addEventListener('change', () => {
      const n = Math.min(+$(id).max, Math.max(+$(id).min, +$(id).value || 0));
      $(id).value = settings[id] = n; save();
    });
  }
}
async function engineStatus() {
  const s = await chrome.runtime.sendMessage({ t: 'status' }), el = $('status');
  el.classList.toggle('bad', !s?.connected);
  if (!s?.connected) { el.textContent = 'Engine not running. Open start.bat, then reload Instagram.'; return; }
  const g = s.hello.gpu;
  el.textContent = `Engine running. Video decoding: ${g.ok ? 'Nvidia GPU' : g.ok === null ? 'starts with the first reel' : 'CPU'}.`;
}
async function report() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  try { return await chrome.tabs.sendMessage(tab.id, { t: 'report' }, { frameId: 0 }); } catch { return null; }
}
async function drawReel() {
  const r = await report(), a = r?.reel?.analysis;
  $('reel').hidden = !r;
  if (!r) return;
  const count = {};
  for (const e of a?.events || []) count[e.type] = (count[e.type] || 0) + 1;
  const found = Object.entries(count).map(([k, n]) => `${RD_EFFECTS.find((e) => e[0] === k)[1]} ×${n}`).join(', ');
  $('reel').textContent = !r.reel ? 'No reel on this page yet.'
    : !r.reel.captured ? 'This reel could not be read. Copy the report so it can be fixed.'
    : !a ? 'Waiting for the engine.' : `This reel: ${found || 'nothing found'}. ${a.cutsPerMinute} cuts per minute.`;
}
$('review').addEventListener('click', () => { chrome.runtime.sendMessage({ t: 'openReview' }); window.close(); });
$('mark').addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  let ok = false;
  try { ok = await chrome.tabs.sendMessage(tab.id, { t: 'mark' }, { frameId: 0 }); } catch { /* not Instagram */ }
  if (ok) window.close(); else $('mark').textContent = 'Open a reel first';
});
$('copy').addEventListener('click', async () => {
  const r = await report();
  await navigator.clipboard.writeText(JSON.stringify(r ?? { error: 'Open an Instagram tab first, or reload it.' }, null, 2));
  $('copy').textContent = 'Copied'; setTimeout(() => { $('copy').textContent = 'Copy reel report'; }, 1500);
});
chrome.storage.local.get('settings').then((r) => {
  settings = rdMerge(r.settings);
  drawEffects(); drawControls(); engineStatus(); drawReel();
  setInterval(() => { engineStatus(); drawReel(); }, 1500);
});
