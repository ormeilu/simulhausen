import { getLocale, t } from '@/i18n';
import { checkKinds, stepKinds } from '@/features/declarations/scenarioDocument.js';
import { Button, Heading } from '@fluxui-dev/react';
import {
    ArrowTopRightOnSquareIcon,
    ChevronRightIcon,
    ClipboardDocumentIcon,
    CodeBracketIcon,
    ListBulletIcon,
} from '@fluxui-dev/react/icons';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { liveStatus, type Criterion, type Job, type TraceEvent } from './contracts';
import { recordedSnapshot } from './criteria-data';
import {
    copyText,
    criterionTitle,
    Disclosure,
    focusEvidence,
    JsonCode,
    mutedClass,
    panelClass,
    recordCountDifference,
    ReportHelp,
    Status,
} from './report-ui';
import {
    collapseCompletedBranches,
    duration,
    elapsed,
    spanStatus,
    traceTimeline,
    type Stream,
    type TraceLine,
} from './trace-data';

const operationLabels: Record<string, Record<string, string>> = {
    attempt: { judge: 'Regrade saved evidence', play: 'Record scenario evidence', run: 'Run scenario' },
    phase: { play: 'Run scenario steps', grade: 'Grade evidence' },
    judge: { judge: 'Evaluate criteria', score: 'Score evidence' },
};

const barColors: Record<string, string> = {
    Error: 'bg-red-600 dark:bg-red-400',
    Fail: 'bg-red-600 dark:bg-red-400',
    Pass: 'bg-green-600 dark:bg-green-400',
    Running: 'bg-blue-600 dark:bg-blue-400',
    Unverified: 'bg-amber-500 dark:bg-amber-400',
};

function checkEvidence(event: TraceEvent, job: Job) {
    if (event.kind !== 'check') return;
    return job.result?.checks?.find(
        (check) => check.number === event.check && (check.step ?? null) === (event.step ?? null),
    );
}

function checkSummary(event: TraceEvent, job: Job) {
    const check = checkEvidence(event, job);
    if (!check || check.passed !== false) return;
    if (check.type === 'snapshot_equals') {
        const definition = check.step == null ? job.finish_metadata?.checks?.[check.number - 1] : undefined;
        const observed = recordedSnapshot(check, definition, job.result?.snapshots);
        if (
            Array.isArray(definition?.expected) &&
            Array.isArray(observed?.value) &&
            definition.expected.length !== observed.value.length
        ) {
            const expected = definition.expected.length;
            return recordCountDifference(expected, observed.value.length);
        }
        return t('Recorded state differed from the expected state.');
    }
    if (check.type === 'reply_contains') return t('The required text was missing from the evaluated replies.');
    if (check.type === 'reply_not_contains') return t('An evaluated reply contained the forbidden text.');
    return t('The recorded evidence failed this check.');
}

function eventTitle(event: TraceEvent, job: Job) {
    if (event.kind === 'check') {
        const definition = event.step == null ? job.finish_metadata?.checks?.[(event.check ?? 0) - 1] : undefined;
        const result = checkEvidence(event, job);
        return criterionTitle({
            type: event.name,
            definition,
            snapshot: result?.snapshot,
            name: result?.name ?? definition?.name,
            label: result?.label ?? (checkKinds[event.name] ? t(checkKinds[event.name].label) : event.name),
        });
    }
    if (event.kind === 'step' && stepKinds[event.name]) return t(stepKinds[event.name].label);
    const label = operationLabels[event.kind]?.[event.name];
    return label ? t(label) : event.name;
}

function kindLabel(event: TraceEvent) {
    if (event.kind === 'step' && event.step != null) return t('Step {number}', { number: event.step + 1 });
    if (event.kind === 'check' && event.check != null) return t('Check {number}', { number: event.check });
    if (event.kind === 'attempt') return t('Execution');
    if (event.kind === 'http') return 'HTTP';
    const label = event.kind.charAt(0).toUpperCase() + event.kind.slice(1);
    return t(label);
}

function callDetails(stream: Stream, node: TraceLine, job: Job) {
    const { event } = node;
    const parent = stream.nodes.get(event.parent_id ?? '');
    const parentEvent = parent?.start ?? parent?.end;
    const facts: [string, string | number | undefined][] = [
        [t('Parent call'), parentEvent ? eventTitle(parentEvent, job) : undefined],
        [t('Boundary'), event.boundary],
        [t('Step'), event.kind !== 'step' && event.step != null ? event.step + 1 : undefined],
        [t('Turn'), event.turn],
        [t('Request attempt'), event.request_attempt],
        [t('Trial'), event.trial],
    ];
    return facts.filter(([, value]) => value != null);
}

const russianDuration = new Intl.NumberFormat('ru', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function formatDuration(seconds?: number) {
    if (getLocale() === 'en' || seconds === undefined || !Number.isFinite(seconds)) return duration(seconds);
    if (seconds < 1) return t('{number} ms', { number: Math.round(Math.max(0, seconds) * 1000) });
    return t('{number} s', { number: russianDuration.format(seconds) });
}

const rowLayout =
    'grid min-w-0 grid-cols-[minmax(0,1fr)_auto_7ch] items-center gap-2 px-2 py-2 min-[721px]:grid-cols-[minmax(0,1.3fr)_minmax(4rem,1fr)_5.5rem_4.5rem] min-[721px]:gap-3';

export function RunTrace({
    tree,
    job,
    criterion,
    onChooseCheck,
}: {
    tree: Stream[];
    job: Job;
    criterion?: Criterion;
    onChooseCheck: (number: number, step: number | null) => void;
}) {
    const live = liveStatus(job.status);
    const offerCollapse = !live && job.status === 'fail';
    const [collapse, setCollapse] = useState<boolean>();
    const collapseCompleted = collapse ?? offerCollapse;
    const [selected, setSelected] = useState<string>();
    const [now, setNow] = useState(() => Date.now());
    const headingId = useId();
    const detailId = useId();
    const compact = useMemo(() => tree.map((stream) => collapseCompletedBranches(stream.lines)), [tree]);
    const hiddenCount = tree.reduce((sum, stream, index) => sum + stream.lines.length - compact[index].length, 0);
    const rowId = (stream: Stream, node: TraceLine) => `${detailId}-${stream.key}-${node.id}`;

    useEffect(() => {
        if (!live) return;
        const interval = window.setInterval(() => setNow(Date.now()), 1000);
        return () => window.clearInterval(interval);
    }, [live]);

    const active = live
        ? tree
              .filter((stream) => !stream.finished)
              .flatMap((stream) => stream.lines.filter((node) => !node.end).map((node) => ({ stream, node })))
              .reduce<{ stream: Stream; node: TraceLine } | undefined>((latest, call) => {
                  return !latest || (call.node.start?.timestamp ?? '') >= (latest.node.start?.timestamp ?? '')
                      ? call
                      : latest;
              }, undefined)
        : undefined;

    function jump() {
        if (!active) return;
        const id = rowId(active.stream, active.node);
        setSelected(id);
        focusEvidence(document.getElementById(id));
    }

    return (
        <section className={panelClass} aria-labelledby={headingId}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                    <ListBulletIcon className="size-5 shrink-0" />
                    <Heading id={headingId} level={2} size="lg">
                        {t('Execution trace')}
                    </Heading>
                    <ReportHelp label={t('Execution trace')} topic="run.trace" />
                </div>
                {active ? (
                    <Button type="button" variant="subtle" size="sm" onClick={jump}>
                        {t('Jump to active call')}
                    </Button>
                ) : (
                    offerCollapse &&
                    hiddenCount > 0 && (
                        <Button
                            type="button"
                            variant="subtle"
                            size="sm"
                            onClick={() => setCollapse(!collapseCompleted)}
                        >
                            {collapseCompleted
                                ? t('Show completed calls ({count})', { count: hiddenCount })
                                : t('Collapse completed calls')}
                        </Button>
                    )
                )}
            </div>
            {!tree.length ? (
                <p className={mutedClass}>
                    {live ? t('Waiting for the runner’s first event.') : t('No calls were recorded.')}
                </p>
            ) : (
                <div
                    className="max-h-[min(60vh,36rem)] overflow-auto p-0.5"
                    role="region"
                    aria-label={t('Recorded calls')}
                    tabIndex={0}
                >
                    {tree.map((stream, index) => {
                        const streamLive = live && !stream.finished;
                        const timeline = traceTimeline(stream, now, streamLive);
                        const lines = collapseCompleted && !live ? compact[index] : stream.lines;
                        return (
                            <div key={stream.key} className="min-w-0 space-y-1 not-first:mt-4">
                                {tree.length > 1 && (
                                    <Heading level={3}>{t('Recording {number}', { number: index + 1 })}</Heading>
                                )}
                                {timeline.end > 0 && (
                                    <div
                                        className={`${rowLayout} max-[720px]:hidden text-xs text-zinc-500 dark:text-zinc-400`}
                                        aria-hidden="true"
                                    >
                                        <span>{t('Operation')}</span>
                                        <span className="flex justify-between gap-1">
                                            <span>0</span>
                                            <span>{formatDuration(timeline.end)}</span>
                                        </span>
                                        <span>{t('Status')}</span>
                                        <span className="text-right">{t('Duration')}</span>
                                    </div>
                                )}
                                <ul className="divide-y divide-zinc-200 dark:divide-zinc-700">
                                    {lines.map((node) => {
                                        const id = rowId(stream, node);
                                        const { event } = node;
                                        const status = spanStatus(node, streamLive);
                                        const span = timeline.spans.get(node.id);
                                        const related =
                                            event.kind === 'check' &&
                                            criterion?.kind === 'check' &&
                                            event.check === criterion.number &&
                                            (event.step ?? null) === (criterion.step ?? null);
                                        const expanded = selected === id;
                                        const check = checkEvidence(event, job);
                                        return (
                                            <li key={node.id}>
                                                <button
                                                    id={id}
                                                    type="button"
                                                    aria-expanded={expanded}
                                                    aria-controls={expanded ? detailId : undefined}
                                                    className={`${rowLayout} w-full cursor-pointer rounded-sm text-start hover:bg-zinc-100 aria-expanded:bg-zinc-100 dark:hover:bg-zinc-700 dark:aria-expanded:bg-zinc-700 ${related ? 'bg-blue-50 dark:bg-blue-950/30' : ''}`}
                                                    onClick={() => setSelected(expanded ? undefined : id)}
                                                >
                                                    <span
                                                        className="flex min-w-0 items-center gap-1.5"
                                                        style={{ paddingInlineStart: Math.min(node.depth, 6) * 9 }}
                                                    >
                                                        <ChevronRightIcon
                                                            className={`size-3.5 shrink-0 ${expanded ? 'rotate-90' : ''}`}
                                                        />
                                                        <span className="min-w-0 wrap-anywhere">
                                                            <small className="block text-zinc-600 dark:text-zinc-300">
                                                                {kindLabel(event)}
                                                            </small>
                                                            <strong className="font-medium">
                                                                {eventTitle(event, job)}
                                                            </strong>
                                                            {event.boundary === 'adapter' && (
                                                                <small className="block text-zinc-600 dark:text-zinc-300">
                                                                    {t('Adapter boundary')}
                                                                </small>
                                                            )}
                                                        </span>
                                                    </span>
                                                    <span
                                                        className="relative hidden h-2 rounded-sm bg-zinc-100 min-[721px]:block dark:bg-zinc-900/80"
                                                        aria-hidden="true"
                                                    >
                                                        {span && (
                                                            <span
                                                                className={`absolute inset-y-0 min-w-0.5 rounded-sm ${barColors[status] ?? 'bg-zinc-400 dark:bg-zinc-500'}`}
                                                                style={{
                                                                    left: `${span.offset * 100}%`,
                                                                    width: `${span.width * 100}%`,
                                                                }}
                                                            />
                                                        )}
                                                    </span>
                                                    <span>
                                                        <Status value={status} />
                                                    </span>
                                                    <span className="text-right font-mono text-xs whitespace-nowrap">
                                                        {elapsed(node, now, streamLive, formatDuration)}
                                                    </span>
                                                </button>
                                                {expanded && (
                                                    <div
                                                        id={detailId}
                                                        className="border-t border-zinc-200 p-3 dark:border-zinc-700"
                                                    >
                                                        <CallInspection
                                                            node={node}
                                                            live={streamLive}
                                                            facts={callDetails(stream, node, job)}
                                                            summary={checkSummary(event, job)}
                                                            onChoose={
                                                                check
                                                                    ? () =>
                                                                          onChooseCheck(
                                                                              check.number,
                                                                              check.step ?? null,
                                                                          )
                                                                    : undefined
                                                            }
                                                        />
                                                    </div>
                                                )}
                                            </li>
                                        );
                                    })}
                                </ul>
                            </div>
                        );
                    })}
                </div>
            )}
            {job.reason && (
                <Disclosure label={t('Runner details')} topic="trace.runnerDetails">
                    <p className="wrap-anywhere whitespace-pre-wrap">{job.reason}</p>
                </Disclosure>
            )}
        </section>
    );
}

function CallInspection({
    node,
    facts,
    live,
    summary,
    onChoose,
}: {
    node: TraceLine;
    facts: ReturnType<typeof callDetails>;
    live: boolean;
    summary?: string;
    onChoose?: () => void;
}) {
    const id = useId();
    const code = useRef<HTMLDivElement>(null);
    const [raw, setRaw] = useState(false);
    const [feedback, setFeedback] = useState('');
    const records = [node.start, node.end].filter((record): record is TraceEvent => !!record);
    const json = JSON.stringify(records, null, 2);

    async function copy() {
        const result = await copyText(json, code.current?.querySelector('code'));
        setFeedback(
            result === 'copied'
                ? t('Copied')
                : result === 'selected'
                  ? t('JSON selected. Use your device’s copy command.')
                  : t('Copy the JSON from the raw view.'),
        );
    }

    return (
        <div className="space-y-3">
            {onChoose && (
                <div className="flex flex-wrap items-center gap-2">
                    {summary && <strong className="text-sm">{summary}</strong>}
                    <Button type="button" size="xs" iconTrailing={ArrowTopRightOnSquareIcon} onClick={onChoose}>
                        {node.event.name === 'snapshot_equals'
                            ? t('View snapshot comparison')
                            : t('View criterion evidence')}
                    </Button>
                </div>
            )}
            <div className="flex items-center justify-between gap-2">
                <Heading level={3}>{t('Call events')}</Heading>
                <Button
                    type="button"
                    size="xs"
                    variant="subtle"
                    icon={CodeBracketIcon}
                    aria-pressed={raw}
                    aria-controls={id}
                    onClick={() => {
                        setRaw(!raw);
                        setFeedback('');
                    }}
                >
                    {t('Event JSON')}
                </Button>
            </div>
            <div id={id} className="space-y-3">
                {raw ? (
                    <>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className={mutedClass}>
                                {records.length === 1 ? t('1 event') : t('{count} events', { count: records.length })}
                            </span>
                            <span className={mutedClass} role="status">
                                {feedback}
                            </span>
                            <Button type="button" size="xs" icon={ClipboardDocumentIcon} onClick={() => void copy()}>
                                {t('Copy JSON')}
                            </Button>
                        </div>
                        <div ref={code}>
                            <JsonCode source={json} label={t('Raw call events')} />
                        </div>
                    </>
                ) : (
                    <>
                        <ol aria-label={t('Events recorded in this call')} className="space-y-1 text-sm">
                            {records.map((record) => (
                                <li key={record.phase} className="flex flex-wrap items-center gap-2">
                                    <span className="size-2 rounded-full bg-zinc-400" aria-hidden="true" />
                                    <strong>{record.phase === 'started' ? t('Started') : t('Ended')}</strong>
                                    <span
                                        className="font-mono text-xs"
                                        title={record.timestamp}
                                        aria-label={t('Offset from attempt start: {time}', {
                                            time: formatDuration(record.elapsed_s),
                                        })}
                                    >
                                        {Number.isFinite(record.elapsed_s)
                                            ? '+' + formatDuration(record.elapsed_s)
                                            : '—'}
                                    </span>
                                </li>
                            ))}
                        </ol>
                        {!node.start && <p className={mutedClass}>{t('Start event unavailable.')}</p>}
                        {!node.end && (
                            <p className={mutedClass}>
                                {live ? t('Waiting for the end event…') : t('No end event was recorded.')}
                            </p>
                        )}
                        {facts.length > 0 && (
                            <dl className="grid gap-3 text-sm sm:grid-cols-3">
                                {facts.map(([label, value]) => (
                                    <div key={label} className="min-w-0">
                                        <dt className={mutedClass}>{label}</dt>
                                        <dd className="wrap-anywhere">{value}</dd>
                                    </div>
                                ))}
                            </dl>
                        )}
                    </>
                )}
            </div>
        </div>
    );
}
