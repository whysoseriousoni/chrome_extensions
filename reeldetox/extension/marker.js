// The "Mark a problem" panel shown over Instagram. Lives in its own shadow root
// so Instagram's styles and keyboard shortcuts do not reach it.
const RD_VERDICTS = [
  ['missed', 'Should have been filtered'], ['wrong', 'Should not have been filtered'],
  ['weak', 'Filter too weak'], ['strong', 'Filter too strong'],
  ['good', 'This reel is filtered just right'], ['idea', 'Idea for something new'],
];
const rdUnit = (v, unit) => `${v}${unit === 'share' ? '' : unit ? (unit === '%' ? '%' : ` ${unit}`) : ''}`;

// Plain-language version of a suggestion. Shared by the panel and the review page.
function rdDescribe(mark) {
  const s = mark.suggestion || {}, name = RD_EFFECTS.find((e) => e[0] === mark.effect)?.[1] || 'New idea';
  if (s.kind === 'threshold') {
    const what = s.changes.map((c) => `${c.label.toLowerCase()}: ${rdUnit(c.from, c.unit)} to ${rdUnit(c.to, c.unit)}`).join('; ');
    const broken = s.broken.length, n = s.checkedMarks;
    return { title: `Change ${name.toLowerCase()}, ${what}.`,
      detail: `Tested on ${s.checkedReels} saved reel${s.checkedReels === 1 ? '' : 's'}. This moment comes out right`
        + (n ? broken ? `, but ${broken} of your ${n} related earlier mark${n === 1 ? '' : 's'} would go wrong.` : `, and your related earlier marks stay right.` : '.')
        + ` Filtered time in those reels goes from ${s.filteredBefore} s to ${s.filteredAfter} s.`,
      warn: broken > 0, canApply: true };
  }
  if (s.kind === 'look') return { title: `${name}: ${s.label.toLowerCase()} ${rdUnit(s.from, s.unit)} to ${rdUnit(s.to, s.unit)}.`, detail: 'Changes how strongly Soften acts, in every reel.', canApply: true };
  if (s.kind === 'mode') return { title: `Switch ${name.toLowerCase()} from ${s.from} to ${s.to}.`, detail: s.reason || 'The strength slider is already at its end.', canApply: true };
  if (s.kind === 'code') return { title: 'This needs a code change.', detail: s.reason, code: true };
  return { title: mark.verdict === 'good' ? 'Saved as a good example.' : 'Nothing to change.', detail: s.reason || '' };
}

class RdMarker {
  // api: { save(mark), accept(id), undo(), brief(id), openReview(), compare(on), close() }
  constructor(player, active, effectsHere, settings, api) {
    this.v = player.video; this.settings = settings; this.api = api;
    const t = this.v.currentTime;
    this.host = document.createElement('div'); this.host.dataset.reeldetox = 'marker';
    this.host.style.cssText = 'all:initial;position:fixed;right:16px;bottom:16px;z-index:2147483600';
    for (const n of ['keydown', 'keyup', 'keypress', 'click', 'pointerdown', 'mousedown', 'focusin', 'wheel']) {
      this.host.addEventListener(n, (e) => { if (n === 'keydown' && e.key === 'Escape') this.close(); e.stopPropagation(); });
    }
    const root = this.root = this.host.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>
      :host{color-scheme:light dark}
      *{box-sizing:border-box}
      .p{--bg:#fbfbfa;--fg:#1c2024;--mute:#5d666e;--line:#d3d7da;--on:#0b6b5d;--onfg:#fff;--warn:#9a3412;
        width:340px;max-height:calc(100vh - 32px);overflow:auto;background:var(--bg);color:var(--fg);
        font:14px/1.4 system-ui,sans-serif;border:1px solid var(--line);border-radius:10px;padding:14px 16px 16px;box-shadow:0 8px 30px rgba(0,0,0,.28)}
      @media (prefers-color-scheme:dark){.p{--bg:#17191c;--fg:#eceef0;--mute:#a2abb3;--line:#3a4046;--on:#59c2ae;--onfg:#0c1f1b;--warn:#fdba74}}
      h2{font-size:16px;margin:0} header{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
      label{display:block;margin-top:10px;font-weight:600} .r{display:flex;gap:8px;align-items:end}.r>label{flex:1}
      select,input,textarea,button{font:inherit;color:inherit;background:transparent;border:1px solid var(--line);border-radius:6px;padding:6px 8px}
      select,input,textarea{width:100%;margin-top:4px;font-weight:400} option{color:#1c2024;background:#fff}
      textarea{height:58px;resize:vertical} button{cursor:pointer}
      :focus-visible{outline:2px solid var(--on);outline-offset:1px}
      .main{background:var(--on);color:var(--onfg);border-color:var(--on);font-weight:600}
      .b{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap} .x{border:0;font-size:18px;line-height:1;padding:4px 8px}
      p{margin:8px 0 0} .m{color:var(--mute)} .warn{color:var(--warn)} [hidden]{display:none!important}
      button:disabled{opacity:.55;cursor:default}
    </style><div class="p" role="dialog" aria-label="Mark a problem">
      <header><h2>Mark a problem</h2><button class="x" id="close" aria-label="Close">×</button></header>
      <div id="form">
        <label>What is wrong?<select id="verdict"></select></label>
        <label id="effectRow">Which effect?<select id="effect"></select></label>
        <div class="r" id="times">
          <label>From (s)<input id="start" type="number" min="0" step="0.1"></label>
          <label>To (s)<input id="end" type="number" min="0" step="0.1"></label>
        </div>
        <div class="b" id="tools"><button id="setStart">From = now</button><button id="setEnd">To = now</button><button id="play">Play this part</button><button id="compare" aria-pressed="false">Show original</button></div>
        <label>What should happen instead? (optional)<textarea id="note"></textarea></label>
        <div class="b"><button class="main" id="save">Save and suggest</button></div>
      </div>
      <div id="result" hidden></div>
      <p id="msg" class="m" role="status"></p></div>`;
    const $ = this.$ = (id) => root.getElementById(id);
    const fill = (el, list) => { for (const [v, n] of list) el.append(new Option(n, v)); };
    fill($('verdict'), RD_VERDICTS);
    fill($('effect'), RD_EFFECTS.filter((e) => e[0] !== 'overload').map((e) => [e[0], e[1]]));
    if (active.length) { $('verdict').value = 'wrong'; $('effect').value = active[0]; }
    $('start').value = Math.max(0, t - 2).toFixed(1); $('end').value = Math.max(0.5, t).toFixed(1);
    const sync = () => {
      const k = $('verdict').value;
      $('effectRow').hidden = k === 'good' || k === 'idea'; $('times').hidden = $('tools').hidden = k === 'good';
      if (['wrong', 'weak', 'strong'].includes(k) && active.length) $('effect').value = active[0];
      else if (['wrong', 'weak', 'strong'].includes(k) && effectsHere.length && !effectsHere.includes($('effect').value)) $('effect').value = effectsHere[0];
    };
    $('verdict').addEventListener('change', sync); sync();
    $('setStart').addEventListener('click', () => { $('start').value = this.v.currentTime.toFixed(1); });
    $('setEnd').addEventListener('click', () => { $('end').value = this.v.currentTime.toFixed(1); });
    $('play').addEventListener('click', () => this.playPart());
    $('compare').addEventListener('click', () => {
      const on = $('compare').getAttribute('aria-pressed') !== 'true';
      $('compare').setAttribute('aria-pressed', on); $('compare').textContent = on ? 'Show filtered' : 'Show original';
      api.compare(on); if (!$('times').hidden) this.playPart();
    });
    $('close').addEventListener('click', () => this.close());
    $('save').addEventListener('click', () => this.save());
    document.documentElement.append(this.host);
    this.v.pause(); $('verdict').focus();
  }
  playPart() {
    const a = +this.$('start').value, b = +this.$('end').value;
    clearInterval(this.timer); this.v.currentTime = a; this.v.play().catch(() => {});
    this.timer = setInterval(() => { if (this.v.currentTime >= b || this.v.currentTime < a - 0.5) { this.v.pause(); clearInterval(this.timer); } }, 30);
  }
  async save() {
    const $ = this.$, verdict = $('verdict').value, effect = ['good', 'idea'].includes(verdict) ? null : $('effect').value;
    const start = verdict === 'good' ? 0 : +$('start').value, end = verdict === 'good' ? Math.max(0.5, this.v.duration || 1) : +$('end').value;
    if (!(end > start)) { $('msg').textContent = '“To” must be later than “From”.'; return; }
    if (verdict === 'idea' && !$('note').value.trim()) { $('msg').textContent = 'Describe the idea in a few words first.'; $('note').focus(); return; }
    $('save').disabled = true; $('msg').textContent = 'Testing changes on your saved reels…';
    const mark = { verdict, effect, start, end, note: $('note').value.trim(), page: location.pathname, mode: effect && this.settings.modes[effect] };
    if (verdict === 'weak' || verdict === 'strong') mark.look = rdLookSuggestion(effect, verdict, this.settings);
    try { this.show(await this.api.save(mark)); $('msg').textContent = ''; } catch (e) { $('msg').textContent = String(e.message || e); $('save').disabled = false; }
  }
  show(mark) {
    const $ = this.$, d = rdDescribe(mark), box = $('result'); $('form').hidden = true; box.hidden = false; box.replaceChildren();
    const el = (tag, text, cls) => { const x = document.createElement(tag); x.textContent = text; if (cls) x.className = cls; box.append(x); return x; };
    const applied = mark.status === 'applied';
    el('strong', applied ? `Applied: ${d.title}` : d.title); el('p', d.detail, d.warn ? 'warn' : 'm');
    const row = document.createElement('div'); row.className = 'b'; box.append(row);
    const button = (text, fn, main) => {
      const b = document.createElement('button'); b.textContent = text; if (main) b.className = 'main';
      b.addEventListener('click', async () => { b.disabled = true; try { await fn(b); } catch (e) { $('msg').textContent = String(e.message || e); b.disabled = false; } });
      row.append(b);
    };
    if (applied) button('Undo', async () => { await this.api.undo(); $('msg').textContent = 'Undone.'; });
    else if (d.canApply) button('Apply', async () => { this.show(await this.api.accept(mark.id)); }, true);
    if (d.code) button('Copy brief for Claude', async (b) => { await navigator.clipboard.writeText(await this.api.brief(mark.id)); b.textContent = 'Copied'; }, true);
    button('Open review page', async () => this.api.openReview());
    button('Close', async () => this.close());
  }
  close() { clearInterval(this.timer); this.api.compare(false); this.host.remove(); this.api.close(); }
}
