import { Badge, Button, Card, Heading, Input, Select, Text } from '@fluxui-dev/react';
import { PlusIcon } from '@fluxui-dev/react/icons';
import { Head, Link, router } from '@inertiajs/react';
import { useState } from 'react';
import DataTable from '@/components/DataTable';
import { Field, FieldHelp } from '@/features/declarations/Fields';
import CreateScenario from '@/features/projects/CreateScenario';
import StartRun from '@/features/projects/StartRun';
import Suites from '@/features/projects/Suites';
import { timestamp } from '@/features/projects/timestamp.js';
import {
    canWrite,
    projectPath,
    scenarioSourceLabel,
    type Environment,
    type Project,
    type RunSummary,
    type ScenarioSummary,
    type Suite,
} from '@/features/projects/types';
import AppLayout from '@/layouts/AppLayout';

type Section = 'Runs' | 'Scenarios' | 'Suites';
type RunSort = { key: string; direction: 'asc' | 'desc' };
type RunPages = { previous?: string | null; next?: string | null };
interface Props {
    project: Project;
    scenarios: ScenarioSummary[];
    runs: RunSummary[];
    runPages: RunPages;
    runSort: RunSort | null;
    environments: Environment[];
    suites: Suite[];
}

const runStatuses = [
    { label: 'Passed', tone: 'pass', statuses: ['pass'] },
    { label: 'Failed', tone: 'fail', statuses: ['fail'] },
    { label: 'Unverified', tone: 'unverified', statuses: ['unverified'] },
    { label: 'Warning', tone: 'warn', statuses: ['warn'] },
    { label: 'In progress', tone: 'running', statuses: ['queued', 'running', 'pending'] },
];
const statusColors = { pass: 'green', fail: 'red', unverified: 'amber', warn: 'amber', running: 'blue' } as const;
const operationNames: Record<string, string> = { execute: 'New run', repeat: 'Repeat', regrade: 'Regrade' };

export default function Show({ project, scenarios, runs, runPages, runSort, environments, suites }: Props) {
    const base = projectPath(project);
    const writable = canWrite(project);
    const [active, setActive] = useState<Section>('Runs');
    const [creating, setCreating] = useState(false);

    return (
        <AppLayout>
            <Head title={project.name} />
            <div className="space-y-5">
                <header className="flex flex-wrap items-end justify-between gap-3">
                    <div>
                        <Link className="text-sm underline underline-offset-2" href="/projects">
                            Projects
                        </Link>
                        <Heading level={1} size="xl" className="mt-1">
                            {project.name}
                        </Heading>
                    </div>
                    {writable && (
                        <div className="flex flex-wrap gap-2">
                            <Button
                                type="button"
                                icon={PlusIcon}
                                onClick={() => {
                                    setActive('Scenarios');
                                    setCreating(true);
                                }}
                            >
                                Create scenario
                            </Button>
                            <StartRun base={base} environments={environments} scenarios={scenarios} suites={suites} />
                        </div>
                    )}
                </header>
                <nav
                    aria-label="Project sections"
                    className="flex flex-wrap gap-2 border-b border-zinc-200 pb-2 dark:border-zinc-700"
                >
                    {(['Runs', 'Scenarios', 'Suites'] as const).map((section) => (
                        <Button
                            key={section}
                            type="button"
                            variant={active === section ? 'filled' : 'ghost'}
                            aria-pressed={active === section}
                            onClick={() => setActive(section)}
                        >
                            {section}
                        </Button>
                    ))}
                </nav>
                {active === 'Runs' && (
                    <RunHistory
                        base={base}
                        runs={runs}
                        runPages={runPages}
                        runSort={runSort}
                        environments={environments}
                    />
                )}
                {active === 'Scenarios' && (
                    <div className="space-y-4">
                        {creating && writable && (
                            <CreateScenario
                                base={base}
                                environments={environments}
                                scenarios={scenarios}
                                close={() => setCreating(false)}
                            />
                        )}
                        <ScenarioLibrary base={base} scenarios={scenarios} />
                    </div>
                )}
                {active === 'Suites' && (
                    <Suites base={base} writable={writable} scenarios={scenarios} suites={suites} />
                )}
            </div>
        </AppLayout>
    );
}

function RunHistory({
    base,
    runs,
    runPages,
    runSort,
    environments,
}: {
    base: string;
    runs: RunSummary[];
    runPages: RunPages;
    runSort: RunSort | null;
    environments: Environment[];
}) {
    const [filter, setFilter] = useState('all');
    const counts = runStatuses
        .map((group) => ({ ...group, count: runs.filter((run) => group.statuses.includes(run.status)).length }))
        .filter((group) => group.count || group.tone === filter);
    const group = runStatuses.find((group) => group.tone === filter);
    const visible = group ? runs.filter((run) => group.statuses.includes(run.status)) : runs;
    const environmentNames = new Map(environments.map((environment) => [environment.slug, environment.name]));
    return (
        <Card className="space-y-4">
            <header className="flex flex-wrap items-end justify-between gap-3">
                <div>
                    <Heading level={2} size="lg">
                        Run history
                    </Heading>
                    <Text size="sm" aria-live="polite">
                        {filter === 'all' ? visible.length : `${visible.length} of ${runs.length}`} on this page
                    </Text>
                </div>
                {!!counts.length && (
                    <div
                        className="flex flex-wrap items-center gap-2"
                        role="group"
                        aria-label="Filter runs on this page"
                    >
                        <Button
                            type="button"
                            size="sm"
                            variant={filter === 'all' ? 'filled' : 'ghost'}
                            aria-pressed={filter === 'all'}
                            onClick={() => setFilter('all')}
                        >
                            All
                        </Button>
                        {counts.map((entry) => (
                            <Button
                                key={entry.tone}
                                type="button"
                                size="sm"
                                variant={filter === entry.tone ? 'filled' : 'ghost'}
                                aria-pressed={filter === entry.tone}
                                onClick={() => setFilter(entry.tone)}
                            >
                                {entry.label} <span className="tabular-nums">{entry.count}</span>
                            </Button>
                        ))}
                        <FieldHelp label="Run statuses" help="project.history.status" />
                    </div>
                )}
            </header>
            {!!runs.length && (
                <DataTable
                    label="Run history"
                    rows={visible}
                    rowKey={(run) => run.id}
                    sort={runSort}
                    onSort={(key, direction) =>
                        router.get(base, key && direction ? { sort: key, direction } : {}, {
                            preserveState: true,
                            preserveScroll: true,
                            only: ['runs', 'runPages', 'runSort'],
                        })
                    }
                    columns={[
                        {
                            key: 'name',
                            label: 'Run',
                            minWidth: 200,
                            value: (run) => run.name || run.id.slice(0, 8),
                            render: (run) => (
                                <div className="max-w-100 whitespace-normal">
                                    <Link className="font-medium hover:underline" href={base + '/runs/' + run.id}>
                                        {run.name || run.id.slice(0, 8)}
                                    </Link>
                                    {(run.operation || run.name) && (
                                        <Text size="sm">
                                            {[
                                                run.operation && (operationNames[run.operation] || run.operation),
                                                run.name && run.id.slice(0, 8),
                                            ]
                                                .filter(Boolean)
                                                .join(' · ')}
                                        </Text>
                                    )}
                                    {run.triage && <Text size="sm">{run.triage}</Text>}
                                </div>
                            ),
                        },
                        {
                            key: 'status',
                            label: 'Status',
                            minWidth: 104,
                            value: (run) => run.status,
                            render: (run) => {
                                const tone = runStatuses.find((group) => group.statuses.includes(run.status))?.tone;
                                return (
                                    <Badge size="sm" color={statusColors[tone as keyof typeof statusColors]}>
                                        {run.status}
                                    </Badge>
                                );
                            },
                        },
                        {
                            key: 'environment',
                            label: 'Environment',
                            minWidth: 130,
                            value: (run) => run.environment,
                            render: (run) => environmentNames.get(run.environment ?? '') || run.environment || '—',
                        },
                        {
                            key: 'created',
                            label: 'Created',
                            minWidth: 155,
                            value: (run) => run.created_at,
                            render: (run) => (
                                <time className="tabular-nums" dateTime={run.created_at}>
                                    {timestamp(run.created_at)}
                                </time>
                            ),
                        },
                    ]}
                />
            )}
            {!visible.length && <Text>{runs.length ? 'No runs match this filter.' : 'No runs yet.'}</Text>}
            {(runPages?.previous || runPages?.next) && (
                <nav className="flex flex-wrap gap-4 text-sm" aria-label="Run history pagination">
                    {runPages.previous && (
                        <Link
                            preserveState
                            preserveScroll
                            className="underline underline-offset-2"
                            href={runPages.previous}
                        >
                            {runSort ? 'Previous page' : 'Newer runs'}
                        </Link>
                    )}
                    {runPages.next && (
                        <Link
                            preserveState
                            preserveScroll
                            className="underline underline-offset-2"
                            href={runPages.next}
                        >
                            {runSort ? 'Next page' : 'Older runs'}
                        </Link>
                    )}
                </nav>
            )}
            {runs.length > 1 && <CompareRuns base={base} runs={runs} />}
        </Card>
    );
}

function CompareRuns({ base, runs }: { base: string; runs: RunSummary[] }) {
    const [left, setLeft] = useState('');
    const [right, setRight] = useState('');
    function runOptions(excluded?: string) {
        return runs.map((run) => (
            <option key={run.id} value={run.id} disabled={run.id === excluded}>
                {run.name || run.id} · {timestamp(run.created_at)} · {run.id.slice(0, 8)}
            </option>
        ));
    }
    return (
        <details className="border-t border-zinc-200 pt-3 dark:border-zinc-700">
            <summary className="cursor-pointer font-medium">Compare two runs</summary>
            <form
                className="mt-4 flex flex-wrap items-end gap-3"
                onSubmit={(event) => {
                    event.preventDefault();
                    router.get(base + '/compare', { left, right });
                }}
            >
                <Field label="Baseline" help="project.compare.baseline">
                    {(id) => (
                        <Select
                            id={id}
                            value={left}
                            required
                            placeholder="Select a run"
                            onChange={(event) => setLeft(event.target.value)}
                        >
                            {runOptions(right)}
                        </Select>
                    )}
                </Field>
                <Field label="Compare with" help="project.compare.candidate">
                    {(id) => (
                        <Select
                            id={id}
                            value={right}
                            required
                            placeholder="Select a run"
                            onChange={(event) => setRight(event.target.value)}
                        >
                            {runOptions(left)}
                        </Select>
                    )}
                </Field>
                <Button type="submit" disabled={!left || !right || left === right}>
                    Compare
                </Button>
            </form>
        </details>
    );
}

function ScenarioLibrary({ base, scenarios }: { base: string; scenarios: ScenarioSummary[] }) {
    const [lookup, setLookup] = useState('');
    const visible = scenarios.filter((scenario) =>
        [scenario.name, scenario.scenario_id, scenario.source, scenarioSourceLabel(scenario.source)]
            .join(' ')
            .toLowerCase()
            .includes(lookup.toLowerCase()),
    );
    return (
        <Card className="space-y-4">
            <header className="flex flex-wrap items-end justify-between gap-3">
                <div>
                    <Heading level={2} size="lg">
                        Scenario library
                    </Heading>
                    <Text size="sm" aria-live="polite">
                        {lookup ? `${visible.length} of ${scenarios.length}` : scenarios.length}{' '}
                        {scenarios.length === 1 ? 'scenario' : 'scenarios'}
                    </Text>
                </div>
                <Field label="Search scenarios" help="project.search">
                    {(id) => (
                        <Input
                            id={id}
                            type="search"
                            value={lookup}
                            onChange={(event) => setLookup(event.target.value)}
                        />
                    )}
                </Field>
            </header>
            {visible.length ? (
                <DataTable
                    label="Scenario library"
                    rows={visible}
                    rowKey={(scenario) => scenario.id}
                    columns={[
                        {
                            key: 'name',
                            label: 'Scenario',
                            minWidth: 210,
                            value: (scenario) => scenario.name,
                            render: (scenario) => (
                                <>
                                    <Link
                                        className="font-medium hover:underline"
                                        href={base + '/scenarios/' + scenario.id}
                                    >
                                        {scenario.name}
                                    </Link>
                                    <Text size="sm" className="font-mono">
                                        {scenario.scenario_id}
                                    </Text>
                                </>
                            ),
                        },
                        {
                            key: 'source',
                            label: 'Source',
                            value: (scenario) => scenarioSourceLabel(scenario.source),
                            render: (scenario) => <Badge size="sm">{scenarioSourceLabel(scenario.source)}</Badge>,
                        },
                        {
                            key: 'publication',
                            label: 'Publication',
                            value: (scenario) => (scenario.latest_revision_id ? 'Published' : 'Draft only'),
                        },
                    ]}
                />
            ) : (
                <Text>{lookup ? 'No matching scenarios.' : 'No scenarios yet.'}</Text>
            )}
        </Card>
    );
}
