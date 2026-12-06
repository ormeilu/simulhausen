export function tokenizeJson(source: string): { text: string; kind?: 'key' | 'string' | 'number' | 'literal' }[] | null;
