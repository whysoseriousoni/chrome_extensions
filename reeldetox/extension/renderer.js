// Draws a filtered copy of the reel on a canvas directly above the video.
const RD_VERT = `#version 300 es
in vec2 p; out vec2 uv; void main(){ uv = p*0.5+0.5; gl_Position = vec4(p,0.,1.); }`;
const RD_COMMON = `#version 300 es
precision highp float; in vec2 uv; out vec4 o;
vec3 lin(vec3 c){ return mix(c/12.92, pow((c+0.055)/1.055, vec3(2.4)), step(0.04045, c)); }
vec3 srgb(vec3 c){ c=clamp(c,0.,1.); return mix(c*12.92, 1.055*pow(c, vec3(1./2.4))-0.055, step(0.0031308, c)); }
`;
// Pass 1: small linear-light copy, eased over time.
const RD_LOW = RD_COMMON + `
uniform sampler2D cur, last; uniform float a, lod;
void main(){
  vec3 s = vec3(0.); vec2 px = vec2(1.)/vec2(textureSize(cur,0));
  float r = exp2(lod);
  for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++)
    s += lin(textureLod(cur, uv+vec2(x,y)*px*r*0.5, max(lod-1.,0.)).rgb);
  o = vec4(mix(texture(last, uv).rgb, s/9., a), 1.);
}`;
// Pass 2: full picture.
const RD_MAIN = RD_COMMON + `
uniform sampler2D cur, hold, low, eased;
uniform float smooth_, dim, gray, holdMix, scale, blurLod; uniform vec2 fit;
uniform vec4 region; uniform float regionMode, regionDim;   // 0 none, 1 blur, 2 cover
vec3 soft(sampler2D t, vec2 v){
  vec3 s = vec3(0.); vec2 px = exp2(blurLod)/vec2(textureSize(t,0));
  for(int y=-2;y<=2;y++) for(int x=-2;x<=2;x++) s += textureLod(t, v+vec2(x,y)*px, blurLod).rgb;
  return s/25.;
}
void main(){
  vec2 v = (uv-0.5)*fit/scale + 0.5;
  bool outside = any(lessThan(v, vec2(0.))) || any(greaterThan(v, vec2(1.)));
  vec2 full = (uv-0.5)*fit+0.5;
  if(outside && (any(lessThan(full, vec2(0.))) || any(greaterThan(full, vec2(1.))))) { o = vec4(0.); return; }
  vec3 c;
  if(outside){
    c = texture(eased, vec2(full.x, 1.-full.y)).rgb*0.12;
  } else {
    vec2 tv = vec2(v.x, 1.-v.y);                 // video rows run top to bottom
    vec3 s = texture(cur, tv).rgb, h = texture(hold, tv).rgb;
    bool inR = regionMode>0. && tv.x>=region.x && tv.x<=region.z && tv.y>=region.y && tv.y<=region.w;
    if(inR && regionMode>1.5) { o = vec4(0.07,0.07,0.08,1.); return; }
    if(inR){ s = soft(cur, tv)*regionDim; h = soft(hold, tv)*regionDim; }
    c = lin(mix(s, h, holdMix));
    vec3 d = texture(eased, tv).rgb - texture(low, tv).rgb;
    c += smooth_*d*(inR?0.3:1.);
    c = clamp(c, 0., 1.);
  }
  float g = dot(c, vec3(0.2126,0.7152,0.0722));
  o = vec4(srgb(mix(c, vec3(g), gray)*dim), 1.);
}`;

class RdRenderer {
  constructor(video) {
    this.video = video;
    this.canvas = document.createElement('canvas');
    this.canvas.dataset.reeldetox = 'picture';
    Object.assign(this.canvas.style, { position: 'absolute', pointerEvents: 'none',
      visibility: 'hidden', margin: 0, padding: 0, border: 0 });
    this.failed = null;
    this.state = { dim: 1, gray: 0, smooth: 0, scale: 1 };
    this.time = -1; this.clock = 0; this.fadeStart = -1; this.fresh = true;
    const gl = this.gl = this.canvas.getContext('webgl2', { premultipliedAlpha: false, alpha: true, preserveDrawingBuffer: false });
    if (!gl) { this.failed = 'WebGL2 is not available'; return; }
    this.canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); this.failed = 'graphics context lost'; });
    try { this.setup(); } catch (e) { this.failed = String(e.message || e); }
  }
  setup() {
    const gl = this.gl;
    const program = (fs) => {
      const p = gl.createProgram();
      for (const [type, src] of [[gl.VERTEX_SHADER, RD_VERT], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
      }
      gl.bindAttribLocation(p, 0, 'p'); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const u = {};
      for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
        const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n);
      }
      return { p, u };
    };
    this.low = program(RD_LOW); this.main = program(RD_MAIN);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    const float = gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float');
    const tex = (min, w, h, half) => {
      const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, min);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (w) gl.texImage2D(gl.TEXTURE_2D, 0, half ? gl.RGBA16F : gl.RGBA8, w, h, 0, gl.RGBA, half ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, null);
      return t;
    };
    const target = () => {
      const t = tex(gl.LINEAR, 32, 56, !!float), f = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, f);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
      return { t, f };
    };
    this.frames = [0, 1, 2].map(() => tex(gl.LINEAR_MIPMAP_LINEAR, 1, 1));  // current, previous, held
    this.lowNow = target(); this.easeA = target(); this.easeB = target();
  }
  place() {
    const v = this.video, c = this.canvas;
    if (c.parentNode !== v.parentNode) {
      if (!v.parentNode) return false;
      v.after(c);
    }
    const w = v.offsetWidth, h = v.offsetHeight;
    if (!w || !h || !v.videoWidth) return false;
    const key = [v.offsetLeft, v.offsetTop, w, h, v.videoWidth, v.videoHeight].join();
    if (key !== this.key) {
      this.key = key;
      const cs = getComputedStyle(v), r = Math.min(devicePixelRatio || 1, 1.5);
      Object.assign(c.style, { left: `${v.offsetLeft}px`, top: `${v.offsetTop}px`, width: `${w}px`,
        height: `${h}px`, borderRadius: cs.borderRadius, transform: cs.transform, zIndex: cs.zIndex });
      c.width = Math.round(w * r); c.height = Math.round(h * r);
      const box = w / h, vid = v.videoWidth / v.videoHeight;
      const cover = cs.objectFit === 'cover', fill = cs.objectFit === 'fill';
      const wide = box > vid;
      this.fit = fill ? [1, 1] : wide === cover ? [1, vid / box] : [box / vid, 1];
    }
    return true;
  }
  bind(unit, t, loc) {
    const gl = this.gl;
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t); gl.uniform1i(loc, unit);
  }
  // p: targets from effects.js. p.cover keeps the canvas up even when it changes nothing,
  // so a browser stall freezes the filtered picture instead of exposing the raw video.
  // Returns true when the filtered picture is showing.
  draw(p) {
    const gl = this.gl, v = this.video;
    if (this.failed) return false;
    if (v.readyState < 2 || !this.place()) return false;
    const now = performance.now() / 1000, t = v.currentTime;
    const dt = Math.min(0.1, Math.max(0.001, now - this.clock)); this.clock = now;
    const jumped = Math.abs(t - this.time) > 0.5 || t < this.time;
    const moved = t !== this.time;
    if (moved || this.fresh) {
      const cut = !jumped && p.fade && p.cutTimes.some((c) => c > this.time - 0.001 && c <= t + 0.001);
      // Rotate textures; on a cut, keep the last picture of the old scene.
      const [a, b, held] = this.frames;
      this.frames = cut ? [held, b, a] : [b, a, held];
      if (cut) { this.fadeStart = now; this.fadeLen = p.fade; }
      gl.bindTexture(gl.TEXTURE_2D, this.frames[0]);
      try {
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, v);
      } catch (e) { this.failed = `cannot read this video: ${e.name}`; this.canvas.style.visibility = 'hidden'; return false; }
      gl.generateMipmap(gl.TEXTURE_2D);
    }
    const lod = Math.max(0, Math.log2(v.videoWidth / 32));
    const pass = (to, last, a) => {
      gl.useProgram(this.low.p); gl.bindFramebuffer(gl.FRAMEBUFFER, to.f); gl.viewport(0, 0, 32, 56);
      this.bind(0, this.frames[0], this.low.u.cur); this.bind(1, last.t, this.low.u.last);
      gl.uniform1f(this.low.u.a, a); gl.uniform1f(this.low.u.lod, lod);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    pass(this.lowNow, this.easeB, 1);
    const track = p.smooth ? 1 - Math.exp(-dt / p.tau) : 1 - Math.exp(-dt / 0.05);
    pass(this.easeA, this.easeB, jumped || this.fresh ? 1 : track);
    [this.easeA, this.easeB] = [this.easeB, this.easeA];
    this.fresh = false; this.time = t;

    // Ease the look in and out so the filter itself is not a sudden change.
    const s = this.state, k = 1 - Math.exp(-dt / (p.ease || 0.15));
    for (const n of ['dim', 'gray', 'scale']) s[n] += (p[n] - s[n]) * k;
    s.smooth = p.smooth > s.smooth ? p.smooth : s.smooth + (p.smooth - s.smooth) * k;
    const holdMix = this.fadeStart < 0 ? 0 : Math.max(0, 1 - (now - this.fadeStart) / (this.fadeLen || 0.35));
    const show = p.cover || p.region || holdMix > 0 || s.smooth > 0.02 || s.gray > 0.02 || s.dim < 0.98 || s.scale < 0.985;
    if (show) {
      const u = this.main.u, r = p.region;
      gl.useProgram(this.main.p); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      this.bind(0, this.frames[0], u.cur); this.bind(1, this.frames[2], u.hold);
      this.bind(2, this.lowNow.t, u.low); this.bind(3, this.easeB.t, u.eased);
      gl.uniform1f(u.smooth_, s.smooth); gl.uniform1f(u.dim, s.dim); gl.uniform1f(u.gray, s.gray);
      gl.uniform1f(u.scale, s.scale); gl.uniform1f(u.holdMix, holdMix); gl.uniform2fv(u.fit, this.fit);
      gl.uniform1f(u.blurLod, Math.max(0, Math.log2(v.videoWidth / 12) * (r?.blur ?? 0.8)));
      gl.uniform1f(u.regionDim, r?.dim ?? 1);
      gl.uniform1f(u.regionMode, r ? (r.cover ? 2 : 1) : 0);
      const e = r || { axis: 'y', from: 0, to: 0 };
      gl.uniform4f(u.region, ...(e.axis === 'y' ? [0, e.from, 1, e.to] : [e.from, 0, e.to, 1]));
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    this.canvas.style.visibility = show ? 'visible' : 'hidden';
    return show;
  }
  // Stops copying frames; the next draw starts clean.
  hide() { this.canvas.style.visibility = 'hidden'; this.fresh = true; this.fadeStart = -1; }
  get neutral() { const s = this.state; return s.smooth < 0.02 && s.gray < 0.02 && s.dim > 0.98 && s.scale > 0.985; }
  destroy() {
    this.canvas.remove();
    this.gl?.getExtension('WEBGL_lose_context')?.loseContext();
  }
}
