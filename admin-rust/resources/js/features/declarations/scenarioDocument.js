import { parse, stringify } from 'smol-toml';

export const scenarioIdPattern = String.raw`(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._\-]{0,99}`;
const scenarioId = new RegExp(`^${scenarioIdPattern}$`, 'u');

export function suggestScenarioId(name) {
    return name
        .normalize('NFKD')
        .replace(/\p{Mark}+/gu, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '')
        .slice(0, 100)
        .replace(/-$/, '');
}

export function isTable(value) {
    if (value === null || typeof value !== 'object') return false;
    const prototype = Object.getPrototypeOf(value);
    return prototype === null || prototype === Object.prototype;
}

export function readJson(text) {
    return JSON.parse(text, (_key, value, context) => {
        if (typeof value !== 'number') return value;
        if (!Number.isFinite(value)) throw new Error('This number is outside the supported range.');
        if (!Number.isInteger(value) || Number.isSafeInteger(value)) return value;
        if (!context?.source) throw new Error('This browser cannot safely read this number.');
        return /^-?\d+$/.test(context.source) ? BigInt(context.source) : value;
    });
}

export function writeJson(value) {
    return JSON.stringify(
        value,
        (_key, item) => {
            if (typeof item !== 'bigint') return item;
            if (!JSON.rawJSON) throw new Error('This browser cannot safely write this number.');
            return JSON.rawJSON(item.toString());
        },
        2,
    );
}

export function readScenarioDocument(text, format) {
    const document = format === 'toml' ? parse(text, { integersAsBigInt: 'asNeeded' }) : readJson(text);
    if (!isTable(document)) throw new Error('Expected a scenario or an array named scenarios.');
    const scenarios = Object.hasOwn(document, 'scenarios') ? document.scenarios : [document];
    if (!Array.isArray(scenarios) || !scenarios.length) {
        throw new Error('The file must contain at least one scenario.');
    }
    const ids = new Set();
    for (const entry of scenarios) {
        if (
            !isTable(entry) ||
            typeof entry.id !== 'string' ||
            typeof entry.name !== 'string' ||
            !entry.name.trim() ||
            Array.from(entry.name).length > 255
        ) {
            throw new Error('Each scenario needs an explicit ID and a name.');
        }
        if (!scenarioId.test(entry.id)) {
            throw new Error(
                'A scenario ID must start with an ASCII letter or digit and use at most 100 letters, digits, periods, underscores, or hyphens. Consecutive periods are invalid.',
            );
        }
        if (ids.has(entry.id)) throw new Error(`The scenario ID “${entry.id}” appears more than once.`);
        ids.add(entry.id);
    }
    return { document, scenarios };
}

export function readScenario(text, format, stableId) {
    const { document, scenarios } = readScenarioDocument(text, format);
    if (!stableId && scenarios.length > 1) throw new Error('Select a scenario ID for this file.');
    const scenario = stableId ? scenarios.find((entry) => entry.id === stableId) : scenarios[0];
    if (!scenario) throw new Error(`The file does not contain the scenario ID “${stableId}”.`);
    return { document, scenario };
}

function checkTomlValue(value) {
    if (value === null) throw new Error('TOML cannot store null. Replace the null value before saving.');
    if (Array.isArray(value)) value.forEach(checkTomlValue);
    else if (isTable(value)) Object.values(value).forEach(checkTomlValue);
}

export function writeScenario(document, format) {
    if (format !== 'toml') return writeJson(document);
    checkTomlValue(document);
    return stringify(document);
}

function copyDeclaration(value) {
    if (Array.isArray(value)) return value.map(copyDeclaration);
    if (isTable(value))
        return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, copyDeclaration(item)]));
    return value;
}

function sameDeclaration(left, right) {
    if (Object.is(left, right)) return true;
    if (Array.isArray(left) && Array.isArray(right)) {
        return left.length === right.length && left.every((item, index) => sameDeclaration(item, right[index]));
    }
    if (isTable(left) && isTable(right)) {
        const keys = Object.keys(left);
        return (
            keys.length === Object.keys(right).length &&
            keys.every((key) => Object.hasOwn(right, key) && sameDeclaration(left[key], right[key]))
        );
    }
    return false;
}

function scenarioDefaults(document) {
    return Array.isArray(document.scenarios) && isTable(document.defaults) ? document.defaults : {};
}

export function editableScenario(document, scenario) {
    return copyDeclaration({ ...scenarioDefaults(document), ...scenario });
}

export function applyScenarioEdit(document, scenario, edited) {
    const defaults = scenarioDefaults(document);
    const updates = Object.fromEntries(
        Object.entries(edited).filter(
            ([key, value]) =>
                Object.hasOwn(scenario, key) || !Object.hasOwn(defaults, key) || !sameDeclaration(defaults[key], value),
        ),
    );
    return Array.isArray(document.scenarios)
        ? {
              ...document,
              scenarios: document.scenarios.map((entry) => (entry === scenario ? updates : entry)),
          }
        : updates;
}

const field = (key, label, type = 'text', options = {}) => ({
    key,
    label,
    type,
    ...options,
});
const optional = { optional: true };
const parameters = field('params', 'Parameters (JSON object)', 'json', {
    empty: {},
});
const channels = field('channels', 'Channels (one per line)', 'lines');

export const participantKinds = {
    target: {
        label: 'Registered target',
        create: () => ({ type: 'target', registration: '', channels: ['chat'] }),
        fields: [field('registration', 'Registered participant'), channels],
    },
    simulated_user: {
        label: 'Simulated user',
        create: () => ({
            type: 'simulated_user',
            goal: '',
            facts: {},
            channels: ['chat'],
        }),
        fields: [
            field('goal', 'Goal', 'textarea'),
            field('facts', 'Known facts (JSON object)', 'json', { empty: {} }),
            channels,
        ],
    },
};

export const reservedParticipantNames = ['user', 'agent', 'world'];

export const generatorFields = [field('name', 'Registered generator'), parameters];

export const checkKinds = {
    snapshot_equals: {
        label: 'Snapshot equals',
        create: () => ({ snapshot: '', expected: [] }),
        fields: [
            field('snapshot', 'Snapshot to compare', 'text', {
                suggestions: 'snapshots',
            }),
            field('expected', 'Expected data (JSON)', 'json'),
        ],
    },
    tool_called: {
        label: 'Tool called',
        create: () => ({ tool: '' }),
        fields: [field('tool', 'Tool name')],
    },
    tool_not_called: {
        label: 'Tool never requested',
        create: () => ({ tool: '' }),
        fields: [field('tool', 'Tool name')],
    },
    tools_in_order: {
        label: 'Tools in order',
        create: () => ({ tools: [] }),
        fields: [field('tools', 'Tool names (one per line)', 'lines')],
    },
    reply_contains: {
        label: 'Reply contains text',
        create: () => ({ text: '' }),
        fields: [field('text', 'Expected text', 'textarea'), field('case_sensitive', 'Match case', 'checkbox')],
    },
    reply_not_contains: {
        label: 'Reply omits text',
        create: () => ({ text: '' }),
        fields: [field('text', 'Text to exclude', 'textarea'), field('case_sensitive', 'Match case', 'checkbox')],
    },
    registered: {
        label: 'Registered check',
        create: () => ({ check: '' }),
        fields: [
            field('check', 'Registered check alias'),
            field('snapshot', 'Snapshot (optional)', 'text', {
                ...optional,
                suggestions: 'snapshots',
            }),
            parameters,
        ],
    },
};

export function checkFields(type) {
    return Object.hasOwn(checkKinds, type)
        ? [field('name', 'Check name (optional)', 'text', optional), ...checkKinds[type].fields]
        : null;
}

export function makeCheck(type) {
    return { type, ...checkKinds[type].create() };
}

const sendFields = [
    field('sender', 'Sender', 'text', { suggestions: 'senders' }),
    field('recipient', 'Recipient', 'text', { suggestions: 'recipients' }),
    field('channel', 'Channel', 'text', { ...optional, placeholder: 'chat' }),
];

export const stepKinds = {
    message: {
        label: 'Fixed user message',
        create: () => ({ user: '' }),
        fields: [field('user', 'User says', 'textarea')],
    },
    simulate: {
        label: 'Simulate a user message',
        create: () => ({ user: true }),
        fields: [],
    },
    agent: { label: 'Agent reply', create: () => ({ agent: true }), fields: [] },
    inject_reply: {
        label: 'Insert a fixed agent reply',
        create: () => ({ agent: '' }),
        fields: [field('agent', 'Agent says', 'textarea')],
    },
    append_message: {
        label: 'Insert a transcript message',
        create: () => ({ message: { role: 'user', content: '' } }),
        action: 'message',
        fields: [
            field('role', 'Role', 'select', {
                choices: { user: 'User', assistant: 'Assistant' },
            }),
            field('content', 'Message', 'textarea'),
        ],
    },
    send: {
        label: 'Send a message',
        create: () => ({
            send: { sender: 'user', recipient: 'agent', content: '' },
        }),
        action: 'send',
        fields: [...sendFields, field('content', 'Message', 'textarea')],
    },
    send_event: {
        label: 'Send an event',
        create: () => ({
            send: { sender: 'world', recipient: 'agent', kind: 'event', content: '' },
        }),
        action: 'send',
        fields: [
            field('sender', 'Sender', 'text', { suggestions: 'event-senders' }),
            ...sendFields.slice(1),
            field('content', 'Event content', 'textarea'),
        ],
    },
    reply: {
        label: 'Ask a participant to reply',
        create: () => ({ reply: { sender: 'agent', recipient: 'user' } }),
        action: 'reply',
        fields: sendFields,
    },
    mutate: {
        label: 'Change world state',
        create: () => ({ mutate: { name: '', params: {} } }),
        action: 'mutate',
        fields: [field('name', 'Registered mutation'), parameters],
    },
    capture: {
        label: 'Capture state',
        create: () => ({ capture: { name: '', reader: '' } }),
        action: 'capture',
        fields: [field('name', 'Snapshot name'), field('reader', 'Registered reader')],
    },
    advance: {
        label: 'Advance simulated time',
        create: () => ({ advance: { seconds: 0 } }),
        action: 'advance',
        fields: [
            field('seconds', 'Seconds to advance', 'number', { min: 0 }),
            field('snapshot', 'Clock snapshot name (optional)', 'text', optional),
        ],
    },
    start_job: {
        label: 'Start a job',
        create: () => ({ start_job: { name: '', job: '', params: {} } }),
        action: 'start_job',
        fields: [field('name', 'Job name in this scenario'), field('job', 'Registered job'), parameters],
    },
    wait_job: {
        label: 'Wait for a job',
        create: () => ({ wait_job: { name: '', timeout: 10 } }),
        action: 'wait_job',
        fields: [
            field('name', 'Job to wait for', 'text', { suggestions: 'started-jobs' }),
            field('timeout', 'Timeout (real seconds)', 'number'),
            field('poll_interval', 'Polling interval (seconds)', 'number', {
                ...optional,
                placeholder: '0.1',
            }),
        ],
    },
    wait_condition: {
        label: 'Wait for a condition',
        create: () => ({ wait_condition: { reader: '', expected: '', timeout: 10 } }),
        action: 'wait_condition',
        fields: [
            field('reader', 'Registered reader'),
            field('expected', 'Expected data (JSON)', 'json'),
            field('timeout', 'Timeout (real seconds)', 'number'),
            field('poll_interval', 'Polling interval (seconds)', 'number', {
                ...optional,
                placeholder: '0.1',
            }),
        ],
    },
    collect_job: {
        label: 'Capture a job result',
        create: () => ({ collect_job: { name: '', snapshot: '' } }),
        action: 'collect_job',
        fields: [
            field('name', 'Job to collect', 'text', { suggestions: 'waited-jobs' }),
            field('snapshot', 'Result snapshot name'),
        ],
    },
    proceed: {
        label: 'Let the agent and user talk',
        create: () => ({ proceed: { turns: 1 } }),
        action: 'proceed',
        fields: [field('turns', 'Turns (optional)', 'integer', { ...optional, min: 1 })],
    },
    judge: {
        label: 'Judge a checkpoint',
        create: () => ({ judge: { criteria: [] } }),
        action: 'judge',
        fields: [
            field('criteria', 'Criteria (one per line)', 'lines'),
            field('additional_context', 'Judge context (optional)', 'textarea', optional),
        ],
    },
    check: {
        label: 'Check a checkpoint',
        create: (type) => ({ check: makeCheck(type) }),
        action: 'check',
    },
    final_judge: {
        label: 'Finish with the judge',
        create: () => ({ judge: true }),
        fields: [],
    },
    custom: { label: 'Other declaration', create: () => ({}) },
};

export function stepKind(step) {
    if (!isTable(step)) return 'custom';
    if (typeof step.user === 'string') return 'message';
    if (step.user === true) return 'simulate';
    if (step.agent === true) return 'agent';
    if (typeof step.agent === 'string') return 'inject_reply';
    if (isTable(step.message)) return 'append_message';
    if (isTable(step.send) && step.send.kind === 'event') return 'send_event';
    if (step.judge === true) return 'final_judge';
    if (step.proceed === true) return 'proceed';
    return (
        Object.entries(stepKinds).find(([kind, { action }]) => action === kind && isTable(step[action]))?.[0] ??
        'custom'
    );
}

export function makeStep(kind, checkType = 'snapshot_equals') {
    return stepKinds[kind].create(checkType);
}
