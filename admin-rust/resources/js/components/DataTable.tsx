import { t } from '@/i18n';
import { Table } from '@fluxui-dev/react';
import { useEffect, useRef, useState, type Key, type ReactNode, type PointerEvent } from 'react';
import { cycleSort, sortedRows } from '../features/projects/tableSort.js';

import { clampColumn, columnLimits, defaultColumnWidths, readColumnWidths } from './tableLayout.js';

type Sort = { key: string; direction: 'asc' | 'desc' };
type Column<Row> = {
    key: string;
    label: string;
    value?: (row: Row) => string | number | bigint | boolean | null | undefined;
    render?: (row: Row) => ReactNode;
    type?: 'text' | 'number' | 'time';
    sortable?: boolean;
    minWidth?: number;
    width?: number;
    maxWidth?: number;
    grow?: number;
};

interface Props<Row> {
    rows: Row[];
    columns: Column<Row>[];
    rowKey: (row: Row) => Key;
    labelKey: string;
    sort?: Sort | null;
    onSort?: (key: string, direction: 'asc' | 'desc' | null) => void;
    rowClassName?: (row: Row) => string | undefined;
    rowLimit?: number;
}
export default function DataTable<Row>({
    labelKey,
    columns,
    rows,
    rowKey,
    sort,
    onSort,
    rowClassName,
    rowLimit,
}: Props<Row>) {
    const key = 'simulhausen.table-widths:' + JSON.stringify([labelKey, columns.map((c) => c.key)]);
    const frame = useRef<HTMLDivElement>(null);
    const [viewport, setViewport] = useState(0);
    const load = () => {
        try {
            return readColumnWidths(localStorage.getItem(key), columns);
        } catch {
            return null;
        }
    };
    const [saved, setSaved] = useState(() => ({ key, widths: load() }));
    if (saved.key !== key) setSaved({ key, widths: load() });
    useEffect(() => {
        const node = frame.current;
        if (!node) return;
        const observer = new ResizeObserver(() => setViewport(node.clientWidth));
        observer.observe(node);
        return () => observer.disconnect();
    }, []);
    const widths = saved.widths ?? defaultColumnWidths(columns, viewport);
    const [localSort, setLocalSort] = useState<Sort | null>(null);
    const active = onSort ? sort : localSort;
    const displayed = onSort
        ? rows
        : sortedRows(
              rows,
              columns.filter((c) => c.value).map((c) => ({ ...c, value: c.value! })),
              active ?? null,
          );
    function save(widths: number[] | null) {
        setSaved({ key, widths });
        try {
            if (widths) localStorage.setItem(key, JSON.stringify(widths));
            else localStorage.removeItem(key);
        } catch {
            /* In-memory resizing still works. */
        }
    }

    function resize(e: PointerEvent<HTMLSpanElement>, index: number) {
        if (e.button !== 0) return;
        e.preventDefault();
        const handle = e.currentTarget;
        const origin = e.clientX;
        const initial = widths[index];
        handle.setPointerCapture(e.pointerId);
        const change = (event: globalThis.PointerEvent) =>
            save(
                widths.map((w, i) => (i === index ? clampColumn(columns[index], initial + event.clientX - origin) : w)),
            );
        const finish = () => {
            handle.removeEventListener('pointermove', change);
            handle.removeEventListener('lostpointercapture', finish);
        };
        handle.addEventListener('pointermove', change);
        handle.addEventListener('lostpointercapture', finish);
    }
    return (
        <div ref={frame} className="min-w-0">
            <Table
                aria-label={t(labelKey)}
                className="table-fixed"
                style={{ width: widths.reduce((a, b) => a + b, 0) }}
            >
                <colgroup>
                    {columns.map((col, i) => (
                        <col key={col.key} style={{ width: widths[i] }} />
                    ))}
                </colgroup>
                <thead>
                    <tr>
                        {columns.map((col, i) => {
                            const direction = col.key === active?.key ? active.direction : undefined;
                            const canSort = col.sortable !== false && !!col.value;
                            return (
                                <th
                                    scope="col"
                                    key={col.key}
                                    className="relative border-b border-zinc-300 px-3 py-2 text-start text-xs font-medium text-zinc-600 dark:border-zinc-700 dark:text-zinc-300"
                                    aria-sort={
                                        direction === 'asc'
                                            ? 'ascending'
                                            : direction === 'desc'
                                              ? 'descending'
                                              : undefined
                                    }
                                >
                                    {canSort ? (
                                        <button
                                            type="button"
                                            className="inline-flex items-center gap-1"
                                            onClick={() => {
                                                const next = cycleSort(active ?? null, col.key);
                                                if (onSort) onSort(col.key, next?.direction ?? null);
                                                else setLocalSort(next);
                                            }}
                                        >
                                            {col.label}
                                            <span aria-hidden="true" className="inline-block w-3">
                                                {direction === 'asc' ? '↑' : direction === 'desc' ? '↓' : ''}
                                            </span>
                                        </button>
                                    ) : (
                                        col.label
                                    )}
                                    <span
                                        role="separator"
                                        aria-label={t('Resize {column}', { column: col.label })}
                                        aria-orientation="vertical"
                                        aria-valuemin={columnLimits(col).min}
                                        aria-valuemax={columnLimits(col).max}
                                        aria-valuenow={widths[i]}
                                        tabIndex={0}
                                        onPointerDown={(e) => resize(e, i)}
                                        onKeyDown={(e) => {
                                            if (
                                                e.key !== 'ArrowLeft' &&
                                                e.key !== 'ArrowRight' &&
                                                e.key !== 'Home' &&
                                                e.key !== 'End'
                                            )
                                                return;
                                            e.preventDefault();
                                            const limits = columnLimits(col);
                                            const step = e.shiftKey ? 48 : 16;
                                            const next =
                                                e.key === 'Home'
                                                    ? limits.min
                                                    : e.key === 'End'
                                                      ? limits.max
                                                      : widths[i] + (e.key === 'ArrowLeft' ? -step : step);
                                            save(
                                                widths.map((width, index) =>
                                                    index === i ? clampColumn(col, next) : width,
                                                ),
                                            );
                                        }}
                                        className="absolute inset-y-0 end-0 w-2 touch-none cursor-col-resize border-e border-zinc-200 hover:border-blue-500 focus-visible:border-blue-500 dark:border-zinc-700"
                                    />
                                </th>
                            );
                        })}
                    </tr>
                </thead>
                <Table.Rows>
                    {displayed.slice(0, rowLimit).map((row) => (
                        <Table.Row key={rowKey(row)} className={rowClassName?.(row)}>
                            {columns.map((col) => (
                                <Table.Cell key={col.key} className="whitespace-normal break-words px-3 py-2">
                                    {col.render ? col.render(row) : String(col.value?.(row) ?? '—')}
                                </Table.Cell>
                            ))}
                        </Table.Row>
                    ))}
                </Table.Rows>
            </Table>
            {saved.widths && (
                <button className="my-1 text-xs underline" type="button" onClick={() => save(null)}>
                    {t('Reset column widths')}
                </button>
            )}
        </div>
    );
}
