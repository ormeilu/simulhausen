import { t } from '@/i18n';
import { Button, Heading, Input, Text } from '@fluxui-dev/react';
import { Form, Head } from '@inertiajs/react';
import { useEffect, useState } from 'react';

import DataTable from '@/components/DataTable';
import FieldHelp from '@/components/FieldHelp';
import AccessSettings, { type Member } from '@/features/settings/AccessSettings';
import ExecutionSettings, { type Environment, type Runner } from '@/features/settings/ExecutionSettings';
import { editorClass, SettingsSection } from '@/features/settings/shared';
import AppLayout from '@/layouts/AppLayout';

const sections = { execution: 'Execution', access: 'Access', repositories: 'Git sources' } as const;
type Section = keyof typeof sections;
interface GitSource {
    id: string;
    name: string;
    repository: string;
}
interface Props {
    project: { slug: string; name: string };
    members: Member[];
    environments: Environment[];
    runners: Runner[];
    gitSources: GitSource[];
    canCreateAccounts: boolean;
    oidcEnabled: boolean;
    oidcCallback: string;
}

function currentSection(): Section {
    const hash = window.location.hash.slice(1);
    return hash === 'access' || hash === 'repositories' ? hash : 'execution';
}

export default function Settings({
    project,
    members,
    environments,
    runners,
    gitSources,
    canCreateAccounts,
    oidcEnabled,
    oidcCallback,
}: Props) {
    const [section, setSection] = useState<Section>('execution');
    const path = `/projects/${encodeURIComponent(project.slug)}/settings`;

    useEffect(() => {
        const sync = () => setSection(currentSection());
        sync();
        window.addEventListener('hashchange', sync);
        return () => window.removeEventListener('hashchange', sync);
    }, []);

    return (
        <AppLayout>
            <Head title={t('Settings · {project}', { project: project.name })} />
            <Heading level={1} size="xl">
                {t('Project settings')}
            </Heading>
            <nav
                aria-label={t('Settings sections')}
                className="flex flex-wrap gap-5 border-b border-zinc-200 dark:border-zinc-800"
            >
                {Object.entries(sections).map(([id, title]) => (
                    <a
                        key={id}
                        href={`#${id}`}
                        aria-current={section === id ? 'location' : undefined}
                        className="border-b-2 border-transparent px-1 py-2 text-sm font-medium text-zinc-600 hover:text-zinc-950 aria-[current=location]:border-accent aria-[current=location]:text-zinc-950 dark:text-zinc-400 dark:hover:text-zinc-100 dark:aria-[current=location]:text-zinc-100"
                    >
                        {t(title)}
                    </a>
                ))}
            </nav>
            <div key={`${project.slug}/${section}`} className="space-y-5">
                {section === 'execution' && (
                    <ExecutionSettings path={path} environments={environments} runners={runners} />
                )}
                {section === 'access' && (
                    <AccessSettings
                        path={path}
                        members={members}
                        canCreateAccounts={canCreateAccounts}
                        oidcEnabled={oidcEnabled}
                        oidcCallback={oidcCallback}
                    />
                )}
                {section === 'repositories' && <GitSources path={path} sources={gitSources} />}
            </div>
        </AppLayout>
    );
}

function GitSources({ path, sources }: { path: string; sources: GitSource[] }) {
    const [adding, setAdding] = useState(false);
    return (
        <SettingsSection
            title={t('Git sources')}
            action={
                <Button type="button" onClick={() => setAdding(!adding)}>
                    {adding ? t('Cancel') : t('Register source')}
                </Button>
            }
        >
            {adding && (
                <Form
                    action={`${path}/git-sources`}
                    method="post"
                    onSuccess={() => setAdding(false)}
                    className={editorClass}
                    options={{ preserveScroll: true }}
                >
                    {({ processing }) => (
                        <>
                            <Input name="name" label={t('Name')} autoFocus maxLength={255} required />
                            <FieldHelp
                                label={t('Repository')}
                                text={t(
                                    'Use the Git repository address runners and imports recognize for this source.',
                                )}
                                example="git@example.com:team/scenarios.git"
                            />
                            <Input name="repository" aria-label={t('Repository')} maxLength={1000} required />
                            <Button type="submit" variant="primary" disabled={processing}>
                                {t('Register source')}
                            </Button>
                        </>
                    )}
                </Form>
            )}
            {sources.length ? (
                <DataTable
                    labelKey="Git sources"
                    rows={sources}
                    rowKey={(row) => row.id}
                    columns={[
                        { key: 'name', label: t('Name'), value: (row) => row.name, minWidth: 140 },
                        {
                            key: 'repository',
                            label: t('Repository'),
                            value: (row) => row.repository,
                            minWidth: 200,
                        },
                    ]}
                />
            ) : (
                <Text>{t('No Git sources registered.')}</Text>
            )}
        </SettingsSection>
    );
}
