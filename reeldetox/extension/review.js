const $ = (id) => document.getElementById(id);
let settings, state = null;
const NAME = Object.fromEntries(RD_EFFECTS.map((e) => [e[0], e[1]]));
const make = (tag, text, cls) => { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; };
const say = (text, bad) => { $('msg').textContent = text || ''; $('msg').classList.toggle('bad', !!bad); };

async function ask(msg) {
  const r = await chrome.runtime.sendMessage({ t: 'studio', msg });
  if (!r || r.error) throw new Error(r?.error || 'The engine did not answer.');
  return r.data;
}
async function act(msg, done) {
  try { const d = await ask(msg); await load(); say(done); return d; } catch (e) { say(e.message, true); }
}
async function load() {
  try { state = await ask({ do: 'state' }); } catch (e) { state = null; say(e.message, true); }
  draw();
}

function tab(name) {
  for (const b of document.querySelectorAll('[data-tab]')) {
    const on = b.dataset.tab === name; b.setAttribute('aria-selected', on); $(b.dataset.tab).hidden = !on;
  }
  location.hash = name;
}

function drawMarks() {
  const box = $('marks'); box.replaceChildren();
  if (!state) { box.append(make('p', 'Start the engine to see your marks.', 'mute')); return; }
  if (!state.marks.length) {
    box.append(make('p', 'No marks yet. On a reel, click Mark or press Alt+M when something is filtered wrongly or slips through. Each mark gets a suggestion here.', 'lead'));
    return;
  }
  for (const m of state.marks) {
    const d = rdDescribe(m), a = make('article', null, 'mark'), top = make('div', null, 'top');
    const verdict = RD_VERDICTS.find((v) => v[0] === m.verdict)[1];
    top.append(make('h3', m.effect ? `${NAME[m.effect]}: ${verdict.toLowerCase()}` : verdict),
      make('span', { applied: 'Applied', dismissed: 'Dismissed', suggested: 'Waiting for you', 'needs code': 'Needs code', saved: 'Saved', new: 'New' }[m.status], 'status'));
    a.append(top);
    a.append(make('p', `${m.start.toFixed(1)}–${m.end.toFixed(1)} s, ${m.level} sensitivity, ${new Date(m.at * 1000).toLocaleString()}${m.note ? `. “${m.note}”` : ''}`, 'mute'));
    a.append(make('p', d.title)); if (d.detail) a.append(make('p', d.detail, d.warn ? 'warn' : 'mute'));
    if (m.suggestion?.measured?.length) {
      const det = make('details'); det.append(make('summary', 'What was measured'));
      const wrap = make('div', null, 'scroll'), t = make('table'); t.innerHTML = '<tr><th>Measure</th><th>Seen here</th><th>Limit</th></tr>';
      for (const x of m.suggestion.measured) {
        const r = make('tr'), odd = x.key === 'max_ms' && x.seen >= 99;
        r.append(make('td', x.label), make('td', odd ? 'Not a single click' : rdUnit(x.seen, x.unit), 'n'), make('td', rdUnit(x.limit, x.unit), 'n')); t.append(r);
      }
      wrap.append(t); det.append(wrap); a.append(det);
    }
    const row = make('div', null, 'row'), manual = state.policy.mode === 'manual';
    const button = (text, fn, main) => { const b = make('button', text, main ? 'main' : ''); b.addEventListener('click', () => fn(b)); row.append(b); };
    if (d.canApply && ['suggested', 'dismissed'].includes(m.status) && !manual) button('Apply', () => act({ do: 'accept', id: m.id }, 'Applied. Undo is under Change rules.'), true);
    if (m.status === 'suggested') button('Dismiss', () => act({ do: 'dismiss', id: m.id }, 'Dismissed.'));
    button('Copy brief for Claude', async (b) => {
      try { await navigator.clipboard.writeText(await ask({ do: 'brief', id: m.id })); b.textContent = 'Copied'; setTimeout(() => { b.textContent = 'Copy brief for Claude'; }, 1500); } catch (e) { say(e.message, true); }
    }, d.code);
    if (m.reel && ['missed', 'wrong'].includes(m.verdict) && m.status !== 'applied') button('Test again', () => act({ do: 'refresh', id: m.id }, 'Tested again.'));
    button('Delete', () => act({ do: 'delete', id: m.id }, 'Deleted, with its stored reel if no other mark uses it.'));
    a.append(row); box.append(a);
  }
}

function drawLook() {
  const groups = Map.groupBy(RD_LOOK, (l) => l[0]);
  $('sliders').replaceChildren(...[...groups].map(([effect, list]) => {
    const g = make('div', null, 'group'), mode = settings.modes[effect];
    g.append(make('h3', NAME[effect] || 'All filters'));
    if (mode && mode !== 'soften') g.append(make('p', `Set to ${mode === 'allow' ? 'Allow' : 'Block'} in the popup, so these have little or no effect.`, 'mute'));
    for (const [, key, label, unit, min, max, step] of list) {
      const l = make('label', null, 'slider'), i = make('input'), o = make('output');
      Object.assign(i, { type: 'range', min, max, step, value: settings.look[key], id: key });
      const show = () => { o.textContent = rdUnit(+i.value, unit); }; show();
      i.addEventListener('input', () => { show(); settings.look[key] = +i.value; chrome.storage.local.set({ settings }); });
      l.append(make('span', label), i, o); g.append(l);
    }
    return g;
  }));
}

function drawNumbers() {
  const box = $('table'); box.replaceChildren(); if (!state) return;
  const lv = $('level').value;
  for (const [effect, params] of Object.entries(state.params)) {
    const g = make('div', null, 'group'), wrap = make('div', null, 'scroll'), t = make('table'); g.append(make('h3', NAME[effect]));
    t.innerHTML = '<tr><th>Measure</th><th>Limit</th><th>Original</th><th>To filter more</th></tr>';
    for (const p of params) {
      const r = make('tr'), i = make('input'), td = make('td'), now = state.numbers[lv][effect][p.key];
      Object.assign(i, { type: 'number', min: p.min, max: p.max, step: 'any', value: now }); i.setAttribute('aria-label', `${NAME[effect]}: ${p.label}`);
      i.addEventListener('change', () => { if (i.value !== '') act({ do: 'number', level: lv, effect, key: p.key, value: +i.value }, 'Saved. Open reels are being checked again.'); });
      td.append(i, ` ${p.unit === 'share' ? '' : p.unit}`);
      r.append(make('td', p.label), td, make('td', state.defaults[lv][effect][p.key], 'n'), make('td', p.moreIsLower ? 'Lower it' : 'Raise it', 'mute')); t.append(r);
    }
    wrap.append(t); g.append(wrap); box.append(g);
  }
}

function drawRules() {
  if (!state) return;
  const modes = [['ask', 'Ask me first', 'Nothing changes until you click Apply.'],
    ['auto', 'Apply it if nothing breaks', 'Applies by itself when all your related earlier marks still come out right. Otherwise it asks.'],
    ['manual', 'Only show it', 'Suggestions are never applied. You change the numbers yourself.']];
  $('mode').replaceChildren(...modes.map(([v, name, note]) => {
    const l = make('label'), i = make('input'), s = make('span'); Object.assign(i, { type: 'radio', name: 'mode', value: v, checked: state.policy.mode === v });
    i.addEventListener('change', () => act({ do: 'policy', policy: { mode: v } }, 'Saved.'));
    s.append(make('b', name), make('span', ` ${note}`, 'mute')); l.append(i, s); return l;
  }));
  $('maxStep').value = state.policy.maxStep;
  $('locks').replaceChildren(...Object.keys(state.params).map((e) => {
    const l = make('label'), i = make('input'); Object.assign(i, { type: 'checkbox', checked: state.policy.locked.includes(e) });
    i.addEventListener('change', () => act({ do: 'policy', policy: { locked: i.checked ? [...state.policy.locked, e] : state.policy.locked.filter((x) => x !== e) } }, 'Saved.'));
    l.append(i, NAME[e]); return l;
  }));
  $('undo').disabled = !state.history.some((h) => h.kind !== 'reset');
  $('history').replaceChildren(...state.history.map((h) => {
    const what = h.changes.map((c) => `${c.label || 'Setting'}: ${rdUnit(c.from, c.unit)} to ${rdUnit(c.to, c.unit)}`).join('; ');
    const li = make('li', `${h.effect ? `${NAME[h.effect]}${h.level ? ` (${h.level})` : ''}. ` : ''}${what}`);
    li.append(make('div', `${h.why}, ${h.by === 'automatic' ? 'applied automatically' : 'by you'}, ${new Date(h.at * 1000).toLocaleString()}`, 'mute')); return li;
  }));
  if (!state.history.length) $('history').replaceChildren(make('p', 'No changes yet.', 'mute'));
  $('folder').textContent = `Marks and stored reels are kept in ${state.folder} on this PC.`;
}
function draw() { drawMarks(); drawNumbers(); drawRules(); }

for (const b of document.querySelectorAll('[data-tab]')) b.addEventListener('click', () => tab(b.dataset.tab));
$('level').addEventListener('change', drawNumbers);
$('maxStep').addEventListener('change', () => act({ do: 'policy', policy: { maxStep: $('maxStep').value } }, 'Saved.'));
$('undo').addEventListener('click', () => act({ do: 'undo' }, 'Last change undone.'));
$('resetNumbers').addEventListener('click', () => act({ do: 'reset' }, 'All detection numbers are back to the originals.'));
$('resetLook').addEventListener('click', () => { settings.look = { ...RD_LOOK_DEFAULTS }; chrome.storage.local.set({ settings }); drawLook(); say('Sliders reset.'); });
chrome.storage.onChanged.addListener((c) => {
  if (!c.settings) return;
  const next = rdMerge(c.settings.newValue), same = JSON.stringify(next) === JSON.stringify(settings);
  settings = next; if (!same) drawLook();
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
(async () => {
  settings = rdMerge((await chrome.storage.local.get('settings')).settings);
  $('level').value = settings.sensitivity;
  tab(['marks', 'look', 'numbers', 'rules'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'marks');
  drawLook();
  await chrome.runtime.sendMessage({ t: 'status' });      // wakes the connection
  await load();
})();
