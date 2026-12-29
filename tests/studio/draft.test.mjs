// Exercise the same calculations as the local Studio form, without a browser.
import assert from 'node:assert/strict';
import test from 'node:test';
import { cutoffRange, resistorFor } from '../../src/agent_ee/studio_assets/draft.js';

test('the suggested range in Hz works with either series for every starter capacitor', () => {
  for (let nf = 1; nf <= 1000; nf++) {
    const [low, high] = cutoffRange(nf, 100, 1000000);
    assert(low > 0 && high > low);
    for (const series of ['E24', 'integer']) {
      for (const target of [low, high]) {
        const choice = resistorFor(target, nf, 100, 1000000, series);
        assert(choice, `${nf} nF, ${target} Hz, ${series}`);
        assert(choice.r >= 100 && choice.r <= 1000000);
        assert(Math.abs(choice.error) < 0.001);
      }
    }
  }
});

test('a 1 kHz request selects the nearest cutoff and reports the actual error', () => {
  const select = (hz, mode) => resistorFor(hz, 100, 100, 1000000, mode);
  const e24 = select(1000, 'E24');
  assert.equal(e24.r, 1600);
  assert.equal(e24.error.toFixed(2), '-0.53');
  assert.equal(select(1000, 'integer').r, 1592);
  for (const hz of [0, NaN, Infinity, -1000, 1e-6, 1e8]) assert.equal(select(hz, 'E24'), null);
});
