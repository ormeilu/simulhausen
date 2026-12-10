import { getLocale, t } from '@/i18n';
import FieldHelp from '@/components/FieldHelp';
import { fieldHelp } from '@/features/declarations/fieldHelp.js';
import { writeJson } from '@/features/declarations/scenarioDocument.js';
import { Badge, Button, type BadgeColor } from '@fluxui-dev/react';
import { ChevronRightIcon } from '@fluxui-dev/react/icons';
import { useId, useState, type ReactNode } from 'react';
import type { Criterion } from './contracts';
import { isReplyCriterion } from './criteria-data';
import { tokenizeJson } from './json-tokens.js';

const statusColors: Record<string, BadgeColor> = {
    pass: 'green',
    passed: 'green',
    active: 'green',
    completed: 'green',
    fail: 'red',
    failed: 'red',
    error: 'red',
    warn: 'amber',
    unverified: 'amber',
    interrupted: 'amber',
    incomplete: 'amber',
    running: 'blue',
    claimed: 'blue',
};

const statusLabels: Record<string, string> = {
    active: 'Active',
    cancelled: 'Cancelled',
    claimed: 'Claimed',
    completed: 'Completed',
    error: 'Error',
    fail: 'Fail',
    failed: 'Failed',
    finished: 'Finished',
    incomplete: 'Incomplete',
    inconclusive: 'Unverified',
    interrupted: 'Interrupted',
    pass: 'Pass',
    passed: 'Passed',
    pending: 'Pending',
    queued: 'Queued',
    running: 'Running',
    unavailable: 'Unavailable',
    unknown: 'Unknown',
    unverified: 'Unverified',
    warn: 'Warning',
};

export function statusLabel(value?: string | null) {
    const status = value || 'unknown';
    const key = status.toLowerCase();
    return getLocale() === 'ru' && Object.hasOwn(statusLabels, key) ? t(statusLabels[key]) : status;
}

export function criterionTitle(row: Pick<Criterion, 'name' | 'snapshot' | 'definition' | 'type' | 'label'>) {
    if (row.name) return row.name;
    const snapshot = row.snapshot ?? row.definition?.snapshot;
    if (row.type === 'snapshot_equals' && snapshot) return t('Snapshot · {name}', { name: snapshot });
    if (isReplyCriterion(row)) return t('Agent reply check');
    return row.label;
}

export function recordCountDifference(expected: number, observed: number) {
    const values = { expected, observed };
    return expected === 1
        ? t('Expected {expected} record · observed {observed}', values)
        : t('Expected {expected} records · observed {observed}', values);
}

export { gateReason } from '@/i18n';

export function Status({ value }: { value?: string | null }) {
    return (
        <Badge size="sm" color={statusColors[value?.toLowerCase() ?? ''] ?? 'zinc'}>
            {statusLabel(value)}
        </Badge>
    );
}

export function ReportHelp({ label, topic }: { label: string; topic: string }) {
    const copy = fieldHelp[topic];
    return copy ? <FieldHelp label={label} text={t(copy[0])} example={t(copy[1])} /> : null;
}

export function ReportField({
    label,
    topic,
    children,
}: {
    label: string;
    topic: string;
    children: (id: string) => ReactNode;
}) {
    const id = useId();
    return (
        <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-1">
                <label htmlFor={id} className="font-medium">
                    {label}
                </label>
                <ReportHelp label={label} topic={topic} />
            </div>
            {children(id)}
        </div>
    );
}

export function Disclosure({
    label,
    topic,
    count,
    detail,
    open,
    onOpenChange,
    children,
}: {
    label: string;
    topic?: string;
    count?: number;
    detail?: string;
    open?: boolean;
    onOpenChange?: (open: boolean) => void;
    children: ReactNode;
}) {
    const id = useId();
    const [expanded, setExpanded] = useState(false);
    const visible = open ?? expanded;
    return (
        <div className="min-w-0 border-t border-zinc-200 dark:border-zinc-700">
            <div className="flex items-center gap-1 py-1">
                <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    align="start"
                    className="min-w-0 grow text-start"
                    aria-expanded={visible}
                    aria-controls={id}
                    onClick={() => {
                        setExpanded(!visible);
                        onOpenChange?.(!visible);
                    }}
                >
                    <ChevronRightIcon className={visible ? 'size-4 shrink-0 rotate-90' : 'size-4 shrink-0'} />
                    <span className="min-w-0 grow wrap-anywhere whitespace-normal">{label}</span>
                    {detail && <span className="text-xs text-zinc-500 dark:text-zinc-400">{detail}</span>}
                    {count != null && <Badge size="sm">{count}</Badge>}
                </Button>
                {topic && <ReportHelp label={label} topic={topic} />}
            </div>
            <div id={id} hidden={!visible} className="min-w-0 space-y-3 pb-3">
                {children}
            </div>
        </div>
    );
}

const tokenClasses = {
    key: 'text-blue-700 dark:text-blue-300',
    string: 'text-emerald-700 dark:text-emerald-300',
    number: 'text-orange-700 dark:text-orange-300',
    literal: 'text-violet-700 dark:text-violet-300',
};

export function JsonCode({
    value,
    source,
    label = t('JSON evidence'),
}: {
    value?: unknown;
    source?: string;
    label?: string;
}) {
    const json = source ?? writeJson(value) ?? 'null';
    const tokens = tokenizeJson(json);
    return (
        <pre
            aria-label={label}
            tabIndex={0}
            className="max-h-96 overflow-auto rounded-md border border-zinc-200 bg-zinc-50 p-3 font-mono text-xs dark:border-zinc-700 dark:bg-zinc-900"
        >
            <code>
                {tokens?.map(({ text, kind }, index) => (
                    <span key={index} className={kind ? tokenClasses[kind] : undefined}>
                        {text}
                    </span>
                )) ?? json}
            </code>
        </pre>
    );
}

export async function copyText(text: string, fallback: HTMLElement | null | undefined) {
    try {
        await navigator.clipboard.writeText(text);
        return 'copied';
    } catch {
        const selection = window.getSelection();
        if (!fallback || !selection) return 'unavailable';
        selection.selectAllChildren(fallback);
        return 'selected';
    }
}

export function focusEvidence(target?: HTMLElement | null) {
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: 'nearest' });
}

export const panelClass =
    'min-w-0 rounded-lg border border-zinc-200 bg-white p-4 sm:p-5 dark:border-zinc-700 dark:bg-zinc-800';
export const mutedClass = 'text-sm text-zinc-600 dark:text-zinc-400';
export const linkClass =
    'font-medium text-zinc-900 underline decoration-zinc-400 underline-offset-3 hover:decoration-current dark:text-zinc-100';
