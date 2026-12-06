import test from 'node:test';
import assert from 'node:assert/strict';
import { cycleSort, sortedRows } from '../tableSort.js';

test('sort cycle returns to original order and starts new columns ascending', () => {
    const ascending = cycleSort(null, 'name');
    const descending = cycleSort(ascending, 'name');
    assert.deepEqual(ascending, { key: 'name', direction: 'asc' });
    assert.deepEqual(descending, { key: 'name', direction: 'desc' });
    assert.equal(cycleSort(descending, 'name'), null);
    assert.deepEqual(cycleSort(descending, 'date'), {
        key: 'date',
        direction: 'asc',
    });
});

test('numeric descending sorts stably and keeps missing values last', () => {
    const rows = [
        { id: 'empty', value: null },
        { id: 'first', value: 10 },
        { id: 'second', value: 10n },
        { id: 'small', value: 2 },
        { id: 'blank', value: '' },
    ];
    const fields = [{ key: 'value', type: 'number', value: (row) => row.value }];
    const sort = (direction) => sortedRows(rows, fields, { key: 'value', direction }).map(({ id }) => id);
    assert.deepEqual(sort('desc'), ['first', 'second', 'small', 'empty', 'blank']);
    assert.deepEqual(sort('asc'), ['small', 'first', 'second', 'empty', 'blank']);
    assert.equal(sortedRows(rows, fields, null), rows);
});

test('chronological and natural text sorting use actual sort keys', () => {
    const rows = [
        { title: 'Run 10', date: '2026-12-04T10:30:00+02:00' },
        { title: 'Run 2', date: '2026-12-04T09:00:00Z' },
        { title: 'Run 1', date: 'unknown' },
    ];
    const fields = [
        { key: 'date', type: 'time', value: (row) => row.date },
        { key: 'name', type: 'text', value: (row) => row.title },
    ];
    const sort = (key) => sortedRows(rows, fields, { key, direction: 'asc' }).map(({ title }) => title);
    assert.deepEqual(sort('date'), ['Run 10', 'Run 2', 'Run 1']);
    assert.deepEqual(sort('name'), ['Run 1', 'Run 2', 'Run 10']);
});
