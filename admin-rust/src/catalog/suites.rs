use std::collections::HashSet;

use laravel::db;
use laravel::http::{Redirect, Request, Response, header};
use serde_json::{Value, json};
use uuid::Uuid;

use crate::project_auth;
use crate::suite_policy::validate_policy;

use super::{back, digest, field, invalid, project_id, project_slug, route_uuid, scenario_snapshot};

pub(super) async fn store(request: Request) -> laravel::Result<Redirect> {
    let slug = project_slug(&request)?;
    let access = project_auth::require(&request, slug, "author").await?;
    let project = project_id(&access)?;
    let input: Value = request.parse()?;
    let name = field(&input, "name", 255)?;
    let id = Uuid::new_v4();
    let empty = json!([]);
    db::query!(
        "INSERT INTO suites (id, project_id, name, members, policy, created_at, updated_at)
        VALUES ({id}, {project}, {name}, {empty}, {empty}, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    .insert()
    .await?;
    Ok(back(&format!("/projects/{slug}"), "Suite created."))
}

pub(super) async fn update(request: Request) -> laravel::Result<Redirect> {
    let slug = project_slug(&request)?;
    let access = project_auth::require(&request, slug, "author").await?;
    let project = project_id(&access)?;
    let suite = route_uuid(&request, "suite")?;
    let input: Value = request.parse()?;
    let name = field(&input, "name", 255)?;
    let members = input["members"]
        .as_array()
        .ok_or_else(|| invalid("members", "Suite members must be a list."))?;
    let mut seen = HashSet::new();
    for (index, member) in members.iter().enumerate() {
        let path = format!("members.{index}");
        if !member
            .as_object()
            .is_some_and(|object| object.keys().all(|key| matches!(key.as_str(), "scenario" | "revision")))
        {
            return Err(invalid(&path, "Choose a scenario and an optional revision."));
        }
        member["scenario"]
            .as_str()
            .and_then(|value| Uuid::parse_str(value).ok())
            .filter(|id| seen.insert(*id))
            .ok_or_else(|| {
                invalid(
                    &format!("{path}.scenario"),
                    "Choose a different scenario for each member.",
                )
            })?;
        if !member["revision"].is_null()
            && member["revision"]
                .as_str()
                .is_none_or(|value| Uuid::parse_str(value).is_err())
        {
            return Err(invalid(
                &format!("{path}.revision"),
                "Choose a valid scenario revision.",
            ));
        }
    }

    db::transaction_with_attempts(5, async |_| {
        lock_suite(project, suite).await?;
        let old_policy: Value = db::query!("SELECT policy FROM suites WHERE id = {suite}")
            .scalar()
            .await?
            .ok_or_else(|| laravel::abort(404))?;
        let policy = input.get("policy").unwrap_or(&old_policy);
        let mut cases = Vec::with_capacity(members.len());
        for member in members {
            let id = member["scenario"]
                .as_str()
                .and_then(|value| Uuid::parse_str(value).ok())
                .ok_or_else(|| invalid("members", "Choose published scenarios."))?;
            let revision = member["revision"].as_str().map(Uuid::parse_str).transpose()?;
            let stable_id: String = db::query!(
                "SELECT s.scenario_id FROM scenarios s
                WHERE s.project_id = {project} AND s.id = {id} AND EXISTS (
                    SELECT 1 FROM scenario_revisions r WHERE r.scenario_id = s.id
                    AND (CAST({revision} AS TEXT) IS NULL OR r.id = {revision})
                )"
            )
            .scalar()
            .await?
            .ok_or_else(|| laravel::abort(404))?;
            cases.push((id.to_string(), stable_id));
        }
        validate_policy(policy, &cases)?;
        let members = &input["members"];
        db::query!(
            "UPDATE suites SET name = {name}, members = {members}, policy = {policy}, updated_at = CURRENT_TIMESTAMP
            WHERE project_id = {project} AND id = {suite}"
        )
        .update()
        .await?;
        Ok(())
    })
    .await?;

    Ok(back(&format!("/projects/{slug}"), "Suite saved."))
}

async fn lock_suite(project: Uuid, suite: Uuid) -> laravel::Result<()> {
    // Update before reading so SQLite has the write lock and PostgreSQL serializes edits and publishes.
    let locked = db::query!("UPDATE suites SET updated_at = updated_at WHERE project_id = {project} AND id = {suite}")
        .update()
        .await?;
    if locked == 0 {
        return Err(laravel::abort(404));
    }
    Ok(())
}

pub(super) async fn publish(request: Request) -> laravel::Result<Redirect> {
    let slug = project_slug(&request)?;
    let access = project_auth::require(&request, slug, "author").await?;
    let project = project_id(&access)?;
    let suite = route_uuid(&request, "suite")?;

    db::transaction_with_attempts(5, async |_| {
        lock_suite(project, suite).await?;
        let record =
            db::query!("SELECT name, members, policy FROM suites WHERE project_id = {project} AND id = {suite}")
                .select_one()
                .await?
                .ok_or_else(|| laravel::abort(404))?;
        let members: Vec<Value> = record
            .try_get::<Value>("members")?
            .as_array()
            .filter(|members| !members.is_empty())
            .cloned()
            .ok_or_else(|| invalid("suite", "Select published scenarios for this suite."))?;
        let scenarios = snapshots(project, &members).await?;
        let release = Uuid::new_v4();
        let version: i64 =
            db::query!("SELECT COALESCE(MAX(version), 0) + 1 FROM suite_releases WHERE suite_id = {suite}")
                .scalar()
                .await?
                .unwrap_or(1);
        let manifest = json!({
            "version": 1, "suite": suite, "release": release, "release_version": version,
            "name": record.try_get::<String>("name")?, "policy": record.try_get::<Value>("policy")?,
            "scenarios": scenarios,
        });
        db::query!(
            "INSERT INTO suite_releases (id, suite_id, version, manifest, created_at)
            VALUES ({release}, {suite}, {version}, {manifest}, CURRENT_TIMESTAMP)"
        )
        .insert()
        .await?;
        Ok(())
    })
    .await?;

    Ok(back(&format!("/projects/{slug}"), "Suite published."))
}

async fn snapshots(project: Uuid, members: &[Value]) -> laravel::Result<Vec<Value>> {
    let project = project.to_string();
    let mut snapshots = Vec::with_capacity(members.len());
    for member in members {
        let id = member["scenario"]
            .as_str()
            .ok_or_else(|| invalid("members", "Choose published scenarios."))?;
        snapshots.push(scenario_snapshot(&project, id, member["revision"].as_str(), false).await?);
    }
    Ok(snapshots)
}

pub(super) async fn manifest(request: Request) -> laravel::Result<Response> {
    let access = project_auth::require(&request, project_slug(&request)?, "reader").await?;
    download(
        project_id(&access)?,
        route_uuid(&request, "suite")?,
        route_uuid(&request, "release")?,
    )
    .await
}

pub(super) async fn ci_manifest(request: Request) -> laravel::Result<Response> {
    let slug = project_slug(&request)?;
    let suite = route_uuid(&request, "suite")?;
    let release = route_uuid(&request, "release")?;
    let token = request
        .bearer_token()
        .filter(|token| {
            token.len() == 64
                && token
                    .bytes()
                    .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
        })
        .ok_or_else(|| laravel::abort(401))?;
    let hash = digest(token);
    let authorized = db::query!(
        "SELECT p.id, p.slug FROM suite_manifest_tokens t
        INNER JOIN projects p ON t.project_id = p.id WHERE t.token_hash = {hash}"
    )
    .select_one()
    .await?
    .ok_or_else(|| laravel::abort(401))?;
    if authorized.try_get::<String>("slug")? != slug {
        return Err(laravel::abort(404));
    }
    download(authorized.try_get("id")?, suite, release).await
}

async fn download(project: Uuid, suite: Uuid, release: Uuid) -> laravel::Result<Response> {
    // The existing PostgreSQL column is JSON, and SQLite stores it as text.
    let manifest: String = db::query!(
        "SELECT CAST(r.manifest AS TEXT)
        FROM suite_releases r INNER JOIN suites s ON r.suite_id = s.id
        WHERE s.project_id = {project} AND s.id = {suite} AND r.id = {release}"
    )
    .scalar()
    .await?
    .ok_or_else(|| laravel::abort(404))?;
    Ok(Response::new(manifest.into_bytes())
        .with_header(header::CONTENT_TYPE, "application/json")
        .with_header(
            header::CONTENT_DISPOSITION,
            format!("attachment; filename=\"suite-{release}.json\""),
        )
        .with_header(header::CACHE_CONTROL, "private, no-store"))
}
