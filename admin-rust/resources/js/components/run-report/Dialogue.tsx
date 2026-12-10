import { getLocale, t } from '@/i18n';
import { useEffect, useMemo, useRef } from 'react';
import type { TranscriptData } from './contracts';
import { Disclosure, focusEvidence, JsonCode, linkClass, mutedClass } from './report-ui';

export async function decodeTranscript(response: Response): Promise<TranscriptData> {
    const body = await response.json();
    if (!Array.isArray(body?.messages)) throw new Error('Invalid transcript');
    return body;
}

const roleLabels = new Map([
    ['assistant', 'Agent'],
    ['user', 'User'],
    ['system', 'System message'],
    ['tool', 'Tool'],
]);

function roleLabel(role: string) {
    const label = roleLabels.get(role);
    return getLocale() === 'ru' && label ? t(label) : role;
}

export function Dialogue({
    url,
    oversized,
    state,
    data,
    evaluated,
    open,
    onOpenChange,
    replyFocus,
}: {
    url: string;
    oversized: boolean;
    state: string;
    data: TranscriptData | null;
    evaluated: number[];
    open: boolean;
    onOpenChange: (value: boolean) => void;
    replyFocus?: { index: number };
}) {
    const list = useRef<HTMLOListElement>(null);
    const indexSet = useMemo(() => new Set(evaluated), [evaluated]);
    const tools = useMemo(
        () => new Map((data?.agent_turns ?? []).map((turn) => [turn.message_index, turn.tools])),
        [data],
    );
    const first = evaluated[0];

    useEffect(() => {
        if (!open || first == null) return;
        const frame = list.current;
        const target = document.getElementById('dialogue-message-' + first);
        if (frame && target) frame.scrollTop += target.getBoundingClientRect().top - frame.getBoundingClientRect().top;
    }, [open, data, first]);

    useEffect(() => {
        if (open && replyFocus) focusEvidence(document.getElementById('dialogue-message-' + replyFocus.index));
    }, [open, replyFocus, data]);

    return (
        <Disclosure label={t('Recorded dialogue')} topic="report.dialogue" open={open} onOpenChange={onOpenChange}>
            {oversized ? (
                <p className={mutedClass}>
                    {t('The transcript exceeds the browser preview limit.')}{' '}
                    <a href={url} className={linkClass}>
                        {t('Download transcript')}
                    </a>
                </p>
            ) : state === 'error' ? (
                <p className={mutedClass} role="status">
                    {t('Could not read the recorded dialogue.')}{' '}
                    <a href={url} className={linkClass}>
                        {t('Download transcript')}
                    </a>
                </p>
            ) : state === 'loading' ? (
                <p className={mutedClass} role="status">
                    {t('Reading transcript…')}
                </p>
            ) : (
                data && (
                    <ol ref={list} className="max-h-[34rem] space-y-3 overflow-y-auto p-0.5">
                        {data.messages.map((message, index) => (
                            <li
                                id={'dialogue-message-' + index}
                                key={index}
                                tabIndex={-1}
                                className={`space-y-2 rounded-md border p-3 ${
                                    indexSet.has(index)
                                        ? 'border-blue-300 bg-blue-50 dark:border-blue-600 dark:bg-blue-950/30'
                                        : 'border-zinc-200 dark:border-zinc-700'
                                }`}
                            >
                                <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm">
                                    <strong>{message.sender || roleLabel(message.role)}</strong>
                                    {message.recipient && <span>→ {message.recipient}</span>}
                                    {message.channel && <span className={mutedClass}>· {message.channel}</span>}
                                    {indexSet.has(index) && (
                                        <small className="text-blue-800 dark:text-blue-200">
                                            {t('Evaluated reply')}
                                        </small>
                                    )}
                                </div>
                                <p className="wrap-anywhere whitespace-pre-wrap">{message.content}</p>
                                {tools.get(index)?.map((tool, i) => (
                                    <Disclosure
                                        key={i}
                                        label={tool.tool_name || t('Tool call {number}', { number: i + 1 })}
                                        detail={
                                            tool.is_paused ? t('Paused') : tool.tool_call_error ? t('Error') : undefined
                                        }
                                    >
                                        <JsonCode value={tool} />
                                    </Disclosure>
                                ))}
                            </li>
                        ))}
                    </ol>
                )
            )}
        </Disclosure>
    );
}
