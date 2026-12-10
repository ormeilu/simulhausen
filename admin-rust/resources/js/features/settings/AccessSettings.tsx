import { getLocale, serverMessage, t } from '@/i18n';
import { Badge, Button, Callout, Heading, Input, Select, Text } from '@fluxui-dev/react';
import { Form, router, useHttp, usePage } from '@inertiajs/react';
import { useState, type FormEvent } from 'react';

import DataTable from '@/components/DataTable';
import FieldHelp from '@/components/FieldHelp';
import PasswordInput from '@/components/PasswordInput';
import { projectRoleLabel } from '@/features/projects/types';
import { ConfirmAction, editorClass, SecretBox, SettingsSection } from './shared';

const roles = ['reader', 'author', 'admin'] as const;
type Role = (typeof roles)[number];
export interface Member {
    id: number;
    name: string;
    email: string;
    role: Role;
    site_admin: boolean;
    disabled_at: string | null;
    account_type: 'local' | 'oidc';
    password_set: boolean;
}
interface SetupLink {
    setup_url?: string;
    expires_at?: string;
}
interface DisplayLink {
    url: string;
    email: string;
    expires: string | undefined;
}
interface Props {
    path: string;
    members: Member[];
    canCreateAccounts: boolean;
    oidcEnabled: boolean;
    oidcCallback: string;
}

export default function AccessSettings({ path, members, canCreateAccounts, oidcEnabled, oidcCallback }: Props) {
    const [editor, setEditor] = useState<'grant' | 'account' | Member | null>(null);
    const [link, setLink] = useState<DisplayLink | null>(null);
    const [status, setStatus] = useState('');
    const [failure, setFailure] = useState('');
    const issueLink = useHttp<Record<string, never>, SetupLink>({});
    const user = usePage().props.auth.user;

    function accountCreated(result: SetupLink, email: string) {
        setStatus(serverMessage('Account created and project access granted.'));
        setLink(result.setup_url ? { url: result.setup_url, email, expires: result.expires_at } : null);
        setEditor(null);
        router.reload({ only: ['members'] });
    }

    async function passwordLink(member: Member) {
        setStatus('');
        setLink(null);
        setFailure('');
        try {
            const result = await issueLink.post(`${path}/members/${member.id}/password-link`, {
                onError: (errors) =>
                    setFailure(serverMessage(String(errors.account ?? 'This account cannot receive a password link.'))),
            });
            if (result.setup_url) setLink({ url: result.setup_url, email: member.email, expires: result.expires_at });
        } catch {
            setFailure((message) => message || t('Could not confirm that a password link was created.'));
        }
    }

    return (
        <>
            <SettingsSection
                title={t('Project members')}
                action={
                    <div className="flex flex-wrap gap-2">
                        <Button type="button" onClick={() => setEditor('grant')}>
                            {t('Grant access')}
                        </Button>
                        {canCreateAccounts && (
                            <Button
                                type="button"
                                onClick={() => {
                                    setLink(null);
                                    setEditor('account');
                                }}
                            >
                                {t('Create account')}
                            </Button>
                        )}
                    </div>
                }
            >
                {status && <Callout variant="success" role="status" heading={status} />}
                {failure && <Callout variant="danger" role="alert" heading={failure} />}
                {link && (
                    <SecretBox
                        label={t('Password link for {email}', { email: link.email })}
                        value={link.url}
                        detail={
                            link.expires
                                ? t('Share this link with the account holder. It expires at {expires}.', {
                                      expires: new Date(link.expires).toLocaleString(getLocale()),
                                  })
                                : t('Share this link with the account holder.')
                        }
                        onClose={() => setLink(null)}
                    />
                )}
                {editor === 'grant' && (
                    <RoleEditor
                        path={`${path}/members`}
                        title={t('Grant access to an existing account')}
                        close={() => setEditor(null)}
                    />
                )}
                {editor === 'account' && (
                    <AccountEditor
                        path={path}
                        oidcEnabled={oidcEnabled}
                        close={() => setEditor(null)}
                        created={accountCreated}
                    />
                )}
                {editor && typeof editor === 'object' && (
                    <RoleEditor
                        key={editor.id}
                        path={`${path}/members/${editor.id}`}
                        title={t('Edit role for {name}', { name: editor.name })}
                        member={editor}
                        close={() => setEditor(null)}
                    />
                )}
                {members.length ? (
                    <DataTable
                        labelKey="Project members"
                        rows={members}
                        rowKey={(row) => row.id}
                        columns={[
                            {
                                key: 'name',
                                label: t('Member'),
                                value: (row) => row.email,
                                minWidth: 170,
                                render: (row) => (
                                    <>
                                        <strong>{row.name}</strong>
                                        <Text>{row.email}</Text>
                                    </>
                                ),
                            },
                            {
                                key: 'role',
                                label: t('Role'),
                                value: (row) => row.role,
                                render: (row) => (
                                    <div className="flex flex-wrap items-center gap-1">
                                        <span>{projectRoleLabel(row.role)}</span>
                                        {row.site_admin && <Badge size="sm">{t('Site admin')}</Badge>}
                                    </div>
                                ),
                            },
                            {
                                key: 'account',
                                label: t('Sign-in state'),
                                value: (row) =>
                                    row.disabled_at
                                        ? t('Deactivated')
                                        : row.account_type === 'oidc'
                                          ? t('Single sign-on')
                                          : row.password_set
                                            ? t('Local')
                                            : t('Password pending'),
                                render: (row) =>
                                    row.disabled_at ? (
                                        <Badge color="red">{t('Deactivated')}</Badge>
                                    ) : row.account_type === 'oidc' ? (
                                        t('Single sign-on')
                                    ) : row.password_set ? (
                                        t('Local')
                                    ) : (
                                        t('Password pending')
                                    ),
                            },
                            {
                                key: 'actions',
                                label: t('Actions'),
                                minWidth: 230,
                                sortable: false,
                                render: (row) => {
                                    const canEdit = canCreateAccounts || (!row.site_admin && user?.id !== row.id);
                                    return (
                                        <div className="flex flex-wrap items-start gap-1">
                                            {canEdit && (
                                                <Button type="button" size="sm" onClick={() => setEditor(row)}>
                                                    {t('Edit role')}
                                                </Button>
                                            )}
                                            {canEdit && (
                                                <ConfirmAction
                                                    label={t('Remove access')}
                                                    message={t('Remove this member from the project?')}
                                                    onConfirm={() =>
                                                        router.delete(`${path}/members/${row.id}`, {
                                                            preserveScroll: true,
                                                        })
                                                    }
                                                />
                                            )}
                                            {canCreateAccounts && row.account_type === 'local' && !row.disabled_at && (
                                                <Button
                                                    type="button"
                                                    size="sm"
                                                    variant="ghost"
                                                    disabled={issueLink.processing}
                                                    onClick={() => {
                                                        void passwordLink(row);
                                                    }}
                                                >
                                                    {t('Password link')}
                                                </Button>
                                            )}
                                            {canCreateAccounts &&
                                                user?.id !== row.id &&
                                                (row.disabled_at ? (
                                                    <Button
                                                        type="button"
                                                        size="sm"
                                                        variant="ghost"
                                                        onClick={() =>
                                                            router.post(
                                                                `${path}/members/${row.id}/reactivate`,
                                                                {},
                                                                { preserveScroll: true },
                                                            )
                                                        }
                                                    >
                                                        {t('Reactivate')}
                                                    </Button>
                                                ) : (
                                                    <ConfirmAction
                                                        label={t('Deactivate')}
                                                        message={t('Deactivate this account across all projects?')}
                                                        onConfirm={() =>
                                                            router.post(
                                                                `${path}/members/${row.id}/deactivate`,
                                                                {},
                                                                { preserveScroll: true },
                                                            )
                                                        }
                                                    />
                                                ))}
                                        </div>
                                    );
                                },
                            },
                        ]}
                    />
                ) : (
                    <Text>{t('No project members assigned.')}</Text>
                )}
            </SettingsSection>
            {canCreateAccounts && (
                <SettingsSection title={t('Single sign-on')}>
                    {oidcEnabled ? (
                        <Input
                            label={t('OpenID Connect callback URL')}
                            value={oidcCallback}
                            readOnly
                            onFocus={(event) => event.target.select()}
                        />
                    ) : (
                        <Text>{t('OpenID Connect is not configured.')}</Text>
                    )}
                </SettingsSection>
            )}
        </>
    );
}

function RoleOptions() {
    return roles.map((role) => (
        <Select.Option key={role} value={role}>
            {projectRoleLabel(role)}
        </Select.Option>
    ));
}

function RoleEditor({
    path,
    title,
    member,
    close,
}: {
    path: string;
    title: string;
    member?: Member;
    close: () => void;
}) {
    return (
        <Form action={path} method="put" onSuccess={close} className={editorClass} options={{ preserveScroll: true }}>
            {({ processing }) => (
                <>
                    <Heading level={3}>{title}</Heading>
                    {!member && (
                        <Input name="email" label={t('Email')} type="email" autoFocus maxLength={255} required />
                    )}
                    <Select name="role" label={t('Project role')} defaultValue={member?.role ?? 'reader'}>
                        <RoleOptions />
                    </Select>
                    <div className="flex gap-2">
                        <Button type="submit" variant="primary" disabled={processing}>
                            {member ? t('Save role') : t('Grant access')}
                        </Button>
                        <Button type="button" variant="ghost" onClick={close}>
                            {t('Cancel')}
                        </Button>
                    </div>
                </>
            )}
        </Form>
    );
}

interface AccountInput {
    name: string;
    email: string;
    role: string;
    method: string;
    password: string;
    subject: string;
}

function AccountEditor({
    path,
    oidcEnabled,
    close,
    created,
}: {
    path: string;
    oidcEnabled: boolean;
    close: () => void;
    created: (response: SetupLink, email: string) => void;
}) {
    const form = useHttp<AccountInput, SetupLink>({
        name: '',
        email: '',
        role: 'reader',
        method: 'local',
        password: '',
        subject: '',
    });
    const [credential, setCredential] = useState('link');
    const [failure, setFailure] = useState('');

    async function save(event: FormEvent) {
        event.preventDefault();
        setFailure('');
        const { email, method } = form.data;
        form.transform(({ password, subject, ...data }) =>
            method === 'oidc' ? { ...data, subject } : credential === 'password' ? { ...data, password } : data,
        );
        try {
            created(
                await form.post(`${path}/accounts`, {
                    onError: (errors) =>
                        setFailure(
                            serverMessage(
                                String(Object.values(errors)[0] ?? 'Check the account details and try again.'),
                            ),
                        ),
                }),
                email,
            );
        } catch {
            setFailure(
                (message) => message || t('Could not confirm account creation. Check the member list before retrying.'),
            );
        } finally {
            form.reset('password');
        }
    }

    return (
        <form
            onSubmit={(event) => {
                void save(event);
            }}
            className={editorClass}
        >
            <Heading level={3}>{t('Create account')}</Heading>
            {failure && <Callout variant="danger" role="alert" heading={failure} />}
            <div className="grid gap-4 sm:grid-cols-2">
                <Input
                    label={t('Name')}
                    autoFocus
                    value={form.data.name}
                    error={form.errors.name && serverMessage(form.errors.name)}
                    onChange={(event) => form.setData('name', event.target.value)}
                    maxLength={255}
                    required
                />
                <Input
                    label={t('Email')}
                    type="email"
                    value={form.data.email}
                    error={form.errors.email && serverMessage(form.errors.email)}
                    onChange={(event) => form.setData('email', event.target.value)}
                    maxLength={255}
                    required
                />
                <Select
                    label={t('Project role')}
                    value={form.data.role}
                    onValueChange={(value) => form.setData('role', value)}
                    error={form.errors.role && serverMessage(form.errors.role)}
                >
                    <RoleOptions />
                </Select>
                <Select
                    label={t('Sign-in method')}
                    value={form.data.method}
                    onValueChange={(value) => {
                        form.setData({ ...form.data, method: value, password: '', subject: '' });
                        form.clearErrors('password', 'subject');
                    }}
                    error={form.errors.method && serverMessage(form.errors.method)}
                >
                    <Select.Option value="local">{t('Local password')}</Select.Option>
                    {oidcEnabled && <Select.Option value="oidc">{t('OpenID Connect')}</Select.Option>}
                </Select>
            </div>
            {form.data.method === 'oidc' ? (
                <div className="space-y-2">
                    <FieldHelp
                        label={t('OIDC subject')}
                        text={t("Use the account's stable subject identifier from your provider.")}
                    />
                    <Input
                        aria-label={t('OIDC subject')}
                        value={form.data.subject}
                        error={form.errors.subject && serverMessage(form.errors.subject)}
                        onChange={(event) => form.setData('subject', event.target.value)}
                        maxLength={255}
                        required
                    />
                </div>
            ) : (
                <>
                    <Select
                        label={t('Initial credential')}
                        value={credential}
                        onValueChange={(value) => {
                            setCredential(value);
                            form.resetAndClearErrors('password');
                        }}
                    >
                        <Select.Option value="link">{t('One-time password link')}</Select.Option>
                        <Select.Option value="password">{t('Set a password')}</Select.Option>
                    </Select>
                    {credential === 'password' && (
                        <PasswordInput
                            label={t('Password')}
                            autoComplete="new-password"
                            minLength={12}
                            required
                            value={form.data.password}
                            error={form.errors.password && serverMessage(form.errors.password)}
                            onChange={(event) => form.setData('password', event.target.value)}
                        />
                    )}
                </>
            )}
            <div className="flex gap-2">
                <Button type="submit" variant="primary" disabled={form.processing}>
                    {t('Create account')}
                </Button>
                <Button type="button" variant="ghost" disabled={form.processing} onClick={close}>
                    {t('Cancel')}
                </Button>
            </div>
        </form>
    );
}
