import { Heading } from '@fluxui-dev/react';
import { ArrowDownTrayIcon } from '@fluxui-dev/react/icons';
import { useId } from 'react';
import { liveStatus } from './contracts';
import {
    decodePytestSuiteReport,
    pytestPreviewBytes,
    type PytestSuiteReport as SuiteReport,
} from './pytest-suite-data';
import { linkClass, mutedClass, panelClass, Status } from './report-ui';
import { useArtifact } from './use-artifact';

export function PytestSuiteReport({
    report,
    outputUrl,
    jobStatus,
}: {
    report?: { url: string; size: number };
    outputUrl?: string;
    jobStatus: string;
}) {
    const headingId = useId();
    const oversized = report !== undefined && report.size > pytestPreviewBytes;
    const preview = useArtifact(oversized ? undefined : report?.url, decodePytestSuiteReport);
    const message = oversized
        ? 'The scenario report exceeds the preview limit.'
        : preview.state === 'loading'
          ? 'Reading the scenario report…'
          : preview.state === 'error'
            ? 'Could not preview the saved scenario report.'
            : preview.state === 'empty'
              ? liveStatus(jobStatus)
                  ? 'The scenario report is pending.'
                  : 'No scenario report was saved for this attempt.'
              : null;

    return (
        <section aria-labelledby={headingId} className={`${panelClass} space-y-4`}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                <Heading id={headingId} level={2} size="lg">
                    Pytest suite results
                </Heading>
                <div className="flex flex-wrap gap-x-4 gap-y-2">
                    {report && <Download href={report.url} label="Download full report" />}
                    {outputUrl && <Download href={outputUrl} label="Download pytest output" />}
                </div>
            </div>
            {message && (
                <p className={mutedClass} role="status">
                    {message}
                </p>
            )}
            {preview.data && <SuiteSummary report={preview.data} />}
        </section>
    );
}

function Download({ href, label }: { href: string; label: string }) {
    return (
        <a href={href} download className={`inline-flex items-center gap-1.5 ${linkClass}`}>
            <ArrowDownTrayIcon className="size-4 shrink-0" /> {label}
        </a>
    );
}

function SuiteSummary({ report }: { report: SuiteReport }) {
    const { gate, counts, attempts } = report;
    return (
        <>
            {gate && <SuiteGate gate={gate} />}
            <div className="space-y-2">
                <Heading level={3} size="base">
                    Scenario attempts
                </Heading>
                {attempts.total === 0 ? (
                    <p className={mutedClass}>No scenario attempts were recorded.</p>
                ) : (
                    <>
                        <AttemptCounts counts={counts} />
                        <ol className="divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700">
                            {attempts.rows.map((attempt, index) => {
                                const { criteria, name, testId, status, trial, trials } = attempt;
                                return (
                                    <li key={index} className="min-w-0 py-2">
                                        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                                            <span className="min-w-0 font-medium wrap-anywhere">{name}</span>
                                            <Status value={status === 'warn' ? 'unverified' : status} />
                                        </div>
                                        {testId && <p className={`${mutedClass} font-mono wrap-anywhere`}>{testId}</p>}
                                        {trial != null && trials != null && (
                                            <p className={mutedClass}>
                                                Trial {trial} of {trials}
                                            </p>
                                        )}
                                        {criteria.total > 0 && (
                                            <details className="mt-1">
                                                <summary className="cursor-pointer font-medium">
                                                    Criterion verdicts
                                                </summary>
                                                <ul className="space-y-2 pt-2 pl-4">
                                                    {criteria.rows.map(({ criterion, status, reasoning }, index) => (
                                                        <li key={index} className="wrap-anywhere">
                                                            <span className="font-medium">{criterion}</span>{' '}
                                                            <Status
                                                                value={
                                                                    status === 'inconclusive' ? 'unverified' : status
                                                                }
                                                            />
                                                            {reasoning && <p className={mutedClass}>{reasoning}</p>}
                                                        </li>
                                                    ))}
                                                </ul>
                                                <PreviewLimit preview={criteria} label="criterion verdicts" />
                                            </details>
                                        )}
                                    </li>
                                );
                            })}
                        </ol>
                        <PreviewLimit preview={attempts} label="scenario attempts" />
                    </>
                )}
            </div>
        </>
    );
}

function SuiteGate({ gate }: { gate: NonNullable<SuiteReport['gate']> }) {
    return (
        <div className="min-w-0 space-y-2 border-b border-zinc-200 pb-4 dark:border-zinc-700">
            <div className="flex flex-wrap items-center gap-2">
                <Heading level={3} size="base">
                    Pytest release decision
                </Heading>
                <Status value={gate.status} />
            </div>
            <p className={`${mutedClass} tabular-nums`}>
                {gate.verified} of {gate.total} scenarios verified · {gate.ordinaryPassed} of {gate.ordinaryVerified}{' '}
                verified ordinary scenarios passed
            </p>
            {gate.pytestExitCode != null && gate.pytestExitCode !== 0 && (
                <p className="font-medium">
                    Pytest exited with code {gate.pytestExitCode} before the release decision.
                </p>
            )}
            {gate.reasons.total > 0 && (
                <ul className="list-disc space-y-1 pl-5 wrap-anywhere">
                    {gate.reasons.rows.map((reason, index) => (
                        <li key={index}>{reason}</li>
                    ))}
                </ul>
            )}
            <PreviewLimit preview={gate.reasons} label="release decision reasons" />
            {gate.cases.total > 0 && (
                <ul
                    aria-label="Release decision cases"
                    className="divide-y divide-zinc-200 border-y border-zinc-200 dark:divide-zinc-700 dark:border-zinc-700"
                >
                    {gate.cases.rows.map(({ name, testId, status, critical, reason, counts, missing }, index) => (
                        <li key={index} className="min-w-0 space-y-1 py-2">
                            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                                <span className="min-w-0 font-medium wrap-anywhere">
                                    {name ?? testId ?? 'Unnamed scenario'}
                                </span>
                                <Status value={status} />
                            </div>
                            {name && testId && <p className={`${mutedClass} font-mono wrap-anywhere`}>{testId}</p>}
                            <p className="wrap-anywhere">
                                {critical && 'Critical · '}
                                {reason}
                            </p>
                            <AttemptCounts counts={counts} missing={missing} />
                        </li>
                    ))}
                </ul>
            )}
            <PreviewLimit preview={gate.cases} label="release decision cases" />
        </div>
    );
}

function AttemptCounts({ counts, missing }: { counts: SuiteReport['counts']; missing?: number }) {
    const metrics = [
        ['Passed', counts.passed],
        ['Failed', counts.failed],
        ['Unverified', counts.unverified],
        ['Missing', missing],
    ] as const;
    return (
        <dl className={`flex flex-wrap gap-x-4 gap-y-1 tabular-nums ${mutedClass}`}>
            {metrics.map(
                ([label, amount]) =>
                    amount != null && (
                        <div key={label} className="flex gap-1">
                            <dt>{label}</dt>
                            <dd className="font-medium">{amount}</dd>
                        </div>
                    ),
            )}
        </dl>
    );
}

function PreviewLimit({ preview, label }: { preview: { rows: unknown[]; total: number }; label: string }) {
    if (preview.rows.length === preview.total) return null;
    return (
        <p className={mutedClass}>
            Showing {preview.rows.length} of {preview.total} {label}. Download the full report to see all.
        </p>
    );
}
