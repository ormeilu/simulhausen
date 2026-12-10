import { LanguageIcon } from '@fluxui-dev/react/icons';
import { getLocale, t } from '@/i18n';

export default function LanguagePicker() {
    return (
        <label className="sim-language relative inline-flex max-w-full items-center gap-1 rounded px-1 text-sm focus-within:ring-2 focus-within:ring-blue-500">
            <LanguageIcon aria-hidden="true" className="pointer-events-none size-4 shrink-0" />
            <select
                aria-label={t('Interface language')}
                title={t('Interface language')}
                className="min-w-0 cursor-pointer bg-transparent py-1 text-inherit"
                defaultValue={getLocale()}
                onChange={(event) => {
                    const value = event.currentTarget.value;
                    if (value !== 'en' && value !== 'ru') return;
                    document.cookie = 'simulhausen_locale=' + value + '; Path=/; Max-Age=31536000; SameSite=Lax';
                    window.location.reload();
                }}
            >
                <option value="en" lang="en">
                    English
                </option>
                <option value="ru" lang="ru">
                    Русский
                </option>
            </select>
        </label>
    );
}
