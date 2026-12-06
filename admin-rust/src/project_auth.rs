//! Session validity and project-scoped authorization for the web application.

use laravel::db;
use laravel::http::{Middleware, Next};
use laravel::prelude::*;
use serde::Serialize;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::models::User;

pub(crate) const SESSION_VERSION: &str = "auth.session_version";

pub struct ActiveSession;

impl Middleware for ActiveSession {
    async fn handle(&self, request: Request, next: Next) -> laravel::Result<Response> {
        if let Some(user) = request.user::<User>().await?
            && !session_is_current(&request, &user)?
        {
            request.session()?.invalidate()?;
            return if request.expects_json() {
                Err(laravel::abort(401))
            } else {
                Ok(Response::new(
                    Redirect::to("/login").with("status", "Your session ended. Sign in again."),
                ))
            };
        }
        Ok(next.run(request).await)
    }
}

fn session_is_current(request: &Request, user: &User) -> laravel::Result<bool> {
    Ok(user.disabled_at.is_none() && request.session()?.get::<i64>(SESSION_VERSION) == Some(user.session_version))
}

pub(crate) async fn active_user(request: &Request) -> laravel::Result<Option<User>> {
    let Some(user) = request.user::<User>().await? else {
        return Ok(None);
    };
    if !session_is_current(request, &user)? {
        request.session()?.invalidate()?;
        return Ok(None);
    }
    Ok(Some(user))
}

fn public_user(user: &User) -> Value {
    json!({
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "is_site_admin": user.site_admin,
    })
}

/// The session actor's public profile when the account can still use this session.
pub async fn actor_optional(request: &Request) -> laravel::Result<Option<Value>> {
    Ok(active_user(request).await?.as_ref().map(public_user))
}

/// The session actor's public profile, requiring an active account.
pub async fn actor(request: &Request) -> laravel::Result<Value> {
    actor_optional(request).await?.ok_or_else(|| laravel::abort(401))
}

#[derive(Serialize)]
struct Membership {
    id: String,
    slug: String,
    name: String,
    role: String,
}

/// Lists accessible projects in navigation order for the active session.
pub async fn memberships(request: &Request) -> laravel::Result<Value> {
    let Some(user) = active_user(request).await? else {
        return Ok(json!([]));
    };
    let connection = db::default_connection()?;
    let rows = db::query!(
        connection,
        "
        SELECT p.id, p.slug, p.name, CASE WHEN {user.site_admin} THEN 'admin' ELSE m.role END AS role
        FROM projects p LEFT JOIN project_members m ON m.project_id = p.id AND m.user_id = {user.id}
        WHERE {user.site_admin} OR m.user_id IS NOT NULL
        ORDER BY p.name, p.slug
    "
    )
    .select()
    .await?;
    let projects = rows
        .into_iter()
        .map(|row| {
            Ok::<_, laravel::Error>(Membership {
                id: row.try_get::<Uuid>("id")?.to_string(),
                slug: row.try_get("slug")?,
                name: row.try_get("name")?,
                role: row.try_get("role")?,
            })
        })
        .collect::<laravel::Result<Vec<_>>>()?;
    Ok(serde_json::to_value(projects)?)
}

pub(crate) fn role_level(role: &str) -> Option<u8> {
    match role {
        "reader" => Some(1),
        "author" => Some(2),
        "admin" => Some(3),
        _ => None,
    }
}

pub(crate) struct Grant {
    pub(crate) id: Uuid,
    pub(crate) slug: String,
    pub(crate) name: String,
    pub(crate) role: String,
    pub(crate) actor_id: i64,
    pub(crate) is_site_admin: bool,
}

impl Grant {
    pub(crate) fn as_json(&self) -> Value {
        json!({
            "id": self.id.to_string(), "slug": self.slug, "name": self.name, "role": self.role,
            "actor_id": self.actor_id, "is_site_admin": self.is_site_admin,
        })
    }
}

pub(crate) async fn grant(request: &Request, slug: &str, role: &str) -> laravel::Result<Grant> {
    let user = active_user(request).await?.ok_or_else(|| laravel::abort(401))?;
    let connection = db::default_connection()?;
    let project = db::query!(
        connection,
        "
        SELECT p.id, p.slug, p.name, CASE WHEN {user.site_admin} THEN 'admin' ELSE m.role END AS role
        FROM projects p LEFT JOIN project_members m ON m.project_id = p.id AND m.user_id = {user.id}
        WHERE p.slug = {slug} AND ({user.site_admin} OR m.user_id IS NOT NULL)
    "
    )
    .select_one()
    .await?
    .ok_or_else(|| laravel::abort(404))?;
    let actual: String = project.try_get("role")?;
    if !matches!((role_level(&actual), role_level(role)), (Some(actual), Some(required)) if actual >= required) {
        return Err(laravel::abort(403));
    }
    Ok(Grant {
        id: project.try_get("id")?,
        slug: project.try_get("slug")?,
        name: project.try_get("name")?,
        role: actual,
        actor_id: user.id,
        is_site_admin: user.site_admin,
    })
}

/// Enforces an active account and the minimum project role, concealing projects from nonmembers.
pub async fn require(request: &Request, slug: &str, role: &str) -> laravel::Result<Value> {
    Ok(grant(request, slug, role).await?.as_json())
}
