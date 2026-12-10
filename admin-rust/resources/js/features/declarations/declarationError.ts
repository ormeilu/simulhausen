import { getLocale, t } from '@/i18n';

export function declarationError(problem: unknown, fallback: string) {
    if (!(problem instanceof Error)) return t(fallback);
    const { message } = problem;
    if (getLocale() === 'en') return message;
    const duplicate = /^The scenario ID “(.*)” appears more than once\.$/.exec(message);
    if (duplicate) return t('The scenario ID “{id}” appears more than once.', { id: duplicate[1] });
    const missing = /^The file does not contain the scenario ID “(.*)”\.$/.exec(message);
    if (missing) return t('The file does not contain the scenario ID “{id}”.', { id: missing[1] });
    const translated = t(message);
    return translated === message
        ? t('{message} Parser details: {details}', { message: t(fallback), details: message })
        : translated;
}
