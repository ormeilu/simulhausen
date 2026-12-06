import { router } from '@inertiajs/react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { liveStatus, type EventRow } from './contracts';
import { eventTree } from './trace-data';

interface EventPage {
    events: EventRow[];
    next: number | null;
    has_more: boolean;
}

export function useRunEvents(path: string, status: string, initial: EventRow[], jobId?: string) {
    const [downloaded, setDownloaded] = useState<Map<number, EventRow>>(() => new Map());
    const [readError, setReadError] = useState(false);
    const [reloadError, setReloadError] = useState(false);
    const live = liveStatus(status);
    const cursor = useRef(0);

    useEffect(() => {
        let active = true;
        let reloadPending = false;
        let reader: AbortController | null = null;
        let cancelReload: (() => void) | undefined;

        async function readEvents() {
            if (reader) return;
            const controller = new AbortController();
            reader = controller;
            try {
                for (;;) {
                    const response = await fetch(path + '/events?after=' + cursor.current, {
                        headers: { Accept: 'application/json' },
                        cache: 'no-store',
                        signal: controller.signal,
                    });
                    if (!response.ok) throw new Error('Could not read the event stream');
                    const page: EventPage = await response.json();
                    if (controller.signal.aborted) return;
                    if (page.events.length) {
                        setDownloaded((previous) => {
                            const next = new Map(previous);
                            for (const row of page.events) next.set(row.id, row);
                            return next;
                        });
                    }
                    const more = page.has_more && page.next != null && page.next > cursor.current;
                    cursor.current = page.next ?? cursor.current;
                    if (!more) break;
                }
                setReadError(false);
            } catch {
                if (!controller.signal.aborted) setReadError(true);
            } finally {
                reader = null;
            }
        }

        function refresh() {
            if (document.hidden) return;
            void readEvents();
            if (reloadPending) return;
            reloadPending = true;
            router.reload({
                only: ['run', 'jobs', 'events', 'artifacts', 'reviews'],
                onCancelToken: ({ cancel }) => {
                    cancelReload = cancel;
                },
                onSuccess: () => {
                    if (active) setReloadError(false);
                },
                onNetworkError: () => {
                    if (active) setReloadError(true);
                },
                onFinish: () => {
                    reloadPending = false;
                    cancelReload = undefined;
                },
            });
        }

        // A terminal update can arrive while a live page is being read.
        // Drain from the last cursor again as soon as the status changes.
        void readEvents();
        const interval = live ? window.setInterval(refresh, 2000) : undefined;
        return () => {
            active = false;
            reader?.abort();
            cancelReload?.();
            window.clearInterval(interval);
        };
    }, [path, live]);

    const tree = useMemo(() => {
        const merged = new Map(downloaded);
        for (const row of initial) merged.set(row.id, row);
        return eventTree([...merged.values()].filter((row) => row.job_id === jobId).sort((a, b) => a.id - b.id));
    }, [downloaded, initial, jobId]);

    return { tree, disconnected: readError || (live && reloadError) };
}
