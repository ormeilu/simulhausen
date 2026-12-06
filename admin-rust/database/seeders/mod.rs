//! Installation and identity commands use the same schema and password hashing as the web app.

#[path = "../migrations/mod.rs"]
mod migrations;

use std::fmt;

use email_address::EmailAddress;
use laravel::Error;
use laravel::config::Section;
use laravel::db::{self, AnyTransaction};
use laravel::foundation::ApplicationBuilder;
use laravel::hash::{self, PasswordHash};
use sha2::{Digest, Sha256};

#[derive(Clone, Section)]
pub(crate) struct InstallSettings {
    #[env("ADMIN_EMAIL")]
    email: Option<String>,
    #[env("ADMIN_PASSWORD")]
    password: Option<String>,
    #[env("ADMIN_NAME", default = "Administrator")]
    name: String,
    #[env("ADMIN_PROJECT_SLUG", default = "demo")]
    project_slug: String,
    #[env("ADMIN_PROJECT_NAME", default = "Demo")]
    project_name: String,
    #[env("ADMIN_USER_PASSWORD")]
    pub(crate) user_password: Option<String>,
    #[env("OIDC_ISSUER")]
    pub(crate) oidc_issuer: Option<String>,
}

impl fmt::Debug for InstallSettings {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.debug_struct("InstallSettings").finish_non_exhaustive()
    }
}

/// Bind framework storage to tables separate from runner jobs and legacy PHP data.
pub fn configure_install(builder: ApplicationBuilder) -> ApplicationBuilder {
    builder.with_config(migrations::configure)
}

/// Apply the native database migrations in the current application context.
pub async fn migrate() -> laravel::Result<()> {
    install(None).await
}

pub(crate) async fn initialize(settings: &InstallSettings, require_admin: bool) -> laravel::Result<()> {
    match settings.email.as_deref().filter(|email| !email.is_empty()) {
        Some(_) => install(Some(settings)).await,
        None if require_admin => Err(Error::msg("Set ADMIN_EMAIL to initialize an administrator.")),
        None => migrate().await,
    }
}

async fn install(settings: Option<&InstallSettings>) -> laravel::Result<()> {
    let connection = db::default_connection()?;
    migrations::prepare(&connection).await?;
    connection
        .transaction_with_attempts(5, async |tx| {
            migrations::lock(tx).await?;
            migrations::apply(tx).await?;
            if let Some(settings) = settings {
                bootstrap_admin(tx, settings).await?;
            }
            Ok(())
        })
        .await
}

async fn bootstrap_admin(tx: &mut AnyTransaction<'_>, settings: &InstallSettings) -> laravel::Result<()> {
    let email = normalized_email(settings.email.as_deref().unwrap_or_default())?;
    if !valid_name(&settings.name) || !valid_name(&settings.project_name) || !valid_slug(&settings.project_slug) {
        return Err(Error::msg(
            "Set valid ADMIN_NAME, ADMIN_PROJECT_SLUG, and ADMIN_PROJECT_NAME values.",
        ));
    }

    let existing = tx
        .query("SELECT id, site_admin FROM users WHERE email = $1")
        .bind(email.as_str())
        .select_one()
        .await?;
    let admin_id = if let Some(user) = existing {
        if !user.try_get::<bool>("site_admin")? {
            return Err(Error::msg(
                "ADMIN_EMAIL refers to an account without site administrator access.",
            ));
        }
        user.try_get::<i64>("id")?
    } else {
        let password = settings
            .password
            .as_deref()
            .filter(|password| !password.trim().is_empty())
            .ok_or_else(|| Error::msg("Provide ADMIN_PASSWORD for a new administrator."))?;
        let password = password_hash(password).await?;
        insert_user(tx, &email, &settings.name, Some(&password), true).await?
    };

    let project_id = laravel::str::uuid();
    let result = tx
        .query(
            "INSERT INTO projects (id, slug, name, created_at, updated_at)
         VALUES ($1, $2, $3, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) ON CONFLICT (slug) DO NOTHING",
        )
        .bind(project_id)
        .bind(settings.project_slug.as_str())
        .bind(settings.project_name.as_str())
        .statement()
        .await?;
    if result.rows_affected() != 0 {
        tx.query("INSERT INTO project_members (project_id, user_id, role) VALUES ($1, $2, 'admin')")
            .bind(project_id)
            .bind(admin_id)
            .statement()
            .await?;
    }
    Ok(())
}

pub(crate) async fn provision_user(
    email: &str,
    name: &str,
    password: Option<&str>,
    oidc: Option<(&str, &str)>,
) -> laravel::Result<()> {
    let email = normalized_email(email)?;
    if !valid_name(name) {
        return Err(Error::msg("Provide an account name of 1–255 characters."));
    }
    if let Some((issuer, subject)) = oidc
        && (!valid_name(issuer) || !valid_name(subject))
    {
        return Err(Error::msg("Configure OIDC_ISSUER and supply a valid OIDC subject."));
    }
    let password = match (password, oidc) {
        (Some(password), None) => Some(password_hash(password).await?),
        (None, Some(_)) => None,
        _ => {
            return Err(Error::msg(
                "Provide a password for local accounts or an OIDC subject for corporate accounts.",
            ));
        }
    };
    db::transaction(async |tx| {
        let user_id = insert_user(tx, &email, name, password.as_ref(), false).await?;
        if let Some((issuer, subject)) = oidc {
            let result = tx
                .query(
                    "INSERT INTO oidc_identities (user_id, issuer, subject) VALUES ($1, $2, $3)
                 ON CONFLICT (issuer, subject) DO NOTHING",
                )
                .bind(user_id)
                .bind(issuer)
                .bind(subject)
                .statement()
                .await?;
            if result.rows_affected() == 0 {
                return Err(Error::msg("The identity is already linked to an account."));
            }
        }
        Ok(())
    })
    .await
}

async fn insert_user(
    tx: &mut AnyTransaction<'_>,
    email: &str,
    name: &str,
    password: Option<&PasswordHash>,
    site_admin: bool,
) -> laravel::Result<i64> {
    tx.query(
        "INSERT INTO users (email, name, password, site_admin, created_at, updated_at)
         VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP) ON CONFLICT (email) DO NOTHING RETURNING id",
    )
    .bind(email)
    .bind(name)
    .bind(password.map(PasswordHash::as_str))
    .bind(site_admin)
    .scalar::<i64>()
    .await?
    .ok_or_else(|| Error::msg("An account with that email already exists."))
}

async fn password_hash(password: &str) -> laravel::Result<PasswordHash> {
    if password.contains('\0') {
        return Err(Error::msg("The password contains an unsupported character."));
    }
    if password.chars().count() < 12 {
        return Err(Error::msg(
            "Use at least 12 characters for your password or passphrase.",
        ));
    }
    if password.len() > hash::MAX_PASSWORD_BYTES {
        return Err(Error::msg("Try a shorter passphrase. Some symbols take more space."));
    }
    hash::make(password).await
}

fn normalized_email(email: &str) -> laravel::Result<String> {
    let email = email.to_lowercase();
    if !EmailAddress::is_valid(&email) || email.chars().count() > 255 {
        return Err(Error::msg("Provide a valid email address."));
    }
    Ok(email)
}

fn valid_name(name: &str) -> bool {
    !name.trim().is_empty() && !name.contains('\0') && name.chars().count() <= 255
}

fn valid_slug(slug: &str) -> bool {
    slug.len() <= 100
        && slug
            .bytes()
            .next()
            .is_some_and(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit())
        && slug
            .bytes()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'-')
}

pub(crate) async fn issue_ci_token(project: &str) -> laravel::Result<String> {
    let mut secret = [0; 32];
    getrandom::fill(&mut secret).map_err(|error| Error::msg(format!("Token generation failed: {error}")))?;
    let token: String = secret.iter().map(|byte| format!("{byte:02x}")).collect();
    let digest = format!("{:x}", Sha256::digest(token.as_bytes()));
    let result = db::default_connection()?
        .query(
            "INSERT INTO suite_manifest_tokens (project_id, token_hash)
        SELECT id, $1 FROM projects WHERE slug = $2
        ON CONFLICT (project_id) DO UPDATE SET token_hash = excluded.token_hash",
        )
        .bind(digest)
        .bind(project)
        .statement()
        .await?;
    if result.rows_affected() == 0 {
        return Err(Error::msg("Project does not exist."));
    }
    Ok(token)
}
