use laravel::auth::Auth;
use laravel::db::{self, AnyTransaction};
use laravel::hash::{self, Password};
use laravel::inertia;
use laravel::prelude::*;
use laravel::time::Timestamp;
use serde::Serialize;
use sha2::{Digest, Sha256};
use url::Url;
use uuid::Uuid;

use crate::models::User;

use super::{invalid, private_response, throttle};

pub(super) fn token() -> laravel::Result<String> {
    let mut bytes = [0; 32];
    getrandom::fill(&mut bytes).map_err(|_| laravel::abort_with(500, "Could not generate a secure token"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

pub(super) fn token_hash(token: &str) -> String {
    format!("{:x}", Sha256::digest(token.as_bytes()))
}

pub(super) fn validate(password: &str) -> laravel::Result<()> {
    let message = if password.contains('\0') {
        "The password contains an unsupported character."
    } else if password.chars().count() < 12 {
        "Use at least 12 characters for your password or passphrase."
    } else if password.len() > hash::MAX_PASSWORD_BYTES {
        "Try a shorter passphrase. Some symbols take more space."
    } else {
        return Ok(());
    };
    Err(invalid("password", message))
}

#[derive(Serialize)]
pub(super) struct SetupLink {
    setup_url: String,
    expires_at: Timestamp,
}

pub(super) async fn issue(tx: &mut AnyTransaction<'_>, user_id: i64, project_id: Uuid) -> laravel::Result<SetupLink> {
    let token = token()?;
    let config = laravel::config();
    let base = config.app.url.trim_end_matches('/');
    let mut link = Url::parse(&format!("{base}/password-setup"))
        .ok()
        .filter(|url| {
            matches!(url.scheme(), "https" | "http")
                && url.has_host()
                && url.username().is_empty()
                && url.password().is_none()
                && url.query().is_none()
                && url.fragment().is_none()
        })
        .ok_or_else(|| {
            invalid(
                "account",
                "Set APP_URL to the public admin URL before issuing password links.",
            )
        })?;
    link.set_fragment(Some(&token));
    let digest = token_hash(&token);
    let expires_at = laravel::now().plus(1.hours()).timestamp();
    db::query!(
        tx,
        "
        INSERT INTO account_password_links (user_id, project_id, token_hash, expires_at)
        VALUES ({user_id}, {project_id}, {digest}, {expires_at})
        ON CONFLICT (user_id) DO UPDATE SET project_id = excluded.project_id,
            token_hash = excluded.token_hash, expires_at = excluded.expires_at
    "
    )
    .insert()
    .await?;
    Ok(SetupLink {
        setup_url: link.into(),
        expires_at,
    })
}

pub(super) async fn show() -> Response {
    private_response(Response::new(inertia::render("Auth/PasswordSetup", ())))
}

#[laravel::input]
struct Redemption {
    token: Password,
    password: Password,
    password_confirmation: Password,
}

fn bad_link() -> laravel::Error {
    invalid(
        "token",
        "This password link is invalid, expired, or already used. Ask a site administrator for a new link.",
    )
}

pub(super) async fn redeem(auth: Auth<User>, request: Request) -> laravel::Result<Response> {
    throttle(&request, "password-setup", 10).await?;
    let form: Redemption = request.parse()?;
    let token = form.token.as_str();
    if token.len() != 64
        || !token
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
    {
        return Err(bad_link());
    }
    let password = form.password.as_str();
    validate(password)?;
    if password != form.password_confirmation.as_str() {
        return Err(invalid("password_confirmation", "The two passwords must match."));
    }
    let digest = token_hash(token);
    let user_id = db::query!("SELECT user_id FROM account_password_links WHERE token_hash = {digest}")
        .scalar::<i64>()
        .await?
        .ok_or_else(bad_link)?;
    let password_hash = hash::make(password).await?;
    let stored = password_hash.as_str();
    db::transaction_with_attempts(5, async |tx| {
        // Acquire the account write lock before inspecting link and membership state.
        db::query!(
            tx,
            "UPDATE users SET session_version = session_version WHERE id = {user_id}"
        )
        .update()
        .await?;
        let expiry = db::query!(
            tx,
            "
            SELECT l.expires_at FROM account_password_links l
            JOIN users u ON u.id = l.user_id
            JOIN project_members m ON m.project_id = l.project_id AND m.user_id = l.user_id
            WHERE l.user_id = {user_id} AND l.token_hash = {digest} AND u.disabled_at IS NULL
                AND NOT EXISTS (SELECT 1 FROM oidc_identities o WHERE o.user_id = u.id)
        "
        )
        .scalar::<Timestamp>()
        .await?;
        if !expiry.is_some_and(|expiry| expiry > laravel::now().timestamp()) {
            return Err(bad_link());
        }
        let now = laravel::now();
        db::query!(
            tx,
            "
            UPDATE users SET password = {stored}, remember_token = NULL,
                session_version = session_version + 1, updated_at = {now} WHERE id = {user_id}
        "
        )
        .update()
        .await?;
        db::query!(tx, "DELETE FROM account_password_links WHERE user_id = {user_id}")
            .delete()
            .await?;
        Ok(())
    })
    .await?;
    if auth.id().await? == Some(user_id) {
        request.session()?.invalidate()?;
    }
    Ok(private_response(Response::new(
        Redirect::to("/login")
            .status(303)
            .with("status", "Password saved. Sign in with your new password."),
    )))
}
