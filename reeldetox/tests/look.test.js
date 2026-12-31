// node --test tests/
const test = require('node:test'), assert = require('node:assert');
Object.assign(globalThis, require('../extension/settings.js'));
const { rdTargets } = require('../extension/effects.js');
const with_ = (m = {}, l = {}) => rdMerge({ modes: m, look: l });

test('too weak and too strong move the slider the right way', () => {
  assert.deepEqual([rdLookSuggestion('pitch', 'weak', with_()).to, rdLookSuggestion('pitch', 'strong', with_()).to], [30, 14]);
  assert.deepEqual([rdLookSuggestion('motion', 'weak', with_()).to, rdLookSuggestion('motion', 'strong', with_()).to], [70, 90]);
});
test('at the end of a slider the mode changes instead', () => {
  assert.equal(rdLookSuggestion('click', 'weak', with_({}, { clickDb: 40 })).to, 'block');
  assert.equal(rdLookSuggestion('flash', 'strong', with_()).to, 'allow');
  assert.equal(rdLookSuggestion('split', 'strong', with_({ split: 'block' })).to, 'soften');
  assert.equal(rdLookSuggestion('split', 'weak', with_({ split: 'block' })), null);
});
test('sliders reach the filters', () => {
  const e = [{ type: 'motion', start: 1, end: 2 }, { type: 'loudness', start: 1, end: 2 }, { type: 'click', start: 1.5, end: 1.55, times: [1.52] }];
  const s = with_({}, { motionSize: 60, loudDb: 20, clickDb: 40 }), r = rdTargets(e, 1.5, s.modes, true, s.look);
  assert.equal(r.picture.scale, 0.6); assert.ok(Math.abs(r.sound.gain - 0.1) < 1e-9); assert.ok(Math.abs(r.sound.click - 0.01) < 1e-9);
  assert.equal(rdTargets(e, 0.5, s.modes, true, { ...s.look, early: 0.6 }).picture.scale, 0.6);
  const off = with_({ click: 'allow' }); assert.equal(rdTargets(e, 1.5, off.modes, true, off.look).sound.click, 0);
});
test('settings saved by version 0.1 gain the new defaults', () => {
  const s = rdMerge({ modes: { flash: 'block' } });
  assert.equal(s.modes.click, 'soften'); assert.equal(s.modes.flash, 'block'); assert.equal(s.look.pitchDb, 22);
});
