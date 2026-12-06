import test from 'node:test';
import assert from 'node:assert/strict';
import { clampColumn, defaultColumnWidths, readColumnWidths } from '../tableLayout.js';

const columns = [
    { key: 'run', width: 300, minWidth: 170, grow: 3 },
    { key: 'status', width: 120, minWidth: 100, grow: 0 },
    { key: 'environment', width: 160, minWidth: 135 },
];

test('layout shares available space but preserves narrow-screen column minimums', () => {
    assert.deepEqual(defaultColumnWidths(columns, 660), [360, 120, 180]);
    assert.deepEqual(defaultColumnWidths(columns, 530), [263, 114, 153]);
    assert.deepEqual(defaultColumnWidths(columns, 360), [170, 100, 135]);
    assert.deepEqual(defaultColumnWidths(columns, 0), [300, 120, 160]);
});

test('stored widths are validated against the table schema and current bounds', () => {
    assert.deepEqual(readColumnWidths('[315,108,151.8]', columns), [315, 108, 152]);
    assert.deepEqual(readColumnWidths('[1400,-2,156]', columns), [1200, 100, 156]);
    assert.equal(readColumnWidths('["315",108,156]', columns), null);
    assert.equal(readColumnWidths('[315,108]', columns), null);
    assert.equal(readColumnWidths('not JSON', columns), null);
    assert.equal(clampColumn({ minWidth: 120, maxWidth: 200 }, 240), 200);
});
