import { t } from '@/i18n';
import { Checkbox, Input, Select, Textarea } from '@fluxui-dev/react';
import { declarationError } from './declarationError';
import { Field } from './Fields';
import { isTable, readJson, writeJson, type FieldSpec } from './scenarioDocument.js';

export interface JsonDraft {
    text: string;
    error?: string;
}
export type JsonDrafts = Record<string, JsonDraft>;

function display(value: unknown, lines: boolean) {
    if (lines) return Array.isArray(value) ? value.join('\n') : '';
    if (typeof value === 'string') return value;
    return typeof value === 'number' || typeof value === 'bigint' || typeof value === 'boolean' ? String(value) : '';
}

export default function EditorField({
    field,
    value,
    disabled,
    update,
    suggestionPrefix,
    jsonDraft,
    onJsonDraft,
}: {
    field: FieldSpec;
    value: unknown;
    disabled: boolean;
    update: (value: unknown) => void;
    suggestionPrefix: string;
    jsonDraft?: JsonDraft;
    onJsonDraft: (draft: JsonDraft) => void;
}) {
    const label = field.label;
    const help = `editor.field.${label}`;
    if (field.type === 'json') {
        return (
            <JsonField
                label={t(label)}
                help={help}
                value={value === undefined ? field.empty : value}
                disabled={disabled}
                table={field.empty !== undefined}
                draft={jsonDraft}
                onDraft={onJsonDraft}
                update={update}
            />
        );
    }
    if (field.type === 'checkbox') {
        return (
            <Field label={t(label)} help={help} checkbox>
                {(id) => <Checkbox id={id} disabled={disabled} checked={value === true} onCheckedChange={update} />}
            </Field>
        );
    }

    const current = display(value, field.type === 'lines');
    const numeric = field.type === 'number' || field.type === 'integer';
    function change(next: string) {
        if (field.type === 'lines') update(next === '' ? [] : next.split('\n'));
        else update(numeric && next !== '' ? Number(next) : next);
    }

    return (
        <Field label={t(label)} help={help}>
            {(id) => {
                if (field.type === 'textarea' || field.type === 'lines') {
                    return (
                        <Textarea
                            id={id}
                            disabled={disabled}
                            rows={2}
                            value={current}
                            onChange={(event) => change(event.target.value)}
                        />
                    );
                }
                if (field.type === 'select') {
                    const choices = field.choices ?? {};
                    return (
                        <Select
                            id={id}
                            disabled={disabled}
                            value={current}
                            onChange={(event) => change(event.target.value)}
                        >
                            {!Object.hasOwn(choices, current) && <option value={current}>{current}</option>}
                            {Object.entries(choices).map(([key, label]) => (
                                <option key={key} value={key}>
                                    {t(label)}
                                </option>
                            ))}
                        </Select>
                    );
                }
                return (
                    <Input
                        id={id}
                        disabled={disabled}
                        type={numeric ? 'number' : 'text'}
                        value={current}
                        min={field.min}
                        list={field.suggestions ? suggestionPrefix + field.suggestions : undefined}
                        step={field.type === 'number' ? 'any' : undefined}
                        placeholder={field.placeholder}
                        onChange={(event) => {
                            if (!event.target.validity.badInput) change(event.target.value);
                        }}
                    />
                );
            }}
        </Field>
    );
}

export function JsonField({
    label,
    help,
    value,
    disabled,
    table,
    draft,
    onDraft,
    update,
}: {
    label: string;
    help: string;
    value: unknown;
    disabled: boolean;
    table: boolean;
    draft?: JsonDraft;
    onDraft: (draft: JsonDraft) => void;
    update: (value: unknown) => void;
}) {
    function change(text: string) {
        let parsed: unknown;
        try {
            parsed = readJson(text);
            if (table && !isTable(parsed)) throw new Error('Enter a JSON object.');
        } catch (problem) {
            onDraft({ text, error: declarationError(problem, 'The JSON could not be read.') });
            return;
        }
        onDraft({ text });
        update(parsed);
    }

    return (
        <Field label={label} help={help}>
            {(id) => (
                <>
                    <Textarea
                        id={id}
                        disabled={disabled}
                        rows={3}
                        className="font-mono"
                        spellCheck={false}
                        value={draft?.text ?? writeJson(value) ?? ''}
                        invalid={!!draft?.error}
                        aria-describedby={draft?.error ? id + '-error' : undefined}
                        onChange={(event) => change(event.target.value)}
                    />
                    {draft?.error && (
                        <p id={id + '-error'} className="text-sm text-red-700 dark:text-red-300">
                            {draft.error}
                        </p>
                    )}
                </>
            )}
        </Field>
    );
}

export function withField(model: Record<string, unknown>, field: FieldSpec, value: unknown) {
    const next = { ...model, [field.key]: value };
    if (field.optional && value === '') delete next[field.key];
    return next;
}
