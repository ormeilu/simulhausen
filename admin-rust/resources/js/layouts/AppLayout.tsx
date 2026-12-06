import { Dropdown, Header, Main, Profile, Sidebar, Spacer } from '@fluxui-dev/react';
import {
    ArrowRightStartOnRectangleIcon,
    Bars2Icon,
    FolderIcon,
    ScaleIcon,
    Cog6ToothIcon,
    ChevronUpDownIcon,
} from '@fluxui-dev/react/icons';
import { usePage } from '@inertiajs/react';
import type { ReactNode } from 'react';
import ThemePicker from '@/components/ThemePicker';

export default function AppLayout({ children }: { children: ReactNode }) {
    const page = usePage();
    const { auth, project, projects, flash, status, errors } = page.props;
    const user = auth.user;
    const root = project && '/projects/' + encodeURIComponent(project.slug);
    const feedback = flash?.status || status;
    const messages = Object.values(errors ?? {}).flatMap((v) => (typeof v === 'string' ? [v] : []));
    return (
        <div className="sim-shell min-h-dvh bg-zinc-50 text-zinc-950 dark:bg-zinc-950 dark:text-zinc-100">
            <a className="sr-only focus:not-sr-only" href="#content">
                Skip to content
            </a>
            <Sidebar
                sticky
                collapsible
                className="border-e border-zinc-200 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-950"
            >
                <Sidebar.Header className="relative">
                    <Sidebar.Brand
                        href="/projects"
                        name="Simulhausen"
                        logo={<span aria-hidden="true">S</span>}
                        logoClassName="rounded bg-indigo-600 text-white font-bold"
                    />
                    <Sidebar.Collapse className="sim-collapse" tooltip="Toggle navigation" />
                </Sidebar.Header>
                <Sidebar.Nav aria-label="Project navigation">
                    <Dropdown align="start">
                        <Dropdown.Trigger>
                            <Sidebar.Item icon={FolderIcon} iconTrailing={ChevronUpDownIcon} tooltip="Choose project">
                                {project?.name ?? 'Choose project'}
                            </Sidebar.Item>
                        </Dropdown.Trigger>
                        <Dropdown.Menu>
                            <Dropdown.Item href="/projects">All projects</Dropdown.Item>
                            {(projects ?? []).map((p) => (
                                <Dropdown.Item key={p.id} href={'/projects/' + encodeURIComponent(p.slug)}>
                                    {p.name}
                                </Dropdown.Item>
                            ))}
                        </Dropdown.Menu>
                    </Dropdown>
                    {root && (
                        <>
                            <Sidebar.Item icon={FolderIcon} href={root} tooltip={'Project · ' + project.name}>
                                Project overview
                            </Sidebar.Item>
                            <Sidebar.Item
                                icon={ScaleIcon}
                                href={root + '/calibration'}
                                tooltip={'Judge reviews · ' + project.name}
                            >
                                Judge reviews
                            </Sidebar.Item>
                            {project.role === 'admin' && (
                                <Sidebar.Item
                                    icon={Cog6ToothIcon}
                                    href={root + '/settings'}
                                    tooltip={'Settings · ' + project.name}
                                >
                                    Settings
                                </Sidebar.Item>
                            )}
                        </>
                    )}
                </Sidebar.Nav>
                <Sidebar.Spacer />
                <div className="sim-theme-picker">
                    <ThemePicker />
                </div>
                {user && (
                    <Dropdown position="top" align="start">
                        <Dropdown.Trigger>
                            <Sidebar.Profile name={user.name} />
                        </Dropdown.Trigger>
                        <UserMenu />
                    </Dropdown>
                )}
            </Sidebar>
            <Header className="lg:hidden">
                <Sidebar.Toggle icon={Bars2Icon} aria-label="Open navigation" />
                <span className="font-semibold">{project?.name ?? 'Simulhausen'}</span>
                <Spacer />
                {user && (
                    <Dropdown>
                        <Dropdown.Trigger>
                            <Profile name={user.name} />
                        </Dropdown.Trigger>
                        <UserMenu />
                    </Dropdown>
                )}
            </Header>
            <Main className="min-w-0">
                <main id="content" className="mx-auto max-w-screen-2xl space-y-4">
                    {feedback && (
                        <div
                            role="status"
                            className="rounded-md border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-600"
                        >
                            {feedback}
                        </div>
                    )}
                    {messages.length > 0 && (
                        <div role="alert" className="rounded-md border border-red-400 px-3 py-2 text-sm">
                            {[...new Set(messages)].join(' ')}
                        </div>
                    )}
                    {children}
                </main>
            </Main>
        </div>
    );
}
function UserMenu() {
    return (
        <Dropdown.Menu>
            <Dropdown.Item href="/logout" method="post" icon={ArrowRightStartOnRectangleIcon}>
                Sign out
            </Dropdown.Item>
        </Dropdown.Menu>
    );
}
