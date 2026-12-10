mod history;

use std::collections::{BTreeMap, HashSet};

use laravel::db::{self, FromRow};
use laravel::http::Request;
use laravel::inertia::{self, Page, props};
use serde::Serialize;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::project_auth;

use super::{project_id, project_slug, valid_name};

pub(super) async fn index(request: Request) -> laravel::Result<Page> {
    let actor = project_auth::actor(&request).await?;
    let user = actor["id"]
        .as_i64()
        .ok_or_else(|| laravel::abort_with(500, "Invalid actor ID."))?;
    let site_admin = actor["is_site_admin"].as_bool().unwrap_or_default();
    let rows = db::query!(
        "SELECT p.id,
        (SELECT COUNT(*) FROM scenarios s WHERE s.project_id = p.id AND
            EXISTS (SELECT 1 FROM scenario_revisions r WHERE r.scenario_id = s.id)) AS published,
        (SELECT COUNT(*) FROM runs WHERE project_id = p.id) AS runs,
        latest.id AS latest_id, latest.manifest ->> 'name' AS latest_name,
        CAST(latest.created_at AS TEXT) AS latest_at
        FROM projects p LEFT JOIN runs latest ON latest.id = (
            SELECT id FROM runs WHERE project_id = p.id ORDER BY created_at DESC, id DESC LIMIT 1
        )
        WHERE {site_admin} OR EXISTS (
            SELECT 1 FROM project_members m WHERE m.project_id = p.id AND m.user_id = {user}
        )"
    )
    .select()
    .await?;

    let mut activity = BTreeMap::new();
    for row in rows {
        let id = row.try_get::<String>("id")?;
        activity.insert(id.clone(), json!({
            "id": id, "published": row.try_get::<i64>("published")?, "runs": row.try_get::<i64>("runs")?,
            "latest_id": row.try_get::<Option<String>>("latest_id")?, "latest_name": row.try_get::<Option<String>>("latest_name")?,
            "latest_at": row.try_get::<Option<String>>("latest_at")?,
        }));
    }
    Ok(inertia::render("Projects/Index", props! { activity => activity }))
}

pub(super) async fn show(request: Request) -> laravel::Result<Page> {
    let access = project_auth::require(&request, project_slug(&request)?, "reader").await?;
    let project = project_id(&access)?;
    let role = access["role"].as_str().unwrap_or_default();
    let environments = environments(&project.to_string(), role).await?;
    let scenarios = scenario_list(project, role == "reader").await?;
    let suites = suite_list(project).await?;
    let (runs, pages, sort) = history::page(&request, project, &environments).await?;

    Ok(inertia::render(
        "Projects/Show",
        props! {
            project => access, scenarios => scenarios, suites => suites, environments => environments,
            runs => runs, runPages => pages, runSort => sort,
        },
    ))
}

#[derive(FromRow, Serialize)]
struct ScenarioCard {
    id: String,
    scenario_id: String,
    source: String,
    name: String,
    latest_revision_id: Option<String>,
    updated_at: Option<String>,
}

async fn scenario_list(project: Uuid, reader: bool) -> laravel::Result<Vec<ScenarioCard>> {
    db::query!(
        "SELECT s.id, s.scenario_id, s.source, CASE WHEN {reader} THEN latest.name ELSE s.name END AS name,
        latest.id AS latest_revision_id, CAST(s.updated_at AS TEXT) AS updated_at FROM scenarios s
        LEFT JOIN scenario_revisions latest ON latest.id = (
            SELECT id FROM scenario_revisions WHERE scenario_id = s.id ORDER BY number DESC LIMIT 1
        )
        WHERE s.project_id = {project} AND (NOT {reader} OR latest.id IS NOT NULL)
        ORDER BY name, s.id"
    )
    .select_as()
    .await
}

#[derive(FromRow, Serialize)]
struct SuiteRelease {
    id: String,
    created_at: String,
    version: i64,
}

async fn suite_list(project: Uuid) -> laravel::Result<Vec<Value>> {
    let mut releases: BTreeMap<String, Vec<SuiteRelease>> = BTreeMap::new();
    for row in db::query!(
        "SELECT r.suite_id, r.id, CAST(r.created_at AS TEXT) AS created_at, r.version
        FROM suite_releases r INNER JOIN suites s ON s.id = r.suite_id
        WHERE s.project_id = {project} ORDER BY r.version DESC"
    )
    .select()
    .await?
    {
        releases
            .entry(row.try_get("suite_id")?)
            .or_default()
            .push(SuiteRelease {
                id: row.try_get("id")?,
                created_at: row.try_get("created_at")?,
                version: row.try_get("version")?,
            });
    }

    db::query!("SELECT id, name, members, policy, CAST(created_at AS TEXT) AS created_at,
        CAST(updated_at AS TEXT) AS updated_at FROM suites WHERE project_id = {project} ORDER BY name, id")
        .select().await?.into_iter().map(|row| {
            let id = row.try_get::<String>("id")?;
            let releases = releases.remove(&id).unwrap_or_default();
            let latest = releases.first().map(|release| &release.id);
            Ok(json!({
                "id": id, "project_id": project, "name": row.try_get::<String>("name")?,
                "members": row.try_get::<Value>("members")?, "policy": row.try_get::<Value>("policy")?,
                "created_at": row.try_get::<Option<String>>("created_at")?, "updated_at": row.try_get::<Option<String>>("updated_at")?,
                "releases": releases, "latest_release_id": latest,
            }))
        }).collect()
}

pub async fn environments(project_id: &str, role: &str) -> laravel::Result<Vec<Value>> {
    let project = Uuid::parse_str(project_id).map_err(|_| laravel::abort(404))?;
    if !matches!(role, "author" | "admin") {
        return Ok(Vec::new());
    }
    let admin = role == "admin";
    db::query!("SELECT id, slug, name, authors_can_run, application_version, registry FROM environments
        WHERE project_id = {project} AND ({admin} OR authors_can_run) ORDER BY name")
        .select().await?.into_iter().map(|row| {
            let registry: Value = row.try_get("registry")?;
            Ok(json!({
                "id": row.try_get::<String>("id")?, "slug": row.try_get::<String>("slug")?, "name": row.try_get::<String>("name")?,
                "authors_can_run": row.try_get::<bool>("authors_can_run")?,
                "application_version": row.try_get::<Option<String>>("application_version")?,
                "registered_targets": registry_names(&registry["targets"]),
                "registered_suites": registry_names(&registry["suites"]),
                "registered_judges": registry_names(&registry["judges"]),
            }))
        }).collect()
}

fn registry_names(items: &Value) -> Vec<&str> {
    let names = match items {
        Value::Array(values) => values.iter().filter_map(Value::as_str).collect::<Vec<_>>(),
        Value::Object(values) => values.keys().map(String::as_str).collect::<Vec<_>>(),
        _ => return Vec::new(),
    };
    let mut seen = HashSet::new();
    names
        .into_iter()
        .filter(|name| valid_name(name) && seen.insert(*name))
        .collect()
}
