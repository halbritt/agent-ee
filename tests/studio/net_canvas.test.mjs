// Run directly with node tests/studio/net_canvas.test.mjs (no WebGL or KiCad).
import assert from 'node:assert/strict';
import test from 'node:test';
import { closest, mapCanvas, prepare } from '../../src/agent_ee/studio_assets/net_canvas.js';

const front = 'F.Cu', back = 'B.Cu';
const rect = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];

function fixture() {
  const pad = {
    ref: 'J1', number: '1', at: [100, 65], layers: [front, back], drill_mm: .4,
    outlines: {
      [front]: [rect(98, 64, 4, 2), rect(98.5, 64.25, .5, .5)],
      [back]: [rect(99, 64, 2, 2)],
    },
    holes: [rect(99.5, 64.8, 1, .4)],
  };
  const trace = { layer: front, width_mm: .3, points: [[101.8, 65], [104, 65], [108, 69]] };
  const net = { name: 'IN', pads: [pad], tracks: [trace], vias: [] };
  return {
    width_mm: 20, height_mm: 10, origin: [90, 60], layers: [front, back],
    outlines: [rect(90, 60, 20, 10)], nets: [net],
  };
}

test('a trace ending off-center still lands inside the front pad', () => {
  const geometry = prepare(fixture());
  assert.deepEqual(geometry.center, [100, 65]);
  const probe = (point, layer) => closest(geometry.features, point, .02, 100, new Set([layer]));
  assert.equal(probe([101.8, 65], front).label, 'J1.1');
  assert.equal(probe([101.7, 65.5], front).kind, 'Pad');
  assert.equal(probe([101.7, 65.5], back), undefined);
  assert.equal(probe([98.75, 64.5], front), undefined, 'custom copper cutout');
  assert.equal(probe([106, 67], front).kind, 'Track');
});

test('missing outlines on a visible layer fall back to a center marker', () => {
  const board = fixture();
  delete board.nets[0].pads[0].outlines[back];
  const pads = prepare(board).features.filter((f) => f.kind === 'Pad');
  assert.equal(closest(pads, [100, 65], .02, 100, new Set([back])).label, 'J1.1');
  assert.equal(closest(pads, [101, 65], .02, 100, new Set([back])), undefined);
  delete board.nets[0].pads[0].outlines;
  assert.equal(closest(prepare(board).features, [100, 65], .02, 100).kind, 'Pad');
});

test('paint only visible contours, then drill slots, reusing paths on zoom', (t) => {
  const board = fixture(), geometry = prepare(board);
  const state = { visible: geometry.features, shown: new Set([front]) };
  const calls = [];
  class Path {
    rings = [];
    moveTo(x, y) { this.rings.push([[x, y]]); }
    lineTo(x, y) { this.rings.at(-1).push([x, y]); }
    closePath() { this.closed = (this.closed || 0) + 1; }
  }
  const original = { Path2D: globalThis.Path2D, ResizeObserver: globalThis.ResizeObserver, devicePixelRatio: globalThis.devicePixelRatio };
  t.after(() => Object.assign(globalThis, original));
  globalThis.Path2D = Path;
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.devicePixelRatio = 1;
  const ctx = new Proxy({
    measureText: () => ({ width: 28 }),
    fill(path, rule) {
      if (!(path instanceof Path)) return;
      assert.equal(rule, 'evenodd');
      assert.equal(path.closed, path.rings.length);
      calls.push(path);
    },
  }, { get: (obj, key) => obj[key] ?? (() => {}) });
  const canvas = { clientWidth: 720, clientHeight: 420, getContext: () => ctx };
  const controller = new AbortController();
  const map = mapCanvas(canvas, board, geometry, state, () => {}, controller.signal);
  const { outlines, holes } = board.nets[0].pads[0];
  assert.deepEqual(calls.map((c) => c.rings), [outlines[front], holes]);
  map.zoom(2);
  assert.equal(calls[0], calls[2]);
  state.shown = new Set([back]);
  state.visible = geometry.features.filter((f) => f.layers.includes(back));
  map.paint();
  assert.deepEqual(calls.slice(-2).map((c) => c.rings), [outlines[back], holes]);
  controller.abort();
});
