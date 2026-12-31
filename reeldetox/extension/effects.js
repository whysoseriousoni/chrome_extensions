// Turns detected events plus your settings into picture and sound targets.
const RD_AUDIO_LEAD = 0.05;

function rdActive(events, t, lead = 0) {
  const on = {};
  for (const e of events) {
    if (t + lead >= e.start && t < e.end) (on[e.type] ||= []).push(e);
  }
  return on;
}

function rdTargets(events, t, modes, checked, look = RD_LOOK_DEFAULTS) {
  const allowed = (k) => modes[k] === 'allow';
  const hard = (k) => modes[k] === 'block';
  const pct = (k) => look[k] / 100, db = (x) => 10 ** (-x / 20);
  const on = rdActive(events, t, look.early), au = rdActive(events, t, look.early + RD_AUDIO_LEAD);
  const p = { smooth: 0, tau: look.flashTime, dim: 1, gray: 0, fade: 0, cutTimes: [], scale: 1, region: null, ease: look.ease };
  const labels = [];
  const use = (set, k) => set[k] && !allowed(k) && (labels.push(k), true);

  // Before the engine has an answer, brightness smoothing alone runs as a safety net.
  if ((!checked && !allowed('flash')) || use(on, 'flash')) {
    p.smooth = 1;
    if (on.flash) p.dim = 1 - pct('flashDim');
    if (hard('flash') && on.flash) { p.tau = Math.max(1.5, p.tau); p.dim = Math.min(0.45, p.dim); p.gray = 0.6; }
  }
  if (use(on, 'cuts')) {
    p.fade = hard('cuts') ? Math.max(0.7, look.cutFade) : look.cutFade;
    p.gray = Math.max(p.gray, hard('cuts') ? 0.85 : pct('cutGray'));
    p.cutTimes = on.cuts.flatMap((e) => e.times);
    if (!p.smooth) { p.smooth = 0.7; p.tau = 0.3; }
  }
  if (use(on, 'motion')) {
    p.scale = hard('motion') ? Math.min(0.55, pct('motionSize')) : pct('motionSize');
    p.gray = Math.max(p.gray, 0.2);
  }
  if (use(on, 'split')) {
    const e = on.split[0];
    p.region = { axis: e.axis, from: e.region[0], to: e.region[1], cover: hard('split'), blur: pct('splitBlur'), dim: 1 - pct('splitDim') };
  }

  const a = { gain: 1, dipDb: 0, shelfDb: 0, click: 0 };       // click: 0 = off, else the lowest gain a click may get
  if (use(au, 'pitch')) a.shelfDb = hard('pitch') ? -50 : -look.pitchDb;
  if (use(au, 'screech')) {
    a.dipDb = hard('screech') ? -40 : -look.screechDb;
    if (hard('screech')) a.gain = 0.02;
  }
  if (use(au, 'loudness')) a.gain = Math.min(a.gain, hard('loudness') ? 0.05 : db(look.loudDb));
  // The click filter finds the exact sample itself; it only needs to know roughly when.
  if (!allowed('click') && events.some((e) => e.type === 'click' && t > e.start - 0.12 && t < e.end + 0.08)) {
    a.click = hard('click') ? 0.001 : Math.min(0.999, db(look.clickDb));
    labels.push('click');
  }
  return { picture: p, sound: a, labels };
}
if (typeof module !== 'undefined') module.exports = { rdTargets, rdActive };
