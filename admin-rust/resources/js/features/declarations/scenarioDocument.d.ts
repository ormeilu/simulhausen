export type Table = Record<string, unknown>;
export type Format = 'toml' | 'json';
export type Entry = Table & { id: string; name: string };

export interface FieldSpec {
    key: string;
    label: string;
    type: 'text' | 'json' | 'select' | 'checkbox' | 'textarea' | 'lines' | 'number' | 'integer';
    optional?: boolean;
    empty?: Table;
    min?: number;
    placeholder?: string;
    suggestions?: string;
    choices?: Record<string, string>;
}

export interface Kind {
    label: string;
    create: (type?: string) => Table;
    fields?: FieldSpec[];
    action?: string;
}

export const scenarioIdPattern: string;
export function suggestScenarioId(name: string): string;
export function isTable(value: unknown): value is Table;
export function readJson(text: string): unknown;
export function writeJson(value: object | string | number | boolean | bigint | null): string;
export function writeJson(value: unknown): string | undefined;
export function readScenarioDocument(text: string, format: Format): { document: Table; scenarios: Entry[] };
export function readScenario(text: string, format: Format, id: string): { document: Table; scenario: Entry };
export function writeScenario(document: Table, format: Format): string;
export function editableScenario(document: Table, scenario: Entry): Entry;
export function applyScenarioEdit(document: Table, scenario: Entry, edited: Entry): Table;
export const participantKinds: Record<string, Kind>;
export const reservedParticipantNames: string[];
export const generatorFields: FieldSpec[];
export const checkKinds: Record<string, Kind>;
export function checkFields(type: unknown): FieldSpec[] | null;
export function makeCheck(type: string): Table;
export const stepKinds: Record<string, Kind>;
export function stepKind(step: unknown): string;
export function makeStep(kind: string, checkType?: string): Table;
