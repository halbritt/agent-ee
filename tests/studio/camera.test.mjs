import test from 'node:test';
import assert from 'node:assert/strict';
import { depthRange } from '../../src/agent_ee/studio_assets/camera.js';

const size = { x: 90, y: 12, z: 60 };
const radius = Math.hypot(size.x, size.y, size.z) / 2;

test('all corners stay between the depth planes after pan, tilt and zoom', () => {
  for (const elevation of [-.96, 0, .6]) {
    const direction = { x: 0, y: elevation, z: -Math.sqrt(1 - elevation ** 2) };
    for (const distance of [radius * 1.2, radius * 20]) {
      const eye = { x: 90, y: -distance * direction.y, z: -distance * direction.z };
      const { near, far } = depthRange(size, radius, eye, direction);
      for (const y of [-size.y / 2, size.y / 2]) for (const z of [-size.z / 2, size.z / 2]) {
        const depth = direction.y * (y - eye.y) + direction.z * (z - eye.z);
        assert.ok(depth > near && depth < far);
      }
      // Even a distant view needs to distinguish metal from the mask.
      const depthStep = far * (far - near) / near / (2 ** 24 - 1);
      assert.ok(depthStep < .001, '24-bit depth step should be under one micron');
    }
  }
});

test('close inspection from inside the bounds keeps a positive near plane', () => {
  const eye = { x: 1, y: 1, z: 0 };
  const { near, far } = depthRange(size, radius, eye, { x: -1, y: 0, z: 0 });
  assert.ok(near > 0 && near < 1);
  assert.ok(far > 1 + size.x / 2);
});
