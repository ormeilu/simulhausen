use std::path::PathBuf;
use std::process::{Command, Output, Stdio};

use laravel::db::sqlx::{self, SqlitePool, sqlite::SqliteConnectOptions};
use sha2::{Digest, Sha256};
use uuid::Uuid;

struct Installation {
    root: PathBuf,
}

impl Installation {
    fn new() -> Self {
        let root = std::env::temp_dir().join(format!("simulhausen-install-{}", Uuid::new_v4()));
        std::fs::create_dir(&root).unwrap();
        Self { root }
    }

    fn command(&self, args: &[&str]) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_simulhausen-admin"));
        command
            .args(args)
            .env_clear()
            .env("APP_KEY", "base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")
            .env("APP_ENV", "testing")
            .env("BCRYPT_ROUNDS", "4")
            .env("OTEL_SDK_DISABLED", "true")
            .env("DB_CONNECTION", "sqlite")
            .env("DB_DATABASE", self.root.join("admin.sqlite"))
            .current_dir(&self.root)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        command
    }

    async fn database(&self) -> SqlitePool {
        SqlitePool::connect_with(
            SqliteConnectOptions::new()
                .filename(self.root.join("admin.sqlite"))
                .create_if_missing(true),
        )
        .await
        .unwrap()
    }

    async fn legacy_database(&self) -> SqlitePool {
        let database = self.database().await;
        let schema = include_str!("../database/schema/php-v1.sql")
            .replace("@ID@", "INTEGER PRIMARY KEY AUTOINCREMENT")
            .replace("@UUID@", "VARCHAR(36)")
            .replace("@JSON@", "TEXT")
            .replace("@TIMESTAMP@", "DATETIME");
        sqlx::raw_sql(sqlx::AssertSqlSafe(schema))
            .execute(&database)
            .await
            .unwrap();
        sqlx::raw_sql(include_str!("fixtures/php-v1-data.sql"))
            .execute(&database)
            .await
            .unwrap();
        database
    }
}

impl Drop for Installation {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.root);
    }
}

fn assert_success(output: &Output) {
    assert!(
        output.status.success(),
        "{}\n{}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
}

#[tokio::test]
async fn concurrent_initialization_and_token_rotation_use_the_normal_cli() {
    let install = Installation::new();
    let mut initialize = install.command(&["initialize"]);
    initialize
        .env("ADMIN_EMAIL", "ADMIN@example.test")
        .env("ADMIN_PASSWORD", "a test passphrase");
    let first = initialize.spawn().unwrap();
    let second = initialize.spawn().unwrap();
    assert_success(&first.wait_with_output().unwrap());
    assert_success(&second.wait_with_output().unwrap());

    let database = install.database().await;
    let scope: (i64, i64, i64) = sqlx::query_as("SELECT (SELECT count(*) FROM users WHERE email = 'admin@example.test'),
        (SELECT count(*) FROM projects WHERE slug = 'demo'), (SELECT count(*) FROM project_members WHERE role = 'admin')")
        .fetch_one(&database).await.unwrap();
    assert_eq!(scope, (1, 1, 1));

    let mut issue = install.command(&["app:ci-token", "demo"]);
    let first = issue.output().unwrap();
    let second = issue.output().unwrap();
    assert_success(&first);
    assert_success(&second);
    let token = std::str::from_utf8(&second.stdout).unwrap().trim();
    assert_eq!(token.len(), 64);
    assert_ne!(first.stdout, second.stdout);
    let hash: String = sqlx::query_scalar("SELECT token_hash FROM suite_manifest_tokens")
        .fetch_one(&database)
        .await
        .unwrap();
    assert_eq!(hash, format!("{:x}", Sha256::digest(token.as_bytes())));
    assert!(
        !install
            .command(&["app:ci-token", "unknown"])
            .output()
            .unwrap()
            .status
            .success()
    );
}

#[tokio::test]
async fn upgrades_php_baseline_and_preserves_pinned_evidence_and_existing_accounts() {
    let install = Installation::new();
    let database = install.legacy_database().await;

    let output = install
        .command(&["initialize"])
        .env("ADMIN_EMAIL", "reviewer@example.test")
        .env("ADMIN_PASSWORD", "a test passphrase")
        .output()
        .unwrap();
    assert!(!output.status.success(), "an existing account must never be promoted");
    let failed_install_versions: i64 = sqlx::query_scalar("SELECT count(*) FROM simulhausen_schema_migrations")
        .fetch_one(&database)
        .await
        .unwrap();
    assert_eq!(failed_install_versions, 0);
    assert_success(&install.command(&["initialize"]).output().unwrap());
    assert_success(&install.command(&["initialize"]).output().unwrap());

    let job: (String, i64, String) = sqlx::query_as("SELECT case_id, attempt, payload FROM jobs")
        .fetch_one(&database)
        .await
        .unwrap();
    assert_eq!(
        job,
        (
            "refund".to_owned(),
            2,
            "{ \"case_id\": null, \"scenario\": \"refund\", \"attempt\": 2 }".to_owned()
        )
    );
    let releases: Vec<(String, i64, String)> =
        sqlx::query_as("SELECT id, version, manifest FROM suite_releases ORDER BY id")
            .fetch_all(&database)
            .await
            .unwrap();
    assert_eq!(
        releases,
        vec![
            (
                "00000000-0000-0000-0000-000000000004".to_owned(),
                1,
                "{ \"pinned\" : true }".to_owned()
            ),
            (
                "00000000-0000-0000-0000-000000000005".to_owned(),
                2,
                "{ \"pinned\" : true }".to_owned()
            ),
        ]
    );
    let evidence: (String, String, String, String, i64) = sqlx::query_as(
        "SELECT runs.manifest, job_events.event,
        job_artifacts.path, reviews.reason, users.site_admin FROM jobs
        JOIN runs ON runs.id = jobs.run_id JOIN job_events ON job_events.job_id = jobs.id
        JOIN job_artifacts ON job_artifacts.job_id = jobs.id JOIN reviews ON reviews.job_id = jobs.id
        JOIN users ON users.id = reviews.user_id",
    )
    .fetch_one(&database)
    .await
    .unwrap();
    assert_eq!(
        evidence,
        (
            "{ \"pinned\" : true }".to_owned(),
            "{ \"event\" : \"historic\" }".to_owned(),
            "historic-job/summary.json".to_owned(),
            "Preserved review.".to_owned(),
            0,
        )
    );
    let php_ledger: Vec<String> = sqlx::query_scalar("SELECT migration FROM migrations")
        .fetch_all(&database)
        .await
        .unwrap();
    assert_eq!(php_ledger, ["2026_12_03_000000_create_admin_schema"]);
}

#[tokio::test]
async fn adopts_current_php_schema_without_replaying_completed_backfills() {
    let install = Installation::new();
    let database = install.legacy_database().await;
    sqlx::raw_sql(include_str!("fixtures/php-v4-data.sql"))
        .execute(&database)
        .await
        .unwrap();
    assert_success(&install.command(&["initialize"]).output().unwrap());

    let job: (Option<String>, i64) = sqlx::query_as("SELECT case_id, attempt FROM jobs")
        .fetch_one(&database)
        .await
        .unwrap();
    assert_eq!(job, (None, 7));
    let php_state: (String, String, String, i64) = sqlx::query_as(
        "SELECT
        (SELECT token_hash FROM suite_manifest_tokens),
        (SELECT token_hash FROM account_password_links),
        (SELECT payload FROM sessions),
        (SELECT count(*) FROM laravel_sessions)",
    )
    .fetch_one(&database)
    .await
    .unwrap();
    assert_eq!(
        php_state,
        (
            "legacy-token-hash".into(),
            "legacy-link-hash".into(),
            "php-encoded".into(),
            0
        )
    );
    let legacy_migrations: i64 = sqlx::query_scalar("SELECT count(*) FROM migrations")
        .fetch_one(&database)
        .await
        .unwrap();
    assert_eq!(legacy_migrations, 4);
}
