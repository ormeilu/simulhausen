# Localization

English (`en`) is the default. Russian (`ru`) is available in the admin and in reports generated with the Python SDK. The browser setting and the report setting are independent.

## Using the two languages

Select **English** or **Русский** on the sign-in page or in the navigation. The choice applies to subsequent visits from that browser. A new browser starts in English regardless of its system language.

For standalone reporting, run your scenario tests with `pytest --sim-locale=ru --sim-report-md=report.md --sim-report=report.json`. The Markdown is in Russian. The JSON schema, stored evidence and verdict values are identical across locales. Use `--sim-report-comment=comment.md` for a compact CI summary or `simulhausen report diff --locale ru` with the two report paths for a comparison.

When using `--sim-artifacts`, the selected report locale also applies to the per-attempt `transcript.md`, including filtered exports. For a direct local run, use `simulhausen harbor run --scenario examples/refund-once.toml --locale ru --out reports/refund` with `examples` on your `PYTHONPATH`. The `play` and `judge` commands accept the same flag. Python callers can pass `locale="ru"` to `reporting.to_markdown`, `reporting.to_comment` and `transcript_markdown`.

The language selector refreshes the current page. The standard admin deployment renders pages in the browser. The optional SSR process renders the initial HTML in English.

The installation browser check covers sign-in, persistence, authenticated navigation and switching back on mobile. Run `node tests/browser/installation.mjs language` in `admin-rust/` using the [browser acceptance environment](../design/acceptance.md).

## Adding product copy

- Admin messages live in `admin-rust/resources/js/i18n/`. Use the English message as the key and add its Russian translation in the appropriate catalog. Translate labels, help, accessible names, form errors and empty states. Use `serverMessage` for known application feedback at the presentation boundary.
- Add human-readable Python report text to `src/simulhausen/_report_locale.py`. Use a locale argument scoped to the report. Keep process defaults and machine protocols independent of the selected language.
- Translate whole sentences. Keep named interpolation parameters in both versions, format dates and numbers for the selected locale, and handle grammatical number when displaying counts.
- Render project names, dialogue, evidence, prompts, raw logs, check names and reviewer text exactly as supplied. Localize the label next to a value. A user’s text can coincide with an English message key.
- Run the frontend catalog tests (`npm test` in `admin-rust/`) and the Python suite (`just ci`). For a new reporting surface, exercise both locales using the same evidence and verify that the JSON and verdicts are unchanged.
