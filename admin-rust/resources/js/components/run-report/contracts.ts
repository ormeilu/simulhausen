export interface Project {
    id: string;
    slug: string;
    name: string;
    role: string;
}

export interface Run {
    id: string;
    name?: string | null;
    status: string;
    created_at?: string | null;
    last_contact_at?: string | null;
    selected_job_id?: string | null;
    source_attempt_run_id?: string | null;
    previous_passing_id?: string | null;
    can_repeat_suite?: boolean;
    gate?: {
        status: string;
        verified: number;
        total: number;
        ordinary_passed: number;
        ordinary_verified: number;
        reasons?: string[];
        min_verification?: number;
        fail_below?: number;
        warn_below?: number;
        cases?: { case_id: string; scenario_id: string; critical: boolean; status: string }[];
    } | null;
}

export interface CheckDefinition {
    type?: string;
    snapshot?: string;
    name?: string;
    expected?: unknown;
    text?: string;
    case_sensitive?: boolean;
}

export interface RecordedCheck {
    label: string;
    type: string;
    number: number;
    step?: number | null;
    name?: string;
    snapshot?: string;
    passed?: boolean | null;
    reasoning?: string;
}

export interface Criterion {
    key: string;
    kind: 'check' | 'judge';
    label: string;
    mark: 'pass' | 'fail' | 'unverified';
    name?: string;
    type?: string;
    number?: number;
    step?: number | null;
    definition?: CheckDefinition;
    snapshot?: string;
    reasoning?: string;
}

export interface Snapshot {
    name: string;
    reader?: string;
    step: number;
    value: unknown;
}

export type ComparisonStatus = 'same' | 'changed' | 'unknown';

export interface SourceComparison {
    source_run_id: string | null;
    source_job_id: string;
    world_inputs: ComparisonStatus;
    scenario_revision: ComparisonStatus;
    target: ComparisonStatus;
    judge: ComparisonStatus;
    settings: ComparisonStatus;
}

export interface Job {
    case_id?: string;
    id: string;
    status: string;
    scenario_id: string;
    attempt?: number;
    attempt_count?: number;
    operation?: string;
    reason?: string | null;
    source?: string | null;
    revision?: string | null;
    source_job_id?: string | null;
    source_comparison?: SourceComparison;
    application_version?: string | null;
    last_contact_at?: string | null;
    manifest?: { environment?: string; suite?: string | null } | null;
    finish_metadata?: {
        initial_world?: { sha256?: string };
        checks?: CheckDefinition[];
        repeat_verified?: boolean;
    } | null;
    available_actions?: string[];
    regrade_revisions?: { id: string; name: string; number: number }[];
    result?: {
        checks?: RecordedCheck[];
        verdicts?: { criterion: string; status: string; reasoning?: string }[];
        snapshots?: Snapshot[];
    } | null;
}

export interface Artifact {
    id: string;
    job_id: string;
    name: string;
    size: string | number;
}

export interface Review {
    id: string | number;
    job_id: string;
    criterion: string;
    verdict: string;
    reason: string;
    expected_answer?: string | null;
    reviewer?: string | null;
    created_at?: string | null;
}

export interface Environment {
    slug: string;
    registered_judges?: string[];
}

export interface TraceEvent {
    stream_id: string;
    span_id: string;
    parent_id?: string | null;
    phase: string;
    kind: string;
    name: string;
    timestamp?: string;
    elapsed_s?: number;
    outcome?: string;
    verdict?: string;
    boundary?: string;
    check?: number;
    step?: number | null;
    turn?: number;
    request_attempt?: number;
    trial?: number;
}

export interface EventRow {
    id: number;
    job_id: string;
    stream_id?: string | null;
    event: TraceEvent;
}

export interface TranscriptData {
    messages: { role: string; content?: string; sender?: string; recipient?: string; channel?: string }[];
    injected?: number[];
    checkpoints?: { kind: string; step: number; message_count: number }[];
    agent_turns?: {
        message_index: number;
        tools?: { tool_name?: string; is_paused?: boolean; tool_call_error?: unknown }[];
    }[];
}

export const liveStatus = (status: string) => ['queued', 'claimed', 'running', 'pending'].includes(status);
export const projectPath = (slug: string) => '/projects/' + encodeURIComponent(slug);
