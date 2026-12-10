import { Input } from '@fluxui-dev/react';
import { EyeIcon, EyeSlashIcon } from '@fluxui-dev/react/icons';
import { useState, type ComponentProps } from 'react';
import { t } from '@/i18n';

export default function PasswordInput(props: Omit<ComponentProps<typeof Input>, 'type' | 'viewable'>) {
    const [visible, setVisible] = useState(false);
    const Icon = visible ? EyeSlashIcon : EyeIcon;
    return (
        <Input
            {...props}
            type={visible ? 'text' : 'password'}
            iconTrailing={
                <button
                    className="rounded px-2 py-1 focus-visible:outline"
                    type="button"
                    aria-label={t('Show password')}
                    aria-pressed={visible}
                    onClick={() => setVisible(!visible)}
                >
                    <Icon className="size-4" aria-hidden="true" />
                </button>
            }
        />
    );
}
