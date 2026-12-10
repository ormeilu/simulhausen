import { getLocale, t } from '@/i18n';
import { Badge, Button, Card, Heading, Select, Text, Textarea } from '@fluxui-dev/react';
import { Head, Link, router, useForm } from '@inertiajs/react';
import { useEffect, useState, type FormEvent } from 'react';
import { declarationError } from '@/features/declarations/declarationError';
import { Field, FormErrors } from '@/features/declarations/Fields';
import type { JsonDrafts } from '@/features/declarations/EditorField';
import VisualEditor from '@/features/declarations/VisualEditor';
import {
    applyScenarioEdit,
    editableScenario,
    readScenario,
    writeScenario,
    type Entry,
    type Format,
} from '@/features/declarations/scenarioDocument.js';
import { timestamp } from '@/features/projects/timestamp.js';
import {
    canWrite,
    projectPath,
    scenarioSourceLabel,
    type Environment,
    type Project,
    type ScenarioSummary,
} from '@/features/projects/types';
import AppLayout from '@/layouts/AppLayout';

interface Scenario extends ScenarioSummary {
    format: Format | null;
    draft_format?: Format | null;
    scenario_text: string | null;
    draft_text?: string | null;
    draft_version: number;
    read_only?: boolean;
}
interface Revision {
    id: string;
    number?: number;
    version?: number;
    created_at?: string;
}
interface Props {
    project: Project;
    scenario: Scenario;
    revisions: Revision[];
    environments: Environment[];
    copies: Pick<ScenarioSummary, 'id' | 'source' | 'name'>[];
}

type View = 'Editor' | 'Source';
type Parsed = ReturnType<typeof readScenario>;
type Draft = { source: string; format: Format; parsed: Parsed | null; entry: Entry | null; error: string };
const editorNav = [
    ['scenario-details', 'Setup'],
    ['scenario-world', 'World data'],
    ['editor-participants', 'Participants'],
    ['editor-script', 'Conversation'],
    ['editor-checks', 'Checks'],
    ['scenario-criteria', 'Judge criteria'],
];

function parseDraft(source: string, format: Format, id: string): Draft {
    try {
        const parsed = readScenario(source, format, id);
        return { source, format, parsed, entry: editableScenario(parsed.document, parsed.scenario), error: '' };
    } catch (problem) {
        return {
            source,
            format,
            parsed: null,
            entry: null,
            error: declarationError(problem, 'The declaration could not be read.'),
        };
    }
}

function readDraft(record: Scenario) {
    return parseDraft(
        record.scenario_text ?? record.draft_text ?? '',
        record.format ?? record.draft_format ?? 'json',
        record.scenario_id,
    );
}

export default function Edit(props: Props) {
    return (
        <AppLayout>
            <Head title={props.scenario.name} />
            <DraftEditor key={props.scenario.id} {...props} />
        </AppLayout>
    );
}

function DraftEditor({ project, scenario, revisions, environments, copies }: Props) {
    const base = projectPath(project);
    const endpoint = base + '/scenarios/' + scenario.id;
    const writable = !scenario.read_only && scenario.source === 'admin' && canWrite(project);
    const [draft, setDraft] = useState(() => readDraft(scenario));
    const [view, setView] = useState<View>(draft.parsed ? 'Editor' : 'Source');
    const [dirty, setDirty] = useState(false);
    const [visualDirty, setVisualDirty] = useState(false);
    const [jsonDrafts, setJsonDrafts] = useState<JsonDrafts>({});
    const [draftVersion, setDraftVersion] = useState(scenario.draft_version);
    const save = useForm({
        name: '',
        format: draft.format,
        scenario_text: '',
        draft_version: draftVersion,
    });
    const publish = useForm({ draft_version: draftVersion });
    const tryRun = useForm({ scenario: scenario.id, environment: '', draft: true });
    const processing = save.processing || publish.processing || tryRun.processing;

    useEffect(() => {
        if (!dirty) return;
        function beforeUnload(event: BeforeUnloadEvent) {
            event.preventDefault();
            event.returnValue = '';
        }
        window.addEventListener('beforeunload', beforeUnload);
        const removeGuard = router.on('before', (event) => {
            const visit = event.detail.visit;
            if (!visit.prefetch && (visit.method !== 'put' || visit.url.pathname !== endpoint)) {
                return window.confirm(t('Leave this draft and discard your unsaved changes?'));
            }
        });
        return () => {
            removeGuard();
            window.removeEventListener('beforeunload', beforeUnload);
        };
    }, [dirty, endpoint]);

    function setError(error: string) {
        setDraft((current) => ({ ...current, error }));
    }

    function sourceForEditor() {
        if (Object.values(jsonDrafts).some((entry) => entry.error)) {
            setError(t('Correct the highlighted JSON before leaving the editor or saving.'));
            return null;
        }
        if (!draft.parsed || !draft.entry) return null;
        if (!visualDirty) return draft.source;
        try {
            const document = applyScenarioEdit(draft.parsed.document, draft.parsed.scenario, draft.entry);
            const source = writeScenario(document, draft.format);
            readScenario(source, draft.format, scenario.scenario_id);
            return source;
        } catch (problem) {
            setError(declarationError(problem, 'The declaration could not be written.'));
            return null;
        }
    }

    function toggle(next: View) {
        if (next === view || processing) return;
        if (next === 'Source') {
            const source = sourceForEditor();
            if (source === null) return;
            setDraft({ ...draft, source, error: '' });
            setVisualDirty(false);
        } else {
            const parsed = parseDraft(draft.source, draft.format, scenario.scenario_id);
            if (!parsed.parsed) {
                setError(parsed.error);
                return;
            }
            setDraft(parsed);
            setJsonDrafts({});
        }
        setView(next);
    }

    function submit(event: FormEvent) {
        event.preventDefault();
        if (!writable || processing) return;
        const source = view === 'Editor' ? sourceForEditor() : draft.source;
        if (source === null) return;
        const parsed = parseDraft(source, draft.format, scenario.scenario_id);
        if (!parsed.entry) {
            setError(parsed.error);
            return;
        }
        if (source.length > 1_000_000 && Array.from(source).length > 1_000_000) {
            setError(t('The declaration must be at most 1,000,000 characters.'));
            return;
        }
        save.transform(() => ({
            name: parsed.entry!.name,
            format: draft.format,
            scenario_text: source,
            draft_version: draftVersion,
        }));
        save.put(endpoint, {
            preserveScroll: true,
            onSuccess: (page) => {
                const record = page.props.scenario as Scenario;
                setDraft(readDraft(record));
                setDraftVersion(record.draft_version);
                setJsonDrafts({});
                setDirty(false);
                setVisualDirty(false);
            },
        });
    }

    return (
        <div className="space-y-5">
            <header className="flex flex-wrap items-end justify-between gap-3">
                <div className="min-w-0">
                    <Link className="text-sm underline underline-offset-2" href={base}>
                        ← {project.name}
                    </Link>
                    <Heading level={1} size="xl" className="mt-1 wrap-anywhere">
                        {scenario.name}
                    </Heading>
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                        <code className="wrap-anywhere text-sm">{scenario.scenario_id}</code>
                        <Badge size="sm">{scenarioSourceLabel(scenario.source)}</Badge>
                    </div>
                </div>
                <div className="flex flex-wrap gap-2">
                    {scenario.latest_revision_id && (
                        <Button render={<a href={endpoint + '/export'} />}>{t('Export published')}</Button>
                    )}
                    {writable && !!draftVersion && (
                        <Button render={<a href={endpoint + '/export?draft=1'} />}>{t('Export saved draft')}</Button>
                    )}
                </div>
            </header>
            <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(230px,280px)]">
                <Card className="min-w-0 space-y-4" aria-label={t('Scenario declaration')}>
                    <div className="space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex gap-2" aria-label={t('Scenario views')} role="group">
                                {(['Editor', 'Source'] as const).map((name) => (
                                    <Button
                                        key={name}
                                        type="button"
                                        aria-pressed={view === name}
                                        variant={view === name ? 'filled' : 'ghost'}
                                        disabled={processing}
                                        onClick={() => toggle(name)}
                                    >
                                        {t(name)}
                                    </Button>
                                ))}
                            </div>
                            {writable && (
                                <div className="flex flex-wrap items-center gap-2">
                                    <Text role="status" size="sm">
                                        {dirty ? t('Unsaved changes') : t('Saved draft')}
                                    </Text>
                                    <Button
                                        type="submit"
                                        form="scenario-draft-form"
                                        variant="primary"
                                        disabled={processing}
                                        loading={save.processing}
                                    >
                                        {t('Save draft')}
                                    </Button>
                                </div>
                            )}
                        </div>
                        {view === 'Editor' && draft.entry && (
                            <nav className="flex flex-wrap gap-x-3 gap-y-1 text-sm" aria-label={t('Editor sections')}>
                                {editorNav.map(([id, label]) => (
                                    <a className="underline underline-offset-2" key={id} href={'#' + id}>
                                        {t(label)}
                                    </a>
                                ))}
                            </nav>
                        )}
                    </div>
                    <FormErrors errors={{ declaration: draft.error, ...save.errors }} />
                    <form id="scenario-draft-form" onSubmit={submit}>
                        {view === 'Editor' && draft.entry && draft.parsed ? (
                            <VisualEditor
                                scenario={draft.entry}
                                document={draft.parsed.document}
                                writable={writable}
                                disabled={processing}
                                jsonDrafts={jsonDrafts}
                                onDrafts={(entries) => {
                                    setJsonDrafts(entries);
                                    if (Object.values(entries).some((entry) => entry.error)) setDirty(true);
                                }}
                                onUpdate={(entry) => {
                                    setDraft((current) => ({ ...current, entry, error: '' }));
                                    setDirty(true);
                                    setVisualDirty(true);
                                }}
                                onError={setError}
                            />
                        ) : (
                            <Field label={t('Scenario file ({format})', { format: draft.format })} help="editor.source">
                                {(id) => (
                                    <Textarea
                                        id={id}
                                        className="font-mono"
                                        rows={24}
                                        spellCheck={false}
                                        readOnly={!writable || processing}
                                        value={draft.source}
                                        onChange={(event) => {
                                            setDraft({ ...draft, source: event.target.value, error: '' });
                                            setDirty(true);
                                        }}
                                    />
                                )}
                            </Field>
                        )}
                    </form>
                </Card>
                <aside className="space-y-4">
                    {!!copies?.length && (
                        <Card className="space-y-2">
                            <Heading level={2}>{t('Related copies')}</Heading>
                            {copies.map((copy) => (
                                <div key={copy.id} className="flex flex-wrap items-center gap-2">
                                    <Link
                                        className="text-sm underline underline-offset-2"
                                        href={base + '/scenarios/' + copy.id}
                                    >
                                        {copy.name}
                                    </Link>
                                    <Badge size="sm">{scenarioSourceLabel(copy.source)}</Badge>
                                </div>
                            ))}
                        </Card>
                    )}
                    <Card className="space-y-3">
                        <Heading level={2}>{t('Revision history')}</Heading>
                        {scenario.source === 'git' && <Text>{t('This file is maintained in Git.')}</Text>}
                        {writable && (
                            <Button
                                type="button"
                                disabled={dirty || processing}
                                loading={publish.processing}
                                onClick={() => {
                                    publish.transform(() => ({ draft_version: draftVersion }));
                                    publish.post(endpoint + '/publish', { preserveScroll: true });
                                }}
                            >
                                {t('Publish saved draft')}
                            </Button>
                        )}
                        {dirty && writable && <Text size="sm">{t('Save changes before publishing.')}</Text>}
                        <FormErrors errors={publish.errors} />
                        {revisions?.length ? (
                            <ul className="space-y-2 text-sm">
                                {revisions.map((revision) => (
                                    <li key={revision.id} className="flex flex-wrap justify-between gap-2">
                                        <a
                                            className="underline underline-offset-2"
                                            href={endpoint + '/export?revision=' + encodeURIComponent(revision.id)}
                                        >
                                            {t('Revision {version}', {
                                                version: revision.number ?? revision.version ?? revision.id.slice(0, 8),
                                            })}
                                        </a>
                                        {revision.created_at && (
                                            <time dateTime={revision.created_at}>
                                                {timestamp(revision.created_at, getLocale(), true)}
                                            </time>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        ) : (
                            <Text size="sm">{t('No published revisions yet.')}</Text>
                        )}
                    </Card>
                    {writable && !!environments?.length && (
                        <Card className="space-y-3">
                            <Heading level={2}>{t('Try saved draft')}</Heading>
                            <form
                                className="space-y-3"
                                onSubmit={(event) => {
                                    event.preventDefault();
                                    if (!dirty && !processing) tryRun.post(base + '/runs');
                                }}
                            >
                                <Field label={t('Environment')} help="editor.env">
                                    {(id) => (
                                        <Select
                                            id={id}
                                            value={tryRun.data.environment}
                                            required
                                            placeholder={t('Select an environment')}
                                            onChange={(event) => tryRun.setData('environment', event.target.value)}
                                        >
                                            {environments.map((environment) => (
                                                <option key={environment.slug} value={environment.slug}>
                                                    {environment.name}
                                                </option>
                                            ))}
                                        </Select>
                                    )}
                                </Field>
                                <FormErrors errors={tryRun.errors} />
                                <Button type="submit" disabled={dirty || processing} loading={tryRun.processing}>
                                    {t('Run draft')}
                                </Button>
                            </form>
                        </Card>
                    )}
                </aside>
            </div>
        </div>
    );
}
