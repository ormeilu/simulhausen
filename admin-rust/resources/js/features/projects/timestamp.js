// SQL timestamps without an offset come from the admin's UTC database connection.
export function timestamp(value, locale = 'en', dateOnly = false) {
    if (!value) return '—';
    const input = String(value).trim().replace(' ', 'T');
    const explicitOffset = /(?:Z|[+-]\d\d(?::?\d\d)?)$/i;
    const iso = input.includes('T') && !explicitOffset.test(input) ? input + 'Z' : input;
    const date = new Date(iso.replace(/(T.*[+-]\d{2})$/, '$1:00'));
    if (Number.isNaN(date.getTime())) return String(value);
    if (locale === 'en') {
        return dateOnly ? date.toISOString().slice(0, 10) : date.toISOString().slice(0, 19).replace('T', ' ') + ' UTC';
    }
    const day = date.toLocaleDateString(locale, { timeZone: 'UTC' });
    return dateOnly ? day : day + ', ' + date.toLocaleTimeString(locale, { timeZone: 'UTC' }) + ' UTC';
}
