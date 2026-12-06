import { timestamp } from '@/features/projects/timestamp.js';
import { Button } from '@fluxui-dev/react';
import { ArrowDownTrayIcon, CheckIcon, ClipboardDocumentIcon } from '@fluxui-dev/react/icons';
import { Fragment, useState } from 'react';
import type { Job, Run } from './contracts';
import { copyText, Disclosure, JsonCode, linkClass, mutedClass } from './report-ui';

export function RunDetails({ run, job, path }: { run: Run; job?: Job; path: string }) {
    const [feedback, setFeedback] = useState('');
    const [copied, setCopied] = useState('');
    const contact = job?.last_contact_at || run.last_contact_at;
    const facts = [
        ['Run ID', run.id],
        ['Job ID', job?.id],
        ['Scenario ID', job?.scenario_id],
        ['Source', job?.source],
        ['Revision', job?.revision],
        ['Source attempt', job?.source_job_id],
        ['Application version', job?.application_version],
        ['Last runner contact', contact ? timestamp(contact) : null],
        ['Initial world SHA-256', job?.finish_metadata?.initial_world?.sha256],
    ];

    return (
        <Disclosure label="Run details" topic="report.identifiers">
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
                                    aria-label={'Copy ' + label?.toLowerCase()}
                                    title={'Copy ' + label}
                                    onClick={async (event) => {
                                        const result = await copyText(
                                            String(value),
                                            event.currentTarget.closest('dd')?.querySelector('code'),
                                        );
                                        if (result === 'copied') setCopied(label ?? '');
                                        setFeedback(
                                            result === 'copied'
                                                ? label + ' copied.'
                                                : result === 'selected'
                                                  ? label + ' selected. Use your device’s copy command.'
                                                  : 'Select the value and use your device’s copy command.',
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
                <p className={mutedClass}>The initial snapshot matched the source attempt.</p>
            )}
            <a className={`inline-flex items-center gap-1.5 ${linkClass}`} href={path + '/manifest'} download>
                <ArrowDownTrayIcon className="size-4" /> Download run manifest
            </a>
            {job?.finish_metadata && Object.keys(job.finish_metadata).length > 0 && (
                <Disclosure label="Recorded inputs and grading settings" detail="JSON">
                    <JsonCode value={job.finish_metadata} />
                </Disclosure>
            )}
        </Disclosure>
    );
}
