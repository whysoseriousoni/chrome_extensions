// Lowers clicks and ticks to the level of the sound around them.
// Works on single samples with a 6 ms look-ahead, so speech under a click
// loses only a few milliseconds. Does nothing while "floor" is 0.
class RdClickFilter extends AudioWorkletProcessor {
  static get parameterDescriptors() {
    return [{ name: 'floor', defaultValue: 0, minValue: 0, maxValue: 1, automationRate: 'k-rate' }];
  }
  constructor() {
    super();
    this.D = Math.round(sampleRate * 0.006);
    this.delay = [new Float32Array(this.D), new Float32Array(this.D)];
    this.want = new Float32Array(this.D).fill(1);
    this.i = 0; this.gain = 1; this.fast = 0; this.slow = 0; this.minAt = -1; this.min = 1;
    // Second-order high-pass at 2 kHz: clicks live there, most of the voice does not.
    const w = 2 * Math.PI * 2000 / sampleRate, q = Math.SQRT1_2, a = Math.sin(w) / (2 * q), c = Math.cos(w), n = 1 + a;
    this.b = [(1 + c) / 2 / n, -(1 + c) / n, (1 + c) / 2 / n]; this.a = [-2 * c / n, (1 - a) / n];
    this.x1 = this.x2 = this.y1 = this.y2 = 0;
    const k = (ms) => 1 - Math.exp(-1 / (sampleRate * ms / 1000));
    this.kFast = k(1.5); this.kUp = k(120); this.kDown = k(25); this.kAttack = k(0.5); this.kRelease = k(4);
  }
  process([input], [output], params) {
    const floor = params.floor[0], L = input[0], R = input[1] || L, n = output[0].length, D = this.D;
    if (!L) { for (const c of output) c.fill(0); this.fast = this.slow = 0; return true; }
    for (let s = 0; s < n; s++) {
      const x = (L[s] + R[s]) / 2;
      const y = this.b[0] * x + this.b[1] * this.x1 + this.b[2] * this.x2 - this.a[0] * this.y1 - this.a[1] * this.y2;
      this.x2 = this.x1; this.x1 = x; this.y2 = this.y1; this.y1 = y;
      const m = Math.abs(y);
      this.fast = m > this.fast ? m : this.fast + (m - this.fast) * this.kFast;
      this.slow += (this.fast - this.slow) * (this.fast > this.slow ? this.kUp : this.kDown);
      const base = this.slow + 1e-4;
      const need = floor > 0 && this.fast > 3 * base ? Math.max(floor, (floor < 0.01 ? 0.5 : 1.3) * base / this.fast) : 1;
      // Lowest gain needed anywhere in the next 6 ms.
      const i = this.i;
      this.want[i] = need;
      if (need <= this.min) { this.min = need; this.minAt = i; }
      else if (this.minAt === i) {
        this.min = 1;
        for (let j = 1; j <= D; j++) { const w = this.want[(i + j) % D]; if (w <= this.min) { this.min = w; this.minAt = (i + j) % D; } }
      }
      this.gain += (this.min - this.gain) * (this.min < this.gain ? this.kAttack : this.kRelease);
      for (let c = 0; c < output.length; c++) {
        const d = this.delay[c] || this.delay[0], out = d[i];
        d[i] = c ? R[s] : L[s];
        output[c][s] = out * this.gain;
      }
      this.i = (i + 1) % D;
    }
    return true;
  }
}
registerProcessor('rd-click-filter', RdClickFilter);
