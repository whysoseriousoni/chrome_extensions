// Shared by the page script, the popup and the review page.
const RD_EFFECTS = [
  ['flash', 'Flashing lights', 'Smooths brightness over time', 'Smooths, darkens and mutes colour'],
  ['cuts', 'Rapid scene cuts', 'Crossfades cuts, softens colour', 'Longer fades, near grey'],
  ['motion', 'Zooming and shaking', 'Shrinks the picture', 'Shrinks it to about half'],
  ['split', 'Split-screen filler', 'Blurs and dims the filler half', 'Covers the filler half'],
  ['pitch', 'High-pitched sound', 'Turns down high frequencies', 'Cuts high frequencies'],
  ['screech', 'Screeching', 'Turns down harsh frequencies', 'Mutes the moment'],
  ['loudness', 'Sudden loud sounds', 'Lowers the spike', 'Nearly mutes the spike'],
  ['click', 'Clicks and ticks', 'Lowers each click to the sound around it', 'Removes each click'],
  ['overload', 'Three or more at once', 'Shows a warning label', 'Covers the reel until you choose'],
];
// How "Soften" changes the reel. [effect, key, label, unit, min, max, step, default, stronger]
// stronger: +1 when a higher number filters more, -1 when a lower one does, 0 when it is taste.
// The first line of each effect is the one that "too weak" and "too strong" marks adjust.
const RD_LOOK = [
  ['flash', 'flashDim', 'Darken during flashing', '%', 0, 80, 5, 0, 1],
  ['flash', 'flashTime', 'Spread brightness changes over', 's', 0.4, 2.5, 0.1, 0.6, 1],
  ['cuts', 'cutFade', 'Crossfade length', 's', 0, 1.2, 0.05, 0.35, 1],
  ['cuts', 'cutGray', 'Remove colour', '%', 0, 100, 5, 35, 1],
  ['motion', 'motionSize', 'Picture size', '%', 40, 100, 5, 80, -1],
  ['split', 'splitBlur', 'Blur', '%', 0, 100, 5, 80, 1],
  ['split', 'splitDim', 'Darken', '%', 0, 95, 5, 45, 1],
  ['pitch', 'pitchDb', 'Turn down by', 'dB', 0, 48, 2, 22, 1],
  ['screech', 'screechDb', 'Turn down by', 'dB', 0, 40, 2, 16, 1],
  ['loudness', 'loudDb', 'Turn down by', 'dB', 0, 30, 1, 12, 1],
  ['click', 'clickDb', 'Turn down by up to', 'dB', 0, 40, 2, 24, 1],
  ['general', 'ease', 'Fade picture filters in and out over', 's', 0.05, 1.5, 0.05, 0.15, 0],
  ['general', 'early', 'Start every filter early by', 's', 0, 1, 0.05, 0, 0],
];
const RD_LOOK_DEFAULTS = Object.fromEntries(RD_LOOK.map((l) => [l[1], l[7]]));

// Suggestion for a "too weak" or "too strong" mark: one slider moves about 15% of its range.
function rdLookSuggestion(effect, verdict, settings) {
  const weak = verdict === 'weak', mode = settings.modes[effect];
  const name = (from, to) => ({ kind: 'mode', effect, from, to });
  if (mode === 'allow') return weak ? name('allow', 'soften') : null;
  if (mode === 'block') return weak ? null : name('block', 'soften');
  const l = RD_LOOK.find((x) => x[0] === effect);
  if (!l) return null;
  const [, key, label, unit, min, max, step, , dir] = l, from = settings.look[key];
  const by = Math.max(step, Math.round((max - min) * 0.15 / step) * step) * (weak ? dir : -dir);
  const to = +Math.min(max, Math.max(min, from + by)).toFixed(2);
  if (to === from) return weak ? name('soften', 'block') : name('soften', 'allow');
  return { kind: 'look', effect, key, label, unit, from, to };
}

const RD_DEFAULTS = {
  enabled: true,
  sensitivity: 'medium',
  modes: { flash: 'soften', cuts: 'soften', motion: 'soften', split: 'soften',
           pitch: 'soften', screech: 'soften', loudness: 'soften', click: 'soften', overload: 'soften' },
  waitForCheck: true,      // hold each reel until the look-ahead is ready
  lookAhead: 3,            // seconds that must be checked first
  stopReplay: true,        // pause at the end instead of looping
  breakEvery: 10,          // 0 = never
  showLabel: true,
  showMark: true,          // small Mark button on each reel
  look: RD_LOOK_DEFAULTS,
};
function rdMerge(saved) {
  const s = { ...RD_DEFAULTS, ...(saved || {}) };
  s.look = { ...RD_LOOK_DEFAULTS, ...(saved?.look || {}) };
  s.modes = { ...RD_DEFAULTS.modes, ...(saved?.modes || {}) };
  return s;
}
if (typeof module !== 'undefined') module.exports = { RD_EFFECTS, RD_LOOK, RD_LOOK_DEFAULTS, RD_DEFAULTS, rdMerge, rdLookSuggestion };
