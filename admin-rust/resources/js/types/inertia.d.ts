import '@inertiajs/core';

export interface User {
    id: number;
    name: string;
    email: string;
    is_site_admin?: boolean;
    site_admin?: boolean;
}
export interface Membership {
    id: string;
    name: string;
    slug: string;
    role: 'reader' | 'author' | 'admin';
}

declare module '@inertiajs/core' {
    export interface InertiaConfig {
        sharedPageProps: {
            name: string;
            auth: { user: User | null };
            status: string | null;
            project?: Membership;
            projects?: Membership[];
            flash?: { status?: string | null; runnerToken?: string | null };
        };
    }
}
