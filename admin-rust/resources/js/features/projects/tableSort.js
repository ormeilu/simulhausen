const textOrder = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: 'base',
});

export function cycleSort(sort, key) {
    if (sort?.key !== key) return { key, direction: 'asc' };
    return sort.direction === 'asc' ? { key, direction: 'desc' } : null;
}

function sortValue(value, type) {
    if (value == null || (typeof value === 'string' && value.trim() === '')) return null;
    if (type === 'time') {
        const time = typeof value === 'number' ? value : value instanceof Date ? value.valueOf() : Date.parse(value);
        return Number.isFinite(time) ? time : null;
    }
    if (type === 'number') {
        if (typeof value === 'bigint') return value;
        const number = Number(value);
        return Number.isFinite(number) ? number : null;
    }
    if (typeof value === 'number' && !Number.isFinite(value)) return null;
    return type === 'text' ? String(value) : value;
}

function compareValues(a, b) {
    const numericA = typeof a === 'number' || typeof a === 'bigint';
    const numericB = typeof b === 'number' || typeof b === 'bigint';
    if (numericA !== numericB) return numericA ? -1 : 1;
    if (numericA) return a < b ? -1 : a > b ? 1 : 0;
    return textOrder.compare(String(a), String(b));
}

export function sortedRows(rows, columns, sort) {
    if (!sort) return rows;
    const column = columns.find(({ key }) => key === sort.key);
    if (!column?.value) return rows;
    return rows
        .map((row, index) => ({
            row,
            index,
            value: sortValue(column.value(row), column.type),
        }))
        .sort((a, b) => {
            if (a.value == null || b.value == null) {
                return a.value == null && b.value == null ? a.index - b.index : a.value == null ? 1 : -1;
            }
            const result = compareValues(a.value, b.value);
            return result ? (sort.direction === 'desc' ? -result : result) : a.index - b.index;
        })
        .map(({ row }) => row);
}
