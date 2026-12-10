import { getLocale, t } from '@/i18n';
import { Badge, Card, Heading, Text } from '@fluxui-dev/react';
import { Head, Link } from '@inertiajs/react';
import DataTable from '@/components/DataTable';
import { timestamp } from '@/features/projects/timestamp.js';
import { projectPath, projectRoleLabel, type Project } from '@/features/projects/types';
import AppLayout from '@/layouts/AppLayout';

interface Activity {
    published: number;
    runs: number;
    latest_id: string | null;
    latest_name: string | null;
    latest_at: string | null;
}

type Row = Project & Partial<Activity>;

export default function Index({
    projects = [],
    activity,
}: {
    projects?: Project[];
    activity: Record<string, Activity>;
}) {
    const rows: Row[] = projects.map((project) => ({ ...project, ...activity?.[project.id] }));
    return (
        <AppLayout>
            <Head title={t('Projects')} />
            <div className="space-y-5">
                <Heading level={1} size="xl">
                    {t('Projects')}
                </Heading>
                <Card className="space-y-4">
                    <div className="flex items-center gap-2">
                        <Heading level={2} size="lg">
                            {t('Your projects')}
                        </Heading>
                        <Text size="sm">{rows.length.toLocaleString(getLocale())}</Text>
                    </div>
                    {rows.length ? (
                        <DataTable
                            labelKey="Project memberships"
                            rows={rows}
                            rowKey={(project) => project.id}
                            columns={[
                                {
                                    key: 'project',
                                    label: t('Project'),
                                    minWidth: 150,
                                    value: (project) => project.name,
                                    render: (project) => (
                                        <Link className="font-medium hover:underline" href={projectPath(project)}>
                                            {project.name}
                                        </Link>
                                    ),
                                },
                                {
                                    key: 'access',
                                    label: t('Your role'),
                                    value: (project) => project.role,
                                    render: (project) => <Badge size="sm">{projectRoleLabel(project.role)}</Badge>,
                                },
                                {
                                    key: 'scenarios',
                                    label: t('Published scenarios'),
                                    type: 'number',
                                    value: (project) => project.published ?? 0,
                                },
                                {
                                    key: 'runs',
                                    label: t('Runs'),
                                    type: 'number',
                                    value: (project) => project.runs ?? 0,
                                },
                                {
                                    key: 'latest',
                                    label: t('Latest run'),
                                    type: 'time',
                                    minWidth: 160,
                                    value: (project) => project.latest_at,
                                    render: (project) =>
                                        project.latest_id ? (
                                            <>
                                                <Link
                                                    className="hover:underline"
                                                    href={projectPath(project) + '/runs/' + project.latest_id}
                                                >
                                                    {project.latest_name || t('View run')}
                                                </Link>
                                                <Text size="sm" className="tabular-nums">
                                                    {timestamp(project.latest_at, getLocale())}
                                                </Text>
                                            </>
                                        ) : (
                                            <Text size="sm">{t('No runs yet')}</Text>
                                        ),
                                },
                            ]}
                        />
                    ) : (
                        <Text>{t('Your account has no project memberships.')}</Text>
                    )}
                </Card>
            </div>
        </AppLayout>
    );
}
