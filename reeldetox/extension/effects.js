// Turns detected events plus your settings into picture and sound targets.
const RD_AUDIO_LEAD = 0.05;

function rdActive(events, t, lead = 0) {
  const on = {};
  for (const e of events) {
    if (t + lead >= e.start && t < e.end) (on[e.type] ||= []).push(e);
  }
  return on;
}

function rdTargets(events, t, modes, checked) {
  const allowed = (k) => modes[k] === 'allow';
  const hard = (k) => modes[k] === 'block';
  const on = rdActive(events, t), au = rdActive(events, t, RD_AUDIO_LEAD);
  const p = { smooth: 0, tau: 0.6, dim: 1, gray: 0, fade: 0, cutTimes: [], scale: 1, region: null };
  const labels = [];
  const use = (set, k) => set[k] && !allowed(k) && (labels.push(k), true);

  // Before the engine has an answer, brightness smoothing alone runs as a safety net.
  if ((!checked && !allowed('flash')) || use(on, 'flash')) {
    p.smooth = 1;
    if (hard('flash') && on.flash) { p.tau = 1.5; p.dim = 0.45; p.gray = 0.6; }
  }
  if (use(on, 'cuts')) {
    p.fade = hard('cuts') ? 0.7 : 0.35;
    p.gray = Math.max(p.gray, hard('cuts') ? 0.85 : 0.35);
    p.cutTimes = on.cuts.flatMap((e) => e.times);
    if (!p.smooth) { p.smooth = 0.7; p.tau = 0.3; }
  }
  if (use(on, 'motion')) {
    p.scale = hard('motion') ? 0.55 : 0.8;
    p.gray = Math.max(p.gray, 0.2);
  }
  if (use(on, 'split')) {
    const e = on.split[0];
    p.region = { axis: e.axis, from: e.region[0], to: e.region[1], cover: hard('split') };
  }

  const a = { gain: 1, dipDb: 0, shelfDb: 0 };
  if (use(au, 'pitch')) a.shelfDb = hard('pitch') ? -50 : -22;
  if (use(au, 'screech')) {
    a.dipDb = hard('screech') ? -40 : -16;
    if (hard('screech')) a.gain = 0.02;
  }
  if (use(au, 'loudness')) a.gain = Math.min(a.gain, hard('loudness') ? 0.05 : 0.25);
  return { picture: p, sound: a, labels };
}
if (typeof module !== 'undefined') module.exports = { rdTargets, rdActive };
