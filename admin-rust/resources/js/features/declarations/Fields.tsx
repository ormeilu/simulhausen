import { serverMessage, t } from '@/i18n';
import SharedFieldHelp from '@/components/FieldHelp';
import { useId, type ReactNode } from 'react';
import { fieldHelp } from './fieldHelp.js';

export function FieldHelp({ label, help }: { label: string; help: string }) {
    const copy = fieldHelp[help];
    return copy ? <SharedFieldHelp label={label} text={t(copy[0])} example={t(copy[1])} /> : null;
}

export function Field({
    label,
    help,
    checkbox,
    suffix,
    children,
}: {
    label: string;
    help: string;
    checkbox?: boolean;
    suffix?: ReactNode;
    children: (id: string) => ReactNode;
}) {
    const id = useId();
    return (
        <div className={checkbox ? 'flex min-w-0 items-center gap-2' : 'min-w-0 space-y-1'}>
            {checkbox && children(id)}
            <div className="flex items-center gap-1">
                <label htmlFor={id} className="text-sm font-medium">
                    {label}
                    {suffix}
                </label>
                <FieldHelp label={label} help={help} />
            </div>
            {!checkbox && children(id)}
        </div>
    );
}

export function FormErrors({ errors, except }: { errors: object; except?: string }) {
    const messages = Object.entries(errors).filter(([key, message]) => key !== except && message);
    if (!messages.length) return null;
    return (
        <div
            role="alert"
            className="space-y-1 rounded-lg border border-red-500/25 bg-red-500/5 p-3 text-sm text-red-700 dark:text-red-300"
        >
            {messages.map(([key, message]) => (
                <p key={key}>{serverMessage(String(message))}</p>
            ))}
        </div>
    );
}
