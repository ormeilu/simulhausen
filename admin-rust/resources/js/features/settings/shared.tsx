import { t } from '@/i18n';
import { Button, Callout, Heading, Input } from '@fluxui-dev/react';
import { useRef, useState, type ReactNode } from 'react';

export function SettingsSection({
    title,
    action,
    children,
}: {
    title: string;
    action?: ReactNode;
    children: ReactNode;
}) {
    return (
        <section className="space-y-4 rounded-lg border border-zinc-200 bg-white p-4 sm:p-5 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <Heading level={2} size="lg">
                    {title}
                </Heading>
                {action}
            </div>
            {children}
        </section>
    );
}

export function SecretBox({
    label,
    value,
    detail,
    onClose,
}: {
    label: string;
    value: string;
    detail: string;
    onClose: () => void;
}) {
    const [copyStatus, setCopyStatus] = useState('');
    const input = useRef<HTMLInputElement>(null);
    async function copy() {
        try {
            await navigator.clipboard.writeText(value);
            setCopyStatus(t('Copied.'));
        } catch {
            input.current?.focus();
            input.current?.select();
            setCopyStatus(t('Selected. Use your browser to copy it.'));
        }
    }
    return (
        <Callout heading={label} text={detail} role="status">
            <div className="mt-3 flex flex-wrap items-end gap-2">
                <Input
                    ref={input}
                    aria-label={label}
                    value={value}
                    readOnly
                    onFocus={(event) => event.target.select()}
                    className="min-w-0 flex-1 font-mono"
                />
                <Button type="button" onClick={copy}>
                    {t('Copy')}
                </Button>
                <Button type="button" variant="ghost" onClick={onClose}>
                    {t('Dismiss')}
                </Button>
            </div>
            {copyStatus && (
                <p className="mt-2 text-sm" role="status">
                    {copyStatus}
                </p>
            )}
        </Callout>
    );
}

export function ConfirmAction({
    label,
    message,
    onConfirm,
    disabled,
}: {
    label: string;
    message: string;
    onConfirm: () => void;
    disabled?: boolean;
}) {
    const [confirming, setConfirming] = useState(false);
    return confirming ? (
        <div className="space-y-2">
            <p className="text-sm">{message}</p>
            <div className="flex flex-wrap gap-2">
                <Button
                    type="button"
                    size="sm"
                    variant="danger"
                    disabled={disabled}
                    onClick={() => {
                        onConfirm();
                        setConfirming(false);
                    }}
                >
                    {label}
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                    {t('Cancel')}
                </Button>
            </div>
        </div>
    ) : (
        <Button type="button" size="sm" variant="ghost" disabled={disabled} onClick={() => setConfirming(true)}>
            {label}
        </Button>
    );
}

export const editorClass =
    'space-y-4 rounded-md border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-700 dark:bg-zinc-800/60';
