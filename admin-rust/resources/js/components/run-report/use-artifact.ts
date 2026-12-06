import { useEffect, useState } from 'react';

type ArtifactState<T> = { state: 'empty' | 'loading' | 'error'; data: null } | { state: 'ready'; data: T };

export function useArtifact<T>(url: string | undefined, decode: (response: Response) => Promise<T>): ArtifactState<T> {
    const [result, setResult] = useState<{ url: string; decoded: ArtifactState<T> }>();
    useEffect(() => {
        if (!url) return;
        const controller = new AbortController();
        const read = async () => {
            try {
                const response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
                if (!response.ok) throw new Error('Artifact unavailable');
                const data = await decode(response);
                if (!controller.signal.aborted) setResult({ url, decoded: { state: 'ready', data } });
            } catch {
                if (!controller.signal.aborted) setResult({ url, decoded: { state: 'error', data: null } });
            }
        };
        void read();
        return () => controller.abort();
    }, [url, decode]);
    if (!url) return { state: 'empty', data: null };
    return result?.url === url ? result.decoded : { state: 'loading', data: null };
}
