use laravel::Error;
use laravel::db::{AnyTransaction, Driver, sqlx::AssertSqlSafe};

const BASELINE: &str = include_str!("../schema/php-v1.sql");
const BASELINE_TABLES: &[&str] = &[
    "users",
    "oidc_identities",
    "projects",
    "project_members",
    "environments",
    "runners",
    "git_sources",
    "scenarios",
    "scenario_revisions",
    "suites",
    "suite_releases",
    "runs",
    "jobs",
    "job_streams",
    "job_events",
    "job_artifacts",
    "reviews",
];

pub(super) async fn baseline(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    if !tx.schema().has_table("projects").await? {
        let (id, uuid, json, timestamp) = match tx.driver() {
            Driver::Postgres => (
                "BIGSERIAL PRIMARY KEY",
                "UUID",
                "JSON",
                "TIMESTAMP(0) WITHOUT TIME ZONE",
            ),
            _ => ("INTEGER PRIMARY KEY AUTOINCREMENT", "VARCHAR(36)", "TEXT", "DATETIME"),
        };
        let sql = BASELINE
            .replace("@ID@", id)
            .replace("@UUID@", uuid)
            .replace("@JSON@", json)
            .replace("@TIMESTAMP@", timestamp);
        for statement in sql.split_terminator(';') {
            if !statement.trim().is_empty() {
                // The baseline and its type replacements are compile-time literals.
                tx.query(AssertSqlSafe(statement.to_owned())).statement().await?;
            }
        }
        return Ok(());
    }

    // Recognize an existing business schema from its tables and distinctive columns. The PHP
    // migrations ledger can be absent, for example when restoring just the business schema.
    for table in BASELINE_TABLES {
        if !tx.schema().has_table(*table).await? {
            return Err(Error::msg(format!(
                "The existing database is missing Simulhausen table '{table}'."
            )));
        }
    }
    if !tx.schema().has_columns("users", ["password", "site_admin"]).await?
        || !tx
            .schema()
            .has_columns("jobs", ["run_id", "operation", "payload", "finish_sha256"])
            .await?
    {
        return Err(Error::msg(
            "The existing users or jobs table does not match the Simulhausen PHP schema.",
        ));
    }
    Ok(())
}

pub(super) async fn suite_versions_and_attempt_metadata(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    suite_versions(tx).await?;
    let has_attempt = tx.schema().has_column("jobs", "attempt").await?;
    let has_case = tx.schema().has_column("jobs", "case_id").await?;
    let has_expected_answer = tx.schema().has_column("reviews", "expected_answer").await?;
    let has_tokens = tx.schema().has_table("suite_manifest_tokens").await?;

    if !has_attempt {
        tx.query("ALTER TABLE jobs ADD COLUMN attempt SMALLINT NOT NULL DEFAULT 1")
            .statement()
            .await?;
    }
    if !has_case {
        tx.query("ALTER TABLE jobs ADD COLUMN case_id VARCHAR(255)")
            .statement()
            .await?;
    }
    let backfill = match tx.driver() {
        Driver::Postgres => {
            let precision = tx.query(
                "SELECT atttypmod FROM pg_attribute WHERE attrelid = 'jobs'::regclass AND attname = 'created_at'",
            ).scalar::<i32>().await?;
            if precision.is_some_and(|precision| (0..6).contains(&precision)) {
                tx.query("ALTER TABLE jobs ALTER COLUMN created_at TYPE TIMESTAMP(6) WITHOUT TIME ZONE")
                    .statement().await?;
            }
            "UPDATE jobs SET case_id = COALESCE(payload ->> 'case_id', payload ->> 'scenario'),
                attempt = COALESCE(payload ->> 'attempt', '1')::SMALLINT
             WHERE case_id IS NULL AND
                COALESCE(NULLIF(json_typeof(payload -> 'case_id'), 'null'), json_typeof(payload -> 'scenario')) = 'string'"
        }
        _ => {
            "UPDATE jobs SET case_id = COALESCE(json_extract(payload, '$.case_id'), json_extract(payload, '$.scenario')),
                attempt = CAST(COALESCE(json_extract(payload, '$.attempt'), 1) AS INTEGER)
             WHERE case_id IS NULL AND
                COALESCE(NULLIF(json_type(payload, '$.case_id'), 'null'), json_type(payload, '$.scenario')) = 'text'"
        }
    };
    // The last two schema changes in the PHP migration followed the backfill. When adopting a
    // complete migration, do not reinterpret job metadata written by newer application versions.
    if !(has_attempt && has_case && has_expected_answer && has_tokens) {
        tx.query(backfill).statement().await?;
    }
    if !has_expected_answer {
        tx.query("ALTER TABLE reviews ADD COLUMN expected_answer TEXT")
            .statement()
            .await?;
    }
    let create_tokens = match tx.driver() {
        Driver::Postgres => {
            "CREATE TABLE IF NOT EXISTS suite_manifest_tokens (
            project_id UUID PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE
        )"
        }
        _ => {
            "CREATE TABLE IF NOT EXISTS suite_manifest_tokens (
            project_id VARCHAR(36) NOT NULL PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE
        )"
        }
    };
    tx.query(create_tokens).statement().await?;
    Ok(())
}

async fn suite_versions(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    let version = tx
        .schema()
        .columns("suite_releases")
        .await?
        .into_iter()
        .find(|column| column.name == "version");
    let needs_not_null = version.as_ref().is_none_or(|column| column.nullable);
    if version.is_none() {
        tx.query("ALTER TABLE suite_releases ADD COLUMN version BIGINT")
            .statement()
            .await?;
    }
    if needs_not_null {
        tx.query(
            "WITH ranked AS (
                SELECT id, ROW_NUMBER() OVER (PARTITION BY suite_id ORDER BY created_at, id) AS version
                FROM suite_releases
            ) UPDATE suite_releases SET version = (SELECT version FROM ranked WHERE ranked.id = suite_releases.id)
              WHERE version IS NULL",
        )
        .statement()
        .await?;
        match tx.driver() {
            Driver::Postgres => {
                tx.query("ALTER TABLE suite_releases ALTER COLUMN version SET NOT NULL")
                    .statement()
                    .await?;
            }
            _ => sqlite_set_version_not_null(tx).await?,
        }
    }
    if !tx
        .schema()
        .has_unique("suite_releases", ["suite_id", "version"])
        .await?
    {
        tx.query("CREATE UNIQUE INDEX suite_releases_suite_id_version_unique ON suite_releases (suite_id, version)")
            .statement()
            .await?;
    }
    Ok(())
}

async fn sqlite_set_version_not_null(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    // SQLite cannot make a column NOT NULL in place. No PHP business table references this table.
    tx.query(
        "CREATE TABLE simulhausen_new_suite_releases (
        id VARCHAR(36) PRIMARY KEY NOT NULL,
        suite_id VARCHAR(36) NOT NULL REFERENCES suites(id),
        manifest TEXT NOT NULL,
        created_at DATETIME NOT NULL,
        version BIGINT NOT NULL
    )",
    )
    .statement()
    .await?;
    tx.query(
        "INSERT INTO simulhausen_new_suite_releases (id, suite_id, manifest, created_at, version)
        SELECT id, suite_id, manifest, created_at, version FROM suite_releases",
    )
    .statement()
    .await?;
    tx.query("DROP TABLE suite_releases").statement().await?;
    tx.query("ALTER TABLE simulhausen_new_suite_releases RENAME TO suite_releases")
        .statement()
        .await?;
    Ok(())
}

pub(super) async fn full_review_criteria(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    // Both SQLite declarations have TEXT affinity and accept full criterion text already.
    if tx.driver() == Driver::Postgres
        && tx
            .schema()
            .columns("reviews")
            .await?
            .iter()
            .any(|column| column.name == "criterion" && column.type_name != "text")
    {
        tx.query("ALTER TABLE reviews ALTER COLUMN criterion TYPE TEXT")
            .statement()
            .await?;
    }
    Ok(())
}

pub(super) async fn account_access(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    if !tx.schema().has_column("users", "disabled_at").await? {
        let sql = match tx.driver() {
            Driver::Postgres => "ALTER TABLE users ADD COLUMN disabled_at TIMESTAMP(0) WITHOUT TIME ZONE",
            _ => "ALTER TABLE users ADD COLUMN disabled_at DATETIME",
        };
        tx.query(sql).statement().await?;
    }
    if !tx.schema().has_column("users", "session_version").await? {
        tx.query("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
            .statement()
            .await?;
    }
    let create_links = match tx.driver() {
        Driver::Postgres => {
            "CREATE TABLE IF NOT EXISTS account_password_links (
            user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            expires_at TIMESTAMP(0) WITHOUT TIME ZONE NOT NULL
        )"
        }
        _ => {
            "CREATE TABLE IF NOT EXISTS account_password_links (
            user_id BIGINT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            project_id VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            expires_at DATETIME NOT NULL
        )"
        }
    };
    tx.query(create_links).statement().await?;
    Ok(())
}
