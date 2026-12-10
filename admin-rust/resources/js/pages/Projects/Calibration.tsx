import { getLocale, t } from '@/i18n';
import DataTable from '@/components/DataTable';
import { projectPath, type Project, type Review } from '@/components/run-report/contracts';
import { linkClass, mutedClass, panelClass, ReportField, Status, statusLabel } from '@/components/run-report/report-ui';
import { timestamp } from '@/features/projects/timestamp.js';
import AppLayout from '@/layouts/AppLayout';
import { Badge, Button, Heading, Select } from '@fluxui-dev/react';
import { ArrowDownTrayIcon, ArrowsRightLeftIcon, ChatBubbleLeftRightIcon, ScaleIcon } from '@fluxui-dev/react/icons';
import { Head, Link, router } from '@inertiajs/react';
import { useState, type ReactNode } from 'react';

interface Evaluation {
    id: string;
    judge?: string | null;
    created_at?: string | null;
    status?: string;
}

interface Source extends Evaluation {
    name?: string | null;
    scenario_id: string;
    regrades: Evaluation[];
}

interface VerdictRow {
    id: string | number;
    criterion: string;
    reviewer?: string | null;
    reviewed_at?: string | null;
    human: string;
    original?: string | null;
    candidate?: string | null;
    reason: string;
    expected_answer?: string | null;
}

interface Candidate {
    environment_id: string;
    environment: string;
    judge: string;
}

interface DatasetRow extends VerdictRow {
    scenario: string;
    source_run: string;
    source_id: string;
    candidate_run?: string | null;
    candidate_id?: string | null;
}

interface CalibrationProps {
    project: Project;
    reviews?: {
        data: (Review & { run_id: string; scenario_id: string })[];
        total: number;
        prev_page_url?: string | null;
        next_page_url?: string | null;
    } | null;
    sources?: Source[];
    comparison?: {
        source_id: string;
        source_run: string;
        candidate_id: string;
        candidate_run: string;
        rows: VerdictRow[];
    } | null;
    reviewSort?: { key: string; direction: 'asc' | 'desc' } | null;
    datasetCandidates?: Candidate[];
    dataset?: {
        selection: Candidate;
        rows: DatasetRow[];
        regraded_recordings: number;
        recordings: number;
        paired: number;
        original_matches: number;
        candidate_matches: number;
    } | null;
}

const candidateKey = (candidate?: Candidate) => (candidate ? candidate.environment_id + ':' + candidate.judge : '');

export default function Calibration(props: CalibrationProps) {
    const base = projectPath(props.project.slug);
    return (
        <AppLayout>
            <Head title={t('Judge calibration')} />
            <div className="min-w-0 space-y-4 text-sm">
                <header className="flex flex-wrap items-end justify-between gap-3">
                    <div className="space-y-2">
                        <Link className={linkClass} href={base}>
                            {props.project.name}
                        </Link>
                        <Heading level={1} size="2xl">
                            {t('Judge calibration')}
                        </Heading>
                        <p className={`max-w-[62ch] ${mutedClass}`}>
                            {t(
                                'Compare judge verdicts with your team’s reviews across recordings or inspect a single regrade.',
                            )}
                        </p>
                    </div>
                    <a
                        className={`inline-flex items-center gap-1.5 ${linkClass}`}
                        href={base + '/calibration/export'}
                        download
                    >
                        <ArrowDownTrayIcon className="size-4" /> {t('Export reviews')}
                    </a>
                </header>
                <CalibrationContent
                    key={`${props.project.id}/${props.comparison?.candidate_id ?? ''}/${candidateKey(props.dataset?.selection)}`}
                    {...props}
                />
            </div>
        </AppLayout>
    );
}

function CalibrationContent({
    project,
    reviews,
    reviewSort,
    comparison,
    sources = [],
    dataset,
    datasetCandidates = [],
}: CalibrationProps) {
    const base = projectPath(project.slug);
    const calibration = base + '/calibration';
    const attemptUrl = (run: string, attempt: string) =>
        base + '/runs/' + encodeURIComponent(run) + '?' + new URLSearchParams({ attempt });
    const [original, setOriginal] = useState(comparison?.source_id ?? '');
    const [candidate, setCandidate] = useState(comparison?.candidate_id ?? '');
    const [selectedDataset, setSelectedDataset] = useState(candidateKey(dataset?.selection));
    const [visiting, setVisiting] = useState<'pair' | 'dataset'>();
    const source = sources.find((item) => item.id === original);
    const displayedSource = sources.find((item) => item.id === comparison?.source_id);
    const displayedRegrade = displayedSource?.regrades.find((item) => item.id === comparison?.candidate_id);
    const selectionChanged = comparison && (original !== comparison.source_id || candidate !== comparison.candidate_id);
    const isDatasetCurrent = selectedDataset === candidateKey(dataset?.selection);

    function chooseSource(id: string) {
        setOriginal(id);
        const chosen = sources.find((row) => row.id === id);
        setCandidate(chosen?.regrades.length === 1 ? chosen.regrades[0].id : '');
    }

    return (
        <div className="space-y-4">
            <section className={`${panelClass} space-y-4`} aria-labelledby="calibration-set">
                <Heading level={2} id="calibration-set" size="lg" className="flex items-center gap-2">
                    <ScaleIcon className="size-5" /> {t('Calibration set')}
                </Heading>
                {datasetCandidates.length ? (
                    <form
                        className="flex flex-wrap items-end gap-3"
                        onSubmit={(event) => {
                            event.preventDefault();
                            const selected = datasetCandidates.find((item) => candidateKey(item) === selectedDataset);
                            if (!selected) return;
                            router.get(
                                calibration + '/dataset',
                                { environment: selected.environment_id, judge: selected.judge },
                                {
                                    onStart: () => setVisiting('dataset'),
                                    onFinish: () => setVisiting(undefined),
                                },
                            );
                        }}
                    >
                        <div className="min-w-0 grow sm:max-w-md">
                            <Select
                                label={t('Candidate judge')}
                                placeholder={t('Choose a judge and environment')}
                                value={selectedDataset}
                                onValueChange={setSelectedDataset}
                                required
                            >
                                {datasetCandidates.map((item) => (
                                    <Select.Option key={candidateKey(item)} value={candidateKey(item)}>
                                        {item.judge} · {item.environment}
                                    </Select.Option>
                                ))}
                            </Select>
                        </div>
                        <Button
                            type="submit"
                            variant="primary"
                            loading={visiting === 'dataset'}
                            disabled={!selectedDataset || isDatasetCurrent}
                        >
                            {t('Compare across recordings')}
                        </Button>
                    </form>
                ) : (
                    <p className={mutedClass}>
                        {t(
                            'Regrade a reviewed recording with a registered judge to start evaluating that judge across the project’s reviews.',
                        )}
                    </p>
                )}
                {dataset && isDatasetCurrent && (
                    <>
                        <div className="space-y-1">
                            <strong>
                                {dataset.selection.judge} · {dataset.selection.environment}
                            </strong>
                            <p className={mutedClass}>
                                {t(
                                    '{completed} of {total} reviewed recordings have a completed regrade for this candidate.',
                                    {
                                        completed: dataset.regraded_recordings,
                                        total: dataset.recordings,
                                    },
                                )}
                            </p>
                            <p className={mutedClass}>
                                {t(
                                    'Uses the latest completed regrade per recording. Agreement uses the {paired} of {total} reviews with verdicts from both evaluations.',
                                    {
                                        paired: dataset.paired,
                                        total: dataset.rows.length,
                                    },
                                )}
                            </p>
                        </div>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <Agreement
                                label={t('Original evaluation')}
                                matched={dataset.original_matches}
                                total={dataset.paired}
                            />
                            <Agreement
                                label={t('Candidate judge')}
                                matched={dataset.candidate_matches}
                                total={dataset.paired}
                            />
                        </div>
                        {!!dataset.rows.length && (
                            <DataTable
                                labelKey="Calibration set verdicts"
                                rows={dataset.rows}
                                rowKey={(row) => String(row.id)}
                                columns={[
                                    {
                                        key: 'scenario',
                                        label: t('Recording'),
                                        value: (row) => row.scenario,
                                        render: (row) => (
                                            <>
                                                <strong>{row.scenario}</strong>
                                                <p className={mutedClass}>
                                                    {t('Attempt {id}', { id: row.source_id.slice(0, 8) })}
                                                </p>
                                            </>
                                        ),
                                    },
                                    {
                                        key: 'criterion',
                                        label: t('Criterion'),
                                        value: (row) => row.criterion,
                                        render: renderCriterion,
                                    },
                                    {
                                        key: 'human',
                                        label: t('Human review'),
                                        value: (row) => row.human,
                                        render: (row) => <Status value={row.human} />,
                                    },
                                    {
                                        key: 'original',
                                        label: t('Original'),
                                        value: (row) => row.original,
                                        render: (row) => (
                                            <DatasetEvaluation
                                                row={row}
                                                verdict={row.original}
                                                label={t('Open source attempt')}
                                                href={attemptUrl(row.source_run, row.source_id)}
                                            />
                                        ),
                                    },
                                    {
                                        key: 'candidate',
                                        label: t('Regrade'),
                                        value: (row) => row.candidate,
                                        render: (row) =>
                                            row.candidate_run && row.candidate_id ? (
                                                <DatasetEvaluation
                                                    row={row}
                                                    verdict={row.candidate}
                                                    label={t('Open regrade attempt')}
                                                    href={attemptUrl(row.candidate_run, row.candidate_id)}
                                                />
                                            ) : (
                                                t('No regrade')
                                            ),
                                    },
                                ]}
                            />
                        )}
                        <Link className={linkClass} href={calibration}>
                            {t('All reviews')}
                        </Link>
                    </>
                )}
            </section>

            <section className={`${panelClass} space-y-4`} aria-labelledby="calibration-pair">
                <Heading level={2} id="calibration-pair" size="lg" className="flex items-center gap-2">
                    <ArrowsRightLeftIcon className="size-5" /> {t('Compare one recording')}
                </Heading>
                {sources.length ? (
                    <form
                        className="grid items-end gap-3 sm:grid-cols-2"
                        onSubmit={(event) => {
                            event.preventDefault();
                            if (!source?.regrades.some((row) => row.id === candidate)) return;
                            router.get(
                                calibration + '/compare',
                                { candidate },
                                {
                                    onStart: () => setVisiting('pair'),
                                    onFinish: () => setVisiting(undefined),
                                },
                            );
                        }}
                    >
                        <ReportField label={t('Recorded attempt')} topic="calibration.source">
                            {(id) => (
                                <Select
                                    id={id}
                                    placeholder={t('Choose recorded evidence')}
                                    value={original}
                                    required
                                    onValueChange={chooseSource}
                                >
                                    {sources.map((item) => (
                                        <Select.Option key={item.id} value={item.id}>
                                            {item.name || item.scenario_id} · {timestamp(item.created_at, getLocale())}{' '}
                                            · {item.id.slice(0, 8)}
                                        </Select.Option>
                                    ))}
                                </Select>
                            )}
                        </ReportField>
                        <ReportField label={t('Regrade')} topic="calibration.attempt">
                            {(id) => (
                                <Select
                                    id={id}
                                    placeholder={source ? t('Choose a regrade') : t('Choose the original first')}
                                    value={candidate}
                                    disabled={!source}
                                    required
                                    onValueChange={setCandidate}
                                >
                                    {source?.regrades.map((item) => (
                                        <Select.Option key={item.id} value={item.id}>
                                            {item.judge || t('Scenario judge')} ·{' '}
                                            {timestamp(item.created_at, getLocale())} · {statusLabel(item.status)} ·{' '}
                                            {item.id.slice(0, 8)}
                                        </Select.Option>
                                    ))}
                                </Select>
                            )}
                        </ReportField>
                        <Button
                            type="submit"
                            variant="primary"
                            className="justify-self-start"
                            loading={visiting === 'pair'}
                            disabled={!candidate || (!!comparison && !selectionChanged)}
                        >
                            {t('Compare verdicts')}
                        </Button>
                    </form>
                ) : (
                    <p className={mutedClass}>
                        {t(
                            'Open a run, record a human review for a criterion, then choose “Regrade saved evidence” in Attempt actions. The pair will appear here.',
                        )}
                    </p>
                )}
            </section>

            {comparison && !selectionChanged && (
                <section className={`${panelClass} space-y-4`} aria-labelledby="judge-agreement">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                        <Heading level={2} id="judge-agreement" size="lg" className="flex items-center gap-2">
                            <ScaleIcon className="size-5" /> {t('Judge agreement')}
                        </Heading>
                        <Link className={linkClass} href={calibration}>
                            {t('All reviews')}
                        </Link>
                    </div>
                    {displayedSource && (
                        <div className="space-y-1">
                            <p className={mutedClass}>{t('Shared recording')}</p>
                            <strong>{displayedSource.name || displayedSource.scenario_id}</strong>
                            <p className={mutedClass}>
                                {t('Attempt {id}', { id: displayedSource.id.slice(0, 8) })} ·{' '}
                                {timestamp(displayedSource.created_at, getLocale())}
                            </p>
                        </div>
                    )}
                    <div className="grid gap-3 sm:grid-cols-2">
                        {(['original', 'candidate'] as const).map((key) => {
                            const label = key === 'original' ? t('Original evaluation') : t('Regrade');
                            const record = key === 'original' ? displayedSource : displayedRegrade;
                            const paired = comparison.rows.filter((row) => row[key] != null);
                            return (
                                <Agreement
                                    key={key}
                                    label={label}
                                    matched={paired.filter((row) => row[key] === row.human).length}
                                    total={paired.length}
                                    missing={comparison.rows.length - paired.length}
                                    details={
                                        <>
                                            {record?.judge || t('Scenario judge')} ·{' '}
                                            {timestamp(record?.created_at, getLocale())}
                                        </>
                                    }
                                />
                            );
                        })}
                    </div>
                    <div className="flex flex-wrap gap-3">
                        <Link className={linkClass} href={attemptUrl(comparison.source_run, comparison.source_id)}>
                            {t('Open original evaluation')}
                        </Link>
                        <Link
                            className={linkClass}
                            href={attemptUrl(comparison.candidate_run, comparison.candidate_id)}
                        >
                            {t('Open regrade')}
                        </Link>
                    </div>
                    {comparison.rows.length ? (
                        <DataTable
                            labelKey="Verdicts by criterion"
                            rows={comparison.rows}
                            rowKey={(row) => String(row.id)}
                            columns={[
                                {
                                    key: 'criterion',
                                    label: t('Criterion'),
                                    value: (row) => row.criterion,
                                    render: renderCriterion,
                                },
                                {
                                    key: 'human',
                                    label: t('Human review'),
                                    value: (row) => row.human,
                                    render: (row) => <Status value={row.human} />,
                                },
                                {
                                    key: 'original',
                                    label: t('Original'),
                                    value: (row) => row.original,
                                    render: (row) => <Status value={row.original || 'unavailable'} />,
                                },
                                {
                                    key: 'candidate',
                                    label: t('Regrade'),
                                    value: (row) => row.candidate,
                                    render: (row) => <Status value={row.candidate || 'unavailable'} />,
                                },
                            ]}
                        />
                    ) : (
                        <p className={mutedClass}>
                            {t('Record a human review on the original run to measure agreement.')}
                        </p>
                    )}
                </section>
            )}

            {!comparison && !dataset && (
                <section className={`${panelClass} space-y-4`} aria-labelledby="human-reviews">
                    <div className="flex items-center gap-2">
                        <ChatBubbleLeftRightIcon className="size-5" />
                        <Heading level={2} id="human-reviews" size="lg">
                            {t('Human reviews')}
                        </Heading>
                        <Badge size="sm">{reviews?.total ?? 0}</Badge>
                    </div>
                    {reviews?.data?.length ? (
                        <DataTable
                            labelKey="Human reviews"
                            rows={reviews.data}
                            rowKey={(row) => String(row.id)}
                            sort={reviewSort ?? undefined}
                            onSort={(key, direction) =>
                                router.get(calibration, key && direction ? { sort: key, direction } : {}, {
                                    preserveScroll: true,
                                    preserveState: true,
                                })
                            }
                            columns={[
                                {
                                    key: 'scenario',
                                    label: t('Scenario'),
                                    value: (row) => row.scenario_id,
                                    render: (row) => (
                                        <Link className={linkClass} href={attemptUrl(row.run_id, row.job_id)}>
                                            {row.scenario_id}
                                        </Link>
                                    ),
                                },
                                { key: 'criterion', label: t('Criterion'), value: (row) => row.criterion },
                                {
                                    key: 'human',
                                    label: t('Human verdict'),
                                    value: (row) => row.verdict,
                                    render: (row) => <Status value={row.verdict} />,
                                },
                                {
                                    key: 'review',
                                    label: t('Review'),
                                    value: (row) => row.reason,
                                    render: (row) => (
                                        <>
                                            {row.reason}
                                            {row.expected_answer && <p className={mutedClass}>{row.expected_answer}</p>}
                                        </>
                                    ),
                                },
                            ]}
                        />
                    ) : (
                        <p className={mutedClass}>
                            {t('No human reviews yet. Open a run and review a criterion to add one.')}
                        </p>
                    )}
                    {(reviews?.prev_page_url || reviews?.next_page_url) && (
                        <nav aria-label={t('Review pages')} className="flex gap-3">
                            {reviews.prev_page_url && (
                                <Link className={linkClass} href={reviews.prev_page_url}>
                                    {t('Previous')}
                                </Link>
                            )}
                            {reviews.next_page_url && (
                                <Link className={linkClass} href={reviews.next_page_url}>
                                    {t('Next')}
                                </Link>
                            )}
                        </nav>
                    )}
                </section>
            )}
        </div>
    );
}

function renderCriterion(row: VerdictRow) {
    return (
        <>
            <strong>{row.criterion}</strong>
            <p className={`${mutedClass} whitespace-pre-wrap`}>{row.reason}</p>
            {row.expected_answer && (
                <p className={`${mutedClass} whitespace-pre-wrap`}>
                    {t('Expected answer · {answer}', { answer: row.expected_answer })}
                </p>
            )}
            <p className={mutedClass}>
                {row.reviewer || t('Reviewer')} · {timestamp(row.reviewed_at, getLocale())}
            </p>
        </>
    );
}

function DatasetEvaluation({
    row,
    verdict,
    label,
    href,
}: {
    row: DatasetRow;
    verdict?: string | null;
    label: string;
    href: string;
}) {
    return (
        <div className="space-y-1">
            <Status value={verdict || 'unavailable'} />
            {verdict != null && verdict !== row.human && (
                <p className="text-sm font-medium text-amber-800 dark:text-amber-200">
                    {t('Differs from human review')}
                </p>
            )}
            <p>
                <Link className={linkClass} href={href} aria-label={`${label} · ${row.scenario} · ${row.criterion}`}>
                    {label}
                </Link>
            </p>
        </div>
    );
}

function Agreement({
    label,
    matched,
    total,
    missing,
    details,
}: {
    label: string;
    matched: number;
    total: number;
    missing?: number;
    details?: ReactNode;
}) {
    return (
        <div className="space-y-2 rounded-md border border-zinc-200 p-3 dark:border-zinc-700">
            <Heading level={3}>{label}</Heading>
            {details && <p className={mutedClass}>{details}</p>}
            {total > 0 ? (
                <>
                    <p>
                        <strong className="tabular-nums">
                            {matched} / {total}
                        </strong>{' '}
                        {t('agreed with human review')}
                    </p>
                    <progress
                        className="block h-2 w-full accent-emerald-600"
                        max={total}
                        value={matched}
                        aria-label={t('{label} agreement with human reviews', { label })}
                    />
                </>
            ) : (
                <p className={mutedClass}>{t('No paired verdicts')}</p>
            )}
            {!!missing && (
                <p className={mutedClass}>{t('Reviews without a judge verdict: {count}', { count: missing })}</p>
            )}
        </div>
    );
}
