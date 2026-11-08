import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isEventId } from '../lib/validate.js';

test('accepts real event ids', () => {
  assert.equal(isEventId('reinvent2026'), true);
  assert.equal(isEventId('Summit-NYC-2026'), true);
});

test('rejects anything that could change an Events API path', () => {
  for (const bad of ['', 'a', '../../v1/favorites', 'x?y=1', 'x/y', 'x%2Fy', 'x y', '-leading', 'a'.repeat(65), undefined, 42, ['x']]) {
    assert.equal(isEventId(bad), false, `expected ${JSON.stringify(bad)} to be rejected`);
  }
});
