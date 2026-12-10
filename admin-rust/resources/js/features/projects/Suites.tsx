import { getLocale, t } from '@/i18n';
import { Badge, Button, Card, Checkbox, Heading, Input, Text, Textarea } from '@fluxui-dev/react';
import { useForm } from '@inertiajs/react';
import { useState, type FormEvent } from 'react';
import { declarationError } from '../declarations/declarationError';
import { Field, FormErrors } from '../declarations/Fields';
import { scenarioSourceLabel, type ScenarioSummary, type Suite } from './types';

export default function Suites({
    base,
    writable,
    scenarios,
    suites,
}: {
    base: string;
    writable: boolean;
    scenarios: ScenarioSummary[];
    suites: Suite[];
}) {
    const form = useForm({ name: '' });
    const [editing, setEditing] = useState<string | null>(null);
    return (
        <div className="space-y-4">
            {writable && (
                <Card>
                    <form
                        className="space-y-3"
                        onSubmit={(event) => {
                            event.preventDefault();
                            form.post(base + '/suites', { onSuccess: () => form.reset() });
                        }}
                    >
                        <Heading level={2}>{t('New suite')}</Heading>
                        <div className="flex flex-wrap items-end gap-3">
                            <Field label={t('Suite name')} help="project.suite.name">
                                {(id) => (
                                    <Input
                                        id={id}
                                        value={form.data.name}
                                        required
                                        maxLength={255}
                                        onChange={(event) => form.setData('name', event.target.value)}
                                    />
                                )}
                            </Field>
                            <Button type="submit" loading={form.processing}>
                                {t('Create suite')}
                            </Button>
                        </div>
                        <FormErrors errors={form.errors} />
                    </form>
                </Card>
            )}
            {suites.map((suite) => (
                <SuiteCard
                    key={suite.id}
                    suite={suite}
                    base={base}
                    writable={writable}
                    scenarios={scenarios}
                    editing={editing === suite.id}
                    edit={() => setEditing(suite.id)}
                    close={() => setEditing(null)}
                />
            ))}
            {!suites.length && <Text>{t('No suites yet.')}</Text>}
        </div>
    );
}

function SuiteCard({
    suite,
    base,
    writable,
    scenarios,
    editing,
    edit,
    close,
}: {
    suite: Suite;
    base: string;
    writable: boolean;
    scenarios: ScenarioSummary[];
    editing: boolean;
    edit: () => void;
    close: () => void;
}) {
    const publish = useForm({});
    const endpoint = base + '/suites/' + suite.id;
    return (
        <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <Heading level={2}>{suite.name}</Heading>
                {writable && (
                    <div className="flex flex-wrap gap-2">
                        <Button type="button" onClick={edit}>
                            {t('Select members')}
                        </Button>
                        <Button
                            type="button"
                            variant="primary"
                            loading={publish.processing}
                            disabled={editing}
                            onClick={() => publish.post(endpoint + '/publish', { preserveScroll: true })}
                        >
                            {t('Publish suite')}
                        </Button>
                    </div>
                )}
            </div>
            <FormErrors errors={publish.errors} />
            {editing ? (
                <SelectionForm suite={suite} scenarios={scenarios} endpoint={endpoint} close={close} />
            ) : (
                <Text>
                    {t('Selected scenarios: {count}', {
                        count: (suite.members?.length ?? 0).toLocaleString(getLocale()),
                    })}
                </Text>
            )}
            {!!suite.releases?.length && (
                <ul className="flex flex-wrap gap-3 text-sm">
                    {suite.releases.map((release) => (
                        <li key={release.id}>
                            <a className="underline underline-offset-2" href={endpoint + '/manifest/' + release.id}>
                                {t('Export suite v{version}', { version: release.version })}
                            </a>
                        </li>
                    ))}
                </ul>
            )}
        </Card>
    );
}

function SelectionForm({
    suite,
    scenarios,
    endpoint,
    close,
}: {
    suite: Suite;
    scenarios: ScenarioSummary[];
    endpoint: string;
    close: () => void;
}) {
    const form = useForm({
        name: suite.name,
        chosen: (suite.members ?? []).map((member) => member.scenario),
        policy: JSON.stringify(suite.policy ?? {}, null, 2),
    });
    const chosen = form.data.chosen;
    function submit(event: FormEvent) {
        event.preventDefault();
        let policy: object;
        try {
            policy = JSON.parse(form.data.policy);
            if (!policy || typeof policy !== 'object') throw new Error('Enter a JSON policy.');
        } catch (problem) {
            form.setError('policy', declarationError(problem, 'The policy could not be read.'));
            return;
        }
        form.transform((data) => ({
            name: data.name,
            members: data.chosen.map(
                (scenario) => suite.members?.find((member) => member.scenario === scenario) ?? { scenario },
            ),
            policy,
        }));
        form.put(endpoint, { preserveScroll: true, onSuccess: close });
    }
    return (
        <form className="space-y-4" onSubmit={submit}>
            <div className="grid gap-2 sm:grid-cols-2">
                {scenarios.map((scenario) => (
                    <Field
                        key={scenario.id}
                        label={scenario.name}
                        checkbox
                        help="project.suite.member"
                        suffix={
                            <>
                                {' '}
                                <Badge size="sm">{scenarioSourceLabel(scenario.source)}</Badge>
                            </>
                        }
                    >
                        {(id) => (
                            <Checkbox
                                id={id}
                                checked={chosen.includes(scenario.id)}
                                disabled={form.processing}
                                onCheckedChange={(checked) =>
                                    form.setData(
                                        'chosen',
                                        checked ? [...chosen, scenario.id] : chosen.filter((id) => id !== scenario.id),
                                    )
                                }
                            />
                        )}
                    </Field>
                ))}
            </div>
            {scenarios
                .filter((scenario) => chosen.includes(scenario.id))
                .map((scenario) => (
                    <div className="flex flex-wrap gap-2" key={scenario.id}>
                        {scenarios
                            .filter((copy) => copy.id !== scenario.id && copy.scenario_id === scenario.scenario_id)
                            .map((copy) => (
                                <Button
                                    key={copy.id}
                                    type="button"
                                    variant="ghost"
                                    size="sm"
                                    disabled={form.processing}
                                    onClick={() =>
                                        form.setData('chosen', [
                                            ...new Set(chosen.map((id) => (id === scenario.id ? copy.id : id))),
                                        ])
                                    }
                                >
                                    {t('Replace {scenario} ({source}) with {replacement} copy', {
                                        scenario: scenario.name,
                                        source: scenarioSourceLabel(scenario.source),
                                        replacement: scenarioSourceLabel(copy.source),
                                    })}
                                </Button>
                            ))}
                    </div>
                ))}
            <Field label={t('Release policy (JSON)')} help="project.suite.policy">
                {(id) => (
                    <Textarea
                        id={id}
                        className="font-mono"
                        rows={4}
                        value={form.data.policy}
                        disabled={form.processing}
                        onChange={(event) => {
                            form.setData('policy', event.target.value);
                            form.clearErrors('policy');
                        }}
                    />
                )}
            </Field>
            <FormErrors errors={form.errors} />
            <div className="flex gap-2">
                <Button type="submit" variant="primary" loading={form.processing}>
                    {t('Save selection')}
                </Button>
                <Button type="button" variant="ghost" disabled={form.processing} onClick={close}>
                    {t('Cancel')}
                </Button>
            </div>
        </form>
    );
}
