const defaultMinWidth = 96;
const defaultMaxWidth = 1200;

export function columnLimits(column) {
    const min = column.minWidth ?? defaultMinWidth;
    return { min, max: Math.max(min, column.maxWidth ?? defaultMaxWidth) };
}

export function clampColumn(column, width) {
    const { min, max } = columnLimits(column);
    return Math.round(Math.min(max, Math.max(min, width)));
}

export function defaultColumnWidths(columns, viewport) {
    const widths = columns.map((column) => clampColumn(column, column.width ?? (column.hideLabel ? 104 : 152)));
    if (viewport <= 0) return widths;
    const total = widths.reduce((sum, width) => sum + width, 0);
    const extra = viewport - total;
    if (!extra) return widths;
    const weights = columns.map((column, index) =>
        extra > 0 ? (column.grow ?? (column.hideLabel ? 0 : 1)) : widths[index] - columnLimits(column).min,
    );
    let remainingWeight = weights.reduce((sum, weight) => sum + weight, 0);
    let remaining = extra;
    return widths.map((width, index) => {
        const weight = weights[index];
        if (!remainingWeight || !weight) return width;
        const updated = clampColumn(columns[index], width + (remaining * weight) / remainingWeight);
        remaining -= updated - width;
        remainingWeight -= weight;
        return updated;
    });
}

export function readColumnWidths(text, columns) {
    try {
        const widths = JSON.parse(text);
        if (!Array.isArray(widths) || widths.length !== columns.length || !widths.every(Number.isFinite)) return null;
        return widths.map((width, index) => clampColumn(columns[index], width));
    } catch {
        return null;
    }
}
