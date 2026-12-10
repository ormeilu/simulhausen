import { getLocale, serverMessage, t } from '@/i18n';
import { timestamp } from '@/features/projects/timestamp.js';
import { Button, Select, Textarea } from '@fluxui-dev/react';
import { router, useForm } from '@inertiajs/react';
import { useEffect, useRef, useState } from 'react';
import type { Criterion, Job, Review } from './contracts';
import { criterionName } from './criteria-data';
import { Disclosure, focusEvidence, mutedClass, ReportField, Status } from './report-ui';

const actionNames: Record<string, string> = {
    regrade: 'Regrade saved evidence',
    repeat: 'Repeat with the same data',
    execute: 'New attempt',
};

export function ErrorMessages({ errors }: { errors: object }) {
    const messages = Object.values(errors).flat().filter(Boolean);
    return messages.length ? (
        <ul className="space-y-1 text-sm text-red-700 dark:text-red-300" role="alert">
            {messages.map((message, index) => (
                <li key={index}>{serverMessage(String(message))}</li>
            ))}
        </ul>
    ) : null;
}

export function RepeatSuite({ path }: { path: string }) {
    const form = useForm({});
    return (
        <div className="space-y-2">
            <Button type="button" size="sm" loading={form.processing} onClick={() => form.post(path + '/repeat')}>
                {t('Run these revisions again')}
            </Button>
            <ErrorMessages errors={form.errors} />
        </div>
    );
}

export function FollowUp({
    job,
    path,
    judges,
    canAct,
    canRepeatSuite,
    criteria,
    selected,
    reviews,
    reviewOpen,
    onReviewOpenChange,
    reviewFocus,
}: {
    job: Job;
    path: string;
    judges: string[];
    canAct: boolean;
    canRepeatSuite: boolean;
    criteria: Criterion[];
    selected?: Criterion;
    reviews: Review[];
    reviewOpen: boolean;
    onReviewOpenChange: (open: boolean) => void;
    reviewFocus?: { criterion: string };
}) {
    const [judgeAlias, setJudgeAlias] = useState('');
    const [revision, setRevision] = useState('');
    const [pending, setPending] = useState<string>();
    const [actionErrors, setActionErrors] = useState<object>({});
    const actions = job.available_actions ?? [];
    const jobPath = path + '/jobs/' + encodeURIComponent(job.id);
    const criterion = selected ? criterionName(selected) : '';
    const review = useForm({ criterion, verdict: 'pass', reason: '', expected_answer: '' });
    const setReviewData = review.setData;
    const criterionInput = useRef<HTMLSelectElement>(null);
    const savedReview = useRef<HTMLElement>(null);
    const firstMatchingReview = reviews.find((row) => row.criterion === reviewFocus?.criterion);

    useEffect(() => {
        setReviewData('criterion', criterion);
    }, [criterion, setReviewData]);

    useEffect(() => {
        if (!reviewFocus || !reviewOpen) return;
        if (canAct) {
            setReviewData('criterion', reviewFocus.criterion);
            focusEvidence(criterionInput.current);
        } else {
            focusEvidence(savedReview.current);
        }
    }, [canAct, reviewFocus, reviewOpen, setReviewData]);

    function runAction(operation: string) {
        const overrides =
            operation === 'regrade'
                ? {
                      ...(judgeAlias ? { judge_alias: judgeAlias } : {}),
                      ...(revision ? { revision } : {}),
                  }
                : {};
        setActionErrors({});
        router.post(
            jobPath + '/actions',
            { operation, ...overrides },
            {
                onStart: () => setPending(operation),
                onFinish: () => setPending(undefined),
                onError: setActionErrors,
                onNetworkError: () => {
                    setActionErrors({ connection: t('Could not reach the server. Try the action again.') });
                },
            },
        );
    }

    return (
        <>
            {canAct && (!!actions.length || canRepeatSuite) && (
                <Disclosure label={t('Attempt actions')} topic="report.actions">
                    <div className="space-y-3">
                        {actions.includes('regrade') && !!judges.length && (
                            <ReportField label={t('Judge for regrade')} topic="run.judge">
                                {(id) => (
                                    <Select id={id} value={judgeAlias} onValueChange={setJudgeAlias}>
                                        <Select.Option value="">{t('Original settings')}</Select.Option>
                                        {judges.map((alias) => (
                                            <Select.Option key={alias} value={alias}>
                                                {alias}
                                            </Select.Option>
                                        ))}
                                    </Select>
                                )}
                            </ReportField>
                        )}
                        {actions.includes('regrade') && !!job.regrade_revisions?.length && (
                            <ReportField label={t('Criteria for regrade')} topic="run.revision">
                                {(id) => (
                                    <Select id={id} value={revision} onValueChange={setRevision}>
                                        <Select.Option value="">{t('Original revision')}</Select.Option>
                                        {job.regrade_revisions?.map((row) => (
                                            <Select.Option key={row.id} value={row.id}>
                                                {t('Revision {number} · {name}', {
                                                    number: row.number,
                                                    name: row.name,
                                                })}
                                            </Select.Option>
                                        ))}
                                    </Select>
                                )}
                            </ReportField>
                        )}
                        <div className="flex flex-wrap gap-2">
                            {actions.map((operation) => (
                                <Button
                                    key={operation}
                                    type="button"
                                    size="sm"
                                    loading={pending === operation}
                                    disabled={pending != null}
                                    onClick={() => runAction(operation)}
                                >
                                    {t(actionNames[operation] ?? operation)}
                                </Button>
                            ))}
                            {canRepeatSuite && <RepeatSuite path={path} />}
                        </div>
                        <ErrorMessages errors={actionErrors} />
                    </div>
                </Disclosure>
            )}
            {((canAct && criteria.length > 0) || reviews.length > 0) && (
                <div id="human-review">
                    <Disclosure
                        label={t('Human review')}
                        topic="report.review"
                        count={reviews.length}
                        open={reviewOpen}
                        onOpenChange={onReviewOpenChange}
                    >
                        {reviews.map((row) => (
                            <article
                                key={row.id}
                                ref={row === firstMatchingReview ? savedReview : undefined}
                                tabIndex={row === firstMatchingReview ? -1 : undefined}
                                className="space-y-1 border-b border-zinc-200 pb-2 dark:border-zinc-700"
                            >
                                <div className="flex flex-wrap items-center gap-2">
                                    <strong>{row.criterion}</strong>
                                    <Status value={row.verdict} />
                                </div>
                                <p className="wrap-anywhere whitespace-pre-wrap">{row.reason}</p>
                                {row.expected_answer && (
                                    <p className={mutedClass}>
                                        {t('Expected answer · {answer}', { answer: row.expected_answer })}
                                    </p>
                                )}
                                {(row.reviewer || row.created_at) && (
                                    <p className={mutedClass}>
                                        {row.reviewer || t('Reviewer')}
                                        {row.created_at && <> · {timestamp(row.created_at, getLocale())}</>}
                                    </p>
                                )}
                            </article>
                        ))}
                        {canAct && criteria.length > 0 && (
                            <form
                                className="space-y-3"
                                onSubmit={(event) => {
                                    event.preventDefault();
                                    review.post(jobPath + '/reviews', {
                                        preserveScroll: true,
                                        onSuccess: () => review.reset('reason'),
                                    });
                                }}
                            >
                                <ReportField label={t('Criterion')} topic="run.review.criterion">
                                    {(id) => (
                                        <Select
                                            ref={criterionInput}
                                            id={id}
                                            name="criterion"
                                            value={review.data.criterion}
                                            required
                                            onValueChange={(value) => review.setData('criterion', value)}
                                        >
                                            <Select.Option value="" disabled>
                                                {t('Choose a criterion')}
                                            </Select.Option>
                                            {criteria.map((row) => (
                                                <Select.Option key={row.key} value={criterionName(row)}>
                                                    {row.name || row.label}
                                                </Select.Option>
                                            ))}
                                        </Select>
                                    )}
                                </ReportField>
                                <ReportField label={t('Expected verdict')} topic="run.review.verdict">
                                    {(id) => (
                                        <Select
                                            id={id}
                                            name="verdict"
                                            value={review.data.verdict}
                                            onValueChange={(value) => review.setData('verdict', value)}
                                        >
                                            <Select.Option value="pass">{t('Pass')}</Select.Option>
                                            <Select.Option value="fail">{t('Fail')}</Select.Option>
                                            <Select.Option value="unverified">{t('Unverified')}</Select.Option>
                                        </Select>
                                    )}
                                </ReportField>
                                <ReportField label={t('Reason')} topic="run.review.reason">
                                    {(id) => (
                                        <Textarea
                                            id={id}
                                            name="reason"
                                            value={review.data.reason}
                                            required
                                            rows={3}
                                            onValueChange={(value) => review.setData('reason', value)}
                                        />
                                    )}
                                </ReportField>
                                <ReportField label={t('Expected answer (optional)')} topic="run.review.answer">
                                    {(id) => (
                                        <Textarea
                                            id={id}
                                            name="expected_answer"
                                            value={review.data.expected_answer}
                                            rows={3}
                                            onValueChange={(value) => review.setData('expected_answer', value)}
                                        />
                                    )}
                                </ReportField>
                                <ErrorMessages errors={review.errors} />
                                <Button type="submit" size="sm" loading={review.processing}>
                                    {t('Record review')}
                                </Button>
                            </form>
                        )}
                    </Disclosure>
                </div>
            )}
        </>
    );
}
