export const pytestPreviewBytes = 4 * 1024 * 1024;

const rowLimit = 50;
const detailLimit = 12;

type ScenarioStatus = 'pass' | 'fail' | 'warn';
type CaseStatus = 'pass' | 'fail' | 'unverified';
type CriterionStatus = 'passed' | 'failed' | 'inconclusive';

interface Counts {
    passed: number;
    failed: number;
    unverified: number;
}

interface Preview<T> {
    rows: T[];
    total: number;
}

interface Attempt {
    name: string;
    testId: string | null;
    status: ScenarioStatus;
    trial: number | null;
    trials: number | null;
    criteria: Preview<{ criterion: string; status: CriterionStatus; reasoning: string }>;
}

interface Case {
    name: string | null;
    testId: string | null;
    status: CaseStatus;
    counts: Counts;
    missing: number;
    critical: boolean;
    reason: string;
}

interface Gate {
    status: ScenarioStatus;
    total: number;
    verified: number;
    ordinaryPassed: number;
    ordinaryVerified: number;
    reasons: Preview<string>;
    cases: Preview<Case>;
    pytestExitCode: number | null;
}

export interface PytestSuiteReport {
    counts: Counts;
    attempts: Preview<Attempt>;
    gate: Gate | null;
}

function invalid(): never {
    throw new Error('Invalid pytest scenario report');
}

function record(value: unknown): Record<string, unknown> {
    if (typeof value !== 'object' || value === null || Array.isArray(value)) invalid();
    return value as Record<string, unknown>;
}

function text(value: unknown): string {
    if (typeof value !== 'string') invalid();
    return value.length > 600 ? value.slice(0, 600) + '…' : value;
}

function count(value: unknown): number {
    if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) invalid();
    return value;
}

function optional<T>(value: unknown, read: (value: unknown) => T): T | null {
    return value == null ? null : read(value);
}

function oneOf<T extends string>(value: unknown, options: readonly T[]): T {
    return options.find((option) => option === value) ?? invalid();
}

function preview<T>(value: unknown, limit: number, read: (value: unknown) => T): Preview<T> {
    if (!Array.isArray(value)) invalid();
    return { rows: value.slice(0, limit).map(read), total: value.length };
}

function counts(value: Record<string, unknown>): Counts {
    return { passed: count(value.passed), failed: count(value.failed), unverified: count(value.warned) };
}

function attempt(value: unknown): Attempt {
    const row = record(value);
    return {
        name: text(row.name),
        testId: optional(row.test_id, text),
        status: oneOf(row.status, ['pass', 'fail', 'warn']),
        trial: optional(row.trial, count),
        trials: optional(row.trials, count),
        criteria: preview(row.verdicts, detailLimit, (value) => {
            const verdict = record(value);
            return {
                criterion: text(verdict.criterion),
                status: oneOf(verdict.status, ['passed', 'failed', 'inconclusive']),
                reasoning: text(verdict.reasoning),
            };
        }),
    };
}

function gate(value: unknown): Gate {
    const row = record(value);
    return {
        status: oneOf(row.status, ['pass', 'fail', 'warn']),
        total: count(row.total),
        verified: count(row.verified),
        ordinaryPassed: count(row.ordinary_passed),
        ordinaryVerified: count(row.ordinary_verified),
        reasons: preview(row.reasons, detailLimit, text),
        pytestExitCode: optional(row.pytest_exit_code_before_gate, count),
        cases: preview(row.cases, rowLimit, (value) => {
            const item = record(value);
            if (typeof item.critical !== 'boolean') invalid();
            return {
                name: optional(item.name, text),
                testId: optional(item.test_id, text),
                status: oneOf(item.status, ['pass', 'fail', 'unverified']),
                reason: text(item.reason),
                counts: counts(item),
                missing: count(item.missing),
                critical: item.critical,
            };
        }),
    };
}

export async function decodePytestSuiteReport(response: Response): Promise<PytestSuiteReport> {
    if (!response.body) invalid();
    const reader = response.body.getReader();
    const decoder = new TextDecoder('utf-8', { fatal: true });
    let remaining = pytestPreviewBytes;
    let source = '';
    try {
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            remaining -= value.byteLength;
            if (remaining < 0) throw new Error('Pytest report exceeds the preview limit');
            source += decoder.decode(value, { stream: true });
        }
    } catch (error) {
        await reader.cancel().catch(() => undefined);
        throw error;
    } finally {
        reader.releaseLock();
    }
    const report = record(JSON.parse(source + decoder.decode()));
    return {
        counts: counts(report),
        attempts: preview(report.scenarios, rowLimit, attempt),
        gate: optional(report.gate, gate),
    };
}
