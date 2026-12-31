// Shared by the page script and the popup.
const RD_EFFECTS = [
  ['flash', 'Flashing lights', 'Smooths brightness over time', 'Smooths, darkens and mutes colour'],
  ['cuts', 'Rapid scene cuts', 'Crossfades cuts, softens colour', 'Longer fades, near grey'],
  ['motion', 'Zooming and shaking', 'Shrinks the picture to 80%', 'Shrinks the picture to 55%'],
  ['split', 'Split-screen filler', 'Blurs and dims the filler half', 'Covers the filler half'],
  ['pitch', 'High-pitched sound', 'Turns down high frequencies', 'Cuts high frequencies'],
  ['screech', 'Screeching', 'Turns down harsh frequencies', 'Mutes the moment'],
  ['loudness', 'Sudden loud sounds', 'Lowers the spike', 'Nearly mutes the spike'],
  ['overload', 'Three or more at once', 'Shows a warning label', 'Covers the reel until you choose'],
];
const RD_DEFAULTS = {
  enabled: true,
  sensitivity: 'medium',
  modes: { flash: 'soften', cuts: 'soften', motion: 'soften', split: 'soften',
           pitch: 'soften', screech: 'soften', loudness: 'soften', overload: 'soften' },
  waitForCheck: true,      // hold each reel until the look-ahead is ready
  lookAhead: 3,            // seconds that must be checked first
  stopReplay: true,        // pause at the end instead of looping
  breakEvery: 10,          // 0 = never
  showLabel: true,
};
function rdMerge(saved) {
  const s = { ...RD_DEFAULTS, ...(saved || {}) };
  s.modes = { ...RD_DEFAULTS.modes, ...(saved?.modes || {}) };
  return s;
}
