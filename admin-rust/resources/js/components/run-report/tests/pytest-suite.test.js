import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { decodePytestSuiteReport, pytestPreviewBytes } from '../pytest-suite-data.ts';

const fixture = await readFile(
    new URL('../../../../../tests/fixtures/pytest-gate-report.json', import.meta.url),
    'utf8',
);

test('reads SDK gate decisions separately from pytest and individual trials', async () => {
    const report = await decodePytestSuiteReport(new Response(fixture));
    assert.deepEqual(report.counts, { passed: 2, failed: 1, unverified: 1 });
    assert.equal(report.gate.status, 'pass');
    assert.equal(report.gate.pytestExitCode, 1);
    assert.equal(report.gate.verified, 2);
    assert.equal(report.gate.total, 4);
    assert.deepEqual(report.gate.reasons.rows, ['All gate thresholds met']);
    assert.deepEqual(
        report.gate.cases.rows.find((row) => row.name === null),
        {
            name: null,
            testId: 'test_refunds.py::test_pending',
            status: 'unverified',
            reason: 'No attempts recorded',
            counts: { passed: 0, failed: 0, unverified: 0 },
            missing: 0,
            critical: false,
        },
    );
    assert.deepEqual(
        report.attempts.rows
            .filter(({ name }) => name === 'Confirm refund')
            .map(({ trial, trials }) => [trial, trials]),
        [
            [1, 2],
            [2, 2],
        ],
    );
    assert.deepEqual(report.attempts.rows.find(({ status }) => status === 'fail').criteria.rows, [
        { criterion: 'Refund once', reasoning: 'Two refunds were recorded.', status: 'failed' },
    ]);
    assert.doesNotMatch(JSON.stringify(report), /Raw assertion payload|failure_reason|messages|judge_calls/);
});

test('accepts a report without a gate and requires real scenario counts and statuses', async () => {
    const ungated = JSON.parse(fixture);
    delete ungated.gate;
    const report = await decodePytestSuiteReport(new Response(JSON.stringify(ungated)));
    assert.equal(report.gate, null);
    assert.equal(report.attempts.total, 4);
    await assert.rejects(decodePytestSuiteReport(new Response('{}')), /Invalid pytest scenario report/);
    ungated.scenarios[0].status = 'unknown';
    await assert.rejects(
        decodePytestSuiteReport(new Response(JSON.stringify(ungated))),
        /Invalid pytest scenario report/,
    );
});

test('bounds saved rows and text and rejects oversized streamed bodies', async () => {
    const fixtureData = JSON.parse(fixture);
    const attempt = {
        ...fixtureData.scenarios[0],
        verdicts: Array(13).fill({ criterion: 'name', status: 'passed', reasoning: 'x'.repeat(650) }),
    };
    const expected = { ...fixtureData, scenarios: Array(51).fill(attempt) };
    const report = await decodePytestSuiteReport(new Response(JSON.stringify(expected)));
    assert.equal(report.attempts.rows.length, 50);
    assert.equal(report.attempts.total, 51);
    assert.equal(report.attempts.rows[0].criteria.rows.length, 12);
    assert.equal(report.attempts.rows[0].criteria.total, 13);
    assert.equal(report.attempts.rows[0].criteria.rows[0].reasoning, 'x'.repeat(600) + '…');
    let cancelled = false;
    const oversized = new ReadableStream({
        start(controller) {
            controller.enqueue(new Uint8Array(pytestPreviewBytes));
            controller.enqueue(new Uint8Array(1));
        },
        cancel() {
            cancelled = true;
        },
    });
    await assert.rejects(decodePytestSuiteReport(new Response(oversized)), /exceeds the preview limit/);
    assert.equal(cancelled, true);
});
