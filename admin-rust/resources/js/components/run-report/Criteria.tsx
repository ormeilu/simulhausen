import { Checkbox, Heading } from '@fluxui-dev/react';
import { ChevronRightIcon, ClipboardDocumentListIcon } from '@fluxui-dev/react/icons';
import { useCallback, useId, type Ref } from 'react';
import type { Artifact, Criterion, Job } from './contracts';
import {
    compareSnapshotRows,
    criterionTitle,
    evidenceDefinition,
    isReplyCriterion,
    recordedReplies,
    recordedSnapshot,
    readSavedScenario,
} from './criteria-data';
import { Disclosure, linkClass, mutedClass, panelClass, ReportHelp, Status } from './report-ui';
import { SnapshotPreview } from './Snapshots';
import { useArtifact } from './use-artifact';

const marks = [
    { mark: 'pass', label: 'Passed', color: 'bg-green-600 dark:bg-green-500' },
    { mark: 'fail', label: 'Failed', color: 'bg-red-600 dark:bg-red-400' },
    { mark: 'unverified', label: 'Unverified', color: 'bg-amber-500 dark:bg-amber-400' },
] as const;

export function Criteria({
    job,
    criterion,
    criteria,
    issuesOnly,
    onIssuesChange,
    onChoose,
    titleRef,
    runStatus,
    transcriptUrl,
    transcriptState,
    oversized,
    replies,
    scenario,
    onShowReply,
    onShowSnapshot,
    reviewLink,
}: {
    job: Job;
    criterion: Criterion;
    criteria: Criterion[];
    issuesOnly: boolean;
    onIssuesChange: (value: boolean) => void;
    onChoose: (key: string) => void;
    titleRef: Ref<HTMLHeadingElement>;
    runStatus: string;
    transcriptUrl?: string;
    transcriptState: string;
    oversized: boolean;
    replies: ReturnType<typeof recordedReplies>;
    scenario?: { artifact: Artifact; url: string };
    onShowReply: (index: number) => void;
    onShowSnapshot: (name: string) => void;
    reviewLink?: { label: string; onFollow: () => void };
}) {
    const headingId = useId();
    const title = criterionTitle(criterion);
    const isReply = isReplyCriterion(criterion);
    const multiple = criteria.length > 1;
    const canFilter = criteria.some((row) => row.mark !== 'pass');
    const displayed = issuesOnly && canFilter ? criteria.filter((row) => row.mark !== 'pass') : criteria;
    const tallies = marks.map((item) => ({ ...item, count: criteria.filter((row) => row.mark === item.mark).length }));

    const scenarioName = scenario?.artifact.name;
    const decodeScenario = useCallback(
        (response: Response) => readSavedScenario(response, scenarioName ?? '', job.scenario_id),
        [scenarioName, job.scenario_id],
    );
    const savedScenario = useArtifact(
        criterion.kind === 'check' && !criterion.definition ? scenario?.url : undefined,
        decodeScenario,
    );
    const definition = evidenceDefinition(criterion, savedScenario.data);
    const snapshotName = criterion.snapshot ?? definition?.snapshot;
    const observation = recordedSnapshot(criterion, definition, job.result?.snapshots);
    const expected = definition?.expected;
    const hasExpected = criterion.type === 'snapshot_equals' && !!definition && Object.hasOwn(definition, 'expected');
    const difference = hasExpected && observation ? compareSnapshotRows(expected, observation.value) : null;

    let diagnosis: string | undefined;
    if (criterion.mark === 'fail' && difference) {
        if (difference.reordered) diagnosis = 'The recorded rows are in a different order.';
        else if (difference.duplicateExtras === 1 && difference.extra.length === 1 && !difference.missing.length) {
            diagnosis = 'The recorded state contains a duplicate of an expected row.';
        } else if (difference.missing.length && difference.extra.length) {
            diagnosis = 'Some recorded rows differ from the expected rows.';
        }
    }

    return (
        <section className={panelClass} aria-labelledby={headingId}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                    <ClipboardDocumentListIcon className="size-5 shrink-0" />
                    <Heading
                        id={headingId}
                        level={2}
                        size="lg"
                        ref={multiple ? undefined : titleRef}
                        tabIndex={multiple ? undefined : -1}
                    >
                        {multiple ? 'Criteria' : title}
                    </Heading>
                    <ReportHelp label="Criteria" topic="run.criteria.results" />
                </div>
                {!multiple && criterion.mark !== runStatus && <Status value={criterion.mark} />}
            </div>

            {multiple && (
                <div className="mb-4 space-y-2">
                    <div className="flex h-1.5 gap-0.5 overflow-hidden rounded-sm" aria-hidden="true">
                        {tallies
                            .filter(({ count }) => count)
                            .map(({ mark, color, count }) => (
                                <span key={mark} className={`basis-0 ${color}`} style={{ flexGrow: count }} />
                            ))}
                    </div>
                    <ul aria-label="Criterion outcomes" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                        {tallies.map(({ mark, label, count }) => (
                            <li key={mark}>
                                <strong>{count}</strong> {label}
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            <div className={multiple ? 'grid gap-4 xl:grid-cols-[minmax(12rem,1fr)_minmax(0,3fr)]' : undefined}>
                {multiple && (
                    <div className="min-w-0 space-y-2">
                        {canFilter && (
                            <div className="flex items-center gap-1">
                                <Checkbox
                                    checked={issuesOnly}
                                    onCheckedChange={onIssuesChange}
                                    label="Failed and unverified only"
                                />
                                <ReportHelp label="Failed and unverified only" topic="run.criteria.filter" />
                            </div>
                        )}
                        <div className="max-h-80 overflow-y-auto rounded-md border border-zinc-200 p-1 dark:border-zinc-700">
                            {displayed.map((row) => (
                                <button
                                    key={row.key}
                                    type="button"
                                    onClick={() => onChoose(row.key)}
                                    aria-pressed={criterion.key === row.key}
                                    className="flex w-full cursor-pointer items-center gap-2 rounded-sm px-2 py-2 text-start hover:bg-zinc-100 aria-pressed:bg-zinc-100 dark:hover:bg-zinc-700 dark:aria-pressed:bg-zinc-700"
                                >
                                    <Status value={row.mark} />
                                    <span className="min-w-0 grow wrap-anywhere" title={row.label}>
                                        {row.name || (row.snapshot ? criterionTitle(row) : row.label)}
                                        {row.step != null && (
                                            <small className="block text-zinc-500 dark:text-zinc-300">
                                                Step {row.step + 1}
                                            </small>
                                        )}
                                    </span>
                                    <ChevronRightIcon className="size-4 shrink-0" />
                                </button>
                            ))}
                        </div>
                    </div>
                )}

                <article className="min-w-0 space-y-3">
                    {multiple && (
                        <header className="flex flex-wrap items-center justify-between gap-2">
                            <Heading level={3} ref={titleRef} tabIndex={-1}>
                                {title}
                            </Heading>
                            <Status value={criterion.mark} />
                        </header>
                    )}
                    {criterion.mark === 'fail' && reviewLink && (
                        <a
                            href="#human-review"
                            className={linkClass}
                            onClick={(event) => {
                                event.preventDefault();
                                reviewLink.onFollow();
                            }}
                        >
                            {reviewLink.label}
                        </a>
                    )}
                    {criterion.step != null && <p className={mutedClass}>Checkpoint at step {criterion.step + 1}</p>}
                    {!isReply && !snapshotName && criterion.label !== title && (
                        <p className="wrap-anywhere">{criterion.label}</p>
                    )}
                    {snapshotName && (
                        <>
                            {Array.isArray(expected) &&
                                Array.isArray(observation?.value) &&
                                expected.length !== observation.value.length && (
                                    <p className="font-medium">
                                        Expected {expected.length} {expected.length === 1 ? 'record' : 'records'} ·
                                        observed {observation.value.length}
                                    </p>
                                )}
                            {diagnosis && <p className="font-medium text-amber-800 dark:text-amber-200">{diagnosis}</p>}
                            <div
                                className={
                                    hasExpected ? 'grid gap-3 lg:grid-cols-[repeat(2,minmax(0,1fr))]' : undefined
                                }
                            >
                                {hasExpected && (
                                    <EvidenceBlock title="Expected state">
                                        <SnapshotPreview
                                            value={expected}
                                            columns={difference?.columns}
                                            unmatched={difference?.missing}
                                            difference="Missing from recorded state"
                                        />
                                    </EvidenceBlock>
                                )}
                                <EvidenceBlock title="Recorded state">
                                    {observation ? (
                                        <>
                                            <SnapshotPreview
                                                value={observation.value}
                                                columns={difference?.columns}
                                                unmatched={difference?.extra}
                                                difference="Extra in recorded state"
                                            />
                                            <p className={mutedClass}>
                                                <a
                                                    href={'#snapshot-' + encodeURIComponent(observation.name)}
                                                    className={linkClass}
                                                    onClick={(event) => {
                                                        if (
                                                            event.metaKey ||
                                                            event.ctrlKey ||
                                                            event.shiftKey ||
                                                            event.altKey
                                                        )
                                                            return;
                                                        event.preventDefault();
                                                        onShowSnapshot(observation.name);
                                                    }}
                                                >
                                                    {observation.name}
                                                </a>{' '}
                                                · Step {observation.step + 1}
                                            </p>
                                        </>
                                    ) : (
                                        <p className={mutedClass}>
                                            Recorded state for {snapshotName} is unavailable for this check.
                                        </p>
                                    )}
                                </EvidenceBlock>
                            </div>
                            {!hasExpected && criterion.type === 'snapshot_equals' && criterion.label !== title && (
                                <Disclosure key={criterion.key} label="Saved check description">
                                    <p>{criterion.label}</p>
                                </Disclosure>
                            )}
                        </>
                    )}
                    {isReply && (
                        <>
                            {criterion.mark === 'fail' && !!replies?.length && (
                                <p className="font-medium text-amber-800 dark:text-amber-200">
                                    {criterion.type === 'reply_contains'
                                        ? 'None of the evaluated agent replies contained the required text.'
                                        : 'An evaluated agent reply contained the forbidden text.'}
                                </p>
                            )}
                            <div className="grid gap-3 lg:grid-cols-[repeat(2,minmax(0,1fr))]">
                                <EvidenceBlock
                                    title={
                                        criterion.type === 'reply_contains'
                                            ? 'At least one reply must contain'
                                            : 'No reply may contain'
                                    }
                                >
                                    {definition?.text ? (
                                        <p className="space-y-1">
                                            <code className="block wrap-anywhere whitespace-pre-wrap">
                                                {definition.text}
                                            </code>
                                            <small className={mutedClass}>
                                                {definition.case_sensitive ? 'Case-sensitive' : 'Case-insensitive'}
                                            </small>
                                        </p>
                                    ) : (
                                        <p className="wrap-anywhere">{criterion.label}</p>
                                    )}
                                </EvidenceBlock>
                                <EvidenceBlock title="Recorded agent replies">
                                    {transcriptState === 'loading' ? (
                                        <p role="status" className={mutedClass}>
                                            Reading transcript…
                                        </p>
                                    ) : !replies ? (
                                        <p className={mutedClass}>
                                            {oversized
                                                ? 'The transcript exceeds the browser preview limit.'
                                                : criterion.step == null
                                                  ? 'The evaluated replies are unavailable.'
                                                  : 'The replies evaluated at this checkpoint are unavailable.'}
                                            {transcriptUrl && (
                                                <>
                                                    {' '}
                                                    <a href={transcriptUrl} className={linkClass}>
                                                        Download transcript
                                                    </a>
                                                </>
                                            )}
                                        </p>
                                    ) : !replies.length ? (
                                        <p className={mutedClass}>No agent replies were recorded for this check.</p>
                                    ) : (
                                        <ol className="max-h-72 space-y-3 overflow-y-auto">
                                            {replies.map((reply) => (
                                                <li key={reply.index} className="space-y-1">
                                                    <small className={mutedClass}>
                                                        Agent · message {reply.index + 1}
                                                    </small>
                                                    <blockquote className="wrap-anywhere whitespace-pre-wrap">
                                                        {reply.content || '(Empty reply)'}
                                                    </blockquote>
                                                    {criterion.mark === 'fail' && (
                                                        <a
                                                            className={linkClass}
                                                            href={'#dialogue-message-' + reply.index}
                                                            aria-label={`View message ${reply.index + 1} in recorded dialogue`}
                                                            onClick={(event) => {
                                                                event.preventDefault();
                                                                onShowReply(reply.index);
                                                            }}
                                                        >
                                                            View in recorded dialogue
                                                        </a>
                                                    )}
                                                </li>
                                            ))}
                                        </ol>
                                    )}
                                </EvidenceBlock>
                            </div>
                        </>
                    )}
                    {criterion.reasoning && criterion.reasoning !== criterion.label && (
                        <p className="wrap-anywhere whitespace-pre-wrap">{criterion.reasoning}</p>
                    )}
                    {criterion.kind === 'judge' && !criterion.reasoning && (
                        <p className={mutedClass}>No reasoning was saved for this verdict.</p>
                    )}
                </article>
            </div>
        </section>
    );
}

function EvidenceBlock({ title, children }: { title: string; children: React.ReactNode }) {
    return (
        <section className="min-w-0 space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700">
            <h4 className="font-semibold">{title}</h4>
            {children}
        </section>
    );
}
