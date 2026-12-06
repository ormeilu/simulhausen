export type Role = 'reader' | 'author' | 'admin';

export interface Project {
    id: string;
    slug: string;
    name: string;
    role: Role;
}

export interface ScenarioSummary {
    id: string;
    scenario_id: string;
    name: string;
    source: string;
    latest_revision_id: string | null;
}

export interface Environment {
    id: string;
    slug: string;
    name: string;
    registered_targets?: string[];
    registered_suites?: string[];
}

export interface RunSummary {
    id: string;
    name: string | null;
    status: string;
    environment: string | null;
    operation: string | null;
    created_at: string;
    triage: string | null;
}

export interface SuiteMember {
    scenario: string;
    revision?: string | null;
}

export interface Suite {
    id: string;
    name: string;
    members: SuiteMember[];
    policy: unknown;
    latest_release_id: string | null;
    releases: { id: string; version: number }[];
}

export function projectPath(project: Project) {
    return '/projects/' + encodeURIComponent(project.slug);
}

export function canWrite(project: Project) {
    return project.role === 'author' || project.role === 'admin';
}

export function scenarioSourceLabel(source: string) {
    if (source === 'admin') return 'Workspace';
    if (source === 'git') return 'Git';
    return source;
}
