import { t } from '@/i18n';
import DataTable from '@/components/DataTable';
import { linkClass, mutedClass, panelClass, Status, statusLabel } from '@/components/run-report/report-ui';
import { projectPath, type Job, type Project, type Run } from '@/components/run-report/contracts';
import AppLayout from '@/layouts/AppLayout';
import { Checkbox, Heading } from '@fluxui-dev/react';
import { ArrowsRightLeftIcon, ArrowTrendingDownIcon, ArrowTrendingUpIcon, MinusIcon } from '@fluxui-dev/react/icons';
import { Head, Link } from '@inertiajs/react';
import { useState } from 'react';

type Attempt = Pick<Job, 'id' | 'attempt' | 'status'>;

interface Comparison {
    case_id?: string;
    scenario_id: string;
    transition: string;
    left?: { status: string } | null;
    right?: { status: string } | null;
    left_attempts?: Attempt[];
    right_attempts?: Attempt[];
    changes?: string[];
    target_changes?: string[];
}

const labels: Record<string, string> = {
    new_failure: 'New failure',
    fixed: 'Fixed',
    changed_basis: 'Comparison basis changed',
    unchanged: 'Unchanged',
    added: 'Added',
    removed: 'Removed',
};

const groups = {
    regression: { label: 'New failures', icon: ArrowTrendingDownIcon, color: 'text-red-700 dark:text-red-300' },
    fixed: { label: 'Fixed', icon: ArrowTrendingUpIcon, color: 'text-green-700 dark:text-green-300' },
    changed: { label: 'Other changes', icon: ArrowsRightLeftIcon, color: 'text-blue-700 dark:text-blue-300' },
    unchanged: { label: 'Unchanged', icon: MinusIcon, color: mutedClass },
};

function outcomeGroup(row: Comparison): keyof typeof groups {
    if (row.transition === 'new_failure') return 'regression';
    if (row.transition === 'fixed') return 'fixed';
    if (row.transition === 'unchanged' && !row.target_changes?.length) return 'unchanged';
    return 'changed';
}

function SideOutcome({
    status,
    attempts,
    runPath,
    scenario,
    side,
}: {
    status?: string;
    attempts?: Attempt[];
    runPath: string;
    scenario: string;
    side: string;
}) {
    if (!status) return '—';
    const attempt = attempts?.find((row) => row.status === status) ?? attempts?.[0];
    const label =
        attempt?.attempt == null ? t('Open attempt') : t('Open attempt {number}', { number: attempt.attempt });

    return (
        <div className="space-y-1">
            <Status value={status} />
            {attempt && (
                <div>
                    <Link
                        href={runPath + '?' + new URLSearchParams({ attempt: attempt.id })}
                        className={linkClass}
                        aria-label={`${label} · ${side} · ${scenario} · ${statusLabel(attempt.status)}`}
                    >
                        {label}
                        {attempt.status !== status && <> ({statusLabel(attempt.status)})</>}
                    </Link>
                </div>
            )}
        </div>
    );
}

export default function Compare({
    project,
    left,
    right,
    comparisons,
}: {
    project: Project;
    left: Run;
    right: Run;
    comparisons: Comparison[];
}) {
    const base = projectPath(project.slug);
    const [changesOnly, setChangesOnly] = useState(false);
    const displayed = changesOnly ? comparisons.filter((row) => outcomeGroup(row) !== 'unchanged') : comparisons;
    const counts = { regression: 0, fixed: 0, changed: 0, unchanged: 0 };
    for (const comparison of comparisons) counts[outcomeGroup(comparison)]++;
    return (
        <AppLayout>
            <Head title={t('Compare runs')} />
            <div className="min-w-0 space-y-4 text-sm">
                <header className="space-y-2">
                    <Link href={base} className={linkClass}>
                        {project.name} / {t('Runs')}
                    </Link>
                    <Heading level={1} size="2xl">
                        {t('Compare runs')}
                    </Heading>
                </header>
                <div className="grid gap-3 sm:grid-cols-2">
                    {[
                        { run: left, label: t('Baseline') },
                        { run: right, label: t('Selected run') },
                    ].map(({ run, label }) => {
                        const { id, name, status } = run;
                        return (
                            <div key={id} className={`${panelClass} flex items-center justify-between gap-2`}>
                                <div className="min-w-0">
                                    <p className={mutedClass}>{label}</p>
                                    <Link
                                        className={`block wrap-anywhere ${linkClass}`}
                                        href={base + '/runs/' + encodeURIComponent(id)}
                                    >
                                        {name || id.slice(0, 8)}
                                    </Link>
                                </div>
                                <Status value={status} />
                            </div>
                        );
                    })}
                </div>
                <section className={`${panelClass} space-y-3`} aria-labelledby="scenario-outcomes">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <Heading id="scenario-outcomes" level={2} size="lg">
                            {t('Scenario outcomes')}
                        </Heading>
                        {!!comparisons.length && (
                            <Checkbox
                                label={t('Changes only')}
                                checked={changesOnly}
                                onCheckedChange={setChangesOnly}
                            />
                        )}
                    </div>
                    {!!comparisons.length && (
                        <ul
                            aria-label={t('Comparison outcomes')}
                            className="grid grid-cols-2 gap-3 border-y border-zinc-200 py-3 dark:border-zinc-700 xl:grid-cols-4"
                        >
                            {Object.entries(groups).map(([key, { label, icon: Icon, color }]) => (
                                <li key={key} className={`flex items-center gap-1.5 ${color}`}>
                                    <Icon className="size-4 shrink-0" />
                                    <span>
                                        <strong className="tabular-nums">{counts[key as keyof typeof counts]}</strong>{' '}
                                        {t(label)}
                                    </span>
                                </li>
                            ))}
                        </ul>
                    )}
                    {displayed.length ? (
                        <DataTable
                            labelKey="Scenario outcomes"
                            rows={displayed}
                            rowKey={(row) => row.case_id || row.scenario_id}
                            columns={[
                                {
                                    key: 'scenario',
                                    label: t('Scenario'),
                                    value: (row) => row.scenario_id,
                                    render: (row) => <strong className="font-medium">{row.scenario_id}</strong>,
                                },
                                {
                                    key: 'baseline',
                                    label: t('Baseline'),
                                    value: (row) => row.left?.status,
                                    render: (row) => (
                                        <SideOutcome
                                            status={row.left?.status}
                                            attempts={row.left_attempts}
                                            runPath={base + '/runs/' + encodeURIComponent(left.id)}
                                            scenario={row.scenario_id}
                                            side={t('Baseline')}
                                        />
                                    ),
                                },
                                {
                                    key: 'selected',
                                    label: t('Selected run'),
                                    value: (row) => row.right?.status,
                                    render: (row) => (
                                        <SideOutcome
                                            status={row.right?.status}
                                            attempts={row.right_attempts}
                                            runPath={base + '/runs/' + encodeURIComponent(right.id)}
                                            scenario={row.scenario_id}
                                            side={t('Selected run')}
                                        />
                                    ),
                                },
                                {
                                    key: 'change',
                                    label: t('Change'),
                                    value: (row) => labels[row.transition] ?? row.transition,
                                    render: (row) => (
                                        <>
                                            <strong className={groups[outcomeGroup(row)].color}>
                                                {t(labels[row.transition] ?? row.transition)}
                                            </strong>
                                            {!!row.changes?.length && (
                                                <p className={mutedClass}>
                                                    {row.changes.map((label) => t(label)).join(', ')}
                                                </p>
                                            )}
                                            {!!row.target_changes?.length && (
                                                <p className={mutedClass}>
                                                    {row.target_changes.map((label) => t(label)).join(', ')}
                                                </p>
                                            )}
                                        </>
                                    ),
                                },
                            ]}
                        />
                    ) : (
                        <p className={mutedClass}>
                            {comparisons.length ? t('No scenario changes.') : t('No scenario outcomes to compare.')}
                        </p>
                    )}
                </section>
            </div>
        </AppLayout>
    );
}
