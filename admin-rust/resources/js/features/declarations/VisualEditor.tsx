import { getLocale, t } from '@/i18n';
import { Button, Heading, Input, Select, Text, Textarea } from '@fluxui-dev/react';
import { ArrowDownIcon, ArrowUpIcon } from '@fluxui-dev/react/icons';
import { useId, useState, type ReactNode } from 'react';
import EditorField, { JsonField, withField, type JsonDraft, type JsonDrafts } from './EditorField';
import {
    describeRow,
    getSuggestions,
    groups,
    readGroup,
    renameParticipantReferences,
    replaceGroup,
    type Group,
} from './editorGroups';
import { checkKinds, isTable, reservedParticipantNames, type Entry, type Table } from './scenarioDocument.js';
import { Field } from './Fields';

interface Props {
    scenario: Entry;
    document: Table;
    writable: boolean;
    disabled: boolean;
    jsonDrafts: JsonDrafts;
    onDrafts: (drafts: JsonDrafts) => void;
    onUpdate: (scenario: Entry) => void;
    onError: (message: string) => void;
}

const initialChoices = {
    generators: '',
    participants: 'target',
    script: 'message',
    checks: 'snapshot_equals',
    checkpoint: 'snapshot_equals',
};

function stringValue(value: unknown) {
    return typeof value === 'string' ? value : '';
}

function Section({ id, title, count, children }: { id: string; title: string; count?: number; children: ReactNode }) {
    return (
        <section
            id={id}
            aria-labelledby={id + '-heading'}
            className="scroll-mt-24 space-y-3 border-t border-zinc-200 pt-4 dark:border-zinc-700"
        >
            <div className="flex items-center gap-2">
                <Heading level={3} id={id + '-heading'}>
                    {title}
                </Heading>
                {count !== undefined && <Text size="sm">{count.toLocaleString(getLocale())}</Text>}
            </div>
            {children}
        </section>
    );
}

export default function VisualEditor({
    scenario,
    document,
    writable,
    disabled,
    jsonDrafts,
    onDrafts,
    onUpdate,
    onError,
}: Props) {
    const [selected, setSelected] = useState(initialChoices);
    const [names, setNames] = useState({ generators: '', participants: '' });
    const [rowIdentity] = useState(() => ({ keys: new WeakMap<object, string>(), next: 0 }));
    const rowKeys = rowIdentity.keys;
    const suggestionPrefix = useId() + '-';
    const world = isTable(scenario.world) ? scenario.world : null;
    const target = isTable(scenario.target) && scenario.target.type === 'registered' ? scenario.target : null;
    const criteria = Array.isArray(scenario.criteria) ? scenario.criteria : null;
    const readonly = !writable || disabled;

    function nameError(group: Group, entries: Table, name: string, previous?: string) {
        if (!name && 'nameLabel' in group) {
            return t(group.id === 'generators' ? 'Enter a generator output name.' : 'Enter a participant name.');
        }
        if (group.id === 'participants' && reservedParticipantNames.includes(name))
            return t('“{name}” is reserved for the built-in participants.', { name });
        if (name !== previous && Object.hasOwn(entries, name)) return t('“{name}” is already in use.', { name });
        return '';
    }

    function groupSection(group: Group) {
        const nameLabel = 'nameLabel' in group ? group.nameLabel : undefined;
        const source = readGroup(scenario, group.id);
        const keyed = group.id === 'generators' || group.id === 'participants';
        const named = isTable(source) ? source : {};
        const list = Array.isArray(source) ? source : [];
        const valid = source == null || (keyed ? isTable(source) : Array.isArray(source));
        const entries: [string, unknown][] = keyed
            ? Object.entries(named)
            : list.map((value, index) => [String(index), value]);
        const assign = (values: Table | unknown[]) => onUpdate(replaceGroup(scenario, group.id, values));

        function add() {
            if (group.id === 'generators' || group.id === 'participants') {
                const name = names[group.id].trim();
                const problem = nameError(group, named, name);
                if (problem) {
                    onError(problem);
                    return;
                }
                assign({ ...named, [name]: group.create(selected[group.id], selected.checkpoint) });
                setNames({ ...names, [group.id]: '' });
                return;
            }
            const values = [...list];
            const tail = list.at(-1);
            const beforeJudge =
                group.id === 'script' && isTable(tail) && tail.judge === true && selected.script !== 'final_judge';
            values.splice(
                beforeJudge ? values.length - 1 : values.length,
                0,
                group.create(selected[group.id], selected.checkpoint),
            );
            assign(values);
        }

        function rename(raw: string, previous: string) {
            const name = raw.trim();
            const problem = nameError(group, named, name, previous);
            if (problem) {
                onError(problem);
                return previous;
            }
            if (name === previous) return name;
            const renamed = Object.fromEntries(entries.map(([key, value]) => [key === previous ? name : key, value]));
            const next = replaceGroup(scenario, group.id, renamed);
            if (group.id !== 'participants') {
                onUpdate(next);
                return name;
            }
            const updated = renameParticipantReferences(next, previous, name);
            if (Array.isArray(updated.script) && Array.isArray(next.script)) {
                updated.script.forEach((value, index) => {
                    const before = (next.script as unknown[])[index];
                    const key = before && typeof before === 'object' ? rowKeys.get(before) : undefined;
                    if (key && value && typeof value === 'object') rowKeys.set(value, key);
                });
            }
            onUpdate(updated);
            return name;
        }

        function remove(key: string, identity: string) {
            onDrafts(Object.fromEntries(Object.entries(jsonDrafts).filter(([id]) => !id.startsWith(identity + ':'))));
            if (keyed) {
                const next = { ...named };
                delete next[key];
                assign(next);
                return;
            }
            const values = list.filter((_, index) => index !== Number(key));
            if (group.id !== 'script' || values.length) {
                assign(values);
                return;
            }
            if (isTable(document.defaults) && Array.isArray(document.defaults.script)) {
                assign([{ proceed: true }]);
            } else {
                const next = { ...scenario };
                delete next.script;
                onUpdate(next);
            }
        }

        function move(index: number, direction: number) {
            const next = [...list];
            const [item] = next.splice(index, 1);
            next.splice(index + direction, 0, item);
            assign(next);
        }

        return (
            <Section
                key={group.id}
                id={`editor-${group.id}`}
                title={t(group.title)}
                count={valid ? entries.length : undefined}
            >
                {!valid && <Text>{t('Open Source to edit this declaration.')}</Text>}
                {entries.map(([key, value], index) => {
                    const row = describeRow(group.id, key, value);
                    const rowTitle = keyed ? row.title : t(row.title);
                    const candidate = `${group.id}-${key}`;
                    let identity = candidate + '-value';
                    if (typeof value === 'object' && value !== null) {
                        identity = rowKeys.get(value) ?? group.id + '-row-' + ++rowIdentity.next;
                        rowKeys.set(value, identity);
                    }
                    const replace = (next: unknown) => {
                        if (next && typeof next === 'object') rowKeys.set(next, identity);
                        if (keyed) assign({ ...named, [key]: next });
                        else assign(list.map((item, position) => (position === index ? next : item)));
                    };
                    const jsonId = (field: string) => identity + ':' + field;
                    const updateJson = (field: string, draft: JsonDraft) =>
                        onDrafts({ ...jsonDrafts, [jsonId(field)]: draft });
                    return (
                        <div
                            key={identity}
                            className="space-y-3 rounded-lg border border-zinc-200 p-3 dark:border-zinc-700"
                        >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                    {group.id === 'script' && <Text size="sm">{index + 1}</Text>}
                                    <strong className="wrap-anywhere">{rowTitle}</strong>
                                </div>
                                {writable && (
                                    <div className="flex flex-wrap gap-1">
                                        {group.id === 'script' && (
                                            <>
                                                <Button
                                                    type="button"
                                                    size="xs"
                                                    variant="ghost"
                                                    icon={ArrowUpIcon}
                                                    aria-label={t('Move step {index} up', { index: index + 1 })}
                                                    disabled={disabled || index === 0}
                                                    onClick={() => move(index, -1)}
                                                />
                                                <Button
                                                    type="button"
                                                    size="xs"
                                                    variant="ghost"
                                                    icon={ArrowDownIcon}
                                                    aria-label={t('Move step {index} down', { index: index + 1 })}
                                                    disabled={disabled || index === list.length - 1}
                                                    onClick={() => move(index, 1)}
                                                />
                                            </>
                                        )}
                                        <Button
                                            type="button"
                                            size="xs"
                                            variant="ghost"
                                            color="red"
                                            aria-label={t('Remove {name}', { name: rowTitle })}
                                            disabled={disabled}
                                            onClick={() => remove(key, identity)}
                                        >
                                            {t('Remove')}
                                        </Button>
                                    </div>
                                )}
                            </div>
                            {row.detail && <Text size="sm">{t(row.detail)}</Text>}
                            {nameLabel && (
                                <Field label={t(nameLabel)} help={`editor.group.name.${group.id}`}>
                                    {(id) => (
                                        <Input
                                            key={key}
                                            id={id}
                                            defaultValue={key}
                                            disabled={readonly}
                                            onBlur={(event) => {
                                                event.target.value = rename(event.target.value, key);
                                            }}
                                        />
                                    )}
                                </Field>
                            )}
                            {row.fields ? (
                                row.fields.map((field) => (
                                    <EditorField
                                        key={field.key}
                                        field={field}
                                        disabled={readonly}
                                        value={row.model[field.key]}
                                        suggestionPrefix={suggestionPrefix}
                                        jsonDraft={jsonDrafts[jsonId(field.key)]}
                                        onJsonDraft={(draft) => updateJson(field.key, draft)}
                                        update={(next) => {
                                            const model = withField(row.model, field, next);
                                            replace(row.action ? { ...(value as Table), [row.action]: model } : model);
                                        }}
                                    />
                                ))
                            ) : (
                                <JsonField
                                    label={t('Declaration (JSON)')}
                                    help="editor.raw"
                                    disabled={readonly}
                                    value={value}
                                    table
                                    draft={jsonDrafts[jsonId('raw')]}
                                    onDraft={(draft) => updateJson('raw', draft)}
                                    update={replace}
                                />
                            )}
                        </div>
                    );
                })}
                {writable && valid && (
                    <div className="flex flex-wrap items-end gap-3">
                        {(group.id === 'generators' || group.id === 'participants') && (
                            <Field
                                label={t(
                                    group.id === 'generators' ? 'New generator output name' : 'New participant name',
                                )}
                                help={`editor.group.newName.${group.id}`}
                            >
                                {(id) => (
                                    <Input
                                        id={id}
                                        value={names[group.id]}
                                        disabled={disabled}
                                        onChange={(event) => setNames({ ...names, [group.id]: event.target.value })}
                                    />
                                )}
                            </Field>
                        )}
                        {group.choices && (
                            <Field label={t(group.choiceLabel ?? 'Type')} help={`editor.group.choice.${group.id}`}>
                                {(id) => (
                                    <Select
                                        id={id}
                                        value={selected[group.id]}
                                        disabled={disabled}
                                        onChange={(event) =>
                                            setSelected({ ...selected, [group.id]: event.target.value })
                                        }
                                    >
                                        {Object.entries(group.choices ?? {}).map(([value, kind]) => (
                                            <option value={value} key={value}>
                                                {t(kind.label)}
                                            </option>
                                        ))}
                                    </Select>
                                )}
                            </Field>
                        )}
                        {group.id === 'script' && selected.script === 'check' && (
                            <Field label={t('Checkpoint check type')} help="editor.checkpoint">
                                {(id) => (
                                    <Select
                                        id={id}
                                        value={selected.checkpoint}
                                        disabled={disabled}
                                        onChange={(event) =>
                                            setSelected({ ...selected, checkpoint: event.target.value })
                                        }
                                    >
                                        {Object.entries(checkKinds).map(([value, kind]) => (
                                            <option value={value} key={value}>
                                                {t(kind.label)}
                                            </option>
                                        ))}
                                    </Select>
                                )}
                            </Field>
                        )}
                        <Button type="button" disabled={disabled} onClick={add}>
                            {t(group.addLabel)}
                        </Button>
                    </div>
                )}
            </Section>
        );
    }

    return (
        <div className="space-y-6">
            <Section id="scenario-details" title={t('Scenario setup')}>
                <div className="grid gap-3 sm:grid-cols-2">
                    <Field label={t('Name')} help="editor.name">
                        {(id) => (
                            <Input
                                id={id}
                                disabled={readonly}
                                required
                                maxLength={255}
                                value={scenario.name}
                                onChange={(event) => onUpdate({ ...scenario, name: event.target.value })}
                            />
                        )}
                    </Field>
                    {target && (
                        <Field label={t('Registered target')} help="editor.target">
                            {(id) => (
                                <Input
                                    id={id}
                                    disabled={readonly}
                                    value={stringValue(target.name)}
                                    onChange={(event) =>
                                        onUpdate({ ...scenario, target: { ...target, name: event.target.value } })
                                    }
                                />
                            )}
                        </Field>
                    )}
                </div>
                <Field label={t('User goal and known facts')} help="editor.goal">
                    {(id) => (
                        <Textarea
                            id={id}
                            disabled={readonly}
                            rows={3}
                            value={stringValue(scenario.description)}
                            onChange={(event) => onUpdate({ ...scenario, description: event.target.value })}
                        />
                    )}
                </Field>
                <Field label={t('Simulated user persona')} help="editor.persona">
                    {(id) => (
                        <Textarea
                            id={id}
                            disabled={readonly}
                            rows={2}
                            value={stringValue(scenario.persona)}
                            onChange={(event) => {
                                const next: Entry = { ...scenario, persona: event.target.value };
                                if (!next.persona) delete next.persona;
                                onUpdate(next);
                            }}
                        />
                    )}
                </Field>
            </Section>
            <Section id="scenario-world" title={t('World data')}>
                {scenario.world == null || world ? (
                    <Field label={t('Random seed (optional)')} help="editor.seed">
                        {(id) => (
                            <Input
                                id={id}
                                disabled={readonly}
                                type="number"
                                value={
                                    typeof world?.seed === 'number' || typeof world?.seed === 'bigint'
                                        ? String(world.seed)
                                        : ''
                                }
                                min={0}
                                max={Number.MAX_SAFE_INTEGER}
                                step={1}
                                onChange={(event) => {
                                    if (event.target.validity.badInput) return;
                                    const next = { ...world };
                                    if (event.target.value === '') delete next.seed;
                                    else next.seed = Number(event.target.value);
                                    onUpdate({ ...scenario, world: next });
                                }}
                            />
                        )}
                    </Field>
                ) : (
                    <Text>{t('Open Source to edit this world declaration.')}</Text>
                )}
            </Section>
            {groups.filter((group) => group.id !== 'generators' || scenario.world == null || world).map(groupSection)}
            {Object.entries(getSuggestions(scenario)).map(([key, values]) => (
                <datalist key={key} id={suggestionPrefix + key}>
                    {[...new Set(values)].map((value) => (
                        <option key={value} value={value} />
                    ))}
                </datalist>
            ))}
            <Section id="scenario-criteria" title={t('Criteria for the judge')} count={criteria?.length}>
                {criteria?.map((criterion, index) => (
                    <div className="flex items-end gap-3 [&>div]:grow" key={index}>
                        <Field label={t('Criterion {index}', { index: index + 1 })} help="editor.criterion">
                            {(id) => (
                                <Textarea
                                    id={id}
                                    disabled={readonly}
                                    rows={2}
                                    value={stringValue(criterion)}
                                    onChange={(event) =>
                                        onUpdate({
                                            ...scenario,
                                            criteria: criteria.map((value, position) =>
                                                position === index ? event.target.value : value,
                                            ),
                                        })
                                    }
                                />
                            )}
                        </Field>
                        {writable && (
                            <Button
                                type="button"
                                variant="ghost"
                                color="red"
                                disabled={disabled}
                                onClick={() =>
                                    onUpdate({
                                        ...scenario,
                                        criteria: criteria.filter((_, position) => position !== index),
                                    })
                                }
                            >
                                {t('Remove')}
                            </Button>
                        )}
                    </div>
                ))}
                {scenario.criteria != null && !criteria && <Text>{t('Open Source to edit these criteria.')}</Text>}
                {writable && (criteria || scenario.criteria == null) && (
                    <Button
                        type="button"
                        disabled={disabled}
                        onClick={() => onUpdate({ ...scenario, criteria: [...(criteria ?? []), ''] })}
                    >
                        {t('Add criterion')}
                    </Button>
                )}
            </Section>
        </div>
    );
}
