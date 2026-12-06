import { Heading } from '@fluxui-dev/react';
import { Link } from '@inertiajs/react';
import type { Job, Run } from './contracts';
import { linkClass, mutedClass, panelClass, ReportHelp, Status } from './report-ui';

const percent = new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 2 });

export function ReleaseDecision({ gate, jobs, path }: { gate: NonNullable<Run['gate']>; jobs: Job[]; path: string }) {
    const metrics = [
        {
            label: 'Scenarios with enough verified attempts',
            count: gate.verified,
            total: gate.total,
            minimum: gate.min_verification,
        },
        {
            label: 'Verified ordinary scenarios that passed',
            count: gate.ordinary_passed,
            total: gate.ordinary_verified,
            minimum: gate.fail_below,
        },
    ];
    const issues = (gate.cases ?? []).filter((item) => item.status === 'fail' || item.status === 'unverified');
    return (
        <section className={panelClass + ' space-y-3'} aria-labelledby="gate-heading">
            <header className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1">
                    <Heading level={2} size="lg" id="gate-heading">
                        Release decision
                    </Heading>
                    <ReportHelp label="Release decision" topic="report.release" />
                </div>
                <Status value={gate.status} />
            </header>
            {gate.reasons?.length ? (
                <ul className="list-disc space-y-1 ps-5">
                    {gate.reasons.map((reason, i) => (
                        <li key={i}>{reason}</li>
                    ))}
                </ul>
            ) : null}
            <dl className="grid gap-3 border-y border-zinc-200 py-3 sm:grid-cols-2 dark:border-zinc-700">
                {metrics.map(({ label, count, total, minimum }) => (
                    <div key={label}>
                        <dt className={mutedClass}>{label}</dt>
                        <dd>
                            <strong className="tabular-nums">
                                {count} / {total}
                            </strong>
                            {total > 0 && <span className="ms-2">{percent.format(count / total)}</span>}
                            {minimum != null && (
                                <span className={mutedClass + ' ms-2'}>Minimum {percent.format(minimum)}</span>
                            )}
                        </dd>
                    </div>
                ))}
            </dl>
            {issues.length > 0 && (
                <ul
                    aria-label="Scenarios to inspect"
                    className="max-h-44 overflow-y-auto divide-y divide-zinc-200 dark:divide-zinc-700"
                >
                    {issues.map((item) => {
                        const attempt = jobs.find(
                            (job) => (job.case_id ?? job.scenario_id) === item.case_id && job.status === item.status,
                        );
                        return (
                            <li key={item.case_id} className="flex flex-wrap items-center gap-2 py-1.5">
                                <Status value={item.status} />
                                <span className="wrap-anywhere">{item.scenario_id}</span>
                                {item.critical && <span className={mutedClass}>Critical</span>}
                                {attempt && (
                                    <Link
                                        className={linkClass}
                                        href={path + '?' + new URLSearchParams({ attempt: attempt.id })}
                                    >
                                        Inspect attempt {attempt.attempt ?? 1}
                                    </Link>
                                )}
                            </li>
                        );
                    })}
                </ul>
            )}
        </section>
    );
}
