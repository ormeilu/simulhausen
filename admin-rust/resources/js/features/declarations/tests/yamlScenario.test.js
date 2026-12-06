import assert from 'node:assert/strict';
import test from 'node:test';
import { readScenarioDocument } from '../scenarioDocument.js';
import { convertYamlScenario } from '../yamlScenario.js';

test('YAML converts a declaration to JSON without dropping data', () => {
    const text = convertYamlScenario(`# A bundle
defaults:
  tags: [support]
scenarios:
  - id: refund
    name: Refund
    description: |
      Request a refund.
      Keep this newline.
    script:
      - user: "Can I get a refund?"
      - agent: true
      - capture: { name: receipt, reader: refunds }
    checks:
      - type: snapshot_equals
        snapshot: receipt
        expected: { total: 99999999999999999, discount: null }
`);
    assert.match(text, /"total": 99999999999999999/);
    const { document, scenarios } = readScenarioDocument(text, 'json');
    assert.deepEqual(document.defaults, { tags: ['support'] });
    assert.equal(scenarios[0].description, 'Request a refund.\nKeep this newline.\n');
    assert.deepEqual(scenarios[0].script, [
        { user: 'Can I get a refund?' },
        { agent: true },
        { capture: { name: 'receipt', reader: 'refunds' } },
    ]);
    assert.deepEqual(scenarios[0].checks[0].expected, { total: 99999999999999999n, discount: null });
});

test('YAML rejects syntax and data that cannot be translated to plain JSON', () => {
    assert.throws(() => convertYamlScenario('name: [unclosed'));
    assert.throws(() => convertYamlScenario('name: A\nname: B'), /unique/i);
    assert.throws(() => convertYamlScenario('name: A\n---\nname: B'), /multiple documents/i);
    assert.throws(() => convertYamlScenario('name: !custom A'), /unresolved tag/i);
    assert.throws(() => convertYamlScenario('name: &label Test\ncopy: *label'), /alias/i);
    assert.throws(() => convertYamlScenario('1: value'), /mapping keys must be strings/);
    assert.throws(() => convertYamlScenario('number: .inf'), /numbers must be finite/);
});
