import { t } from '@/i18n';
import { Button, Heading, Input, Modal, Select, Text } from '@fluxui-dev/react';
import { PlayIcon } from '@fluxui-dev/react/icons';
import { useForm } from '@inertiajs/react';
import { useState, type FormEvent } from 'react';
import { Field, FormErrors } from '../declarations/Fields';
import { scenarioSourceLabel, type Environment, type ScenarioSummary, type Suite } from './types';

type Source = 'scenario' | 'suite' | 'registered_suite';

export default function StartRun({
    base,
    environments,
    scenarios,
    suites,
}: {
    base: string;
    environments: Environment[];
    scenarios: ScenarioSummary[];
    suites: Suite[];
}) {
    const [open, setOpen] = useState(false);
    const [source, setSource] = useState<Source>('scenario');
    const form = useForm({
        environment: '',
        scenario: '',
        suite: '',
        registered_suite: '',
        application_version: '',
        attempts: '',
    });
    const environment = environments.find((entry) => entry.slug === form.data.environment);
    const availableSources = {
        scenario: {
            label: t('Scenario'),
            placeholder: t('Select a scenario'),
            help: 'project.run.scenario',
            choices: scenarios.map((entry) => ({
                id: entry.id,
                name: `${entry.name} (${scenarioSourceLabel(entry.source)})`,
            })),
        },
        suite: {
            label: t('Suite'),
            placeholder: t('Select a suite'),
            help: 'project.run.suite',
            choices: suites
                .filter((suite) => suite.latest_release_id)
                .map((suite) => ({ id: suite.id, name: suite.name })),
        },
        registered_suite: {
            label: t('Registered Python suite'),
            placeholder: t('Select an environment and suite'),
            help: 'project.run.registered',
            choices: (environment?.registered_suites ?? []).map((name) => ({ id: name, name })),
        },
    };
    const selection = availableSources[source];

    function submit(event: FormEvent) {
        event.preventDefault();
        form.transform((data) => ({
            environment: data.environment,
            [source]: data[source],
            ...(data.application_version.trim() ? { application_version: data.application_version.trim() } : {}),
            ...(data.attempts ? { attempts: Number(data.attempts) } : {}),
        }));
        form.post(base + '/runs', {
            onSuccess: () => {
                setOpen(false);
                form.reset();
            },
        });
    }

    return (
        <Modal
            open={open}
            onOpenChange={setOpen}
            aria-labelledby="launch-title"
            closable={false}
            keepMounted
            trigger={
                <Button type="button" variant="primary" icon={PlayIcon}>
                    {t('Start a run')}
                </Button>
            }
        >
            <form className="space-y-4" onSubmit={submit}>
                <Heading level={2} size="lg" id="launch-title">
                    {t('Start a run')}
                </Heading>
                <FormErrors errors={form.errors} />
                <Field label={t('Run a')} help="project.run.source">
                    {(id) => (
                        <Select id={id} value={source} onChange={(event) => setSource(event.target.value as Source)}>
                            <option value="scenario">{t('Scenario')}</option>
                            <option value="suite">{t('Published suite')}</option>
                            <option value="registered_suite">{t('Registered Python suite')}</option>
                        </Select>
                    )}
                </Field>
                <Field label={t('Environment')} help="project.run.environment">
                    {(id) => (
                        <Select
                            id={id}
                            value={form.data.environment}
                            required
                            placeholder={t('Select an environment')}
                            onChange={(event) =>
                                form.setData((data) => ({
                                    ...data,
                                    environment: event.target.value,
                                    registered_suite: '',
                                }))
                            }
                        >
                            {environments.map((entry) => (
                                <option key={entry.id} value={entry.slug}>
                                    {entry.name}
                                </option>
                            ))}
                        </Select>
                    )}
                </Field>
                <Field label={selection.label} help={selection.help}>
                    {(id) => (
                        <Select
                            id={id}
                            value={form.data[source]}
                            required
                            placeholder={selection.placeholder}
                            onChange={(event) => form.setData(source, event.target.value)}
                        >
                            {selection.choices.map((entry) => (
                                <option key={entry.id} value={entry.id}>
                                    {entry.name}
                                </option>
                            ))}
                        </Select>
                    )}
                </Field>
                <Field label={t('Attempts per scenario')} help="project.run.attempts">
                    {(id) => (
                        <>
                            <Input
                                id={id}
                                type="number"
                                min={1}
                                max={100}
                                value={form.data.attempts}
                                aria-describedby={id + '-note'}
                                onChange={(event) => form.setData('attempts', event.target.value)}
                            />
                            <Text id={id + '-note'} size="sm">
                                {t('Optional · uses the suite policy by default')}
                            </Text>
                        </>
                    )}
                </Field>
                <Field label={t('Application version')} help="project.run.version">
                    {(id) => (
                        <>
                            <Input
                                id={id}
                                value={form.data.application_version}
                                placeholder={t('Build or Git commit')}
                                aria-describedby={id + '-note'}
                                onChange={(event) => form.setData('application_version', event.target.value)}
                            />
                            <Text id={id + '-note'} size="sm">
                                {t('Optional')}
                            </Text>
                        </>
                    )}
                </Field>
                <div className="flex flex-wrap gap-2">
                    <Button type="submit" variant="primary" loading={form.processing}>
                        {t('Start run')}
                    </Button>
                    <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                        {t('Cancel')}
                    </Button>
                </div>
            </form>
        </Modal>
    );
}
