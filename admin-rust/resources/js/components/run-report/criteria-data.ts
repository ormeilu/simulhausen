import { editableScenario, readScenario, writeJson } from '../../features/declarations/scenarioDocument.js';
import type { Artifact, CheckDefinition, Criterion, Job, Snapshot, TranscriptData } from './contracts';

const judgeMarks: Record<string, Criterion['mark']> = { passed: 'pass', failed: 'fail', inconclusive: 'unverified' };

export function criteriaFor(job: Job): Criterion[] {
    return [
        ...(job.result?.checks ?? []).map((check, index): Criterion => {
            const definition = check.step == null ? job.finish_metadata?.checks?.[check.number - 1] : undefined;
            return {
                ...check,
                kind: 'check',
                key: job.id + '/check/' + index,
                definition: definition?.type === check.type ? definition : undefined,
                mark: check.passed === true ? 'pass' : check.passed === false ? 'fail' : 'unverified',
            };
        }),
        ...(job.result?.verdicts ?? []).map((verdict, index): Criterion => ({
            ...verdict,
            name: verdict.criterion,
            label: verdict.criterion,
            kind: 'judge',
            key: job.id + '/verdict/' + index,
            mark: judgeMarks[verdict.status] ?? 'unverified',
        })),
    ];
}

export function criterionTitle(row: Pick<Criterion, 'name' | 'snapshot' | 'definition' | 'type' | 'label'>) {
    if (row.name) return row.name;
    const snapshot = row.snapshot ?? row.definition?.snapshot;
    if (row.type === 'snapshot_equals' && snapshot) return 'Snapshot · ' + snapshot;
    if (isReplyCriterion(row)) return 'Agent reply check';
    return row.label;
}

export function criterionName(criterion: Criterion) {
    return criterion.name || criterion.label;
}

export const isReplyCriterion = (row?: { type?: string }) =>
    row?.type === 'reply_contains' || row?.type === 'reply_not_contains';

interface SavedScenario {
    checks?: CheckDefinition[];
    script?: { check?: CheckDefinition }[];
}

export async function readSavedScenario(
    response: Response,
    artifactName: Artifact['name'],
    scenarioId: string,
): Promise<SavedScenario> {
    const format = artifactName.endsWith('.toml') ? 'toml' : 'json';
    const { document, scenario } = readScenario(await response.text(), format, scenarioId);
    return editableScenario(document, scenario) as SavedScenario;
}

export function evidenceDefinition(criterion: Criterion, scenario: SavedScenario | null) {
    if (criterion.definition) return criterion.definition;
    const check =
        criterion.step == null
            ? scenario?.checks?.[(criterion.number ?? 0) - 1]
            : scenario?.script?.[criterion.step]?.check;
    return check?.type === criterion.type ? check : undefined;
}

export function recordedReplies(transcript: TranscriptData | null, step?: number | null) {
    if (!Array.isArray(transcript?.messages) || !Array.isArray(transcript.injected)) return null;
    let limit = transcript.messages.length;
    if (step != null) {
        const checkpoint = transcript.checkpoints?.find((row) => row.kind === 'check' && row.step === step);
        if (
            !checkpoint ||
            !Number.isInteger(checkpoint.message_count) ||
            checkpoint.message_count < 0 ||
            checkpoint.message_count > limit
        )
            return null;
        limit = checkpoint.message_count;
    }
    const injected = new Set(transcript.injected);
    return transcript.messages
        .slice(0, limit)
        .flatMap((message, index) =>
            message.role === 'assistant' && !injected.has(index) ? [{ index, content: message.content }] : [],
        );
}

export function recordedSnapshot(
    criterion: Pick<Criterion, 'snapshot' | 'step'>,
    definition?: CheckDefinition,
    snapshots?: Snapshot[],
) {
    const name = criterion.snapshot ?? definition?.snapshot;
    if (name == null) return;
    return snapshots?.find((entry) => entry.name === name && (criterion.step == null || entry.step < criterion.step));
}

export type SnapshotRow = Record<string, string | number | boolean | bigint | null>;

export function snapshotColumns(value: unknown, maxRows = 10, maxColumns = 6) {
    if (!Array.isArray(value) || value.length > maxRows) return null;
    const keys = new Set<string>();
    for (const row of value) {
        if (!row || typeof row !== 'object' || Array.isArray(row)) return null;
        for (const [key, cell] of Object.entries(row)) {
            if (cell !== null && typeof cell === 'object') return null;
            keys.add(key);
            if (keys.size > maxColumns) return null;
        }
    }
    return [...keys];
}

export function worldSnapshotColumns(snapshots: Snapshot[]) {
    const maxColumns = 12;
    const groups = new Map<string | Snapshot, { fields: Set<string>; names: string[] }>();
    const columns = new Map<string, string[]>();
    for (const snapshot of snapshots) {
        const own = snapshotColumns(snapshot.value, Infinity, maxColumns);
        if (!own?.length) continue;
        const key = snapshot.reader || snapshot;
        const group = groups.get(key) ?? { fields: new Set<string>(), names: [] };
        for (const field of own) group.fields.add(field);
        group.names.push(snapshot.name);
        groups.set(key, group);
    }
    for (const { fields, names } of groups.values()) {
        if (fields.size > maxColumns) continue;
        const shared = [...fields].sort();
        for (const name of names) columns.set(name, shared);
    }
    return columns;
}

export function compareSnapshotRows(expected: unknown, recorded: unknown) {
    const leftColumns = snapshotColumns(expected);
    const rightColumns = snapshotColumns(recorded);
    if (!leftColumns || !rightColumns) return null;
    const columns = [...new Set([...leftColumns, ...rightColumns])];
    if (!columns.length || columns.length > 6) return null;

    const rowKey = (row: SnapshotRow) =>
        writeJson(Object.entries(row).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
    const left = (expected as SnapshotRow[]).map(rowKey);
    const right = (recorded as SnapshotRow[]).map(rowKey);
    const unmatched = (source: string[], target: string[]) => {
        const remaining = [...target];
        return source.flatMap((key, index) => {
            const match = remaining.indexOf(key);
            if (match < 0) return [index];
            remaining.splice(match, 1);
            return [];
        });
    };
    const missing = unmatched(left, right);
    const extra = unmatched(right, left);
    return {
        columns,
        missing,
        extra,
        duplicateExtras: extra.filter((index) => left.includes(right[index])).length,
        reordered: !missing.length && !extra.length && left.some((key, index) => key !== right[index]),
    };
}
