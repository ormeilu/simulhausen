const highlightLimit = 48 * 1024;
const tokenLimit = 3500;
/* eslint-disable no-control-regex -- JSON strings cannot contain unescaped control characters. */
const jsonToken =
    /"(?:[^"\\\u0000-\u001f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|\b(?:true|false|null)\b/g;
/* eslint-enable no-control-regex */

export function tokenizeJson(source) {
    if (source.length > highlightLimit) return null;
    const tokens = [];
    let cursor = 0;
    for (const match of source.matchAll(jsonToken)) {
        if (tokens.length >= tokenLimit) return null;
        const [text] = match;
        if (match.index > cursor) tokens.push({ text: source.slice(cursor, match.index) });
        cursor = match.index + text.length;
        const kind =
            text[0] === '"'
                ? /^\s*:/.test(source.slice(cursor))
                    ? 'key'
                    : 'string'
                : /[\d-]/.test(text[0])
                  ? 'number'
                  : 'literal';
        tokens.push({ text, kind });
    }
    if (cursor < source.length) tokens.push({ text: source.slice(cursor) });
    return tokens;
}
