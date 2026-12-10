import test from 'node:test';
import assert from 'node:assert/strict';
import {
    compareSnapshotRows,
    criteriaFor,
    evidenceDefinition,
    readSavedScenario,
    recordedReplies,
    recordedSnapshot,
    worldSnapshotColumns,
} from '../criteria-data.ts';

test('checkpoint replies exclude injected assistant messages and dialogue after the checkpoint', () => {
    const transcript = {
        messages: [
            { role: 'user', content: 'Check my order' },
            { role: 'assistant', content: 'Scripted reply' },
            { role: 'assistant', content: 'Confirmed' },
            { role: 'assistant', content: 'A later reply' },
        ],
        injected: [1],
        checkpoints: [{ kind: 'check', step: 4, message_count: 3 }],
    };

    assert.deepEqual(recordedReplies(transcript, 4), [{ index: 2, content: 'Confirmed' }]);
    assert.equal(recordedReplies(transcript, null).length, 2);
    assert.equal(recordedReplies(transcript, 3), null);
    assert.equal(recordedReplies({ ...transcript, injected: undefined }, 4), null);
});

test('checkpoint metadata uses its own script step and ignores captures beyond its evidence boundary', () => {
    const [check] = criteriaFor({
        id: 'job',
        result: {
            checks: [{ number: 1, step: 3, type: 'snapshot_equals', passed: false }],
        },
        finish_metadata: {
            checks: [{ type: 'snapshot_equals', snapshot: 'unrelated' }],
        },
    });
    const definition = {
        type: 'snapshot_equals',
        snapshot: 'orders',
        expected: [],
    };
    assert.equal(check.definition, undefined);
    assert.equal(evidenceDefinition(check, { script: [{}, {}, {}, { check: definition }] }), definition);
    assert.equal(recordedSnapshot(check, definition, [{ name: 'orders', step: 3 }]), undefined);
    assert.deepEqual(recordedSnapshot(check, definition, [{ name: 'orders', step: 2, value: [] }]), {
        name: 'orders',
        step: 2,
        value: [],
    });
});

test('uses Harbor check outcomes and avoids duplicating the merged verdicts in the record', () => {
    const definition = { type: 'reply_contains', text: 'deliberately absent' };
    const rows = criteriaFor({
        id: 'job',
        result: {
            checks: [
                {
                    number: 1,
                    type: 'reply_contains',
                    passed: false,
                    label: "an agent reply contains 'deliberately absent'",
                },
            ],
            verdicts: [],
            record: { verdicts: [{ status: 'failed' }] },
        },
        finish_metadata: { checks: [definition] },
    });
    assert.equal(rows.length, 1);
    assert.equal(rows[0].mark, 'fail');
    assert.equal(evidenceDefinition(rows[0]), definition);
    assert.deepEqual(
        recordedReplies({
            messages: [
                { role: 'user', content: 'Check my order' },
                { role: 'assistant', content: 'confirmed' },
            ],
            injected: [],
        }),
        [{ index: 1, content: 'confirmed' }],
    );
});

test('reads the selected entry and inherits defaults from a TOML scenario artifact', async () => {
    const declaration = `
[defaults]
script = [{ check = { type = "reply_contains", text = "inherited", case_sensitive = true } }]

[[scenarios]]
id = "override"
name = "Override"
script = [{ check = { type = "reply_contains", text = "other" } }]

[[scenarios]]
id = "inherits"
name = "Inherits"
`;
    const scenario = await readSavedScenario(new Response(declaration), 'scenario.toml', 'inherits');
    assert.deepEqual(evidenceDefinition({ kind: 'check', type: 'reply_contains', step: 0 }, scenario), {
        type: 'reply_contains',
        text: 'inherited',
        case_sensitive: true,
    });
    const overridden = await readSavedScenario(new Response(declaration), 'scenario.toml', 'override');
    assert.equal(overridden.script[0].check.text, 'other');
    await assert.rejects(() => readSavedScenario(new Response(declaration), 'scenario.toml', 'missing'));
});

test('snapshot rows align columns and match duplicate occurrences individually', () => {
    const match = compareSnapshotRows(
        [
            { order: 42, cents: 100 },
            { order: 43, cents: 200 },
        ],
        [
            { cents: 100, order: 42 },
            { cents: 100, order: 42 },
            { cents: 250, order: 43 },
        ],
    );
    assert.deepEqual(match, {
        columns: ['order', 'cents'],
        missing: [1],
        extra: [1, 2],
        duplicateExtras: 1,
        reordered: false,
    });
});

test('snapshot row reordering is distinct from changed rows', () => {
    const left = [{ order: 42 }, { order: 43 }];
    assert.equal(compareSnapshotRows(left, left.toReversed()).reordered, true);
    assert.equal(compareSnapshotRows([{ row: [1] }], [{ row: [2] }]), null);
});

test('flat world snapshots for the same reader use a common sorted column order', () => {
    const groups = worldSnapshotColumns([
        { reader: 'orders', name: 'initial', value: [{ order: 42, cents: 100 }] },
        {
            reader: 'orders',
            name: 'repeated',
            value: [{ cents: 100, note: 'paid' }],
        },
        { reader: 'orders', name: 'empty', value: [] },
        { reader: 'orders', name: 'nested', value: [{ order: { id: 42 } }] },
        { reader: 'customers', name: 'other', value: [{ customer: 'a' }] },
    ]);
    assert.deepEqual(
        [...groups],
        [
            ['initial', ['cents', 'note', 'order']],
            ['repeated', ['cents', 'note', 'order']],
            ['other', ['customer']],
        ],
    );
});
