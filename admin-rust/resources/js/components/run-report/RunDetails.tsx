import { getLocale, t } from '@/i18n';
import { timestamp } from '@/features/projects/timestamp.js';
import { Badge, Button } from '@fluxui-dev/react';
import { ArrowDownTrayIcon, CheckIcon, ClipboardDocumentIcon } from '@fluxui-dev/react/icons';
import { Link } from '@inertiajs/react';
import { Fragment, useId, useState } from 'react';
import { projectPath, type Job, type Run, type SourceComparison } from './contracts';
import { copyText, Disclosure, JsonCode, linkClass, mutedClass } from './report-ui';

const comparisonFacts = [
    ['world_inputs', 'World inputs'],
    ['scenario_revision', 'Scenario revision'],
    ['target', 'Target'],
    ['judge', 'Judge model'],
    ['settings', 'Grading settings'],
] as const;

const statusLabels = { same: 'Same', changed: 'Changed', unknown: 'Unknown' };

function AttemptComparison({
    comparison,
    runsPath,
    regrade,
}: {
    comparison: SourceComparison;
    runsPath: string;
    regrade: boolean;
}) {
    const heading = useId();
    const { source_run_id, source_job_id } = comparison;
    const sourcePath = source_run_id
        ? runsPath + '/' + encodeURIComponent(source_run_id) + '?' + new URLSearchParams({ attempt: source_job_id })
        : null;

    return (
        <section aria-labelledby={heading} className="space-y-2 border-b border-zinc-200 pb-3 dark:border-zinc-700">
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <h2 id={heading} className="font-medium">
                    {t('Source attempt comparison')}
                </h2>
                {sourcePath && (
                    <Link href={sourcePath} className={linkClass}>
                        {t('View source report')}
                    </Link>
                )}
            </div>
            {sourcePath ? (
                regrade && <p className={mutedClass}>{t('Target details refer to the saved interaction.')}</p>
            ) : (
                <p className={mutedClass}>{t('The source report is unavailable.')}</p>
            )}
            <dl className="max-w-sm space-y-1">
                {comparisonFacts.map(([field, label]) => (
                    <div key={field} className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                        <dt>{t(label)}</dt>
                        <dd>
                            <Badge size="sm" color={comparison[field] === 'changed' ? 'amber' : 'zinc'}>
                                {t(statusLabels[comparison[field]])}
                            </Badge>
                        </dd>
                    </div>
                ))}
            </dl>
            {sourcePath && comparisonFacts.some(([field]) => comparison[field] === 'unknown') && (
                <p className={mutedClass}>
                    {t('Unknown means one or both attempts lack enough recorded information.')}
                </p>
            )}
        </section>
    );
}

export function RunDetails({ run, job, projectSlug }: { run: Run; job?: Job; projectSlug: string }) {
    const [feedback, setFeedback] = useState('');
    const [copied, setCopied] = useState('');
    const runsPath = projectPath(projectSlug) + '/runs';
    const path = runsPath + '/' + encodeURIComponent(run.id);
    const contact = job?.last_contact_at || run.last_contact_at;
    const facts = [
        [t('Run ID'), run.id],
        [t('Job ID'), job?.id],
        [t('Scenario ID'), job?.scenario_id],
        [t('Run source'), job?.source],
        [t('Revision'), job?.revision],
        [t('Source attempt'), job?.source_job_id],
        [t('Application version'), job?.application_version],
        [t('Last runner contact'), contact ? timestamp(contact, getLocale()) : null],
        [t('Initial world SHA-256'), job?.finish_metadata?.initial_world?.sha256],
    ];

    return (
        <Disclosure label={t('Run details')} topic="report.identifiers">
            {job?.source_comparison && (
                <AttemptComparison
                    comparison={job.source_comparison}
                    runsPath={runsPath}
                    regrade={job.operation === 'regrade'}
                />
            )}
            <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[max-content_minmax(0,1fr)]">
                {facts
                    .filter(([, value]) => value != null && value !== '')
                    .map(([label, value]) => (
                        <Fragment key={label}>
                            <dt className={`${mutedClass} self-center`}>{label}</dt>
                            <dd className="flex min-w-0 items-center gap-2">
                                <code className="wrap-anywhere">{value}</code>
                                <Button
                                    type="button"
                                    size="xs"
                                    variant="ghost"
                                    square
                                    icon={copied === label ? CheckIcon : ClipboardDocumentIcon}
                                    aria-label={t('Copy {label}', { label: String(label).toLowerCase() })}
                                    title={t('Copy {label}', { label: String(label) })}
                                    onClick={async (event) => {
                                        const result = await copyText(
                                            String(value),
                                            event.currentTarget.closest('dd')?.querySelector('code'),
                                        );
                                        if (result === 'copied') setCopied(label ?? '');
                                        setFeedback(
                                            result === 'copied'
                                                ? t('{label} copied.', { label: String(label) })
                                                : result === 'selected'
                                                  ? t('{label} selected. Use your device’s copy command.', {
                                                        label: String(label),
                                                    })
                                                  : t('Select the value and use your device’s copy command.'),
                                        );
                                    }}
                                />
                            </dd>
                        </Fragment>
                    ))}
            </dl>
            <p className={mutedClass} role="status">
                {feedback}
            </p>
            {job?.finish_metadata?.repeat_verified && (
                <p className={mutedClass}>{t('The initial snapshot matched the source attempt.')}</p>
            )}
            <a className={`inline-flex items-center gap-1.5 ${linkClass}`} href={path + '/manifest'} download>
                <ArrowDownTrayIcon className="size-4" /> {t('Download run manifest')}
            </a>
            {job?.finish_metadata && Object.keys(job.finish_metadata).length > 0 && (
                <Disclosure label={t('Recorded inputs and grading settings')} detail="JSON">
                    <JsonCode value={job.finish_metadata} />
                </Disclosure>
            )}
        </Disclosure>
    );
}
