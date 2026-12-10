import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import test from 'node:test';
import ts from 'typescript';
import { fieldHelp } from '../../features/declarations/fieldHelp.js';

const root = fileURLToPath(new URL('../../', import.meta.url));
const catalogs = ['common', 'projects', 'reports', 'server', 'gate'].map((name) => {
    const file = path.join(root, 'i18n', name + '.ts');
    const ast = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
    const entries = [];
    function visit(node) {
        if (ts.isPropertyAssignment(node) && ts.isStringLiteralLike(node.initializer)) {
            entries.push([node.name.text, node.initializer.text]);
        }
        ts.forEachChild(node, visit);
    }
    visit(ast);
    return entries;
});
test('shared labels have a single meaning across UI catalogs', () => {
    const seen = new Map();
    for (const [source, value] of catalogs.slice(0, 3).flat()) {
        if (seen.has(source)) assert.equal(value, seen.get(source), source);
        seen.set(source, value);
    }
});

const messages = new Map(catalogs.slice(0, 3).flat());
const args = (message) => [...new Set(message.match(/\{[a-zA-Z_]\w*\}/g) ?? [])].sort((a, b) => a.localeCompare(b));

test('field help and examples are available in Russian', () => {
    for (const [topic, pair] of Object.entries(fieldHelp)) {
        for (const copy of pair) {
            if (/[A-Za-z]+ [A-Za-z]+/.test(copy)) assert.ok(messages.has(copy), topic + ': ' + copy);
        }
    }
});

test('Russian messages preserve the named arguments from English', () => {
    for (const [source, value] of catalogs.flat()) {
        assert.ok(value.trim(), source);
        assert.deepEqual(args(value), args(source), source);
    }
});

test('static UI messages have a Russian translation', () => {
    const missing = new Set();
    const raw = [];
    // A code sample, a locale autonym and example identifiers retain their original spelling.
    const literalExamples = new Set(['refund-once', 'refund-desk']);
    for (const relative of readdirSync(root, { recursive: true })) {
        if (!/\.[jt]sx?$/.test(relative) || /(^|\/)(tests|i18n)\//.test(relative)) continue;
        const file = path.join(root, relative);
        const ast = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
        function visit(node) {
            if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 't') {
                const key = node.arguments[0];
                if (key && ts.isStringLiteralLike(key) && !messages.has(key.text)) missing.add(key.text);
            }
            if (ts.isJsxAttribute(node) && node.name.getText(ast) === 'labelKey') {
                const key = node.initializer;
                if (key && ts.isStringLiteralLike(key) && !messages.has(key.text)) missing.add(key.text);
            }
            if (ts.isJsxText(node) && /[a-z]{2}/i.test(node.text)) {
                const parent = node.parent;
                const tag = ts.isJsxElement(parent) ? parent.openingElement.tagName.getText(ast) : '';
                const autonym = tag === 'option' && relative.endsWith('LanguagePicker.tsx');
                if (tag !== 'code' && !autonym) raw.push(relative + ': ' + node.text.trim());
            }
            if (
                ts.isJsxAttribute(node) &&
                /^(aria-label|alt|description|heading|label|placeholder|title)$/.test(node.name.getText(ast))
            ) {
                const value = node.initializer;
                if (
                    value &&
                    ts.isStringLiteralLike(value) &&
                    /[a-z]{2}/i.test(value.text) &&
                    !literalExamples.has(value.text)
                ) {
                    raw.push(relative + ': ' + value.text);
                }
            }
            ts.forEachChild(node, visit);
        }
        visit(ast);
    }
    assert.deepEqual(
        [...missing].sort((a, b) => a.localeCompare(b)),
        [],
    );
    assert.deepEqual(raw, []);
});
