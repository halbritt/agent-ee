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

function captureMap(t, board, width = 720, height = 420) {
  const geometry = prepare(board);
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
    measureText: (label) => ({ width: label.length * 7.2 }),
    fillRect(x, y, w, h) {
      if (h === 17) pending = { x, y, w, h };
    },
    fillText(text) {
      if (pending) labels.push({ ...pending, text });
      pending = null;
    },
    fill(path, rule) {
      if (!(path instanceof Path)) return;
      assert.equal(rule, 'evenodd');
      assert.equal(path.closed, path.rings.length);
      calls.push(path);
    },
  }, { get: (obj, key) => obj[key] ?? (() => {}) });
  const labels = [];
  let pending;
  const canvas = { clientWidth: width, clientHeight: height, getContext: () => ctx };
  const controller = new AbortController();
  t.after(() => controller.abort());
  const map = mapCanvas(canvas, board, geometry, state, () => {}, controller.signal);
  return { map, state, geometry, calls, labels };
}

test('paint only visible contours, then drill slots, reusing paths on zoom', (t) => {
  const board = fixture();
  const { map, state, geometry, calls } = captureMap(t, board);
  const { outlines, holes } = board.nets[0].pads[0];
  assert.deepEqual(calls.map((c) => c.rings), [outlines[front], holes]);
  map.zoom(2);
  assert.equal(calls[0], calls[2]);
  state.shown = new Set([back]);
  state.visible = geometry.features.filter((f) => f.layers.includes(back));
  map.paint();
  assert.deepEqual(calls.slice(-2).map((c) => c.rings), [outlines[back], holes]);
});

const intersects = (a, b) => a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;

test('compact phone labels leave adjacent pins, plated holes, traces and the reticle clear', (t) => {
  // Two 2.54 mm headers beside surface-mount pads at phone scale. A label
  // fixed above J1.2 would land on the preceding pin and obscure its drill.
  const width = 362, height = 295;
  const ratio = (width - 40) / 30;
  const pads = [], obstacles = [];
  const project = (x, y, w, h) => ({
    x: width / 2 + (x - 15 - w / 2) * ratio, y: height / 2 + (y - 10 - h / 2) * ratio,
    w: w * ratio, h: h * ratio,
  });
  function pad(ref, number, x, y, size) {
    const outline = rect(x - size / 2, y - size / 2, size, size);
    const holes = ref.startsWith('J') ? [rect(x - .5, y - .5, 1, 1)] : [];
    pads.push({ ref, number, at: [x, y], layers: [front], outlines: { [front]: [outline] }, holes });
    obstacles.push(project(x, y, size, size));
  }
  pad('J1', '1', 2.5, 8.73, 1.7);
  pad('J1', '2', 2.5, 11.27, 1.7);
  pad('R1', '1', 4.9, 9.2, .9);
  pad('R1', '2', 6.5, 9.2, .9);
  pad('C1', '1', 25, 9.2, .9);
  pad('C1', '2', 25, 10.8, .9);
  pad('J2', '1', 27.5, 8.73, 1.7);
  pad('J2', '2', 27.5, 11.27, 1.7);
  const tracks = [{ layer: front, width_mm: .2, points: [[6.5, 9.2], [25, 9.2]] }];
  obstacles.push(project(15.75, 9.2, 18.5, .2));
  const board = {
    width_mm: 30, height_mm: 20, origin: [0, 0], layers: [front],
    outlines: [rect(0, 0, 30, 20)], nets: [{ name: 'Example', pads, tracks, vias: [] }],
  };
  const { map, state, labels } = captureMap(t, board, width, height);
  const label = (text) => labels.find((entry) => entry.text === text);
  function checkClearance() {
    for (const entry of labels) {
      assert(!obstacles.some((box) => intersects(entry, box)), entry.text + ' covers a feature');
      assert(!labels.some((other) => entry !== other && intersects(entry, other)), entry.text + ' overlaps a label');
    }
  }
  assert(label('J1.1').y < obstacles[0].y);
  assert(label('J1.2').y > obstacles[1].y + obstacles[1].h);
  assert(labels.length >= 5);
  checkClearance();
  // The selected centerline can be closer to a label than to its own pad.
  state.target = [2.5, 6.7];
  const { x, y } = project(...state.target, 0, 0);
  obstacles.push({ x: x - 24, y: y - 24, w: 48, h: 48 });
  labels.length = 0;
  map.paint();
  assert(labels.length > 0);
  checkClearance();
});
