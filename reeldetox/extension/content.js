// Finds every reel player on the page and applies the engine's instructions.
(() => {
  let settings = rdMerge(), port = null, engine = { connected: false };
  const streams = new Map();      // id -> what we know about one reel
  const byUrl = new Map();
  const players = new Map();      // <video> -> Player
  const RD_PICTURE = new Set(['flash', 'cuts', 'motion', 'split']);
  let marker = null;
  let watched = 0, breakAt = null;      // breakAt: the player showing the break card

  const stream = (id) => {
    if (!streams.has(id)) {
      streams.set(id, { id, chunks: 0, bytes: 0, mimes: new Set(), firstAt: performance.now(), analysis: null, error: null });
      if (streams.size > 60) streams.delete(streams.keys().next().value);
    }
    return streams.get(id);
  };

  // ---- talk to the background script
  function connect() {
    try { port = chrome.runtime.connect({ name: 'reel' }); } catch { port = null; return; }   // extension was reloaded
    port.onMessage.addListener((m) => {
      if (m.t === 'status') engine = m;
      if (m.t === 'analysis') { const s = streams.get(m.stream); if (s) { s.analysis = m; s.answerAt ??= performance.now(); } }
      if (m.t === 'studio') { const w = waiting.get(m.n); waiting.delete(m.n); if (m.error) w?.no(new Error(m.error)); else w?.ok(m.data); }
      if (m.t === 'fileError') { const s = streams.get(m.stream); if (s) s.error = m.error; }
    });
    port.onDisconnect.addListener(() => { port = null; engine = { connected: false }; setTimeout(connect, 1000); });
  }
  // Requests to the review tool. "stream" is resolved by the background script.
  const waiting = new Map(); let nextAsk = 1;
  function ask(msg) {
    return new Promise((ok, no) => {
      const n = nextAsk++; waiting.set(n, { ok, no });
      send({ t: 'studio', n, msg });
      setTimeout(() => { if (waiting.delete(n)) no(new Error('The engine did not answer. Is start.bat open?')); }, 120000);
    });
  }
  const send = (m) => { try { port?.postMessage(m); } catch { /* reconnecting */ } };
  function encode(buf) {
    const a = new Uint8Array(buf);
    if (a.toBase64) return a.toBase64();
    let s = '';
    for (let i = 0; i < a.length; i += 32768) s += String.fromCharCode(...a.subarray(i, i + 32768));
    return btoa(s);
  }
  window.addEventListener('message', (e) => {
    const m = e.data;
    if (e.source !== window || !m || m.__reeldetox !== 1) return;
    const s = stream(m.stream);
    if (m.t === 'open') { s.url = m.url; byUrl.set(m.url, m.stream); }
    if (m.t === 'chunk') {
      s.chunks++; s.bytes += m.bytes.byteLength; s.mimes.add(m.mime);
      if (settings.enabled) send({ t: 'chunk', stream: m.stream, track: m.track, mime: m.mime, offset: m.offset, abort: m.abort, b64: encode(m.bytes) });
    }
    if (m.t === 'end') { s.ended = true; if (settings.enabled) send({ t: 'end', stream: m.stream }); }
  });

  // ---- one per <video>
  class Player {
    constructor(video) {
      this.video = video; this.picture = null; this.sound = new RdSound(video);
      this.src = null; this.lastT = 0; this.played = 0; this.released = false; this.lead = null;
      for (const n of ['playing', 'loadstart', 'emptied', 'seeked']) video.addEventListener(n, () => this.resolve());
      video.addEventListener('playing', () => this.maybeHold());
      this.resolve();
    }
    resolve() {
      const src = this.video.currentSrc || this.video.src;
      if (!src || src === this.src) return;
      this.src = src; this.released = false; this.holding = false; this.counted = false; this.dismissed = false;
      this.played = 0; this.lastT = 0; this.lead = null; this.stopped = false; this.showCard(null);
      if (breakAt === this) { breakAt = null; watched = 0; }
      if (src.startsWith('blob:')) this.id = byUrl.get(src) || null;
      else {
        this.id = `file:${src.split('?')[0]}`;
        if (!streams.has(this.id) && settings.enabled) { stream(this.id).mimes.add('plain file'); send({ t: 'file', stream: this.id, url: src }); }
      }
      if (this.picture) { this.picture.destroy(); this.picture = null; }
    }
    get info() { return this.id ? streams.get(this.id) : null; }
    checkedTo() { return this.info?.analysis?.analysedUntil || 0; }

    maybeHold() {
      const v = this.video;
      if (!settings.enabled || !settings.waitForCheck || this.released || this.holding || !engine.connected || !this.info || this.info.error) return;
      const ready = () => this.checkedTo() >= Math.min((v.duration || 1e9) - 0.3, v.currentTime + settings.lookAhead);
      if (ready()) { this.released = true; return; }
      this.holding = true; v.pause();
      const began = performance.now();
      const poll = () => {
        if (!this.holding) return;
        if (ready() || performance.now() - began > settings.lookAhead * 1000 || !engine.connected) {
          this.holding = false; this.released = true; this.held = Math.round(performance.now() - began);
          v.play().catch(() => {});
        } else setTimeout(poll, 40);
      };
      poll();
    }

    tick(dt) {
      const v = this.video;
      if (!v.isConnected) return this.destroy();
      if (!settings.enabled || this.original) { this.picture?.hide(); this.sound.neutral(); this.label([]); return; }
      const r = v.getBoundingClientRect();
      const visible = r.width > 80 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
      if (!visible) {                                       // free the graphics context
        if (this.picture) { this.picture.destroy(); this.picture = null; }
        this.sound.neutral(); return;
      }
      if (v.readyState < 2) { this.picture?.hide(); return; }
      if (!v.paused) {
        this.played += dt;
        if (!this.counted && this.played > 2 && v.duration < 600) { this.counted = true; watched++; }
      }
      const t = v.currentTime, a = this.info?.analysis, checked = this.checkedTo() > t;
      if (!v.paused && a && !a.ended) this.lead = Math.min(this.lead ?? 1e9, this.checkedTo() - t);
      const want = rdTargets(a?.events || [], t, settings.modes, checked, settings.look);
      this.now = want.labels;
      // Copy frames only around a visual effect, starting 0.5 s early so the
      // smoothing already knows what the picture looked like before it.
      const soon = (e) => settings.modes[e.type] !== 'allow' && t > e.start - 0.5 - settings.look.early && t < e.end + 0.5 + settings.look.ease * 3;
      const events = (a?.events || []).filter((e) => RD_PICTURE.has(e.type) && soon(e));
      want.picture.cover = events.some((e) => e.type === 'flash');
      const near = events.length > 0 || (!checked && settings.modes.flash !== 'allow');
      if (near && !(v.paused && !this.picture)) {
        this.picture ||= new RdRenderer(v);
        this.showing = this.picture.draw(want.picture);
        if (this.picture.failed) this.fallback(want.picture);
      } else if (this.picture && !v.paused) {
        if (this.picture.neutral || this.picture.failed) this.picture.hide(); else this.picture.draw(want.picture);
      }
      if (!v.paused && !v.muted) this.sound.apply(want.sound);
      this.overload(a, t, want.labels);
      this.stopAtEnd(t);
      this.label(want.labels);
      this.markButton();
      this.lastT = t;
    }
    // If the picture cannot be copied, plain CSS filters still take the edge off.
    fallback(p) {
      const f = [];
      if (p.smooth && this.info?.analysis) f.push('contrast(0.45) brightness(0.6)');
      if (p.gray) f.push(`grayscale(${p.gray})`);
      this.video.style.filter = f.join(' ');
    }
    stopAtEnd(t) {
      const v = this.video;
      if (!settings.stopReplay || v.paused || !(v.duration > 1)) return;
      if (this.stopped) {                                    // you chose to watch it again
        if (t < v.duration - 0.6) this.stopped = false;
        return;
      }
      const wrapped = t < 0.6 && this.lastT > v.duration - 0.6;
      if (wrapped || (v.loop && t > v.duration - 0.12)) { v.pause(); this.stopped = true; }
    }
    overload(a, t, labels) {
      const mode = settings.modes.overload, o = a?.overload;
      if (!o || mode === 'allow' || this.dismissed) return;
      if (mode === 'soften') { if (t >= o.at - 0.5) labels.push('overload'); return; }
      if (!this.card && t >= o.at - 1) {
        this.video.pause();
        const names = o.types.map((k) => RD_EFFECTS.find((e) => e[0] === k)[1].toLowerCase());
        this.showCard(`This reel combines ${names.slice(0, -1).join(', ')} and ${names.at(-1)}.`, 'Watch filtered', () => {
          this.dismissed = true; this.video.play().catch(() => {});
        });
      }
    }
    showCard(text, button, onClick) {
      this.card?.remove(); this.card = null;
      if (!text || !this.video.parentNode) return;
      const v = this.video, d = this.card = document.createElement('div');
      d.dataset.reeldetox = 'card';
      d.style.cssText = `position:absolute;left:${v.offsetLeft}px;top:${v.offsetTop}px;width:${v.offsetWidth}px;height:${v.offsetHeight}px;`
        + 'z-index:2147483000;background:#15171a;color:#eef0f2;display:flex;flex-direction:column;gap:20px;align-items:center;'
        + 'justify-content:center;text-align:center;font:16px/1.5 system-ui,sans-serif;padding:32px;box-sizing:border-box';
      const p = document.createElement('div'); p.textContent = text; p.style.maxWidth = '28ch';
      const b = document.createElement('button'); b.textContent = button;
      b.style.cssText = 'font:600 15px system-ui,sans-serif;padding:10px 18px;border-radius:8px;border:1px solid #6d757d;background:transparent;color:inherit;cursor:pointer';
      for (const n of ['click', 'pointerdown', 'mousedown']) d.addEventListener(n, (e) => e.stopPropagation());
      b.addEventListener('click', (e) => { e.preventDefault(); this.showCard(null); onClick(); });
      d.append(p, b); v.parentNode.append(d);
    }
    label(kinds) {
      // Keep each name up for a moment, so short clicks do not make the label flicker.
      const now = performance.now(); this.shown ||= new Map();
      if (!kinds.length && !settings.enabled) this.shown.clear();
      for (const k of kinds) this.shown.set(k, now);
      for (const [k, at] of this.shown) if (now - at > 1200) this.shown.delete(k);
      const names = [...this.shown.keys()].map((k) => RD_EFFECTS.find((e) => e[0] === k)[1]);
      const text = !settings.showLabel ? '' : names.join(' · ');
      if (text === (this.pill?.textContent || '') && (!text || this.pill.isConnected)) return;
      if (!text) { this.pill?.remove(); this.pill = null; return; }
      if (!this.pill?.isConnected) {
        this.pill = document.createElement('div'); this.pill.dataset.reeldetox = 'label';
        this.pill.style.cssText = 'position:absolute;pointer-events:none;z-index:2147482999;font:600 12px/1 system-ui,sans-serif;'
          + 'color:#fff;background:rgba(20,22,25,.78);padding:7px 10px;border-radius:6px;max-width:80%';
        this.video.parentNode.append(this.pill);
      }
      this.pill.style.left = `${this.video.offsetLeft + 12}px`; this.pill.style.top = `${this.video.offsetTop + 12}px`;
      this.pill.textContent = text;
    }
    markButton() {
      if (!settings.showMark || !engine.connected) { this.mark?.remove(); this.mark = null; return; }
      if (!this.mark?.isConnected) {
        const b = this.mark = document.createElement('button'); b.dataset.reeldetox = 'mark'; b.textContent = 'Mark';
        b.title = 'Mark a problem in this reel (Alt+M)';
        b.style.cssText = 'position:absolute;z-index:2147482998;font:600 12px/1 system-ui,sans-serif;color:#fff;background:rgba(20,22,25,.62);'
          + 'border:0;border-radius:6px;padding:7px 10px;cursor:pointer';
        for (const n of ['pointerdown', 'mousedown', 'mouseup']) b.addEventListener(n, (e) => e.stopPropagation());
        b.addEventListener('click', (e) => { e.stopPropagation(); e.preventDefault(); openMarker(this); });
        this.video.parentNode.append(b);
      }
      const left = `${this.video.offsetLeft + 12}px`, top = `${this.video.offsetTop + 44}px`;
      if (this.mark.style.left !== left) this.mark.style.left = left;
      if (this.mark.style.top !== top) this.mark.style.top = top;
    }
    destroy() {
      this.mark?.remove();
      this.picture?.destroy(); this.card?.remove(); this.pill?.remove(); players.delete(this.video);
      if (breakAt === this) { breakAt = null; watched = 0; }
    }
    report() {
      const v = this.video, s = this.info;
      return { source: !this.src ? 'none' : this.src.startsWith('blob:') ? 'streamed' : 'plain file',
        captured: !!s && (s.chunks > 0 || !this.src.startsWith('blob:')), chunks: s?.chunks, megabytes: s && +(s.bytes / 1e6).toFixed(2),
        formats: s && [...s.mimes], captureError: s?.error, size: `${v.videoWidth}x${v.videoHeight}`, duration: +(v.duration || 0).toFixed(2),
        position: +v.currentTime.toFixed(2), heldMs: this.held ?? 0, smallestLeadSeconds: this.lead == null ? null : +this.lead.toFixed(2),
        firstAnswerMs: s?.answerAt ? Math.round(s.answerAt - s.firstAt) : null,
        picture: this.picture ? this.picture.failed || 'ok' : 'not started', sound: this.sound.status,
        analysis: s?.analysis && (({ t, op, stream, ...rest }) => rest)(s.analysis) };
    }
  }

  function current() {
    const all = [...players.values()].filter((p) => p.src && p.video.isConnected);
    const middle = (p) => { const r = p.video.getBoundingClientRect(); return Math.abs((r.top + r.bottom - innerHeight) / 2); };
    return all.find((p) => !p.video.paused) || all.sort((a, b) => middle(a) - middle(b))[0];
  }
  function openMarker(p = current()) {
    if (!p || marker) return false;
    const events = p.info?.analysis?.events || [];
    marker = new RdMarker(p, [...new Set(p.now || [])].filter((k) => k !== 'overload'), [...new Set(events.map((e) => e.type))], settings, {
      save: (mark) => ask({ do: 'mark', stream: p.id, mark }), accept: (id) => ask({ do: 'accept', id }),
      undo: () => ask({ do: 'undo' }), brief: (id) => ask({ do: 'brief', id }),
      openReview: () => send({ t: 'openReview' }), compare: (on) => { p.original = on; }, close: () => { marker = null; },
    });
    return true;
  }

  function breakCard() {
    if (!settings.breakEvery || breakAt || watched < settings.breakEvery) return;
    const p = [...players.values()].find((x) => !x.video.paused && x.played > 0.3 && !x.counted);
    if (!p) return;
    breakAt = p; p.video.pause();
    p.showCard(`That was ${watched} reels. Good moment to stop?`, 'Keep watching', () => {
      watched = 0; breakAt = null; p.video.play().catch(() => {});
    });
  }

  // ---- main loop
  let last = performance.now();
  function loop(now) {
    const dt = Math.min(0.25, (now - last) / 1000); last = now;
    for (const p of [...players.values()]) { try { p.tick(dt); } catch (e) { p.fault = String(e); } }
    if (settings.enabled) breakCard();
    requestAnimationFrame(loop);
  }
  function scan() {
    for (const v of document.querySelectorAll('video')) {
      if (!players.has(v)) players.set(v, new Player(v)); else players.get(v).resolve();
    }
  }
  chrome.storage.local.get('settings').then((r) => { settings = rdMerge(r.settings); });
  chrome.storage.onChanged.addListener((c) => { if (c.settings) settings = rdMerge(c.settings.newValue); });
  chrome.runtime.onMessage.addListener((m, _s, reply) => {
    if (window !== top) return;
    if (m.t === 'mark') { reply(openMarker()); return; }
    if (m.t !== 'report') return;
    const seen = [...players.values()].filter((p) => p.src);
    const main = seen.find((p) => !p.video.paused) || seen.sort((a, b) => b.played - a.played)[0];
    reply({ page: location.pathname, engine, watched, settings, streamsSeen: streams.size, videosOnPage: seen.length,
            fault: main?.fault, reel: main ? main.report() : null });
  });
  connect();
  const start = () => {
    new MutationObserver(scan).observe(document.documentElement, { childList: true, subtree: true });
    setInterval(scan, 700); scan(); requestAnimationFrame(loop);
  };
  start();
})();
