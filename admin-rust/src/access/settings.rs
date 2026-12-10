use std::collections::BTreeSet;

use laravel::db;
use laravel::inertia::{self, Page, props};
use laravel::prelude::*;
use laravel::time::Timestamp;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::project_auth;

use super::{accounts::lock_project, invalid, oidc, passwords, registry, secret_response};

const OPERATIONS: [&str; 3] = ["execute", "repeat", "regrade"];

pub(super) async fn show(Params(slug): Params<String>, request: Request) -> laravel::Result<Page> {
    let grant = project_auth::grant(&request, &slug, "admin").await?;
    let project_id = grant.id;
    let members = db::query!("
        SELECT u.id, u.name, u.email, m.role, u.site_admin, u.disabled_at,
            EXISTS (SELECT 1 FROM oidc_identities o WHERE o.user_id = u.id) AS oidc,
            (u.password IS NOT NULL) AS password_set
        FROM users u JOIN project_members m ON m.user_id = u.id
        WHERE m.project_id = {project_id} ORDER BY u.email
    ").select().await?.into_iter().map(|row| {
        let oidc: bool = row.try_get("oidc")?;
        let password: bool = row.try_get("password_set")?;
        Ok::<_, laravel::Error>(json!({
            "id": row.try_get::<i64>("id")?, "name": row.try_get::<String>("name")?,
            "email": row.try_get::<String>("email")?, "role": row.try_get::<String>("role")?,
            "site_admin": row.try_get::<bool>("site_admin")?, "disabled_at": row.try_get::<Option<Timestamp>>("disabled_at")?,
            "account_type": if oidc { "oidc" } else { "local" }, "password_set": !oidc && password,
        }))
    }).collect::<laravel::Result<Vec<_>>>()?;
    let environments = db::query!(
        "
        SELECT id, slug, name, authors_can_run, application_version, registry
        FROM environments WHERE project_id = {project_id} ORDER BY name
    "
    )
    .select()
    .await?
    .into_iter()
    .map(|row| {
        Ok::<_, laravel::Error>(json!({
            "id": row.try_get::<Uuid>("id")?.to_string(), "name": row.try_get::<String>("name")?,
            "slug": row.try_get::<String>("slug")?, "authors_can_run": row.try_get::<bool>("authors_can_run")?,
            "application_version": row.try_get::<Option<String>>("application_version")?,
            "registry_aliases": registry::describe(&row.try_get::<db::Json<Value>>("registry")?.0),
        }))
    })
    .collect::<laravel::Result<Vec<_>>>()?;
    let runners = db::query!("
        SELECT r.id, r.name, r.environment_id, e.slug AS environment, r.operations, r.last_contact_at, r.revoked_at
        FROM runners r JOIN environments e ON e.id = r.environment_id AND e.project_id = r.project_id
        WHERE r.project_id = {project_id} ORDER BY r.name
    ").select().await?.into_iter().map(|row| {
        Ok::<_, laravel::Error>(json!({
            "id": row.try_get::<Uuid>("id")?.to_string(), "name": row.try_get::<String>("name")?,
            "environment_id": row.try_get::<Uuid>("environment_id")?.to_string(), "environment": row.try_get::<String>("environment")?,
            "operations": row.try_get::<db::Json<Value>>("operations")?.0,
            "last_contact_at": row.try_get::<Option<Timestamp>>("last_contact_at")?, "revoked_at": row.try_get::<Option<Timestamp>>("revoked_at")?,
        }))
    }).collect::<laravel::Result<Vec<_>>>()?;
    let git_sources =
        db::query!("SELECT id, name, repository FROM git_sources WHERE project_id = {project_id} ORDER BY name")
            .select()
            .await?
            .into_iter()
            .map(|row| {
                Ok::<_, laravel::Error>(json!({
                    "id": row.try_get::<Uuid>("id")?.to_string(), "name": row.try_get::<String>("name")?,
                    "repository": row.try_get::<String>("repository")?,
                }))
            })
            .collect::<laravel::Result<Vec<_>>>()?;
    Ok(inertia::render(
        "Projects/Settings",
        props! {
            project => grant.as_json(), members, environments, runners, gitSources => git_sources,
            canCreateAccounts => grant.is_site_admin, oidcEnabled => oidc::enabled(), oidcCallback => oidc::callback_url(),
        },
    ))
}

fn saved(slug: &str, section: &str, message: &str) -> Redirect {
    Redirect::to(format!("/projects/{slug}/settings#{section}"))
        .status(303)
        .with("status", message)
}

fn validate_text(value: &str, max: usize, field: &str) -> laravel::Result<()> {
    if value.trim().is_empty() || value.chars().count() > max || value.contains('\0') {
        return Err(invalid(field, format!("Enter a value of at most {max} characters.")));
    }
    Ok(())
}

#[laravel::input]
struct Environment {
    slug: String,
    name: String,
    authors_can_run: bool,
    application_version: Option<String>,
    registry: Option<Value>,
    registry_aliases: Option<Value>,
}

pub(super) async fn create_environment(Params(slug): Params<String>, request: Request) -> laravel::Result<Redirect> {
    save_environment(&request, &slug, None).await
}

pub(super) async fn update_environment(
    Params((slug, environment)): Params<(String, Uuid)>,
    request: Request,
) -> laravel::Result<Redirect> {
    save_environment(&request, &slug, Some(environment)).await
}

async fn save_environment(
    request: &Request,
    project_slug: &str,
    environment: Option<Uuid>,
) -> laravel::Result<Redirect> {
    let project_id = project_auth::grant(request, project_slug, "admin").await?.id;
    let Environment {
        slug,
        name,
        authors_can_run,
        application_version,
        registry,
        registry_aliases,
    } = request.parse()?;
    if slug.len() > 100
        || !slug.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        || !slug
            .bytes()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'-')
    {
        return Err(invalid(
            "slug",
            "Use lowercase letters, digits and hyphens, starting with a letter or digit.",
        ));
    }
    validate_text(&name, 255, "name")?;
    if let Some(version) = &application_version {
        validate_text(version, 255, "application_version")?;
    }
    if registry.is_some() && registry_aliases.is_some() {
        return Err(invalid(
            "registry_aliases",
            "Submit registry metadata or alias edits separately.",
        ));
    }
    if registry.as_ref().is_some_and(|registry| {
        registry.as_array().is_none_or(|array| array.len() > 100)
            && registry.as_object().is_none_or(|object| object.len() > 100)
    }) {
        return Err(invalid(
            "registry",
            "Enter a registry object or list of up to 100 entries.",
        ));
    }
    db::transaction_with_attempts(5, async |tx| {
        lock_project(tx, project_id).await?;
        let current = if let Some(id) = environment {
            let row = db::query!(tx, "SELECT slug, registry FROM environments WHERE project_id = {project_id} AND id = {id}")
                .select_one().await?.ok_or_else(|| laravel::abort(404))?;
            if row.try_get::<String>("slug")? != slug {
                return Err(invalid("slug", "Environment slugs are fixed after creation."));
            }
            Some(row.try_get::<db::Json<Value>>("registry")?.0)
        } else {
            let exists = db::query!(tx, "SELECT id FROM environments WHERE project_id = {project_id} AND slug = {slug}")
                .select_one().await?.is_some();
            if exists {
                return Err(invalid("slug", "An environment already uses this slug."));
            }
            None
        };
        let registry = db::Json(match &registry {
            Some(registry) => registry.clone(),
            None => registry::merge(current.unwrap_or_else(|| json!({})), registry_aliases.clone())?,
        });
        let now = laravel::now();
        if let Some(id) = environment {
            db::query!(tx, "
                UPDATE environments SET name = {name}, authors_can_run = {authors_can_run}, registry = {registry},
                    application_version = {application_version}, updated_at = {now}
                WHERE project_id = {project_id} AND id = {id}
            ").update().await?;
        } else {
            let id = Uuid::new_v4();
            db::query!(tx, "
                INSERT INTO environments (id, project_id, slug, name, authors_can_run, registry, application_version, created_at, updated_at)
                VALUES ({id}, {project_id}, {slug}, {name}, {authors_can_run}, {registry}, {application_version}, {now}, {now})
            ").insert().await?;
        }
        Ok(())
    }).await?;
    Ok(saved(project_slug, "execution", "Environment saved."))
}

#[laravel::input]
struct Runner {
    name: String,
    environment: String,
    operations: Option<Vec<String>>,
}

#[laravel::input]
struct Operations {
    operations: Vec<String>,
}

fn operation_set(operations: Vec<String>) -> laravel::Result<db::Json<Value>> {
    if operations.is_empty()
        || operations.len() > OPERATIONS.len()
        || operations
            .iter()
            .any(|operation| !OPERATIONS.contains(&operation.as_str()))
        || operations.iter().collect::<BTreeSet<_>>().len() != operations.len()
    {
        return Err(invalid("operations", "Choose one or more distinct runner operations."));
    }
    Ok(db::Json(json!(operations)))
}

pub(super) async fn create_runner(Params(slug): Params<String>, request: Request) -> laravel::Result<Response> {
    let project_id = project_auth::grant(&request, &slug, "admin").await?.id;
    let Runner {
        name,
        environment,
        operations,
    } = request.parse()?;
    validate_text(&name, 255, "name")?;
    let operations = operation_set(operations.unwrap_or_else(|| vec!["execute".into()]))?;
    let environment_id =
        db::query!("SELECT id FROM environments WHERE project_id = {project_id} AND slug = {environment}")
            .scalar::<Uuid>()
            .await?
            .ok_or_else(|| invalid("environment", "Choose an environment in this project."))?;
    let id = Uuid::new_v4();
    let token = passwords::token()?;
    let digest = passwords::token_hash(&token);
    let now = laravel::now();
    db::query!(
        "
        INSERT INTO runners (id, project_id, environment_id, name, token_hash, operations, created_at, updated_at)
        VALUES ({id}, {project_id}, {environment_id}, {name}, {digest}, {operations}, {now}, {now})
    "
    )
    .insert()
    .await?;
    Ok(secret_response(
        json!({ "runnerToken": token, "status": "Runner registered." }),
    ))
}

pub(super) async fn update_operations(
    Params((slug, id)): Params<(String, Uuid)>,
    request: Request,
) -> laravel::Result<Redirect> {
    let project_id = project_auth::grant(&request, &slug, "admin").await?.id;
    let Operations { operations } = request.parse()?;
    let operations = operation_set(operations)?;
    let now = laravel::now();
    let updated = db::query!(
        "
        UPDATE runners SET operations = {operations}, updated_at = {now} WHERE project_id = {project_id} AND id = {id}
    "
    )
    .update()
    .await?;
    require_runner(updated)?;
    Ok(saved(&slug, "execution", "Runner operations updated."))
}

pub(super) async fn rotate_runner(
    Params((slug, id)): Params<(String, Uuid)>,
    request: Request,
) -> laravel::Result<Response> {
    let project_id = project_auth::grant(&request, &slug, "admin").await?.id;
    let token = passwords::token()?;
    let digest = passwords::token_hash(&token);
    let now = laravel::now();
    let updated = db::query!("
        UPDATE runners SET token_hash = {digest}, revoked_at = NULL, updated_at = {now} WHERE project_id = {project_id} AND id = {id}
    ").update().await?;
    require_runner(updated)?;
    Ok(secret_response(
        json!({ "runnerToken": token, "status": "Runner token rotated." }),
    ))
}

pub(super) async fn revoke_runner(
    Params((slug, id)): Params<(String, Uuid)>,
    request: Request,
) -> laravel::Result<Redirect> {
    let project_id = project_auth::grant(&request, &slug, "admin").await?.id;
    let now = laravel::now();
    let updated = db::query!(
        "
        UPDATE runners SET revoked_at = {now} WHERE project_id = {project_id} AND id = {id}
    "
    )
    .update()
    .await?;
    require_runner(updated)?;
    Ok(saved(&slug, "execution", "Runner token revoked."))
}

fn require_runner(updated: u64) -> laravel::Result<()> {
    if updated == 0 {
        return Err(laravel::abort(404));
    }
    Ok(())
}

#[laravel::input]
struct GitSource {
    name: String,
    repository: String,
}

pub(super) async fn create_git_source(Params(slug): Params<String>, request: Request) -> laravel::Result<Redirect> {
    let project_id = project_auth::grant(&request, &slug, "admin").await?.id;
    let GitSource { name, repository } = request.parse()?;
    validate_text(&name, 255, "name")?;
    validate_text(&repository, 1000, "repository")?;
    let id = Uuid::new_v4();
    let now = laravel::now();
    let inserted = db::query!(
        "
        INSERT INTO git_sources (id, project_id, name, repository, created_at, updated_at)
        VALUES ({id}, {project_id}, {name}, {repository}, {now}, {now}) ON CONFLICT (project_id, name) DO NOTHING
    "
    )
    .insert()
    .await?;
    if inserted.rows_affected() == 0 {
        return Err(invalid("name", "A Git source already uses this name."));
    }
    Ok(saved(&slug, "repositories", "Git source registered."))
}
