import test from 'node:test';
import assert from 'node:assert/strict';
import { fieldHelp } from '../fieldHelp.js';
import { checkFields, checkKinds, generatorFields, participantKinds, stepKinds } from '../scenarioDocument.js';

test('every generated editor field has an explanation and example', () => {
    const fields = [
        ...generatorFields,
        ...Object.values(participantKinds).flatMap(({ fields }) => fields),
        ...Object.keys(checkKinds).flatMap(checkFields),
        ...Object.values(stepKinds).flatMap(({ fields }) => fields ?? []),
    ];
    for (const { label } of fields) {
        const copy = fieldHelp[`editor.field.${label}`];
        assert.ok(
            copy?.every((line) => line.length > 0),
            label,
        );
    }
    assert.ok(Object.values(fieldHelp).every((copy) => copy.length === 2));
});
