import type { EventRow, TraceEvent } from './contracts';

interface Span {
    id: string;
    children: Span[];
    start?: TraceEvent;
    end?: TraceEvent;
}

export interface TraceLine extends Span {
    event: TraceEvent;
    depth: number;
    last: number;
}

export interface Stream {
    key: string;
    lines: TraceLine[];
    finished: boolean;
    nodes: Map<string, Span>;
}

export function eventTree(rows: EventRow[]): Stream[] {
    const streams = new Map<string, { nodes: Map<string, Span>; last: number }>();
    for (const row of rows) {
        const event = row.event;
        if (!event?.span_id || !['started', 'ended'].includes(event.phase)) continue;
        const key = row.stream_id ?? event.stream_id;
        const stream = streams.get(key) ?? { nodes: new Map<string, Span>(), last: 0 };
        streams.set(key, stream);
        stream.last = Math.max(stream.last, event.elapsed_s ?? 0);
        const node = stream.nodes.get(event.span_id) ?? { id: event.span_id, children: [] };
        stream.nodes.set(node.id, node);
        if (event.phase === 'started') node.start = event;
        else node.end = event;
    }

    return [...streams].map(([key, { nodes, last }]) => {
        const roots: Span[] = [];
        for (const node of nodes.values()) {
            const parent = nodes.get((node.start ?? node.end)?.parent_id ?? '');
            if (parent && parent !== node) parent.children.push(node);
            else roots.push(node);
        }

        const lines: TraceLine[] = [];
        const seen = new Set<string>();
        const stack = roots.toReversed().map((node) => ({ node, depth: 0 }));
        while (stack.length) {
            const { node, depth } = stack.pop()!;
            const event = node.start ?? node.end;
            if (!event || seen.has(node.id)) continue;
            seen.add(node.id);
            lines.push({ ...node, event, depth, last });
            for (let i = node.children.length - 1; i >= 0; i--) {
                stack.push({ node: node.children[i], depth: depth + 1 });
            }
        }
        return { key, lines, nodes, finished: roots.some((node) => node.end?.kind === 'attempt') };
    });
}

export function duration(seconds?: number) {
    if (seconds === undefined || !Number.isFinite(seconds)) return '—';
    if (seconds < 1) return Math.round(Math.max(0, seconds) * 1000) + ' ms';
    return seconds.toFixed(1) + ' s';
}

function spanTiming(node: TraceLine, now: number, live: boolean) {
    const start = node.start?.elapsed_s;
    if (start == null || !Number.isFinite(start)) return null;
    if (node.end) {
        const end = node.end.elapsed_s;
        return end != null && Number.isFinite(end) ? { start, end: Math.max(start, end), prefix: '' } : null;
    }
    const wall = (now - Date.parse(node.start?.timestamp ?? '')) / 1000;
    return live && Number.isFinite(wall)
        ? { start, end: Math.max(node.last, start + wall), prefix: '≈' }
        : { start, end: Math.max(start, node.last), prefix: '≥' };
}

export function elapsed(node: TraceLine, now: number, live: boolean, formatDuration = duration) {
    const timing = spanTiming(node, now, live);
    return timing ? timing.prefix + formatDuration(timing.end - timing.start) : '—';
}

export function traceTimeline(stream: Stream, now: number, live: boolean) {
    const timings = new Map(stream.lines.map((node) => [node.id, spanTiming(node, now, live)]));
    const end = stream.lines.reduce((max, node) => Math.max(max, timings.get(node.id)?.end ?? node.last), 0);
    const spans = new Map<string, { offset: number; width: number }>();
    if (end > 0) {
        for (const [id, timing] of timings) {
            if (timing) spans.set(id, { offset: timing.start / end, width: (timing.end - timing.start) / end });
        }
    }
    return { end, spans };
}

export function spanStatus(node: TraceLine, live: boolean) {
    if (!node.end) return live ? 'Running' : 'Incomplete';
    if (node.end.outcome === 'error') return 'Error';
    if (node.end.outcome === 'cancelled') return 'Cancelled';
    const verdict = node.end.verdict;
    return verdict && node.end.kind !== 'attempt' ? verdict.charAt(0).toUpperCase() + verdict.slice(1) : 'Finished';
}

export function collapseCompletedBranches(lines: TraceLine[]) {
    const completed = new Set<string>();
    for (const node of lines.toReversed()) {
        if (
            node.end?.outcome === 'ok' &&
            (!node.end.verdict || node.end.verdict === 'pass') &&
            node.children.every((child) => completed.has(child.id))
        ) {
            completed.add(node.id);
        }
    }
    let hiddenBelow = Infinity;
    return lines.filter((node) => {
        if (node.depth > hiddenBelow) return false;
        hiddenBelow =
            node.children.length && node.end?.kind !== 'attempt' && completed.has(node.id) ? node.depth : Infinity;
        return true;
    });
}
