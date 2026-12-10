import {
    checkFields,
    checkKinds,
    generatorFields,
    isTable,
    makeCheck,
    makeStep,
    participantKinds,
    stepKind,
    stepKinds,
    type Entry,
    type FieldSpec,
    type Kind,
    type Table,
} from './scenarioDocument.js';

type GroupId = 'generators' | 'participants' | 'script' | 'checks';
type GroupValues = Table | unknown[];
interface NamedGroup {
    id: 'generators' | 'participants';
    title: string;
    addLabel: string;
    nameLabel: string;
    choiceLabel?: string;
    choices?: Record<string, Kind>;
    create: (type: string, checkpoint: string) => Table;
}
interface ListGroup {
    id: 'script' | 'checks';
    title: string;
    addLabel: string;
    choiceLabel: string;
    choices: Record<string, Kind>;
    create: (type: string, checkpoint: string) => Table;
}
export type Group = NamedGroup | ListGroup;

export const groups: Group[] = [
    {
        id: 'generators',
        title: 'Initial data generators',
        addLabel: 'Add generator',
        nameLabel: 'Generator output name',
        create: () => ({ name: '', params: {} }),
    },
    {
        id: 'participants',
        title: 'Participants',
        addLabel: 'Add participant',
        nameLabel: 'Participant name',
        choiceLabel: 'Participant type',
        choices: participantKinds,
        create: (type) => participantKinds[type].create(),
    },
    {
        id: 'script',
        title: 'Conversation steps',
        addLabel: 'Add step',
        choiceLabel: 'New step type',
        choices: stepKinds,
        create: makeStep,
    },
    {
        id: 'checks',
        title: 'Deterministic checks',
        addLabel: 'Add check',
        choiceLabel: 'New check type',
        choices: checkKinds,
        create: makeCheck,
    },
];

export function readGroup(scenario: Entry, id: GroupId) {
    return id === 'generators' ? (isTable(scenario.world) ? scenario.world.generate : undefined) : scenario[id];
}

export function replaceGroup(scenario: Entry, id: GroupId, entries: GroupValues): Entry {
    if (id === 'generators') {
        const world = isTable(scenario.world) ? scenario.world : {};
        return { ...scenario, world: { ...world, generate: entries } };
    }
    return { ...scenario, [id]: entries };
}

function getKind(kinds: Record<string, Kind>, key: unknown) {
    return typeof key === 'string' && Object.hasOwn(kinds, key) ? kinds[key] : undefined;
}

export interface Row {
    title: string;
    detail?: string;
    fields?: FieldSpec[] | null;
    model: Table;
    action?: string;
}

export function describeRow(id: GroupId, key: string, value: unknown): Row {
    const table = isTable(value) ? value : null;
    const model = table ?? {};
    if (id === 'generators') return { title: key, fields: table && generatorFields, model };
    if (id === 'participants') {
        const kind = getKind(participantKinds, model.type);
        return { title: key, fields: kind?.fields, detail: kind?.label, model };
    }
    if (id === 'checks') {
        const kind = getKind(checkKinds, model.type);
        return { title: kind?.label ?? 'Other check', fields: checkFields(model.type), model };
    }

    const type = stepKind(value);
    const kind = stepKinds[type];
    const nested = kind.action ? model[kind.action] : model;
    const actionModel = isTable(nested) ? nested : {};
    const fields = type === 'check' ? checkFields(actionModel.type) : nested === true ? [] : kind.fields;
    return {
        title: kind.label,
        fields,
        model: actionModel,
        action: kind.action,
        detail: type === 'check' ? getKind(checkKinds, actionModel.type)?.label : undefined,
    };
}

export function renameParticipantReferences(scenario: Entry, from: string, to: string): Entry {
    if (!Array.isArray(scenario.script)) return scenario;
    return {
        ...scenario,
        script: scenario.script.map((step) => {
            if (!isTable(step)) return step;
            const updates = Object.fromEntries(
                ['send', 'reply'].flatMap((action) => {
                    const address = step[action];
                    if (!isTable(address) || (address.sender !== from && address.recipient !== from)) return [];
                    return [
                        [
                            action,
                            {
                                ...address,
                                ...(address.sender === from ? { sender: to } : {}),
                                ...(address.recipient === from ? { recipient: to } : {}),
                            },
                        ],
                    ];
                }),
            );
            return Object.keys(updates).length ? { ...step, ...updates } : step;
        }),
    };
}

export function getSuggestions(scenario: Entry) {
    const participants = ['user', 'agent', ...Object.keys(isTable(scenario.participants) ? scenario.participants : {})];
    const steps = Array.isArray(scenario.script) ? scenario.script.filter(isTable) : [];
    function values(action: string, key: string) {
        return steps.flatMap((step) => {
            const value = step[action];
            const name = isTable(value) ? value[key] : undefined;
            return typeof name === 'string' && name ? [name] : [];
        });
    }
    return {
        senders: participants,
        'event-senders': [...participants, 'world'],
        recipients: participants,
        snapshots: [
            ...values('capture', 'name'),
            ...values('advance', 'snapshot'),
            ...values('collect_job', 'snapshot'),
        ],
        'started-jobs': values('start_job', 'name'),
        'waited-jobs': values('wait_job', 'name'),
    };
}
