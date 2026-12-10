//! The application owns this forward-only migration ledger separately from PHP's `migrations`.

mod framework;
mod legacy;

use laravel::Error;
use laravel::db::{AnyConnection, AnyTransaction, Driver};

pub(super) use framework::configure;

const LEDGER: &str = "CREATE TABLE IF NOT EXISTS simulhausen_schema_migrations (version INTEGER PRIMARY KEY)";

pub(super) async fn prepare(connection: &AnyConnection) -> laravel::Result<()> {
    if connection.driver() == Driver::Sqlite {
        // Create the empty ledger before BEGIN, allowing the installer transaction's first SQL
        // statement to take the write lock without first opening a SQLite read snapshot.
        connection.query(LEDGER).statement().await?;
    }
    Ok(())
}

/// Acquire the install lock before reading any schema or account data.
pub(super) async fn lock(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    match tx.driver() {
        Driver::Postgres => {
            tx.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                .statement()
                .await?;
            // Same key as PHP's docker/initialize.php, scoped here to this transaction.
            tx.query("SELECT pg_advisory_xact_lock(73892857)").statement().await?;
            tx.query(LEDGER).statement().await?;
        }
        Driver::Sqlite => {
            tx.query("UPDATE simulhausen_schema_migrations SET version = version WHERE version = 0")
                .statement()
                .await?;
        }
        driver => {
            return Err(Error::msg(format!(
                "The installer supports PostgreSQL and SQLite. Found {driver}."
            )));
        }
    }

    Ok(())
}

/// Steps 1–4 correspond to the PHP migrations. Step 5 creates Rust framework storage.
pub(super) async fn apply(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    const CURRENT: i64 = 5;
    let version = tx
        .query("SELECT COALESCE(MAX(version), 0) FROM simulhausen_schema_migrations")
        .scalar::<i64>()
        .await?
        .unwrap_or_default();
    if version > CURRENT {
        return Err(Error::msg(format!(
            "This binary supports schema version {CURRENT}. The database is at version {version}."
        )));
    }
    for next in version + 1..=CURRENT {
        match next {
            1 => legacy::baseline(tx).await?,
            2 => legacy::suite_versions_and_attempt_metadata(tx).await?,
            3 => legacy::full_review_criteria(tx).await?,
            4 => legacy::account_access(tx).await?,
            5 => framework::create_tables(tx).await?,
            _ => return Err(Error::msg(format!("Unknown schema migration version {next}."))),
        }
        tx.query("INSERT INTO simulhausen_schema_migrations (version) VALUES ($1)")
            .bind(next as i32)
            .statement()
            .await?;
    }
    Ok(())
}
