//! The Laravel Rust 0.1.6 storage layouts, isolated from the PHP application and runner tables.

use laravel::config::{
    Config, Env,
    cache::StoreConfig,
    queue::{ConnectionConfig, FailedJobs},
    session::Driver,
};
use laravel::db::AnyTransaction;

const SESSIONS: &str = "laravel_sessions";
const CACHE: &str = "laravel_cache";
const CACHE_LOCKS: &str = "laravel_cache_locks";
const JOBS: &str = "laravel_jobs";
const FAILED_JOBS: &str = "laravel_failed_jobs";
const JOB_BATCHES: &str = "laravel_job_batches";
const JOB_BATCH_JOBS: &str = "laravel_job_batch_jobs";

pub(in crate::seeders) fn configure(config: &mut Config, env: &Env) {
    if env.get::<String>("SESSION_DRIVER").is_none() {
        config.session.driver = Driver::Database;
    }
    config.session.table = SESSIONS.into();
    if env.get::<String>("SESSION_COOKIE").is_none() {
        config.session.cookie = "simulhausen_rust_session".into();
    }

    if env.get::<String>("CACHE_STORE").is_none() {
        config.cache.default = "database".into();
    }
    if let Some(StoreConfig::Database(store)) = config.cache.stores.get_mut("database") {
        store.table = CACHE.into();
        store.lock_table = CACHE_LOCKS.into();
    }
    if let Some(ConnectionConfig::Database(queue)) = config.queue.connections.get_mut("database") {
        queue.table = JOBS.into();
    }
    if let FailedJobs::Database(failed) = &mut config.queue.failed {
        failed.table = FAILED_JOBS.into();
    }
    config.queue.batches.table = JOB_BATCHES.into();
    config.queue.batches.jobs_table = JOB_BATCH_JOBS.into();
}

pub(super) async fn create_tables(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    tx.schema()
        .create(SESSIONS, |table| {
            table.string("id").primary();
            table.big_integer("user_id").nullable().index();
            table.string("ip_address").length(45).nullable();
            table.text("user_agent").nullable();
            table.long_text("payload");
            table.timestamp("last_activity").index();
        })
        .await?;
    tx.schema()
        .create(CACHE, |table| {
            table.string("key").primary();
            table.medium_text("value");
            table.timestamp("expiration").index();
        })
        .await?;
    tx.schema()
        .create(CACHE_LOCKS, |table| {
            table.string("key").primary();
            table.string("owner");
            table.timestamp("expiration").index();
        })
        .await?;
    tx.schema()
        .create(JOBS, |table| {
            table.id();
            table.string("queue").index();
            table.long_text("payload");
            table.integer("attempts").default(0);
            table.timestamp("reserved_at").nullable();
            table.timestamp("available_at");
            table.timestamp("created_at");
        })
        .await?;
    tx.schema()
        .create(FAILED_JOBS, |table| {
            table.id();
            table.string("job_id").length(36).unique();
            table.string("connection");
            table.string("queue");
            table.long_text("payload");
            table.long_text("error");
            table.timestamp("failed_at");
            table.index(["connection", "queue", "failed_at"]);
        })
        .await?;
    tx.schema()
        .create(JOB_BATCHES, |table| {
            table.string("id").length(36).primary();
            table.string("name").nullable();
            table.integer("total_jobs");
            table.integer("pending_jobs");
            table.integer("failed_jobs");
            table.long_text("options");
            table.timestamp("created_at");
            table.timestamp("cancelled_at").nullable();
            table.timestamp("finished_at").nullable();
        })
        .await?;
    tx.schema()
        .create(JOB_BATCH_JOBS, |table| {
            table.string("batch_id").length(36);
            table.string("job_id").length(36);
            table.string("status").length(16);
            table.primary(["batch_id", "job_id"]);
        })
        .await
}
