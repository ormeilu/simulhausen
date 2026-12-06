use email_address::EmailAddress;
use laravel::db::{self, AnyTransaction};
use laravel::hash::{self, Password};
use laravel::prelude::*;
use laravel::time::Timestamp;
use serde_json::json;
use uuid::Uuid;

use crate::project_auth::{self, Grant, role_level};

use super::{invalid, oidc, passwords, secret_response, throttle};

#[laravel::input]
struct AccountForm {
    name: String,
    email: String,
    role: String,
    method: String,
    password: Option<Password>,
    subject: Option<String>,
}

#[laravel::input]
struct AddMember {
    email: String,
    role: String,
}

#[laravel::input]
struct EditRole {
    role: String,
}

fn role(role: &str) -> laravel::Result<&str> {
    role_level(role)
        .map(|_| role)
        .ok_or_else(|| invalid("role", "Choose a valid project role."))
}

fn email(value: &str) -> laravel::Result<String> {
    if value.chars().count() > 255 || !EmailAddress::is_valid(value) {
        return Err(invalid("email", "Enter a valid email address."));
    }
    Ok(value.to_lowercase())
}

async fn site_admin(request: &Request, slug: &str) -> laravel::Result<Grant> {
    let grant = project_auth::grant(request, slug, "admin").await?;
    if !grant.is_site_admin {
        return Err(laravel::abort(403));
    }
    Ok(grant)
}

pub(super) fn access_redirect(slug: &str, status: &str) -> Redirect {
    Redirect::to(format!("/projects/{slug}/settings#access"))
        .status(303)
        .with("status", status)
}

pub(super) async fn create(Params(slug): Params<String>, request: Request) -> laravel::Result<Response> {
    let grant = site_admin(&request, &slug).await?;
    let AccountForm {
        name,
        email: address,
        role: assigned,
        method,
        password,
        subject,
    } = request.parse()?;
    let email = email(&address)?;
    let role = role(&assigned)?;
    if name.trim().is_empty() || name.chars().count() > 255 || name.contains('\0') {
        return Err(invalid("name", "Enter a name of at most 255 characters."));
    }
    let identity = match method.as_str() {
        "local" if subject.as_deref().is_none_or(str::is_empty) => None,
        "oidc" if password.as_ref().is_none_or(|value| value.as_str().is_empty()) => {
            let config =
                oidc::config().ok_or_else(|| invalid("method", "OpenID Connect sign-in is not configured."))?;
            let subject = subject
                .filter(|value| !value.is_empty() && value.len() <= 255 && !value.contains('\0'))
                .ok_or_else(|| {
                    invalid(
                        "subject",
                        "Enter an OIDC subject of at most 255 bytes without null bytes.",
                    )
                })?;
            Some((config.issuer().to_owned(), subject))
        }
        _ => {
            return Err(invalid(
                "method",
                "Choose a sign-in method and only supply its credentials.",
            ));
        }
    };
    let hash = match password
        .as_ref()
        .map(Password::as_str)
        .filter(|password| !password.is_empty())
    {
        Some(password) => {
            passwords::validate(password)?;
            Some(hash::make(password).await?)
        }
        None => None,
    };
    let password_hash = hash.as_ref().map(|hash| hash.as_str());
    let project_id = grant.id;
    let link = db::transaction_with_attempts(5, async |tx| {
        require_current_site_admin(tx, grant.actor_id).await?;
        let now = laravel::now();
        let new_account = db::query!(
            tx,
            "
            INSERT INTO users (name, email, password, created_at, updated_at)
            VALUES ({name}, {email}, {password_hash}, {now}, {now})
            ON CONFLICT (email) DO NOTHING RETURNING id
        "
        )
        .insert_returning()
        .await?
        .ok_or_else(|| {
            invalid(
                "email",
                "An account already uses this email. Grant access to the existing account instead.",
            )
        })?;
        let user_id: i64 = new_account.try_get("id")?;
        if let Some((issuer, subject)) = &identity {
            let inserted = db::query!(
                tx,
                "
                INSERT INTO oidc_identities (issuer, subject, user_id) VALUES ({issuer}, {subject}, {user_id})
                ON CONFLICT (issuer, subject) DO NOTHING
            "
            )
            .insert()
            .await?;
            if inserted.rows_affected() == 0 {
                return Err(invalid(
                    "subject",
                    "This OpenID Connect identity already belongs to an account.",
                ));
            }
        }
        db::query!(
            tx,
            "
            INSERT INTO project_members (project_id, user_id, role) VALUES ({project_id}, {user_id}, {role})
        "
        )
        .insert()
        .await?;
        if identity.is_none() && password_hash.is_none() {
            return Ok(Some(passwords::issue(tx, user_id, project_id).await?));
        }
        Ok(None)
    })
    .await?;
    Ok(match link {
        Some(link) => secret_response(link),
        None if request.expects_json() => secret_response(json!({})),
        None => Response::new(access_redirect(&slug, "Account created and project access granted.")),
    })
}

pub(super) async fn add_member(Params(slug): Params<String>, request: Request) -> laravel::Result<Redirect> {
    let grant = project_auth::grant(&request, &slug, "admin").await?;
    let AddMember {
        email: address,
        role: assigned,
    } = request.parse()?;
    let email = email(&address)?;
    let role = role(&assigned)?;
    let user_id = db::query!("SELECT id FROM users WHERE email = {email}")
        .scalar::<i64>()
        .await?
        .ok_or_else(|| {
            invalid(
                "email",
                if grant.is_site_admin {
                    "No account exists for this email yet. Create an account to grant project access."
                } else {
                    "Ask a site administrator to create the account, then assign its project role here."
                },
            )
        })?;
    set_role(&grant, user_id, Some(role), true).await?;
    Ok(access_redirect(&slug, "Project access added."))
}

pub(super) async fn update_member(
    Params((slug, user_id)): Params<(String, i64)>,
    request: Request,
) -> laravel::Result<Redirect> {
    let grant = project_auth::grant(&request, &slug, "admin").await?;
    let EditRole { role: assigned } = request.parse()?;
    set_role(&grant, user_id, Some(role(&assigned)?), false).await?;
    Ok(access_redirect(&slug, "Project role updated."))
}

pub(super) async fn remove_member(
    Params((slug, user_id)): Params<(String, i64)>,
    request: Request,
) -> laravel::Result<Redirect> {
    let grant = project_auth::grant(&request, &slug, "admin").await?;
    set_role(&grant, user_id, None, false).await?;
    Ok(access_redirect(&slug, "Project access removed."))
}

async fn set_role(grant: &Grant, user_id: i64, role: Option<&str>, add: bool) -> laravel::Result<()> {
    let project_id = grant.id;
    db::transaction_with_attempts(5, async |tx| {
        lock_account(tx, user_id).await?;
        lock_project(tx, project_id).await?;
        let current_site_admin = require_current_admin(tx, grant).await?;
        let target_site_admin = db::query!(tx, "SELECT site_admin FROM users WHERE id = {user_id}")
            .scalar::<bool>()
            .await?
            .ok_or_else(|| laravel::abort(404))?;
        let previous = membership(tx, project_id, user_id).await?;
        if add && previous.is_some() {
            return Err(invalid(
                "email",
                "This account is already a member. Edit its role in the members list.",
            ));
        }
        if !add && previous.is_none() {
            return Err(laravel::abort(404));
        }
        if target_site_admin && !current_site_admin {
            return Err(laravel::abort(403));
        }
        if grant.actor_id == user_id && !current_site_admin && role != Some("admin") {
            return Err(invalid("role", "You cannot remove your own administrator access."));
        }
        if previous.as_deref() == Some("admin") && role != Some("admin") {
            require_other_admin(tx, project_id, user_id).await?;
        }
        match (role, add) {
            (None, _) => {
                db::query!(
                    tx,
                    "DELETE FROM account_password_links WHERE project_id = {project_id} AND user_id = {user_id}"
                )
                .delete()
                .await?;
                db::query!(
                    tx,
                    "DELETE FROM project_members WHERE project_id = {project_id} AND user_id = {user_id}"
                )
                .delete()
                .await?;
            }
            (Some(role), true) => {
                db::query!(
                    tx,
                    "INSERT INTO project_members (project_id, user_id, role) VALUES ({project_id}, {user_id}, {role})"
                )
                .insert()
                .await?;
            }
            (Some(role), false) => {
                db::query!(
                    tx,
                    "UPDATE project_members SET role = {role} WHERE project_id = {project_id} AND user_id = {user_id}"
                )
                .update()
                .await?;
            }
        }
        Ok(())
    })
    .await
}

pub(super) async fn password_link(
    Params((slug, user_id)): Params<(String, i64)>,
    request: Request,
) -> laravel::Result<Response> {
    let grant = site_admin(&request, &slug).await?;
    throttle(&request, "issue-password-link", 15).await?;
    let link = db::transaction_with_attempts(5, async |tx| {
        lock_account(tx, user_id).await?;
        require_current_site_admin(tx, grant.actor_id).await?;
        require_membership(tx, grant.id, user_id).await?;
        let eligible = db::query!(
            tx,
            "
            SELECT id FROM users u WHERE u.id = {user_id} AND u.disabled_at IS NULL
                AND NOT EXISTS (SELECT 1 FROM oidc_identities o WHERE o.user_id = u.id)
        "
        )
        .select_one()
        .await?
        .is_some();
        if !eligible {
            return Err(invalid(
                "account",
                "Password links are only available for active local accounts.",
            ));
        }
        passwords::issue(tx, user_id, grant.id).await
    })
    .await?;
    Ok(secret_response(link))
}

pub(super) async fn deactivate(
    Params((slug, user_id)): Params<(String, i64)>,
    request: Request,
) -> laravel::Result<Redirect> {
    set_disabled(&request, &slug, user_id, true).await?;
    Ok(access_redirect(&slug, "Account deactivated across all projects."))
}

pub(super) async fn reactivate(
    Params((slug, user_id)): Params<(String, i64)>,
    request: Request,
) -> laravel::Result<Redirect> {
    set_disabled(&request, &slug, user_id, false).await?;
    Ok(access_redirect(&slug, "Account reactivated."))
}

async fn set_disabled(request: &Request, slug: &str, user_id: i64, disabled: bool) -> laravel::Result<()> {
    let grant = site_admin(request, slug).await?;
    if disabled && grant.actor_id == user_id {
        return Err(invalid("account", "You cannot deactivate your own account."));
    }
    db::transaction_with_attempts(5, async |tx| {
        // Serialize site administrator changes across projects before testing the actor.
        db::query!(tx, "UPDATE users SET session_version = session_version WHERE site_admin = TRUE")
            .update().await?;
        require_current_site_admin(tx, grant.actor_id).await?;
        lock_account(tx, user_id).await?;
        require_membership(tx, grant.id, user_id).await?;
        let already_disabled = db::query!(tx, "SELECT disabled_at FROM users WHERE id = {user_id}")
            .scalar::<Option<Timestamp>>().await?.flatten().is_some();
        if disabled == already_disabled {
            return Ok(());
        }
        let now = laravel::now();
        if disabled {
            let affected = db::query!(tx, "SELECT project_id FROM project_members WHERE user_id = {user_id} AND role = 'admin' ORDER BY project_id")
                .select().await?;
            for project in affected {
                let project_id = project.try_get("project_id")?;
                lock_project(tx, project_id).await?;
                require_other_admin(tx, project_id, user_id).await?;
            }
            db::query!(tx, "
                UPDATE users SET disabled_at = {now}, updated_at = {now}, remember_token = NULL,
                    session_version = session_version + 1 WHERE id = {user_id}
            ").update().await?;
            db::query!(tx, "DELETE FROM account_password_links WHERE user_id = {user_id}").delete().await?;
        } else {
            db::query!(tx, "UPDATE users SET disabled_at = NULL, updated_at = {now} WHERE id = {user_id}")
                .update().await?;
        }
        Ok(())
    }).await
}

pub(super) async fn lock_project(tx: &mut AnyTransaction<'_>, project_id: Uuid) -> laravel::Result<()> {
    // Use a write lock in both backends, including SQLite's deferred transactions.
    let changed = db::query!(tx, "UPDATE projects SET name = name WHERE id = {project_id}")
        .update()
        .await?;
    if changed == 0 {
        return Err(laravel::abort(404));
    }
    Ok(())
}

async fn lock_account(tx: &mut AnyTransaction<'_>, user_id: i64) -> laravel::Result<()> {
    let changed = db::query!(
        tx,
        "UPDATE users SET session_version = session_version WHERE id = {user_id}"
    )
    .update()
    .await?;
    if changed == 0 {
        return Err(laravel::abort(404));
    }
    Ok(())
}

async fn membership(tx: &mut AnyTransaction<'_>, project_id: Uuid, user_id: i64) -> laravel::Result<Option<String>> {
    db::query!(
        tx,
        "SELECT role FROM project_members WHERE project_id = {project_id} AND user_id = {user_id}"
    )
    .scalar()
    .await
}

async fn require_membership(tx: &mut AnyTransaction<'_>, project_id: Uuid, user_id: i64) -> laravel::Result<()> {
    membership(tx, project_id, user_id)
        .await?
        .map(|_| ())
        .ok_or_else(|| laravel::abort(404))
}

async fn require_current_site_admin(tx: &mut AnyTransaction<'_>, actor_id: i64) -> laravel::Result<()> {
    let enabled = db::query!(
        tx,
        "SELECT id FROM users WHERE id = {actor_id} AND site_admin = TRUE AND disabled_at IS NULL"
    )
    .select_one()
    .await?
    .is_some();
    if !enabled {
        return Err(laravel::abort(403));
    }
    Ok(())
}

async fn require_current_admin(tx: &mut AnyTransaction<'_>, grant: &Grant) -> laravel::Result<bool> {
    let actor_id = grant.actor_id;
    let site_admin = db::query!(
        tx,
        "SELECT site_admin FROM users WHERE id = {actor_id} AND disabled_at IS NULL"
    )
    .scalar::<bool>()
    .await?
    .ok_or_else(|| laravel::abort(403))?;
    if !site_admin && membership(tx, grant.id, actor_id).await?.as_deref() != Some("admin") {
        return Err(laravel::abort(403));
    }
    Ok(site_admin)
}

async fn require_other_admin(tx: &mut AnyTransaction<'_>, project_id: Uuid, user_id: i64) -> laravel::Result<()> {
    let oidc = oidc::config();
    let issuer = oidc.as_ref().map(oidc::Config::issuer);
    let active_admins = db::query!(
        tx,
        "
        SELECT u.id FROM users u JOIN project_members m ON m.user_id = u.id
        WHERE m.project_id = {project_id} AND m.role = 'admin' AND u.disabled_at IS NULL
            AND ((u.password IS NOT NULL AND NOT EXISTS (SELECT 1 FROM oidc_identities o WHERE o.user_id = u.id))
                OR EXISTS (SELECT 1 FROM oidc_identities o WHERE o.user_id = u.id AND o.issuer = {issuer}))
    "
    )
    .select()
    .await?;
    let mut target_is_active = false;
    for admin in active_admins {
        if admin.try_get::<i64>("id")? != user_id {
            return Ok(());
        }
        target_is_active = true;
    }
    if target_is_active {
        return Err(invalid(
            "role",
            "Grant administrator access to another active account first.",
        ));
    }
    Ok(())
}
