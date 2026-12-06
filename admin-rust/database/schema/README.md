# Admin database installation and upgrade

Run `simulhausen-admin initialize` before serving requests. On an empty PostgreSQL database or a new SQLite file it creates the schema. When `ADMIN_EMAIL` is set, the same transaction also creates the first administrator and project if needed. PostgreSQL uses a transaction-scoped advisory lock, and SQLite acquires its writer lock before inspecting the schema. Multiple replicas can issue the command concurrently. A failed initialization rolls back the business schema, migration versions, and bootstrap records together. SQLite may retain an empty migration ledger after a failed first start.

## Existing installations

Back up the database and artifact storage and stop the PHP writers before starting the Rust deployment. Point the Rust process at the existing database and artifact storage. The installer adopts an existing Simulhausen schema from the PHP migrations, beginning with `2026_12_03_000000_create_admin_schema`. It applies missing schema changes and preserves the existing PHP migration history.

The Rust ledger is `simulhausen_schema_migrations`. Versions 1–4 correspond to the PHP baseline, suite versions and attempt metadata, full review criteria, and account access controls. Version 5 creates the Laravel Rust 0.1.6 storage tables. The business schema keeps PHP table names, PostgreSQL UUID and JSON columns, and SQLite text UUIDs and JSON. For legacy data the installer numbers suite releases by `(created_at, id)` within each suite and populates missing attempt metadata from pinned job payloads. Run manifests and job evidence remain in their original tables and artifact locations.

Laravel Rust uses the `laravel_sessions`, `laravel_cache`, `laravel_cache_locks`, `laravel_jobs`, `laravel_failed_jobs`, `laravel_job_batches`, and `laravel_job_batch_jobs` tables. PHP session and cache tables remain available for backup and inspection. The default Rust session cookie is `simulhausen_rust_session`, so users sign in again after switching to Rust. Use the same `APP_KEY` across replicas. The app uses the `users` table for existing accounts and memberships, including PHP bcrypt hashes.

Use `initialize` for this schema. The framework's built-in `migrate:fresh` command drops all tables, including business data. A rollback to a prior application release should use a verified database and artifact backup as appropriate for that release.

## Connection settings

For PostgreSQL, supply `DATABASE_URL` or the legacy `DB_URL`. The deployment can also use `DB_CONNECTION=pgsql` with `DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`, and `DB_SSLMODE`. Create the PostgreSQL database before running `initialize`. Rust also accepts `DB_CONNECTION=postgres`.

For SQLite, set `DB_CONNECTION=sqlite` and `DB_DATABASE` to the database file, or set `DATABASE_URL=sqlite:///absolute/path/admin.sqlite?mode=rwc`. Keep the database file on a writable local volume.

## Operator commands

| Command | Effect |
| --- | --- |
| `simulhausen-admin initialize` | Applies native migrations and bootstraps the administrator when `ADMIN_EMAIL` is set. |
| `simulhausen-admin app:bootstrap` | Requires `ADMIN_EMAIL`. Reads `ADMIN_PASSWORD` for a new administrator plus `ADMIN_NAME`, `ADMIN_PROJECT_SLUG`, and `ADMIN_PROJECT_NAME`. Existing administrators keep their password. |
| `simulhausen-admin app:user-create EMAIL NAME` | Creates a local account with a masked password prompt. Automation can provide `ADMIN_USER_PASSWORD`. |
| `simulhausen-admin app:user-create EMAIL NAME --oidc-subject SUBJECT` | Creates an account linked to the configured `OIDC_ISSUER` and subject. |
| `simulhausen-admin app:ci-token PROJECT` | Prints a new project token once and stores its SHA-256 digest. Issuing another token replaces the previous token. |
| `simulhausen-admin app:git-import PROJECT SOURCE MIRROR COMMIT PATH` | Imports revisions from an exact commit in the supplied mirror of a registered Git source. |
