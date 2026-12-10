import { isScalar, parseDocument, visit } from 'yaml';
import { writeJson } from './scenarioDocument.js';

export function convertYamlScenario(text) {
    const document = parseDocument(text, { schema: 'core', intAsBigInt: true });
    const problem = document.errors[0] ?? document.warnings[0];
    if (problem) throw new Error(problem.message);

    visit(document, {
        Pair(_key, pair) {
            if (!isScalar(pair.key) || typeof pair.key.value !== 'string')
                throw new Error('YAML mapping keys must be strings. Quote keys that look like numbers or booleans.');
        },
        Scalar(_key, node) {
            const { value } = node;
            if (typeof value === 'number' && !Number.isFinite(value)) throw new Error('YAML numbers must be finite.');
            if (typeof value === 'bigint' && Number.isSafeInteger(Number(value))) node.value = Number(value);
        },
    });

    return writeJson(document.toJS({ maxAliasCount: 0 })) + '\n';
}
