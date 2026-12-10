import { t } from '@/i18n';
import { Button, Heading } from '@fluxui-dev/react';
import { Head } from '@inertiajs/react';
import { Fragment, useState } from 'react';
import { stringify } from 'yaml';
import { readScenarioDocument, writeJson } from '@/features/declarations/scenarioDocument.js';
import AppLayout from '@/layouts/AppLayout';

const toml = `id = "reset-password"
name = "Password reset"
description = "A customer asks how to reset their password."
target = { type = "registered", name = "support" }

[[script]]
user = "How do I reset my password?"

[[script]]
agent = true

[[checks]]
type = "reply_contains"
text = "reset password"
`;

const { document } = readScenarioDocument(toml, 'toml');
const examples = [
    { format: 'TOML', filename: 'reset-password.scenario.toml', text: toml },
    {
        format: 'JSON',
        filename: 'reset-password.scenario.json',
        text: (writeJson(document) ?? '') + '\n',
    },
    { format: 'YAML', filename: 'reset-password.scenario.yaml', text: stringify(document) },
];

function description(message: string) {
    return t(message)
        .split('`')
        .map((part, index) => (index % 2 ? <code key={index}>{part}</code> : <Fragment key={index}>{part}</Fragment>));
}

function downloadUrl(text: string) {
    return 'data:text/plain;charset=utf-8,' + encodeURIComponent(text);
}

export default function DeclarationReference() {
    const [selectedFormat, setSelectedFormat] = useState('TOML');
    const selected = examples.find((example) => example.format === selectedFormat) ?? examples[0];
    return (
        <AppLayout>
            <Head title={t('Scenario declaration reference')} />
            <header className="mb-5">
                <div>
                    <Heading level={1} size="xl">
                        {t('Scenario declaration reference')}
                    </Heading>
                    <p className="mt-1 text-zinc-600 dark:text-zinc-300">
                        {t('Write a declaration that describes the conversation and how to grade it.')}
                    </p>
                </div>
            </header>
            <nav
                className="mb-5 flex flex-wrap gap-4 text-sm underline underline-offset-2"
                aria-label={t('Declaration topics')}
            >
                <a href="#formats">{t('File formats')}</a>
                <a href="#examples">{t('Examples')}</a>
                <a href="#fields">{t('Fields')}</a>
                <a href="#steps">{t('Steps')}</a>
                <a href="#checks">{t('Checks')}</a>
            </nav>
            <div className="grid max-w-220 grid-cols-1 gap-4 wrap-anywhere">
                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="formats"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="formats">
                        {t('File formats')}
                    </Heading>
                    <p>
                        {description(
                            'Use TOML or JSON for Admin, Git import, pytest, and the CLI. Admin also accepts `.yaml` and `.yml` and converts them to JSON before saving. Use one YAML document with string keys and plain scalars, arrays, and mappings. Expand aliases and custom tags before importing.',
                        )}
                    </p>
                    <p>
                        {description(
                            'Put one scenario at the root, or place multiple under `scenarios`. In TOML, use `[[scenarios]]` for each entry. To share settings across entries, add a root `defaults` object (`[defaults]` in TOML). A scenario field replaces the entire value of that field in the defaults.',
                        )}
                    </p>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="examples"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="examples">
                        {t('Example declaration')}
                    </Heading>
                    <p>
                        {description(
                            'Each file describes the same fixed user message, one reply from the target, and a deterministic check on that reply. In Admin, choose an environment that has a target registered as `support`, or edit the target name to match one in your environment.',
                        )}
                    </p>
                    <div className="flex flex-wrap gap-2" aria-label={t('Example language')} role="group">
                        {examples.map((example) => (
                            <Button
                                key={example.format}
                                type="button"
                                aria-pressed={selectedFormat === example.format}
                                variant={selectedFormat === example.format ? 'filled' : 'ghost'}
                                onClick={() => setSelectedFormat(example.format)}
                            >
                                {example.format}
                            </Button>
                        ))}
                    </div>
                    <div className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                            <Heading level={3} id="declaration-example">
                                {selected.format}
                            </Heading>
                            <a
                                className="text-sm underline underline-offset-2"
                                href={downloadUrl(selected.text)}
                                download={selected.filename}
                            >
                                {t('Download {format}', { format: selected.format })}
                            </a>
                        </div>
                        <pre
                            className="overflow-auto rounded-lg bg-zinc-100 p-3 text-sm dark:bg-zinc-800"
                            tabIndex={0}
                            aria-labelledby="declaration-example"
                        >
                            <code>{selected.text}</code>
                        </pre>
                    </div>
                    <p>
                        {description(
                            'From the CLI, supply your target adapter configuration in `target.json` to override the registered target. The TOML and JSON examples also use the `*.scenario.*` filenames recognized by pytest.',
                        )}
                    </p>
                    <pre
                        className="overflow-auto rounded-lg bg-zinc-100 p-3 text-sm dark:bg-zinc-800"
                        tabIndex={0}
                        aria-label={t('CLI command')}
                    >
                        <code>
                            simulhausen harbor run --scenario reset-password.scenario.toml --target-file target.json
                            --out reset-password-report
                        </code>
                    </pre>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="fields"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="fields">
                        {t('Scenario fields')}
                    </Heading>
                    <dl className="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>id</code>
                        </dt>
                        <dd>
                            {description(
                                'Stable identifier. In Admin and Git imports, give every entry an explicit ID of up to 100 characters. Start with an ASCII letter or digit and use ASCII letters, digits, periods, underscores, and hyphens. Avoid consecutive periods. The SDK can derive an omitted ID from `name`. A project can hold one Admin record per ID and a separate record for the same ID in each registered Git source.',
                            )}
                        </dd>
                        <dt>
                            <code>name</code>, <code>description</code>
                        </dt>
                        <dd>
                            {t(
                                'Required display name and situation. Keep the name within 255 characters for Admin and Git import.',
                            )}
                        </dd>
                        <dt>
                            <code>script</code>, <code>max_turns</code>, <code>min_turns</code>
                        </dt>
                        <dd>
                            {t(
                                'An ordered list of steps and optional positive turn limits. With no script, the simulator and target talk freely.',
                            )}
                        </dd>
                        <dt>
                            <code>criteria</code>, <code>checks</code>, <code>score_threshold</code>
                        </dt>
                        <dd>
                            {t(
                                'List of judge criteria, list of deterministic checks, and optional integer score threshold from 1 to 10 for scenarios with criteria. Give each run something to grade, such as a criterion, a deterministic check, or a checkpoint.',
                            )}
                        </dd>
                        <dt>
                            <code>persona</code>, <code>simulator_prompt</code>, <code>additional_context</code>
                        </dt>
                        <dd>
                            {t(
                                "Optional strings for the user's persona, a replacement simulator prompt, and context for the judge.",
                            )}
                        </dd>
                        <dt>
                            <code>target</code>, <code>simulator_model</code>, <code>judge_model</code>
                        </dt>
                        <dd>
                            {description(
                                "Optional target configuration with a `type`, plus optional model strings such as `openai:gpt-4.1-mini`. Admin runs use the environment's registered configuration.",
                            )}
                        </dd>
                        <dt>
                            <code>world</code>, <code>participants</code>
                        </dt>
                        <dd>
                            {description(
                                'Optional fixture generation and named participants. Under `world`, set `seed` and a `generate` map of registered operations with `name` and optional `params`. Each participant has a `type` and optional `channels`. Use `target` with `registration`, or `simulated_user` with `goal` and optional `facts`. The names `user`, `agent`, and `world` are reserved.',
                            )}
                        </dd>
                        <dt>
                            <code>tags</code>
                        </dt>
                        <dd>{t('Optional list of strings used to group scenarios.')}</dd>
                    </dl>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="steps"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="steps">
                        {t('Script steps')}
                    </Heading>
                    <p>{t('Give each step exactly one action.')}</p>
                    <dl className="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>user</code>, <code>agent</code>
                        </dt>
                        <dd>
                            {description(
                                'A string supplies a fixed message. Use `true` to ask the simulator or target to generate one.',
                            )}
                        </dd>
                        <dt>
                            <code>message</code>, <code>proceed</code>
                        </dt>
                        <dd>
                            {description(
                                'Append a message with `role` and `content`, or let the dialogue run with `proceed: true` or an object with a positive `turns` limit.',
                            )}
                        </dd>
                        <dt>
                            <code>judge</code>, <code>check</code>
                        </dt>
                        <dd>
                            {description(
                                "Evaluate the dialogue to this point using `judge` with `criteria` and optional `additional_context`, or `check` with a deterministic check object. Use `judge: true` as the last step to judge against the scenario's criteria.",
                            )}
                        </dd>
                        <dt>
                            <code>send</code>, <code>reply</code>
                        </dt>
                        <dd>
                            {description(
                                'Address a named participant with `sender`, `recipient`, and optional `channel` (default `chat`). A `send` also supplies `content`. For an external event, use `kind: event` and `sender: world`.',
                            )}
                        </dd>
                        <dt>
                            <code>mutate</code>, <code>capture</code>, <code>advance</code>
                        </dt>
                        <dd>
                            {description(
                                'Invoke a registered mutation with `name` and optional `params`, save a snapshot with `name` and `reader`, or advance the fixture clock by `seconds` with an optional `snapshot` name.',
                            )}
                        </dd>
                        <dt>
                            <code>start_job</code>, <code>wait_job</code>, <code>collect_job</code>
                        </dt>
                        <dd>
                            {description(
                                'Start a registered `job` with an attempt-local `name` and optional `params`. Wait by `name` with a positive `timeout` and optional `poll_interval` in real seconds. Collect the result with `name` and a unique `snapshot` name.',
                            )}
                        </dd>
                        <dt>
                            <code>wait_condition</code>
                        </dt>
                        <dd>
                            {description(
                                'Poll a registered `reader` until its JSON value equals `expected`. Set a positive `timeout` and an optional `poll_interval` in real seconds. A healthy reader that still differs at the deadline fails the check. A reader error leaves it unverified. The attempt records the last successfully read value for offline grading.',
                            )}
                        </dd>
                    </dl>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="checks"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="checks">
                        {t('Deterministic checks')}
                    </Heading>
                    <p>
                        {description(
                            'Use `type` to select a check. An optional `name` must be unique in the scenario. Root `checks` see the full dialogue. Script `check` steps see the evidence available at that point.',
                        )}
                    </p>
                    <dl className="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>tool_called</code>, <code>tool_not_called</code>, <code>tools_in_order</code>
                        </dt>
                        <dd>
                            {description(
                                'Use `tool` for a single tool or `tools` for an ordered list. Successful invocations count for positive checks. Any request counts against `tool_not_called`. Missing tool evidence can make a check inconclusive.',
                            )}
                        </dd>
                        <dt>
                            <code>reply_contains</code>, <code>reply_not_contains</code>
                        </dt>
                        <dd>
                            {description(
                                "Search the target's replies for `text`. Set optional `case_sensitive` to require matching case.",
                            )}
                        </dd>
                        <dt>
                            <code>snapshot_equals</code>
                        </dt>
                        <dd>
                            {description(
                                'Compare a named `snapshot` against an `expected` value. Choose JSON or YAML if the expected value includes `null`.',
                            )}
                        </dd>
                        <dt>
                            <code>registered</code>
                        </dt>
                        <dd>
                            {description(
                                'Run a developer-registered `check` alias with optional `snapshot` and `params`.',
                            )}
                        </dd>
                    </dl>
                </section>
            </div>
        </AppLayout>
    );
}
