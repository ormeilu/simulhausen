interface Sizing {
    width?: number;
    minWidth?: number;
    maxWidth?: number;
    grow?: number;
    hideLabel?: boolean;
}
export function columnLimits(col: Sizing): { min: number; max: number };
export function clampColumn(col: Sizing, width: number): number;
export function defaultColumnWidths(cols: Sizing[], viewport: number): number[];
export function readColumnWidths(text: string | null, cols: Sizing[]): number[] | null;
