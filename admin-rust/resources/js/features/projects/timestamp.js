// SQL timestamps without an offset come from the admin's UTC database connection.
export function timestamp(value) {
    if (!value) return '—';
    const input = String(value).trim().replace(' ', 'T');
    const explicitOffset = /(?:Z|[+-]\d\d(?::?\d\d)?)$/i;
    const iso = input.includes('T') && !explicitOffset.test(input) ? input + 'Z' : input;
    const date = new Date(iso.replace(/(T.*[+-]\d{2})$/, '$1:00'));
    return Number.isNaN(date.getTime()) ? String(value) : date.toISOString().slice(0, 19).replace('T', ' ') + ' UTC';
}
