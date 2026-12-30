// Exercise the same calculations as the local Studio form, without a browser.
import assert from 'node:assert/strict';
import test from 'node:test';
import { cutoffRange, resistorFor, showDraft, starterValue } from '../../src/agent_ee/studio_assets/draft.js';

test('starter selection keeps numeric thickness when building and opening as JSON', () => {
  const field = { type: 'select', options: [{ value: 1.2 }, { value: 1.6 }] };
  assert.equal(starterValue(field, { selectedIndex: 0, value: '1.2' }), 1.2);
  assert.equal(starterValue(field, { selectedIndex: 1, value: '1.6' }), 1.6);
  assert.equal(starterValue({ type: 'number' }, { value: '30', valueAsNumber: 30 }), 30);
  assert.equal(starterValue({ type: 'select', options: [{ value: '0603' }] }, { selectedIndex: 0 }), '0603');
});

test('the starter sketch follows nominal thickness and old jobs retain their 1.2 mm profile', (t) => {
  const original = globalThis.document;
  t.after(() => { globalThis.document = original; });
  const nodes = { draft: { querySelector: () => ({}) } };
  globalThis.document = { getElementById: (id) => nodes[id] ??= {} };
  const values = { resistance_ohm: 10000, capacitance_nf: 100, width_mm: 30, height_mm: 20 };
  function preview(extra) {
    showDraft({ id: 'rc-low-pass' }, { ...values, ...extra }, 'starter', 'outline', true, true);
    return { svg: nodes.drawing.innerHTML, legend: nodes.legend.textContent, cutoff: nodes.cutoff.textContent };
  }
  const legacy = preview({});
  assert.deepEqual(legacy, preview({ thickness_mm: 1.2 }));
  assert.match(legacy.legend, /1\.2 mm/);
  const thicker = preview({ thickness_mm: 1.6 });
  assert.match(thicker.legend, /1\.6 mm/);
  assert.match(thicker.svg, /aria-label="[^"]+1\.6 mm thick/);
  assert.equal(thicker.cutoff, legacy.cutoff);
  const frontEdge = (image) => /<polygon fill="#b2a15e" points="([^"]+)"/.exec(image.svg)[1];
  assert.notEqual(frontEdge(legacy), frontEdge(thicker));
});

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
