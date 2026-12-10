import { getLocale, t } from '@/i18n';
import AppLayout from '@/layouts/AppLayout';
import { timestamp } from '@/features/projects/timestamp.js';
import { Button, Heading, Select } from '@fluxui-dev/react';
import { ArrowDownTrayIcon, ClipboardDocumentListIcon, DocumentDuplicateIcon } from '@fluxui-dev/react/icons';
import { Head, Link, router } from '@inertiajs/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
    liveStatus,
    projectPath,
    type Artifact,
    type Environment,
    type EventRow,
    type Job,
    type Project,
    type Review,
    type Run,
} from '@/components/run-report/contracts';
import { ReleaseDecision } from '@/components/run-report/ReleaseDecision';
import { Criteria } from '@/components/run-report/Criteria';
import {
    criteriaFor,
    criterionName,
    isReplyCriterion,
    recordedReplies,
    worldSnapshotColumns,
} from '@/components/run-report/criteria-data';
import { decodeTranscript, Dialogue } from '@/components/run-report/Dialogue';
import { FollowUp, RepeatSuite } from '@/components/run-report/FollowUp';
import { PytestSuiteReport } from '@/components/run-report/PytestSuiteReport';
import {
    Disclosure,
    focusEvidence,
    linkClass,
    mutedClass,
    panelClass,
    ReportField,
    Status,
    statusLabel,
} from '@/components/run-report/report-ui';
import { RunDetails } from '@/components/run-report/RunDetails';
import { RunTrace } from '@/components/run-report/RunTrace';
import { WorldSnapshot } from '@/components/run-report/Snapshots';
import { useArtifact } from '@/components/run-report/use-artifact';
import { useRunEvents } from '@/components/run-report/use-run-events';
import type { Stream } from '@/components/run-report/trace-data';

interface ShowProps {
    project: Project;
    run: Run;
    jobs: Job[];
    events: EventRow[];
    artifacts: Artifact[];
    reviews: Review[];
    environments: Environment[];
}

const operationNames: Record<string, string> = {
    regrade: 'Regraded saved evidence',
    repeat: 'Repeated with the same data',
    execute: 'Scenario execution',
};
const noEvaluatedReplies: number[] = [];

export default function Show(props: ShowProps) {
    return (
        <AppLayout>
            <Head title={props.run.name || t('Run')} />
            <RunReport key={props.run.id} {...props} />
        </AppLayout>
    );
}

function RunReport({ project, run, jobs, events, artifacts, reviews, environments }: ShowProps) {
    const base = projectPath(project.slug);
    const path = base + '/runs/' + encodeURIComponent(run.id);
    const job =
        jobs.find((row) => row.id === run.selected_job_id) ?? jobs.find((row) => row.status === 'fail') ?? jobs[0];
    const { tree, disconnected } = useRunEvents(path, run.status, events, job?.id);
    const live = liveStatus(run.status);
    const contact = job?.last_contact_at || run.last_contact_at;
    const canAct = project.role === 'admin' || project.role === 'author';
    const compare = (left: string) => base + '/compare?' + new URLSearchParams({ left, right: run.id });
    const source = job?.source_comparison;
    const sourceRun = source ? source.source_run_id : run.source_attempt_run_id;
    const sourceAttempt = source?.source_job_id ?? job?.source_job_id;
    const operation = job?.operation;
    const operationName = operation && operationNames[operation];

    return (
        <div className="min-w-0 space-y-4 text-sm">
            <header className="flex flex-wrap items-end justify-between gap-3">
                <div className="min-w-0 space-y-2">
                    <Link href={base} className={linkClass}>
                        {project.name} / {t('Runs')}
                    </Link>
                    <div className="flex flex-wrap items-center gap-2">
                        <Heading level={1} size="2xl" className="wrap-anywhere">
                            {run.name || t('Scenario run')}
                        </Heading>
                        <Status value={run.status} />
                    </div>
                    <div className={`flex flex-wrap gap-x-4 gap-y-1 ${mutedClass}`}>
                        {operation && (
                            <span>
                                {job?.manifest?.suite
                                    ? t('Pytest suite execution')
                                    : operationName
                                      ? t(operationName)
                                      : operation}
                            </span>
                        )}
                        {run.created_at && (
                            <time dateTime={run.created_at}>{timestamp(run.created_at, getLocale())}</time>
                        )}
                        {jobs.length > 1 && <span>{t('{count} attempts', { count: jobs.length })}</span>}
                    </div>
                </div>
                <div className="flex flex-wrap gap-2">
                    {sourceRun && (
                        <>
                            <Button
                                size="sm"
                                href={
                                    base +
                                    '/runs/' +
                                    encodeURIComponent(sourceRun) +
                                    (sourceAttempt ? '?' + new URLSearchParams({ attempt: sourceAttempt }) : '')
                                }
                            >
                                {t('Open source attempt')}
                            </Button>
                            <Button size="sm" href={compare(sourceRun)}>
                                {t('Compare with source run')}
                            </Button>
                        </>
                    )}
                    {run.previous_passing_id && (
                        <Button size="sm" href={compare(run.previous_passing_id)}>
                            {t('Compare with last pass')}
                        </Button>
                    )}
                </div>
            </header>
            <RunDetails key={job?.id} run={run} job={job} projectSlug={project.slug} />
            {live && contact && (
                <p className={mutedClass}>
                    {t('Last runner contact')} <time dateTime={contact}>{timestamp(contact, getLocale())}</time>
                </p>
            )}
            {run.gate && <ReleaseDecision gate={run.gate} jobs={jobs} path={path} />}
            {disconnected && (
                <p
                    className="rounded-md border border-amber-300 bg-amber-50 p-3 text-amber-950 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-100"
                    role="status"
                >
                    {t('Connection interrupted. Showing the latest received events.')}
                </p>
            )}
            {jobs.length > 1 && (
                <div className="max-w-xl">
                    <ReportField label={t('Attempt')} topic="run.attempt">
                        {(id) => (
                            <Select
                                id={id}
                                value={job?.id ?? ''}
                                onValueChange={(attempt) => router.get(path, { attempt }, { preserveScroll: true })}
                            >
                                {jobs.map((row) => (
                                    <Select.Option key={row.id} value={row.id}>
                                        {t('{scenario} · attempt {number}/{total} · {status} · {id}', {
                                            scenario: row.scenario_id,
                                            number: row.attempt || 1,
                                            total: row.attempt_count || 1,
                                            status: statusLabel(row.status),
                                            id: row.id.slice(0, 8),
                                        })}
                                    </Select.Option>
                                ))}
                            </Select>
                        )}
                    </ReportField>
                </div>
            )}
            {job ? (
                <AttemptReport
                    key={job.id}
                    job={job}
                    run={run}
                    path={path}
                    tree={tree}
                    canAct={canAct}
                    files={artifacts.filter((row) => row.job_id === job.id)}
                    reviews={reviews.filter((row) => row.job_id === job.id)}
                    judges={environments.find((row) => row.slug === job.manifest?.environment)?.registered_judges ?? []}
                />
            ) : (
                canAct && run.can_repeat_suite && <RepeatSuite path={path} />
            )}
        </div>
    );
}

function AttemptReport({
    job,
    run,
    path,
    tree,
    canAct,
    files,
    reviews,
    judges,
}: {
    job: Job;
    run: Run;
    path: string;
    tree: Stream[];
    canAct: boolean;
    files: Artifact[];
    reviews: Review[];
    judges: string[];
}) {
    const [selection, setSelection] = useState<string>();
    const [issuesOnly, setIssuesOnly] = useState(false);
    const [focusCriterion, setFocusCriterion] = useState(0);
    const title = useRef<HTMLHeadingElement>(null);
    const criteria = useMemo(() => criteriaFor(job), [job]);
    const choices =
        issuesOnly && criteria.some((row) => row.mark !== 'pass')
            ? criteria.filter((row) => row.mark !== 'pass')
            : criteria;
    const criterion =
        choices.find((row) => row.key === selection) ??
        choices.find((row) => row.mark === 'fail') ??
        choices.find((row) => row.mark === 'unverified') ??
        choices[0];
    const [dialogueOpen, setDialogueOpen] = useState(false);
    const [replyFocus, setReplyFocus] = useState<{ index: number }>();
    const [snapshotsOpen, setSnapshotsOpen] = useState(false);
    const [snapshotFocus, setSnapshotFocus] = useState<{ id: string }>();
    const [reviewOpen, setReviewOpen] = useState(false);
    const [reviewFocus, setReviewFocus] = useState<{ criterion: string }>();
    const snapshots = job.result?.snapshots ?? [];
    const selectedSnapshot = criterion?.snapshot ?? criterion?.definition?.snapshot;
    const snapshotColumns = worldSnapshotColumns(snapshots);
    const artifactUrl = (file: Artifact) => path + '/artifacts/' + encodeURIComponent(file.id);
    const pytestReport = files.find((file) => file.name === 'pytest-report.json');
    const pytestOutput = files.find((file) => file.name === 'pytest-output.txt');
    const transcript = files.find((file) => file.name === 'transcript.json');
    const transcriptUrl = transcript ? artifactUrl(transcript) : undefined;
    const oversized = !!transcript && Number(transcript.size) > 4 * 1024 * 1024;
    const scenario = files.find((file) => /^scenario\.(toml|json)$/.test(file.name));
    const dialogue = useArtifact(
        !oversized && (dialogueOpen || isReplyCriterion(criterion)) ? transcriptUrl : undefined,
        decodeTranscript,
    );
    const replies = useMemo(() => recordedReplies(dialogue.data, criterion?.step), [dialogue.data, criterion?.step]);
    const evaluated = useMemo(
        () =>
            criterion?.mark === 'fail' && isReplyCriterion(criterion) && replies?.length
                ? replies.map((reply) => reply.index)
                : noEvaluatedReplies,
        [criterion, replies],
    );
    const revealedCriterion = useRef<string | undefined>(undefined);
    const showFollowUp =
        (canAct && (!!job.available_actions?.length || !!run.can_repeat_suite || !!criteria.length)) ||
        !!reviews.length;
    const reviewName = criterion && criterionName(criterion);
    const canOpenReview = reviewName && (canAct || reviews.some((row) => row.criterion === reviewName));

    useEffect(() => {
        if (focusCriterion) focusEvidence(title.current);
    }, [focusCriterion]);

    useEffect(() => {
        if (!evaluated.length) {
            revealedCriterion.current = undefined;
            return;
        }
        if (revealedCriterion.current !== criterion?.key) {
            revealedCriterion.current = criterion?.key;
            setDialogueOpen(true);
        }
    }, [evaluated, criterion?.key]);

    useEffect(() => {
        function followHash() {
            if (!window.location.hash.startsWith('#snapshot-')) return;
            try {
                const id = decodeURIComponent(window.location.hash.slice(1));
                setSnapshotsOpen(true);
                setSnapshotFocus({ id });
            } catch {
                // A malformed URL fragment does not identify a snapshot.
            }
        }
        followHash();
        window.addEventListener('hashchange', followHash);
        return () => window.removeEventListener('hashchange', followHash);
    }, []);

    useEffect(() => {
        if (snapshotsOpen && snapshotFocus) focusEvidence(document.getElementById(snapshotFocus.id));
    }, [snapshotsOpen, snapshotFocus]);

    function showSnapshot(name: string) {
        const id = 'snapshot-' + name;
        window.history.pushState(window.history.state, '', '#' + encodeURIComponent(id));
        setSnapshotsOpen(true);
        setSnapshotFocus({ id });
    }

    return (
        <div className="grid min-w-0 gap-4">
            {job?.manifest?.suite && (
                <PytestSuiteReport
                    report={
                        pytestReport ? { url: artifactUrl(pytestReport), size: Number(pytestReport.size) } : undefined
                    }
                    outputUrl={pytestOutput ? artifactUrl(pytestOutput) : undefined}
                    jobStatus={job.status}
                />
            )}
            {criterion && (
                <Criteria
                    job={job}
                    criterion={criterion}
                    criteria={criteria}
                    issuesOnly={issuesOnly}
                    onIssuesChange={setIssuesOnly}
                    onChoose={setSelection}
                    titleRef={title}
                    runStatus={run.status}
                    transcriptUrl={transcriptUrl}
                    transcriptState={dialogue.state}
                    oversized={oversized}
                    replies={replies}
                    scenario={scenario ? { artifact: scenario, url: artifactUrl(scenario) } : undefined}
                    onShowReply={(index) => {
                        setDialogueOpen(true);
                        setReplyFocus({ index });
                    }}
                    onShowSnapshot={showSnapshot}
                    reviewLink={
                        canOpenReview
                            ? {
                                  label: canAct ? t('Review this criterion') : t('Read human reviews'),
                                  onFollow: () => {
                                      setReviewOpen(true);
                                      setReviewFocus({ criterion: reviewName });
                                  },
                              }
                            : undefined
                    }
                />
            )}
            {transcriptUrl && (
                <div className="min-w-0">
                    <Dialogue
                        url={transcriptUrl}
                        oversized={oversized}
                        state={dialogue.state}
                        data={dialogue.data}
                        evaluated={evaluated}
                        open={dialogueOpen}
                        onOpenChange={(value) => {
                            setDialogueOpen(value);
                            setReplyFocus(undefined);
                        }}
                        replyFocus={replyFocus}
                    />
                </div>
            )}
            <RunTrace
                tree={tree}
                job={job}
                criterion={criterion}
                onChooseCheck={(number, step) => {
                    const matches = criteria.filter(
                        (row) => row.kind === 'check' && row.number === number && (row.step ?? null) === step,
                    );
                    if (matches.length !== 1) return;
                    if (matches[0].mark === 'pass') setIssuesOnly(false);
                    setSelection(matches[0].key);
                    setFocusCriterion((current) => current + 1);
                }}
            />
            <div
                className={`grid min-w-0 items-start gap-4 ${snapshotsOpen ? '' : 'lg:grid-cols-[repeat(2,minmax(0,1fr))]'}`}
            >
                {(files.length > 0 || snapshots.length > 0) && (
                    <section className={panelClass}>
                        <Heading level={2} size="lg" className="mb-2 flex items-center gap-2">
                            <DocumentDuplicateIcon className="size-5 shrink-0" /> {t('Run evidence')}
                        </Heading>
                        {!!snapshots.length && (
                            <Disclosure
                                label={t('World snapshots')}
                                topic="report.snapshots"
                                count={snapshots.length}
                                open={snapshotsOpen}
                                onOpenChange={(value) => {
                                    setSnapshotsOpen(value);
                                    setSnapshotFocus(undefined);
                                }}
                            >
                                <div className="grid min-w-0 gap-3">
                                    {snapshotsOpen &&
                                        snapshots.map((snapshot) => (
                                            <WorldSnapshot
                                                key={snapshot.name}
                                                snapshot={snapshot}
                                                columns={snapshotColumns.get(snapshot.name)}
                                                selected={selectedSnapshot === snapshot.name}
                                            />
                                        ))}
                                </div>
                            </Disclosure>
                        )}
                        {!!files.length && (
                            <Disclosure label={t('Evidence files')} topic="report.artifacts" count={files.length}>
                                <ul className="space-y-2">
                                    {files.map((file) => (
                                        <li key={file.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                                            <a
                                                href={artifactUrl(file)}
                                                download={file.name}
                                                className={`inline-flex items-center gap-1.5 wrap-anywhere ${linkClass}`}
                                            >
                                                <ArrowDownTrayIcon className="size-4 shrink-0" /> {file.name}
                                            </a>
                                            <span className={mutedClass}>{t('{size} bytes', { size: file.size })}</span>
                                        </li>
                                    ))}
                                </ul>
                            </Disclosure>
                        )}
                    </section>
                )}
                {showFollowUp && (
                    <section className={panelClass}>
                        <Heading level={2} size="lg" className="mb-2 flex items-center gap-2">
                            <ClipboardDocumentListIcon className="size-5 shrink-0" /> {t('Follow-up')}
                        </Heading>
                        <FollowUp
                            job={job}
                            path={path}
                            canAct={canAct}
                            canRepeatSuite={!!run.can_repeat_suite}
                            criteria={criteria}
                            selected={criterion}
                            reviews={reviews}
                            judges={judges}
                            reviewOpen={reviewOpen}
                            onReviewOpenChange={(open) => {
                                setReviewOpen(open);
                                setReviewFocus(undefined);
                            }}
                            reviewFocus={reviewFocus}
                        />
                    </section>
                )}
            </div>
        </div>
    );
}
