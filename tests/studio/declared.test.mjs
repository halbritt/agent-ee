import assert from 'node:assert/strict';
import test from 'node:test';
import { declaredConnections, designSummary, matchingConnections } from '../../src/agent_ee/studio_assets/design.js';

test('the JSON summary uses declared thickness without inventing a missing value', (t) => {
  const original = globalThis.document;
  t.after(() => { globalThis.document = original; });
  globalThis.document = {
    createElement: () => ({ children: [], append(...items) { this.children.push(...items); } }),
  };
  function summary(board) {
    const [facts] = designSummary({ board });
    return Object.fromEntries(facts.children.map(({ children: [key, value] }) => [key.textContent, value.textContent]));
  }
  assert.equal(summary({ thickness_mm: 1.2 })['Nominal thickness'], '1.2 mm');
  assert.equal(summary({ thickness_mm: 1.6 })['Nominal thickness'], '1.6 mm');
  assert.equal(summary({})['Nominal thickness'], '—');
  assert.equal(summary({ thickness_mm: 'not a number' })['Nominal thickness'], '—');
});

const input = {
  parts: { U1: { value: 'Switch' }, J1: { value: 'Output' }, R1: { value: '2k2' } },
  nets: { OUT: ['U1.10', 'U1.2', 'J1.1'], REF: ['U1.A1', 'R1.2'] },
  no_connects: ['U1.3', 'J1.2'],
};

test('declared pins can be followed in both directions, including repeated references on a net', () => {
  const original = structuredClone(input);
  const { parts, nets } = declaredConnections(input);
  assert.deepEqual(nets.get('OUT').pins.map((pin) => pin.terminal), ['U1.10', 'U1.2', 'J1.1']);
  assert.deepEqual(parts.get('U1').pins.map((pin) => [pin.terminal, pin.net]), [
    ['U1.2', 'OUT'], ['U1.3', null], ['U1.10', 'OUT'], ['U1.A1', 'REF'],
  ]);
  assert.deepEqual([...nets.keys()], ['OUT', 'REF']);
  assert.deepEqual(input, original);
});

test('connection search matches net names, parts, values and pins without inventing a no-connect net', () => {
  const { nets, parts } = declaredConnections(input);
  const names = (items, term) => matchingConnections(items, term).map((item) => item.name);
  assert.deepEqual(names(nets, '  u1.a1 '), ['REF']);
  assert.deepEqual(names(nets, 'J1'), ['OUT']);
  assert.deepEqual(names(nets, '2K2'), ['REF']);
  assert.deepEqual(names(parts, 'ReF'), ['U1', 'R1']);
  assert.deepEqual(names(parts, 'j1.2'), ['J1']);
  assert.deepEqual(names(nets, 'j1.2'), []);
  assert.deepEqual(names(nets, ''), ['OUT', 'REF']);
});

test('the exact pin or net is shown first even with shared prefixes and connector labels', () => {
  const { nets } = declaredConnections({
    parts: { U1: {}, J1: { value: 'OUTPUT' } },
    nets: { GND: ['U1.10', 'J1.2'], OUTPUT: ['U1.1', 'J1.1'] },
  });
  assert.equal(matchingConnections(nets, 'U1.1')[0].name, 'OUTPUT');
  assert.equal(matchingConnections(nets, 'output')[0].name, 'OUTPUT');
});
