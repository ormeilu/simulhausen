export interface Sort {
    key: string;
    direction: 'asc' | 'desc';
}

export interface Column<Row> {
    key: string;
    label: string;
    value: (row: Row) => unknown;
    type?: 'number' | 'time' | 'text';
}

export function cycleSort(sort: Sort | null, key: string): Sort | null;
export function sortedRows<Row>(rows: Row[], columns: Column<Row>[], sort: Sort | null): Row[];
