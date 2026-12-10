import { t } from '@/i18n';
import DataTable from '@/components/DataTable';
import { writeJson } from '@/features/declarations/scenarioDocument.js';
import { Badge, Button } from '@fluxui-dev/react';
import { ClipboardDocumentIcon, CodeBracketIcon } from '@fluxui-dev/react/icons';
import { useEffect, useId, useRef, useState } from 'react';
import type { Snapshot } from './contracts';
import { snapshotColumns, type SnapshotRow } from './criteria-data';
import { copyText, JsonCode, mutedClass } from './report-ui';

export function SnapshotPreview({
    value,
    columns,
    unmatched = [],
    difference,
    limit,
}: {
    value: unknown;
    columns?: string[];
    unmatched?: number[];
    difference?: string;
    limit?: number;
}) {
    const keys = columns ?? snapshotColumns(value) ?? [];
    if (!Array.isArray(value) || !keys.length) {
        return Array.isArray(value) && !value.length ? (
            <p className={mutedClass}>{t('0 records')}</p>
        ) : (
            <JsonCode value={value} />
        );
    }
    if (!value.length) return <p className={mutedClass}>{t('0 records')}</p>;
    const rows = (value as SnapshotRow[]).map((entry, index) => ({ entry, index }));
    const mismatch = new Set(unmatched);
    return (
        <>
            <DataTable<(typeof rows)[number]>
                labelKey="Snapshot records"
                rows={rows}
                rowKey={(row) => String(row.index)}
                rowLimit={limit}
                rowClassName={(row) => (mismatch.has(row.index) ? 'bg-amber-50 dark:bg-amber-950/30' : undefined)}
                columns={keys.map((key, index) => ({
                    key,
                    label: key,
                    value: ({ entry }) => entry[key],
                    render: (row) => (
                        <span className="block wrap-anywhere font-mono text-xs">
                            {Object.hasOwn(row.entry, key) ? String(row.entry[key]) : '—'}
                            {index === 0 && mismatch.has(row.index) && (
                                <small className="block pt-1 font-sans text-xs text-amber-800 dark:text-amber-200">
                                    {difference}
                                </small>
                            )}
                        </span>
                    ),
                }))}
            />
            {limit && limit < rows.length ? (
                <p className={mutedClass}>
                    {t('Showing {count} of {total} records', { count: limit, total: rows.length })}
                </p>
            ) : null}
        </>
    );
}

export function WorldSnapshot({
    snapshot,
    columns,
    selected,
}: {
    snapshot: Snapshot;
    columns?: string[];
    selected: boolean;
}) {
    const headingId = useId();
    const rawId = useId();
    const [raw, setRaw] = useState(false);
    const [pendingCopy, setPendingCopy] = useState(false);
    const [feedback, setFeedback] = useState('');
    const code = useRef<HTMLDivElement>(null);
    const canPreview = !!columns?.length || (Array.isArray(snapshot.value) && snapshot.value.length === 0);
    const json = writeJson(snapshot.value) ?? 'null';

    useEffect(() => {
        if (!pendingCopy) return;
        const selection = window.getSelection();
        const value = code.current?.querySelector('code');
        if (value) selection?.selectAllChildren(value);
        setFeedback(
            value && selection
                ? t('JSON selected. Use your device’s copy command.')
                : t('Copy the JSON from the raw view.'),
        );
        setPendingCopy(false);
    }, [pendingCopy]);

    async function copy() {
        const result = await copyText(json, code.current?.querySelector('code'));
        if (result === 'copied') setFeedback(t('JSON copied.'));
        else {
            setRaw(true);
            setPendingCopy(true);
        }
    }

    return (
        <article
            id={'snapshot-' + snapshot.name}
            aria-labelledby={headingId}
            tabIndex={-1}
            className={`min-w-0 space-y-3 rounded-lg border p-3 ${selected ? 'border-blue-400 dark:border-blue-500' : 'border-zinc-200 dark:border-zinc-700'}`}
        >
            <header className="flex items-start justify-between gap-3">
                <div className="min-w-0 wrap-anywhere">
                    <h3 id={headingId} className="font-semibold">
                        {snapshot.name}
                    </h3>
                    {snapshot.reader && <p className={mutedClass}>{snapshot.reader}</p>}
                </div>
                <Badge size="sm">{t('Step {number}', { number: snapshot.step + 1 })}</Badge>
            </header>
            {canPreview && !raw && <SnapshotPreview value={snapshot.value} columns={columns} limit={50} />}
            <div id={rawId} ref={code} hidden={canPreview && !raw}>
                {(raw || !canPreview) && <JsonCode source={json} />}
            </div>
            <div className="flex flex-wrap items-center gap-2">
                {canPreview && (
                    <Button
                        type="button"
                        size="xs"
                        icon={CodeBracketIcon}
                        aria-expanded={raw}
                        aria-controls={rawId}
                        onClick={() => setRaw(!raw)}
                    >
                        {raw ? t('Hide raw JSON') : t('Raw JSON')}
                    </Button>
                )}
                <Button type="button" size="xs" icon={ClipboardDocumentIcon} onClick={() => void copy()}>
                    {t('Copy JSON')}
                </Button>
                <span className={mutedClass} role="status">
                    {feedback}
                </span>
            </div>
        </article>
    );
}
