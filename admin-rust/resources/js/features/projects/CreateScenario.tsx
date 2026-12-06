import { Button, Card, Heading, Input, Select, Text } from '@fluxui-dev/react';
import { ArrowUpTrayIcon } from '@fluxui-dev/react/icons';
import { Link, useForm } from '@inertiajs/react';
import { useId, useRef, useState, type DragEvent, type FormEvent } from 'react';
import { Field, FieldHelp, FormErrors } from '../declarations/Fields';
import {
    readScenarioDocument,
    scenarioIdPattern,
    suggestScenarioId,
    writeScenario,
    type Entry,
    type Format,
} from '../declarations/scenarioDocument.js';
import { convertYamlScenario } from '../declarations/yamlScenario.js';
import type { Environment, ScenarioSummary } from './types';

interface Imported {
    filename: string;
    format: Format;
    scenarioText: string;
    scenarios: Entry[];
    converted: boolean;
}

export default function CreateScenario({
    base,
    scenarios,
    environments,
    close,
}: {
    base: string;
    scenarios: ScenarioSummary[];
    environments: Environment[];
    close: () => void;
}) {
    const form = useForm({ name: '', scenario_id: '', registered_target: '' });
    const [mode, setMode] = useState<'editor' | 'import'>('editor');
    const [customId, setCustomId] = useState(false);
    const [imported, setImported] = useState<Imported | null>(null);
    const [selected, setSelected] = useState('');
    const [importError, setImportError] = useState('');
    const [reading, setReading] = useState(false);
    const [dragDepth, setDragDepth] = useState(0);
    const fileInput = useRef<HTMLInputElement>(null);
    const sequence = useRef(0);
    const stableIdErrorId = useId();
    const targetAliases = [
        ...new Set(environments.flatMap((environment) => environment.registered_targets ?? [])),
    ].sort();
    const selectedEntry = imported?.scenarios.find((scenario) => scenario.id === selected);
    const stableId = mode === 'editor' ? form.data.scenario_id : selectedEntry?.id;
    const duplicate = scenarios.find((scenario) => scenario.source === 'admin' && scenario.scenario_id === stableId);
    const invalid = !!(duplicate || form.errors.scenario_id);

    function clearImport() {
        sequence.current++;
        form.clearErrors();
        setImported(null);
        setSelected('');
        setImportError('');
        setReading(false);
        setDragDepth(0);
        if (fileInput.current) fileInput.current.value = '';
    }

    async function importFiles(selection: FileList | null, hasDirectory = false) {
        if (form.processing) return;
        const files = Array.from(selection ?? []);
        clearImport();
        const current = sequence.current;
        if (hasDirectory || files.length !== 1) {
            setImportError('Choose or drop one declaration file.');
            return;
        }
        const file = files[0];
        const extension = /\.(toml|json|yaml|yml)$/i.exec(file.name)?.[1].toLowerCase();
        if (!extension) {
            setImportError('Choose a TOML, JSON, or YAML declaration.');
            return;
        }
        setReading(true);
        try {
            const sizeError = 'The declaration must be at most 1,000,000 characters.';
            if (file.size > 4_000_000) throw new Error(sizeError);
            const raw = await file.text();
            if (sequence.current !== current) return;
            if (raw.length > 1_000_000 && Array.from(raw).length > 1_000_000) throw new Error(sizeError);
            const converted = extension === 'yaml' || extension === 'yml';
            const format = extension === 'toml' ? 'toml' : 'json';
            const scenarioText = converted ? convertYamlScenario(raw) : raw;
            if (scenarioText.length > 1_000_000 && Array.from(scenarioText).length > 1_000_000)
                throw new Error(sizeError);
            const { scenarios: entries } = readScenarioDocument(scenarioText, format);
            setImported({ filename: file.name, format, scenarioText, scenarios: entries, converted });
            setSelected(entries.length === 1 ? entries[0].id : '');
        } catch (problem) {
            if (sequence.current === current)
                setImportError(problem instanceof Error ? problem.message : 'The declaration could not be read.');
        } finally {
            if (sequence.current === current) setReading(false);
        }
    }

    function drop(event: DragEvent) {
        event.preventDefault();
        const hasDirectory = Array.from(event.dataTransfer.items).some(
            (item) => item.webkitGetAsEntry?.()?.isDirectory,
        );
        void importFiles(event.dataTransfer.files, hasDirectory);
    }

    function submit(event: FormEvent) {
        event.preventDefault();
        if (form.processing || duplicate || !stableId) return;
        const { name, registered_target } = form.data;
        if (mode === 'editor' && (!name.trim() || !registered_target.trim())) {
            form.setError(
                !name.trim() ? 'name' : 'registered_target',
                !name.trim() ? 'Enter a scenario name.' : 'Enter a registered target alias.',
            );
            return;
        }
        const declaration =
            mode === 'import' && imported && selectedEntry
                ? {
                      name: selectedEntry.name,
                      scenario_id: selectedEntry.id,
                      format: imported.format,
                      scenario_text: imported.scenarioText,
                  }
                : {
                      name: name.trim(),
                      scenario_id: stableId,
                      format: 'json',
                      scenario_text: writeScenario(
                          {
                              id: stableId,
                              name: name.trim(),
                              description: name.trim(),
                              target: { type: 'registered', name: registered_target.trim() },
                              script: [{ user: 'Hello' }, { agent: true }],
                              criteria: [],
                          },
                          'json',
                      ),
                  };
        form.transform(() => declaration);
        form.post(base + '/scenarios', { onSuccess: close });
    }

    return (
        <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <Heading level={2} size="lg">
                    Create a scenario
                </Heading>
                <a
                    className="underline underline-offset-2"
                    href="/declaration-reference"
                    target="_blank"
                    rel="noopener"
                >
                    Declaration reference
                </a>
            </div>
            <div role="group" aria-label="Creation method" className="flex flex-wrap gap-2">
                {[
                    ['editor', 'Build in editor'],
                    ['import', 'Import file'],
                ].map(([value, label]) => (
                    <Button
                        key={value}
                        type="button"
                        disabled={form.processing}
                        aria-pressed={mode === value}
                        variant={mode === value ? 'filled' : 'ghost'}
                        onClick={() => {
                            if (value === mode) return;
                            clearImport();
                            setMode(value === 'import' ? 'import' : 'editor');
                        }}
                    >
                        {label}
                    </Button>
                ))}
            </div>
            <form className="space-y-4" onSubmit={submit}>
                {mode === 'editor' ? (
                    <>
                        <Text>The editor suggests a stable ID from the name. You can edit it before saving.</Text>
                        <div className="grid gap-3 sm:grid-cols-2">
                            <Field label="Name" help="project.create.name">
                                {(id) => (
                                    <Input
                                        id={id}
                                        value={form.data.name}
                                        readOnly={form.processing}
                                        maxLength={255}
                                        required
                                        onChange={(event) => {
                                            const name = event.target.value;
                                            form.setData((data) => ({
                                                ...data,
                                                name,
                                                scenario_id: customId ? data.scenario_id : suggestScenarioId(name),
                                            }));
                                            form.clearErrors('name', 'scenario_id');
                                        }}
                                    />
                                )}
                            </Field>
                            <Field label="Stable scenario ID" help="project.create.stableId">
                                {(id) => (
                                    <Input
                                        id={id}
                                        value={form.data.scenario_id}
                                        readOnly={form.processing}
                                        maxLength={100}
                                        required
                                        pattern={scenarioIdPattern}
                                        placeholder="refund-once"
                                        invalid={invalid}
                                        aria-describedby={invalid ? stableIdErrorId : undefined}
                                        onChange={(event) => {
                                            setCustomId(true);
                                            form.setData('scenario_id', event.target.value.trim());
                                            form.clearErrors('scenario_id');
                                        }}
                                    />
                                )}
                            </Field>
                        </div>
                        <Field label="Registered target" help="project.create.target">
                            {(id) => (
                                <>
                                    <Input
                                        id={id}
                                        value={form.data.registered_target}
                                        list={targetAliases.length ? id + '-aliases' : undefined}
                                        readOnly={form.processing}
                                        required
                                        placeholder="refund-desk"
                                        onChange={(event) => form.setData('registered_target', event.target.value)}
                                    />
                                    {targetAliases.length > 0 && (
                                        <datalist id={id + '-aliases'}>
                                            {targetAliases.map((alias) => (
                                                <option key={alias} value={alias} />
                                            ))}
                                        </datalist>
                                    )}
                                    <Text size="sm">
                                        {targetAliases.length
                                            ? 'Choose a suggestion or enter another registered alias.'
                                            : 'Enter a target alias configured on the runner.'}
                                    </Text>
                                </>
                            )}
                        </Field>
                    </>
                ) : (
                    <>
                        <div
                            className={`flex flex-wrap items-center gap-4 rounded-lg border border-dashed p-4 ${dragDepth ? 'border-accent bg-accent/5' : 'border-zinc-300 dark:border-zinc-600'}`}
                            onDragEnter={(event) => {
                                event.preventDefault();
                                setDragDepth((depth) => depth + 1);
                            }}
                            onDragOver={(event) => event.preventDefault()}
                            onDragLeave={(event) => {
                                event.preventDefault();
                                setDragDepth((depth) => Math.max(0, depth - 1));
                            }}
                            onDrop={drop}
                        >
                            <ArrowUpTrayIcon variant="outline" aria-hidden="true" />
                            <div className="grow">
                                <div className="flex items-center gap-1">
                                    <strong>Drop a declaration here</strong>
                                    <FieldHelp label="Import declaration" help="project.create.importFile" />
                                </div>
                                <Text size="sm">One TOML, JSON, or YAML file. YAML is converted to JSON.</Text>
                            </div>
                            <Button type="button" disabled={form.processing} onClick={() => fileInput.current?.click()}>
                                Choose file
                            </Button>
                            <input
                                ref={fileInput}
                                type="file"
                                accept=".toml,.json,.yaml,.yml"
                                hidden
                                onChange={(event) => void importFiles(event.target.files)}
                            />
                        </div>
                        {(imported || reading || importError) && (
                            <div className="flex flex-wrap items-center gap-2">
                                {reading && <Text role="status">Reading declaration…</Text>}
                                {imported && (
                                    <Text role="status">
                                        {imported.filename}
                                        {imported.converted && ' · converted to JSON'}
                                    </Text>
                                )}
                                <Button
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    disabled={form.processing}
                                    onClick={clearImport}
                                >
                                    Clear import
                                </Button>
                            </div>
                        )}
                        {imported && imported.scenarios.length > 1 && (
                            <Field label="Declaration to import" help="project.create.importSelection">
                                {(id) => (
                                    <Select
                                        id={id}
                                        value={selected}
                                        disabled={form.processing}
                                        required
                                        placeholder="Select a scenario"
                                        invalid={invalid}
                                        aria-describedby={invalid ? stableIdErrorId : undefined}
                                        onChange={(event) => {
                                            form.clearErrors('scenario_id');
                                            setSelected(event.target.value);
                                        }}
                                    >
                                        {imported.scenarios.map((scenario) => (
                                            <option key={scenario.id} value={scenario.id}>
                                                {scenario.name} ({scenario.id})
                                            </option>
                                        ))}
                                    </Select>
                                )}
                            </Field>
                        )}
                        {selectedEntry && imported?.scenarios.length === 1 && (
                            <Text>
                                {selectedEntry.name} ({selectedEntry.id})
                            </Text>
                        )}
                        <FormErrors errors={{ import: importError }} />
                    </>
                )}
                {invalid && (
                    <p id={stableIdErrorId} role="alert" className="text-sm text-red-700 dark:text-red-300">
                        {duplicate ? (
                            <>
                                The stable ID <code>{stableId}</code> is already used by{' '}
                                <Link className="underline" href={base + '/scenarios/' + duplicate.id}>
                                    {duplicate.name}
                                </Link>
                                .
                            </>
                        ) : (
                            form.errors.scenario_id
                        )}
                    </p>
                )}
                <FormErrors errors={form.errors} except="scenario_id" />
                <div className="flex flex-wrap gap-2">
                    <Button
                        type="submit"
                        variant="primary"
                        loading={form.processing}
                        disabled={!!duplicate || (mode === 'import' && !selectedEntry)}
                    >
                        {mode === 'editor' ? 'Create draft and open editor' : 'Import and open editor'}
                    </Button>
                    <Button type="button" variant="ghost" disabled={form.processing} onClick={close}>
                        Cancel
                    </Button>
                </div>
            </form>
        </Card>
    );
}
