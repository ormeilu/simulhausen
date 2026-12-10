import gate from './gate.ts';
import common from './common.ts';
import projects from './projects.ts';
import reports from './reports.ts';
import server from './server.ts';

export type Locale = 'en' | 'ru';
const russian: Record<string, string> = { ...common, ...projects, ...reports };

export function getLocale(): Locale {
    return typeof document !== 'undefined' && document.documentElement.lang === 'ru' ? 'ru' : 'en';
}

type Values = Readonly<Record<string, string | number>>;

function interpolate(template: string, values: Values): string {
    return template.replace(/\{(\w+)\}/g, (original, key: string) =>
        Object.hasOwn(values, key) ? String(values[key]) : original,
    );
}

export function t(source: string, values: Values = {}): string {
    const template = getLocale() === 'ru' && Object.hasOwn(russian, source) ? russian[source] : source;
    return interpolate(template, values);
}

// Only call for messages supplied by the application, never for a scenario's recorded evidence.
export function serverMessage(source: string): string {
    if (getLocale() === 'en') return source;
    if (Object.hasOwn(server, source)) return server[source as keyof typeof server];
    const maxLength = /^Enter a value of at most (\d+) characters\.$/.exec(source);
    if (maxLength) return t('Enter a value of at most {max} characters.', { max: maxLength[1] });
    return gateReason(source);
}

// Gate reports may also contain arbitrary reasons supplied by an SDK user.
export function gateReason(source: string): string {
    if (getLocale() === 'en') return source;
    if (Object.hasOwn(gate, source)) return gate[source as keyof typeof gate];
    // History summaries omit the period from the gate's canonical reason.
    const punctuated = source + '.';
    if (Object.hasOwn(gate, punctuated)) return gate[punctuated as keyof typeof gate].replace(/\.$/, '');
    const failure = /^Critical product failure: (.+)$/s.exec(source);
    if (failure) return t('Critical product failure: {scenario}', { scenario: failure[1] });

    const unverified = /^Critical scenario unverified: (.+)$/s.exec(source);
    if (unverified) return t('Critical scenario unverified: {scenario}', { scenario: unverified[1] });

    const pytest = /^Critical scenario (.+): (product failure|unverified)$/s.exec(source);
    if (pytest) {
        return pytest[2] === 'product failure'
            ? t('Critical scenario {scenario}: product failure', { scenario: pytest[1] })
            : t('Critical scenario {scenario}: unverified', { scenario: pytest[1] });
    }

    return source;
}
