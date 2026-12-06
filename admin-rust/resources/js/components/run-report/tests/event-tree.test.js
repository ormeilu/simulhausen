import test from 'node:test';
import assert from 'node:assert/strict';
import { collapseCompletedBranches, elapsed, eventTree, spanStatus, traceTimeline } from '../trace-data.ts';

const startTime = '2026-12-03T19:50:21.000Z';
const row = (span_id, phase, elapsed_s, fields) => ({
    stream_id: 'one',
    event: { span_id, phase, elapsed_s, timestamp: startTime, ...fields },
});

test('finished regrade keeps its failed check under a completed execution', () => {
    const [stream] = eventTree([
        row('root', 'started', 0, { kind: 'attempt', name: 'judge' }),
        row('check', 'started', 0.015, {
            kind: 'check',
            parent_id: 'root',
            check: 1,
        }),
        row('check', 'ended', 0.038, {
            kind: 'check',
            parent_id: 'root',
            verdict: 'fail',
            outcome: 'ok',
        }),
        row('root', 'ended', 0.054, {
            kind: 'attempt',
            verdict: 'fail',
            outcome: 'ok',
        }),
    ]);
    assert.equal(stream.finished, true);
    assert.deepEqual(
        stream.lines.map(({ id, depth }) => [id, depth]),
        [
            ['root', 0],
            ['check', 1],
        ],
    );
    assert.equal(spanStatus(stream.lines[0], false), 'Finished');
    assert.equal(spanStatus(stream.lines[1], false), 'Fail');
    assert.equal(elapsed(stream.lines[1], 0, false), '23 ms');
});

test('an active adapter call shows elapsed time and a different status when interrupted', () => {
    const now = Date.parse(startTime) + 6500;
    const [stream] = eventTree([
        row('call', 'started', 0, { kind: 'target', boundary: 'adapter' }),
        row('nested', 'started', 2, { kind: 'http', parent_id: 'call' }),
    ]);
    const [call] = stream.lines;
    assert.equal(stream.finished, false);
    assert.equal(spanStatus(call, true), 'Running');
    assert.equal(elapsed(call, now, true), '≈6.5 s');
    assert.equal(spanStatus(call, false), 'Incomplete');
    assert.equal(elapsed(call, now, false), '≥2.0 s');
});

test('trace positions use offsets from the same clock within each recording', () => {
    const [stream] = eventTree([
        row('root', 'started', 0, { kind: 'attempt' }),
        row('target', 'started', 2, { kind: 'target', parent_id: 'root' }),
        row('target', 'ended', 5, { kind: 'target', parent_id: 'root' }),
        row('unknown-start', 'ended', 7, { kind: 'target', parent_id: 'root' }),
        row('root', 'ended', 10, { kind: 'attempt' }),
    ]);
    const scale = traceTimeline(stream, Date.now(), false);
    assert.equal(scale.end, 10);
    assert.deepEqual(scale.spans.get('root'), { offset: 0, width: 1 });
    assert.deepEqual(scale.spans.get('target'), { offset: 0.2, width: 0.3 });
    assert.equal(scale.spans.has('unknown-start'), false);
});

test('live span extends the recording while an incomplete span stops at the last event', () => {
    const [stream] = eventTree([
        row('root', 'started', 0, { kind: 'attempt' }),
        row('target', 'started', 2, {
            kind: 'target',
            parent_id: 'root',
            timestamp: '2026-12-03T19:50:23.000Z',
        }),
        row('detail', 'ended', 4, { kind: 'http', parent_id: 'target' }),
    ]);
    const now = Date.parse(startTime) + 8000;
    const liveScale = traceTimeline(stream, now, true);
    assert.equal(liveScale.end, 8);
    assert.deepEqual(liveScale.spans.get('target'), {
        offset: 0.25,
        width: 0.75,
    });
    const retainedScale = traceTimeline(stream, now, false);
    assert.equal(retainedScale.end, 4);
    assert.deepEqual(retainedScale.spans.get('target'), {
        offset: 0.5,
        width: 0.5,
    });
});

test('failed traces retain paths to failed and unfinished calls when completed branches collapse', () => {
    const [stream] = eventTree([
        row('root', 'started', 0, { kind: 'attempt' }),
        row('phase', 'started', 1, { kind: 'phase', parent_id: 'root' }),
        row('tool', 'ended', 2, {
            kind: 'tool',
            parent_id: 'phase',
            outcome: 'ok',
        }),
        row('phase', 'ended', 3, {
            kind: 'phase',
            parent_id: 'root',
            outcome: 'ok',
        }),
        row('grade', 'started', 4, { kind: 'phase', parent_id: 'root' }),
        row('check', 'ended', 5, {
            kind: 'check',
            parent_id: 'grade',
            verdict: 'fail',
            outcome: 'ok',
        }),
        row('grade', 'ended', 6, {
            kind: 'phase',
            parent_id: 'root',
            outcome: 'ok',
        }),
        row('open', 'started', 7, { kind: 'target', parent_id: 'root' }),
        row('root', 'ended', 8, {
            kind: 'attempt',
            verdict: 'fail',
            outcome: 'ok',
        }),
    ]);
    assert.deepEqual(
        collapseCompletedBranches(stream.lines).map(({ id }) => id),
        ['root', 'phase', 'grade', 'check', 'open'],
    );
});
