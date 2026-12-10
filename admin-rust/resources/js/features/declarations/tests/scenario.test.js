import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import {
    applyScenarioEdit,
    checkFields,
    checkKinds,
    editableScenario,
    makeCheck,
    makeStep,
    participantKinds,
    readScenario,
    readScenarioDocument,
    stepKind,
    stepKinds,
    suggestScenarioId,
    writeScenario,
} from '../scenarioDocument.js';

const source = `
[defaults]
description = "Shared goal"
criteria = ["Answers clearly"]
world = { seed = 12, generate = { order = { name = "order-fixture", params = { cents = 4900 }, extension = "keep" } } }
[[scenarios]]
id = "first"
name = "First scenario"
extension = { integer = 9223372036854775807, date = 2026-12-03 }
[[scenarios]]
id = "second"
name = "Second scenario"
script = [{ user = "Hello", future = { preserve = true } }, { future_step = { preserve = true } }]
`;

test('visual editing preserves siblings, unknowns, and untouched shared defaults', () => {
    const { document, scenario } = readScenario(source, 'toml', 'second');
    const edited = editableScenario(document, scenario);
    assert.equal(edited.description, 'Shared goal');
    assert.equal(edited.world.generate.order.params.cents, 4900);
    edited.world.generate.order.params.cents = 5100;
    edited.script[0].user = 'Please help';
    edited.persona = 'Customer';
    const saved = readScenario(writeScenario(applyScenarioEdit(document, scenario, edited), 'toml'), 'toml', 'second');
    assert.equal(saved.scenario.world.generate.order.params.cents, 5100);
    assert.equal(saved.scenario.world.generate.order.extension, 'keep');
    assert.equal(saved.document.defaults.world.generate.order.params.cents, 4900);
    assert.equal(saved.scenario.description, undefined);
    assert.equal(saved.scenario.criteria, undefined);
    assert.equal(saved.scenario.persona, 'Customer');
    assert.equal(saved.scenario.script[0].user, 'Please help');
    assert.equal(saved.scenario.script[0].future.preserve, true);
    assert.equal(saved.scenario.script[1].future_step.preserve, true);
    assert.deepEqual(saved.document.scenarios[0], document.scenarios[0]);
});

test('all imported entries need unique explicit IDs and names, with exact selection', () => {
    const { scenarios } = readScenarioDocument(source, 'toml');
    assert.deepEqual(
        scenarios.map(({ id, name }) => [id, name]),
        [
            ['first', 'First scenario'],
            ['second', 'Second scenario'],
        ],
    );
    assert.throws(() => readScenario(source, 'toml'), /Select a scenario ID/);
    assert.throws(() => readScenario(source, 'toml', 'missing'), /does not contain/);
    assert.throws(() => readScenario('{"id":"first","name":"First"}', 'json', 'second'), /does not contain/);
    assert.throws(
        () => readScenarioDocument(source.replace('id = "second"', 'id = "first"'), 'toml'),
        /appears more than once/,
    );
    assert.throws(
        () => readScenarioDocument(source.replace('name = "Second scenario"', ''), 'toml'),
        /explicit ID and a name/,
    );
    assert.throws(
        () => readScenarioDocument('{"id":"refund..once","name":"Refund"}', 'json'),
        /Consecutive periods are invalid/,
    );
    const { scenarios: versioned } = readScenarioDocument('{"id":"refund.v2-once","name":"Refund"}', 'json');
    assert.equal(versioned[0].id, 'refund.v2-once');
    assert.throws(() => readScenarioDocument('{"scenarios":[]}', 'json'), /at least one scenario/);
    assert.throws(() => readScenarioDocument('[{"id":"first","name":"First"}]', 'json'), /Expected a scenario/);
});

test('declaration builder writes SDK action, participant and check fields', () => {
    for (const kind of Object.keys(stepKinds)) assert.equal(stepKind(makeStep(kind)), kind);
    assert.deepEqual(makeStep('send_event'), {
        send: { sender: 'world', recipient: 'agent', kind: 'event', content: '' },
    });
    assert.deepEqual(makeStep('reply'), {
        reply: { sender: 'agent', recipient: 'user' },
    });
    assert.deepEqual(makeStep('advance'), { advance: { seconds: 0 } });
    assert.deepEqual(makeStep('start_job'), {
        start_job: { name: '', job: '', params: {} },
    });
    assert.deepEqual(makeStep('wait_job'), {
        wait_job: { name: '', timeout: 10 },
    });
    assert.deepEqual(makeStep('wait_condition'), {
        wait_condition: { reader: '', expected: '', timeout: 10 },
    });
    assert.deepEqual(makeStep('collect_job'), {
        collect_job: { name: '', snapshot: '' },
    });
    assert.deepEqual(makeStep('check', 'tool_called'), {
        check: { type: 'tool_called', tool: '' },
    });
    assert.deepEqual(participantKinds.target.create(), {
        type: 'target',
        registration: '',
        channels: ['chat'],
    });
    assert.deepEqual(participantKinds.simulated_user.create(), {
        type: 'simulated_user',
        goal: '',
        facts: {},
        channels: ['chat'],
    });
    assert.deepEqual(makeCheck('registered'), { type: 'registered', check: '' });
    for (const [type] of Object.entries(checkKinds)) assert.equal(checkFields(type)[0].key, 'name');
    assert.equal(checkFields('a_future_check'), null);
});

test('JSON edits preserve exact large integers, custom data and a null snapshot expectation', () => {
    const { document, scenario } = readScenario(
        '{"id":"single","name":"Example","extension":{"__proto__":{"large":9223372036854775807}},"checks":[{"type":"snapshot_equals","snapshot":"before","expected":null}]}',
        'json',
    );
    const edited = editableScenario(document, scenario);
    edited.checks[0].name = 'Initial value is absent';
    const encoded = writeScenario(applyScenarioEdit(document, scenario, edited), 'json');
    assert.match(encoded, /9223372036854775807/);
    assert.equal(JSON.parse(encoded).checks[0].expected, null);
    assert.equal(Object.prototype.large, undefined);
    assert.deepEqual(readScenario(encoded, 'json').scenario.extension, scenario.extension);
    assert.throws(() => writeScenario(edited, 'toml'), /TOML cannot store null/);
});

test('loads the checked-in refund declaration through the same parser as the editor', async () => {
    const fixture = await readFile(new URL('../../../../../../examples/refund-once.toml', import.meta.url), 'utf8');
    const { document, scenario } = readScenario(fixture, 'toml', 'refund-once');
    assert.equal(stepKind(scenario.script[0]), 'capture');
    assert.deepEqual(readScenario(writeScenario(document, 'toml'), 'toml', 'refund-once').scenario, scenario);
});

test('suggests a valid draft ID from a name without inventing one for unsupported scripts', () => {
    assert.equal(suggestScenarioId('  Réfund — charged twice!  '), 'refund-charged-twice');
    assert.equal(suggestScenarioId('7. Order/Refund'), '7-order-refund');
    assert.equal(suggestScenarioId('回金確認'), '');
    assert.equal(suggestScenarioId(`${'a'.repeat(99)} tail`), 'a'.repeat(99));
});
