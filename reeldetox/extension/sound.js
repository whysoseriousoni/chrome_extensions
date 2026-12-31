// Filters the reel's sound. Connected once per <video>, only after you have
// clicked in the page, because Chrome keeps audio processing silent until then.
let rdAudioContext = null;
const rdConnected = new WeakMap();
let rdClickModule = null;                 // null, 'loading', 'ready' or the reason it failed

class RdSound {
  constructor(video) { this.video = video; this.status = 'waiting for a click'; this.nodes = rdConnected.get(video) || null; if (this.nodes) this.status = 'on'; }
  static loadClickFilter(ctx) {
    rdClickModule = 'loading';
    const url = globalThis.chrome?.runtime?.getURL?.('click-filter.js') || '/click-filter.js';
    ctx.audioWorklet.addModule(url).then(() => { rdClickModule = 'ready'; }, (e) => { rdClickModule = `failed: ${e.name}`; });
  }
  connect() {
    if (this.nodes) return true;
    if (this.blocked) return false;
    const src = this.video.currentSrc || '';
    if (!src.startsWith('blob:') && !src.startsWith(location.origin)) {
      this.status = 'not possible for this reel (cross-site file)'; return false;
    }
    if (!navigator.userActivation?.hasBeenActive) return false;
    rdAudioContext ||= new AudioContext({ latencyHint: 'interactive' });
    const ctx = rdAudioContext;
    if (ctx.state !== 'running') { ctx.resume(); return false; }
    if (!rdClickModule) RdSound.loadClickFilter(ctx);
    if (rdClickModule === 'loading') return false;
    try {
      const source = ctx.createMediaElementSource(this.video);
      const shelf = new BiquadFilterNode(ctx, { type: 'highshelf', frequency: 3000, gain: 0 });
      const shelf2 = new BiquadFilterNode(ctx, { type: 'highshelf', frequency: 3800, gain: 0 });
      const dips = [2700, 4200, 6300].map((f) => new BiquadFilterNode(ctx, { type: 'peaking', frequency: f, Q: 1.1, gain: 0 }));
      const gain = new GainNode(ctx, { gain: 1 });
      const click = rdClickModule === 'ready' ? new AudioWorkletNode(ctx, 'rd-click-filter', { outputChannelCount: [2] }) : null;
      const chain = [source, ...(click ? [click] : []), shelf, shelf2, ...dips, gain, ctx.destination];
      for (let i = 1; i < chain.length; i++) chain[i - 1].connect(chain[i]);
      this.nodes = { shelves: [shelf, shelf2], dips, gain, click };
      rdConnected.set(this.video, this.nodes);
      this.status = click ? 'on' : `on, without the click filter (${rdClickModule})`;
      return true;
    } catch (e) {
      this.blocked = true; this.status = `could not connect: ${e.name}`; return false;
    }
  }
  apply(a) {
    if (!this.nodes && !this.connect()) return false;
    if (this.nodes.click) this.nodes.click.parameters.get('floor').value = a.click || 0;
    const now = rdAudioContext.currentTime, n = this.nodes;
    const key = `${a.gain}|${a.dipDb}|${a.shelfDb}`;
    if (key === this.key) return true;
    this.key = key;
    // Fast down, slower back up.
    const set = (param, value, down) => {
      param.cancelScheduledValues(now); param.setTargetAtTime(value, now, down ? 0.012 : 0.08);
    };
    set(n.gain.gain, a.gain, a.gain < n.gain.gain.value);
    for (const s of n.shelves) set(s.gain, a.shelfDb / 2, a.shelfDb / 2 < s.gain.value);
    for (const d of n.dips) set(d.gain, a.dipDb * 0.7, a.dipDb * 0.7 < d.gain.value);
    return true;
  }
  neutral() { if (this.nodes) this.apply({ gain: 1, dipDb: 0, shelfDb: 0, click: 0 }); }
}
