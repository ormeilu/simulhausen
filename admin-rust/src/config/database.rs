use laravel::config::database::{ConnectionConfig, Database};
use laravel::config::{self, Env};
use laravel::db::sqlx::{
    postgres::{PgConnectOptions, PgSslMode},
    sqlite::SqliteConnectOptions,
};

#[config::section]
fn database(env: &Env) -> Database {
    let url = env.get::<String>("DATABASE_URL").or_else(|| {
        env.get::<String>("DB_URL")
            .map(|url| match url.strip_prefix("pgsql://") {
                Some(location) => format!("postgres://{location}"),
                None => url,
            })
    });
    let default = env.get("DB_CONNECTION").unwrap_or_else(|| {
        if url.as_deref().is_none_or(|url| url.starts_with("sqlite:")) {
            "sqlite".to_owned()
        } else {
            "postgres".to_owned()
        }
    });
    let mut database = Database {
        default,
        ..Database::default()
    };
    let sqlite = url
        .as_deref()
        .map_or_else(|| database.default == "sqlite", |url| url.starts_with("sqlite:"));
    let postgres = url.as_deref().map_or_else(
        || matches!(database.default.as_str(), "pgsql" | "postgres" | "postgresql"),
        |url| url.starts_with("postgres://") || url.starts_with("postgresql://"),
    );
    let memory = url.as_deref() == Some("sqlite::memory:")
        || (url.is_none() && sqlite && env.get::<String>("DB_DATABASE").as_deref() == Some(":memory:"));
    let mut connection = match url {
        Some(url) => ConnectionConfig::new(url),
        None if sqlite => sqlite_from_env(env),
        None if postgres => postgres_from_env(env),
        None => ConnectionConfig::new("unsupported-db-connection://"),
    };
    if sqlite {
        connection = connection
            .initialize("PRAGMA busy_timeout = 60000")
            .initialize("PRAGMA foreign_keys = ON");
    } else if postgres {
        connection = connection.initialize("SET TIME ZONE 'UTC'");
    }
    database
        .add_connection(database.default.clone(), connection)
        .apply_env(env);
    if memory && let Some(connection) = database.connections.get_mut(&database.default) {
        connection.max_connections = 1;
    }
    database
}

fn sqlite_from_env(env: &Env) -> ConnectionConfig {
    let path: String = env
        .get("DB_DATABASE")
        .unwrap_or_else(|| "database/database.sqlite".to_owned());
    let mut options = SqliteConnectOptions::new();
    if path == ":memory:" {
        options = options.in_memory(true);
    } else {
        options = options.filename(path).create_if_missing(true);
    }
    ConnectionConfig::sqlite(options)
}

fn postgres_from_env(env: &Env) -> ConnectionConfig {
    let host: String = env.get("DB_HOST").unwrap_or_else(|| "127.0.0.1".to_owned());
    let database: String = env.get("DB_DATABASE").unwrap_or_else(|| "simulhausen".to_owned());
    let username: String = env.get("DB_USERNAME").unwrap_or_else(|| "simulhausen".to_owned());
    let mut options = PgConnectOptions::new()
        .host(&host)
        .port(env.get("DB_PORT").unwrap_or(5432))
        .database(&database)
        .username(&username)
        .ssl_mode(env.get("DB_SSLMODE").unwrap_or(PgSslMode::Prefer));
    if let Some(password) = env.get::<String>("DB_PASSWORD") {
        options = options.password(&password);
    }
    ConnectionConfig::postgres(options)
}
