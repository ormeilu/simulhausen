import { useAppearance } from '@fluxui-dev/react';
import { ComputerDesktopIcon, MoonIcon, SunIcon } from '@fluxui-dev/react/icons';

const modes = [
    { name: 'Light', value: 'light', Icon: SunIcon },
    { name: 'System', value: 'system', Icon: ComputerDesktopIcon },
    { name: 'Dark', value: 'dark', Icon: MoonIcon },
] as const;

export default function ThemePicker() {
    const { appearance, setAppearance } = useAppearance();
    return (
        <div role="group" aria-label="Theme" className="inline-flex gap-1 rounded-lg bg-zinc-100 p-1 dark:bg-zinc-800">
            {modes.map(({ name, value, Icon }) => (
                <button
                    type="button"
                    key={value}
                    aria-label={name + ' theme'}
                    title={name}
                    aria-pressed={appearance === value}
                    onClick={() => setAppearance(value)}
                    className="rounded px-2 py-1.5 text-zinc-500 aria-pressed:bg-white aria-pressed:text-zinc-900 aria-pressed:shadow-sm dark:aria-pressed:bg-zinc-600 dark:aria-pressed:text-white"
                >
                    <Icon className="size-4" aria-hidden="true" />
                </button>
            ))}
        </div>
    );
}
