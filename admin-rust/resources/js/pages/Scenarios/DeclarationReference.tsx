import { Button, Heading } from '@fluxui-dev/react';
import { Head } from '@inertiajs/react';
import { useState } from 'react';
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
    { format: 'JSON', filename: 'reset-password.scenario.json', text: (writeJson(document) ?? '') + '\n' },
    { format: 'YAML', filename: 'reset-password.scenario.yaml', text: stringify(document) },
];

function downloadUrl(text: string) {
    return 'data:text/plain;charset=utf-8,' + encodeURIComponent(text);
}

export default function DeclarationReference() {
    const [selectedFormat, setSelectedFormat] = useState('TOML');
    const selected = examples.find((example) => example.format === selectedFormat) ?? examples[0];
    return (
        <AppLayout>
            <Head title="Scenario declaration reference" />
            <header className="mb-5">
                <div>
                    <Heading level={1} size="xl">
                        Scenario declaration reference
                    </Heading>
                    <p className="mt-1 text-zinc-600 dark:text-zinc-300">
                        Write a declaration that describes the conversation and how to grade it.
                    </p>
                </div>
            </header>
            <nav
                className="mb-5 flex flex-wrap gap-4 text-sm underline underline-offset-2"
                aria-label="Declaration topics"
            >
                <a href="#formats">File formats</a>
                <a href="#examples">Examples</a>
                <a href="#fields">Fields</a>
                <a href="#steps">Steps</a>
                <a href="#checks">Checks</a>
            </nav>
            <div className="grid max-w-220 gap-4">
                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="formats"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="formats">
                        File formats
                    </Heading>
                    <p>
                        Use TOML or JSON for Admin, Git import, pytest, and the CLI. Admin also accepts
                        <code>.yaml</code> and <code>.yml</code> and converts them to JSON before saving. Use one YAML
                        document with string keys and plain scalars, arrays, and mappings. Expand aliases and custom
                        tags before importing.
                    </p>
                    <p>
                        Put one scenario at the root, or place multiple under <code>scenarios</code>. In TOML, use{' '}
                        <code>[[scenarios]]</code> for each entry. To share settings across entries, add a root{' '}
                        <code>defaults</code> object (<code>[defaults]</code> in TOML). A scenario field replaces the
                        entire value of that field in the defaults.
                    </p>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="examples"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="examples">
                        Example declaration
                    </Heading>
                    <p>
                        Each file describes the same fixed user message, one reply from the target, and a deterministic
                        check on that reply. In Admin, choose an environment that has a target registered as{' '}
                        <code>support</code>, or edit the target name to match one in your environment.
                    </p>
                    <div className="flex flex-wrap gap-2" aria-label="Example language" role="group">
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
                                Download {selected.format}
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
                        From the CLI, supply your target adapter configuration in <code>target.json</code>
                        to override the registered target. The TOML and JSON examples also use the{' '}
                        <code>*.scenario.*</code> filenames recognized by pytest.
                    </p>
                    <pre
                        className="overflow-auto rounded-lg bg-zinc-100 p-3 text-sm dark:bg-zinc-800"
                        tabIndex={0}
                        aria-label="CLI command"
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
                        Scenario fields
                    </Heading>
                    <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>id</code>
                        </dt>
                        <dd>
                            Stable identifier. In Admin and Git imports, give every entry an explicit ID of up to 100
                            characters. Start with an ASCII letter or digit and use ASCII letters, digits, periods,
                            underscores, and hyphens. Avoid consecutive periods. The SDK can derive an omitted ID from{' '}
                            <code>name</code>. A project can hold one Admin record per ID and a separate record for the
                            same ID in each registered Git source.
                        </dd>
                        <dt>
                            <code>name</code>, <code>description</code>
                        </dt>
                        <dd>
                            Required display name and situation. Keep the name within 255 characters for Admin and Git
                            import.
                        </dd>
                        <dt>
                            <code>script</code>, <code>max_turns</code>, <code>min_turns</code>
                        </dt>
                        <dd>
                            An ordered list of steps and optional positive turn limits. With no script, the simulator
                            and target talk freely.
                        </dd>
                        <dt>
                            <code>criteria</code>, <code>checks</code>, <code>score_threshold</code>
                        </dt>
                        <dd>
                            List of judge criteria, list of deterministic checks, and optional integer score threshold
                            from 1 to 10 for scenarios with criteria. Give each run something to grade, such as a
                            criterion, a deterministic check, or a checkpoint.
                        </dd>
                        <dt>
                            <code>persona</code>, <code>simulator_prompt</code>, <code>additional_context</code>
                        </dt>
                        <dd>
                            Optional strings for the user's persona, a replacement simulator prompt, and context for the
                            judge.
                        </dd>
                        <dt>
                            <code>target</code>, <code>simulator_model</code>, <code>judge_model</code>
                        </dt>
                        <dd>
                            Optional target configuration with a <code>type</code>, plus optional model strings such as{' '}
                            <code>openai:gpt-4.1-mini</code>. Admin runs use the environment's registered configuration.
                        </dd>
                        <dt>
                            <code>world</code>, <code>participants</code>
                        </dt>
                        <dd>
                            Optional fixture generation and named participants. Under
                            <code>world</code>, set <code>seed</code> and a <code>generate</code> map of registered
                            operations with <code>name</code> and optional <code>params</code>. Each participant has a{' '}
                            <code>type</code> and optional <code>channels</code>. Use <code>target</code> with{' '}
                            <code>registration</code>, or
                            <code>simulated_user</code> with <code>goal</code> and optional <code>facts</code>. The
                            names <code>user</code>, <code>agent</code>, and <code>world</code> are reserved.
                        </dd>
                        <dt>
                            <code>tags</code>
                        </dt>
                        <dd>Optional list of strings used to group scenarios.</dd>
                    </dl>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="steps"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="steps">
                        Script steps
                    </Heading>
                    <p>Give each step exactly one action.</p>
                    <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>user</code>, <code>agent</code>
                        </dt>
                        <dd>
                            A string supplies a fixed message. Use <code>true</code> to ask the simulator or target to
                            generate one.
                        </dd>
                        <dt>
                            <code>message</code>, <code>proceed</code>
                        </dt>
                        <dd>
                            Append a message with <code>role</code> and <code>content</code>, or let the dialogue run
                            with <code>proceed: true</code> or an object with a positive <code>turns</code> limit.
                        </dd>
                        <dt>
                            <code>judge</code>, <code>check</code>
                        </dt>
                        <dd>
                            Evaluate the dialogue to this point using <code>judge</code> with
                            <code>criteria</code> and optional <code>additional_context</code>, or
                            <code>check</code> with a deterministic check object. Use <code>judge: true</code> as the
                            last step to judge against the scenario's criteria.
                        </dd>
                        <dt>
                            <code>send</code>, <code>reply</code>
                        </dt>
                        <dd>
                            Address a named participant with <code>sender</code>,<code>recipient</code>, and optional{' '}
                            <code>channel</code> (default <code>chat</code>). A <code>send</code> also supplies{' '}
                            <code>content</code>. For an external event, use <code>kind: event</code> and{' '}
                            <code>sender: world</code>.
                        </dd>
                        <dt>
                            <code>mutate</code>, <code>capture</code>, <code>advance</code>
                        </dt>
                        <dd>
                            Invoke a registered mutation with <code>name</code> and optional
                            <code>params</code>, save a snapshot with <code>name</code> and
                            <code>reader</code>, or advance the fixture clock by <code>seconds</code>
                            with an optional <code>snapshot</code> name.
                        </dd>
                        <dt>
                            <code>start_job</code>, <code>wait_job</code>, <code>collect_job</code>
                        </dt>
                        <dd>
                            Start a registered <code>job</code> with an attempt-local <code>name</code>
                            and optional <code>params</code>. Wait by <code>name</code> with a positive
                            <code>timeout</code> and optional <code>poll_interval</code> in real seconds. Collect the
                            result with <code>name</code> and a unique <code>snapshot</code> name.
                        </dd>
                        <dt>
                            <code>wait_condition</code>
                        </dt>
                        <dd>
                            Poll a registered <code>reader</code> until its JSON value equals
                            <code>expected</code>. Set a positive <code>timeout</code> and an optional
                            <code>poll_interval</code> in real seconds. A healthy reader that still differs at the
                            deadline fails the check. A reader error leaves it unverified. The attempt records the last
                            successfully read value for offline grading.
                        </dd>
                    </dl>
                </section>

                <section
                    className="space-y-3 rounded-xl border border-zinc-200 p-4 dark:border-zinc-700"
                    aria-labelledby="checks"
                >
                    <Heading level={2} size="lg" className="scroll-mt-24" id="checks">
                        Deterministic checks
                    </Heading>
                    <p>
                        Use <code>type</code> to select a check. An optional <code>name</code>
                        must be unique in the scenario. Root <code>checks</code> see the full dialogue. Script{' '}
                        <code>check</code> steps see the evidence available at that point.
                    </p>
                    <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-[minmax(130px,1fr)_2fr] [&>dt]:font-medium [&>dd]:mb-2 [&>dt]:break-words">
                        <dt>
                            <code>tool_called</code>, <code>tool_not_called</code>, <code>tools_in_order</code>
                        </dt>
                        <dd>
                            Use <code>tool</code> for a single tool or <code>tools</code> for an ordered list.
                            Successful invocations count for positive checks. Any request counts against{' '}
                            <code>tool_not_called</code>. Missing tool evidence can make a check inconclusive.
                        </dd>
                        <dt>
                            <code>reply_contains</code>, <code>reply_not_contains</code>
                        </dt>
                        <dd>
                            Search the target's replies for <code>text</code>. Set optional
                            <code>case_sensitive</code> to require matching case.
                        </dd>
                        <dt>
                            <code>snapshot_equals</code>
                        </dt>
                        <dd>
                            Compare a named <code>snapshot</code> against an <code>expected</code> value. Choose JSON or
                            YAML if the expected value includes <code>null</code>.
                        </dd>
                        <dt>
                            <code>registered</code>
                        </dt>
                        <dd>
                            Run a developer-registered <code>check</code> alias with optional
                            <code>snapshot</code> and <code>params</code>.
                        </dd>
                    </dl>
                </section>
            </div>
        </AppLayout>
    );
}
