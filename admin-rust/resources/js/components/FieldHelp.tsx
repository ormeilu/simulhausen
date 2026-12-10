import { t } from '@/i18n';
import { useId, useState } from 'react';
import { Tooltip } from '@fluxui-dev/react';

export default function FieldHelp({ label, text, example }: { label: string; text: string; example?: string }) {
    const id = useId();
    const [open, setOpen] = useState(false);
    return (
        <Tooltip
            open={open}
            onOpenChange={setOpen}
            toggleable
            content={
                <span id={id} className="block max-w-72">
                    {text}
                    {example && <span className="mt-1 block">{t('Example: {example}', { example })}</span>}
                </span>
            }
        >
            <button
                type="button"
                aria-label={t('Help for {label}', { label })}
                aria-describedby={open ? id : undefined}
                onPointerEnter={(e) => {
                    if (e.pointerType === 'mouse') setOpen(true);
                }}
                onPointerLeave={(e) => {
                    if (e.pointerType === 'mouse') setOpen(false);
                }}
                onFocus={(e) => {
                    if (e.currentTarget.matches(':focus-visible')) setOpen(true);
                }}
                onBlur={() => setOpen(false)}
                onKeyDown={(e) => {
                    if (e.key === 'Escape') setOpen(false);
                }}
                className="ms-1 inline-flex size-5 items-center justify-center rounded-full text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100"
            >
                ⓘ
            </button>
        </Tooltip>
    );
}
