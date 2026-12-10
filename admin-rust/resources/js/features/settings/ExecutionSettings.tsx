import { getLocale, serverMessage, t } from '@/i18n';
import { Badge, Button, Callout, Checkbox, Heading, Input, Select, Text } from '@fluxui-dev/react';
import { Form, router, useForm, useHttp } from '@inertiajs/react';
import { useState, type FormEvent } from 'react';

import DataTable from '@/components/DataTable';
import FieldHelp from '@/components/FieldHelp';
import { ConfirmAction, editorClass, SecretBox, SettingsSection } from './shared';

const aliasGroups = ['targets', 'suites', 'judges'] as const;
type AliasGroup = (typeof aliasGroups)[number];
const aliasGroupNames = { targets: 'Targets', suites: 'Suites', judges: 'Judges' } as const;
interface AliasEdit {
    original: string | null;
    alias: string | null;
}
type AliasEdits = Record<AliasGroup, AliasEdit[] | null>;
export interface Environment {
    id: string;
    slug: string;
    name: string;
    authors_can_run: boolean;
    application_version: string | null;
    registry_aliases: Record<AliasGroup, string[] | null>;
}
const operations = ['execute', 'repeat', 'regrade'] as const;
type Operation = (typeof operations)[number];
const operationNames = { execute: 'Execute', repeat: 'Repeat', regrade: 'Regrade evidence' } as const;
function operationLabel(operation: Operation) {
    return getLocale() === 'en' ? operation : t(operationNames[operation] ?? operation);
}

export interface Runner {
    id: string;
    name: string;
    environment: string;
    operations: Operation[];
    last_contact_at: string | null;
    revoked_at: string | null;
}
interface RunnerSecret {
    runnerToken: string;
    status: string;
}

export default function ExecutionSettings({
    path,
    environments,
    runners,
}: {
    path: string;
    environments: Environment[];
    runners: Runner[];
}) {
    const [environment, setEnvironment] = useState<Environment | 'new' | null>(null);
    const [runner, setRunner] = useState<Runner | 'new' | null>(null);
    const [secret, setSecret] = useState<RunnerSecret | null>(null);
    const [failure, setFailure] = useState('');
    const rotate = useHttp<Record<string, never>, RunnerSecret>({});

    function onToken(result: RunnerSecret) {
        setSecret(result);
        setFailure('');
        setRunner(null);
        router.reload({ only: ['runners'] });
    }

    async function rotateToken(id: string) {
        setSecret(null);
        setFailure('');
        try {
            onToken(await rotate.post(`${path}/runners/${id}/rotate`));
        } catch {
            setFailure(t('Could not confirm token rotation. Check the runner before retrying.'));
        }
    }

    return (
        <>
            <SettingsSection
                title={t('Environments')}
                action={
                    <Button type="button" onClick={() => setEnvironment('new')}>
                        {t('Add environment')}
                    </Button>
                }
            >
                {environment && (
                    <EnvironmentEditor
                        key={environment === 'new' ? 'new' : environment.id}
                        path={path}
                        environment={environment === 'new' ? undefined : environment}
                        close={() => setEnvironment(null)}
                    />
                )}
                {environments.length ? (
                    <DataTable
                        labelKey="Environments"
                        rows={environments}
                        rowKey={(row) => row.id}
                        columns={[
                            {
                                key: 'name',
                                label: t('Name'),
                                value: (row) => row.name,
                                render: (row) => (
                                    <>
                                        <strong>{row.name}</strong>
                                        <Text className="font-mono">{row.slug}</Text>
                                    </>
                                ),
                            },
                            {
                                key: 'version',
                                label: t('Application version'),
                                value: (row) => row.application_version,
                            },
                            {
                                key: 'authors',
                                label: t('Author runs'),
                                value: (row) => (row.authors_can_run ? t('Allowed') : t('Admin only')),
                            },
                            {
                                key: 'actions',
                                label: t('Actions'),
                                sortable: false,
                                render: (row) => (
                                    <Button type="button" size="sm" onClick={() => setEnvironment(row)}>
                                        {t('Edit')}
                                    </Button>
                                ),
                            },
                        ]}
                    />
                ) : (
                    <Text>{t('No environments registered.')}</Text>
                )}
            </SettingsSection>
            <SettingsSection
                title={t('Runners')}
                action={
                    <Button
                        type="button"
                        disabled={!environments.length}
                        onClick={() => {
                            setSecret(null);
                            setRunner('new');
                        }}
                    >
                        {t('Register runner')}
                    </Button>
                }
            >
                {failure && <Callout variant="danger" heading={failure} role="alert" />}
                {secret && (
                    <SecretBox
                        label={t('Runner token')}
                        value={secret.runnerToken}
                        detail={serverMessage(secret.status) + ' ' + t('Copy this token to the runner now.')}
                        onClose={() => setSecret(null)}
                    />
                )}
                {runner === 'new' && (
                    <RunnerRegistration
                        path={path}
                        environments={environments}
                        onToken={onToken}
                        close={() => setRunner(null)}
                    />
                )}
                {runner && runner !== 'new' && (
                    <RunnerOperations key={runner.id} path={path} record={runner} close={() => setRunner(null)} />
                )}
                {runners.length ? (
                    <DataTable
                        labelKey="Runners"
                        rows={runners}
                        rowKey={(row) => row.id}
                        columns={[
                            { key: 'name', label: t('Runner'), value: (row) => row.name },
                            { key: 'environment', label: t('Environment'), value: (row) => row.environment },
                            {
                                key: 'operations',
                                label: t('Operations'),
                                value: (row) => row.operations.map(operationLabel).join(', '),
                            },
                            {
                                key: 'state',
                                label: t('Status'),
                                render: (row) =>
                                    row.revoked_at ? (
                                        <Badge color="red">{t('Revoked')}</Badge>
                                    ) : row.last_contact_at ? (
                                        <time dateTime={row.last_contact_at}>
                                            {new Date(row.last_contact_at).toLocaleString(getLocale())}
                                        </time>
                                    ) : (
                                        t('Awaiting contact')
                                    ),
                            },
                            {
                                key: 'actions',
                                label: t('Actions'),
                                minWidth: 210,
                                sortable: false,
                                render: (row) => (
                                    <div className="flex flex-wrap items-start gap-1">
                                        <Button type="button" size="sm" onClick={() => setRunner(row)}>
                                            {t('Edit operations')}
                                        </Button>
                                        <ConfirmAction
                                            label={t('Rotate token')}
                                            message={t('The current runner token will stop working.')}
                                            disabled={rotate.processing}
                                            onConfirm={() => {
                                                void rotateToken(row.id);
                                            }}
                                        />
                                        {!row.revoked_at && (
                                            <ConfirmAction
                                                label={t('Revoke token')}
                                                message={t('This runner will lose access.')}
                                                onConfirm={() =>
                                                    router.delete(`${path}/runners/${row.id}`, { preserveScroll: true })
                                                }
                                            />
                                        )}
                                    </div>
                                ),
                            },
                        ]}
                    />
                ) : (
                    <Text>
                        {environments.length
                            ? t('No runners registered.')
                            : t('Create an environment before registering a runner.')}
                    </Text>
                )}
            </SettingsSection>
        </>
    );
}

function EnvironmentEditor({
    path,
    environment,
    close,
}: {
    path: string;
    environment?: Environment;
    close: () => void;
}) {
    const initialAliases = (group: AliasGroup) => {
        const names = environment ? environment.registry_aliases[group] : [];
        return names?.map((alias) => ({ original: alias, alias })) ?? null;
    };
    const form = useForm({
        name: environment?.name ?? '',
        slug: environment?.slug ?? '',
        authors_can_run: environment?.authors_can_run ?? true,
        application_version: environment?.application_version ?? '',
        registry_aliases: {
            targets: initialAliases('targets'),
            suites: initialAliases('suites'),
            judges: initialAliases('judges'),
        } as AliasEdits,
    });

    function save(event: FormEvent) {
        event.preventDefault();
        const options = { preserveScroll: true, onSuccess: close };
        if (environment) form.put(`${path}/environments/${environment.id}`, options);
        else form.post(`${path}/environments`, options);
    }

    return (
        <form onSubmit={save} className={editorClass}>
            <Heading level={3}>{environment ? t('Edit environment') : t('New environment')}</Heading>
            <div className="grid gap-4 sm:grid-cols-2">
                <Input
                    label={t('Name')}
                    value={form.data.name}
                    error={form.errors.name && serverMessage(form.errors.name)}
                    onChange={(event) => form.setData('name', event.target.value)}
                    autoFocus
                    maxLength={255}
                    required
                />
                <Input
                    label={t('Slug')}
                    value={form.data.slug}
                    error={form.errors.slug && serverMessage(form.errors.slug)}
                    onChange={(event) => form.setData('slug', event.target.value)}
                    readOnly={!!environment}
                    pattern="[a-z0-9][a-z0-9-]*"
                    maxLength={100}
                    required
                />
                <Input
                    label={t('Application version')}
                    value={form.data.application_version}
                    error={form.errors.application_version && serverMessage(form.errors.application_version)}
                    onChange={(event) => form.setData('application_version', event.target.value)}
                    maxLength={255}
                />
                <Checkbox
                    label={t('Allow authors to run scenarios')}
                    checked={form.data.authors_can_run}
                    onCheckedChange={(checked) => form.setData('authors_can_run', checked)}
                />
            </div>
            <details>
                <summary className="cursor-pointer text-sm font-medium">{t('Registry aliases')}</summary>
                <div className="mt-3 grid gap-4 md:grid-cols-3">
                    {aliasGroups.map((group) => (
                        <AliasFields
                            key={group}
                            group={group}
                            rows={form.data.registry_aliases[group]}
                            edit={(rows) =>
                                form.setData('registry_aliases', { ...form.data.registry_aliases, [group]: rows })
                            }
                        />
                    ))}
                </div>
            </details>
            <EditorActions saving={form.processing} close={close} label={t('Save environment')} />
        </form>
    );
}

function AliasFields({
    group,
    rows,
    edit,
}: {
    group: AliasGroup;
    rows: AliasEdit[] | null;
    edit: (rows: AliasEdit[]) => void;
}) {
    const groupLabel = getLocale() === 'en' ? group : t(aliasGroupNames[group]);
    return (
        <fieldset className="min-w-0 space-y-2">
            <legend className="text-sm font-medium capitalize">{groupLabel}</legend>
            {rows === null ? (
                <Text>{t('This registry group cannot be edited here.')}</Text>
            ) : (
                <>
                    {rows.map(
                        (row, index) =>
                            row.alias !== null && (
                                <div key={row.original ?? `new-${index}`} className="flex items-center gap-2">
                                    <Input
                                        aria-label={t('{group} alias {index}', {
                                            group: groupLabel,
                                            index: index + 1,
                                        })}
                                        value={row.alias}
                                        maxLength={100}
                                        pattern="[A-Za-z0-9][A-Za-z0-9._\-]*"
                                        onChange={(event) =>
                                            edit(
                                                rows.map((item, position) =>
                                                    position === index ? { ...item, alias: event.target.value } : item,
                                                ),
                                            )
                                        }
                                    />
                                    <Button
                                        type="button"
                                        variant="ghost"
                                        size="sm"
                                        onClick={() =>
                                            edit(
                                                rows.map((item, position) =>
                                                    position === index ? { ...item, alias: null } : item,
                                                ),
                                            )
                                        }
                                    >
                                        {t('Remove')}
                                    </Button>
                                </div>
                            ),
                    )}
                    <Button type="button" size="sm" onClick={() => edit([...rows, { original: null, alias: '' }])}>
                        {t('Add alias')}
                    </Button>
                </>
            )}
        </fieldset>
    );
}

function OperationFields({ value, change }: { value: Operation[]; change: (value: Operation[]) => void }) {
    return (
        <fieldset className="space-y-2">
            <legend className="mb-1">
                <FieldHelp
                    label={t('Operations')}
                    text={t('The runner claims jobs only for its enabled operations.')}
                />
            </legend>
            <div className="flex flex-wrap gap-4">
                {operations.map((operation) => (
                    <Checkbox
                        key={operation}
                        label={operationLabel(operation)}
                        checked={value.includes(operation)}
                        onCheckedChange={(checked) =>
                            change(checked ? [...value, operation] : value.filter((item) => item !== operation))
                        }
                    />
                ))}
            </div>
        </fieldset>
    );
}

function RunnerRegistration({
    path,
    environments,
    onToken,
    close,
}: {
    path: string;
    environments: Environment[];
    onToken: (response: RunnerSecret) => void;
    close: () => void;
}) {
    const form = useHttp<{ name: string; environment: string; operations: Operation[] }, RunnerSecret>({
        name: '',
        environment: environments[0]?.slug ?? '',
        operations: ['execute'],
    });
    const [failure, setFailure] = useState('');
    async function save(event: FormEvent) {
        event.preventDefault();
        setFailure('');
        try {
            onToken(
                await form.post(`${path}/runners`, {
                    onError: () => setFailure(t('Check the runner settings and try again.')),
                }),
            );
        } catch {
            setFailure(
                (message) =>
                    message || t('Could not confirm runner registration. Check the runner list before retrying.'),
            );
        }
    }
    return (
        <form
            onSubmit={(event) => {
                void save(event);
            }}
            className={editorClass}
        >
            <Heading level={3}>{t('Register runner')}</Heading>
            {failure && <Callout variant="danger" heading={failure} role="alert" />}
            <Input
                label={t('Name')}
                value={form.data.name}
                onChange={(event) => form.setData('name', event.target.value)}
                error={form.errors.name && serverMessage(form.errors.name)}
                autoFocus
                maxLength={255}
                required
            />
            <Select
                label={t('Environment')}
                value={form.data.environment}
                onValueChange={(value) => form.setData('environment', value)}
                error={form.errors.environment && serverMessage(form.errors.environment)}
                required
            >
                {environments.map((environment) => (
                    <Select.Option key={environment.id} value={environment.slug}>
                        {environment.name}
                    </Select.Option>
                ))}
            </Select>
            <OperationFields value={form.data.operations} change={(value) => form.setData('operations', value)} />
            {form.errors.operations && (
                <Callout variant="danger" heading={serverMessage(form.errors.operations)} role="alert" />
            )}
            <EditorActions
                saving={form.processing || !form.data.operations.length}
                close={close}
                label={t('Register runner')}
            />
        </form>
    );
}

function RunnerOperations({ path, record, close }: { path: string; record: Runner; close: () => void }) {
    const form = useForm({ operations: record.operations });
    return (
        <Form
            action={`${path}/runners/${record.id}/operations`}
            method="put"
            transform={() => form.data}
            onSuccess={close}
            className={editorClass}
            options={{ preserveScroll: true }}
        >
            {({ processing }) => (
                <>
                    <Heading level={3}>{t('Edit operations for {name}', { name: record.name })}</Heading>
                    <OperationFields
                        value={form.data.operations}
                        change={(value) => form.setData('operations', value)}
                    />
                    <EditorActions
                        saving={processing || !form.data.operations.length}
                        close={close}
                        label={t('Save operations')}
                    />
                </>
            )}
        </Form>
    );
}

function EditorActions({ saving, close, label }: { saving: boolean; close: () => void; label: string }) {
    return (
        <div className="flex gap-2">
            <Button type="submit" variant="primary" disabled={saving}>
                {label}
            </Button>
            <Button type="button" variant="ghost" onClick={close}>
                {t('Cancel')}
            </Button>
        </div>
    );
}
