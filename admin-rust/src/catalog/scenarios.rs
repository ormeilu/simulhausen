use laravel::db::{self, FromRow};
use laravel::http::{Redirect, Request, Response, header};
use laravel::inertia::{self, Page, props};
use serde::Serialize;
use serde_json::{Value, json};
use uuid::Uuid;

use crate::project_auth;

use super::{Format, back, digest, field, invalid, project_id, project_slug, route_uuid, valid_name};

#[derive(FromRow, Serialize)]
struct Scenario {
    id: String,
    project_id: String,
    git_source_id: Option<String>,
    source: String,
    source_key: String,
    scenario_id: String,
    name: String,
    draft_format: Option<String>,
    draft_text: Option<String>,
    draft_version: i64,
    created_at: Option<String>,
    updated_at: Option<String>,
}

#[derive(FromRow, Serialize)]
struct Revision {
    id: String,
    scenario_id: String,
    number: i64,
    name: String,
    format: String,
    sha256: String,
    git_commit: Option<String>,
    git_path: Option<String>,
    created_by: Option<i64>,
    created_at: String,
}

struct Draft<'a> {
    name: &'a str,
    format: Format,
    text: &'a str,
    version: Option<i64>,
}

impl<'a> Draft<'a> {
    fn read(input: &'a Value) -> laravel::Result<Self> {
        Ok(Self {
            name: field(input, "name", 255)?,
            format: input["format"]
                .as_str()
                .and_then(Format::parse)
                .ok_or_else(|| invalid("format", "Choose TOML or JSON."))?,
            text: field(input, "scenario_text", 1_000_000)?,
            version: draft_version(input)?,
        })
    }

    fn selected_id(&self, selected: Option<&str>) -> laravel::Result<String> {
        let cases = self.format.scenarios(self.text)?;
        let selected = selected.or_else(|| (cases.len() == 1).then(|| cases[0].0.as_str()));
        selected
            .filter(|id| cases.iter().any(|(case, _)| case.as_str() == *id))
            .map(str::to_owned)
            .ok_or_else(|| invalid("scenario_text", "The file must contain the selected scenario ID."))
    }
}

fn draft_version(input: &Value) -> laravel::Result<Option<i64>> {
    input
        .get("draft_version")
        .map(|value| {
            value
                .as_i64()
                .or_else(|| value.as_str()?.parse().ok())
                .filter(|version| *version >= 1)
                .ok_or_else(|| invalid("draft_version", "Enter a valid draft version."))
        })
        .transpose()
}

async fn scenario(project: Uuid, scenario: Uuid) -> laravel::Result<Scenario> {
    db::query!(
        "SELECT id, project_id, git_source_id, source, source_key, scenario_id, name,
        draft_format, draft_text, draft_version, CAST(created_at AS TEXT) AS created_at,
        CAST(updated_at AS TEXT) AS updated_at FROM scenarios WHERE project_id = {project} AND id = {scenario}"
    )
    .select_one_as()
    .await?
    .ok_or_else(|| laravel::abort(404))
}

async fn latest_revisions(scenario: Uuid) -> laravel::Result<Vec<Revision>> {
    db::query!(
        "SELECT id, scenario_id, number, name, format, sha256, git_commit, git_path,
        created_by, CAST(created_at AS TEXT) AS created_at
        FROM scenario_revisions WHERE scenario_id = {scenario} ORDER BY number DESC"
    )
    .select_as()
    .await
}

pub(super) async fn reference(request: Request) -> laravel::Result<Page> {
    project_auth::actor(&request).await?;
    Ok(inertia::render("Scenarios/DeclarationReference", ()))
}

pub(super) async fn show(request: Request) -> laravel::Result<Page> {
    let access = project_auth::require(&request, project_slug(&request)?, "reader").await?;
    let project = project_id(&access)?;
    let id = route_uuid(&request, "scenario")?;
    let mut record = scenario(project, id).await?;
    let revisions = latest_revisions(id).await?;
    let latest = revisions.first();
    let role = access["role"].as_str().unwrap_or_default();
    let reader = role == "reader";

    if reader {
        let revision = latest.ok_or_else(|| laravel::abort(404))?;
        record.name.clone_from(&revision.name);
        record.draft_format = None;
        record.draft_text = None;
        record.draft_version = 0;
    }
    let published_text: Option<String> = match (&record.draft_text, latest) {
        (None, Some(revision)) => {
            let revision_id = Uuid::parse_str(&revision.id)?;
            db::query!("SELECT scenario_text FROM scenario_revisions WHERE id = {revision_id}")
                .scalar()
                .await?
        }
        _ => None,
    };
    let mut props = serde_json::to_value(&record)?;
    props["scenario_text"] = json!(record.draft_text.as_ref().or(published_text.as_ref()));
    props["format"] = json!(
        record
            .draft_format
            .as_ref()
            .or_else(|| latest.map(|value| &value.format))
    );
    props["latest_revision_id"] = json!(latest.map(|value| &value.id));
    props["read_only"] = json!(reader || record.source == "git");

    let stable_id = &record.scenario_id;
    let copies = db::query!("SELECT s.id, s.name, s.source, s.git_source_id,
        (SELECT r.name FROM scenario_revisions r WHERE r.scenario_id = s.id ORDER BY r.number DESC LIMIT 1) AS published_name
        FROM scenarios s WHERE s.project_id = {project} AND s.scenario_id = {stable_id} AND s.id <> {id}
        ORDER BY s.name, s.id")
        .select().await?.into_iter().map(|row| {
            let name: Option<String> = if reader { row.try_get("published_name")? } else { Some(row.try_get("name")?) };
            name.map(|name| -> laravel::Result<Value> {
                Ok(json!({
                    "id": row.try_get::<String>("id")?, "name": name,
                    "source": row.try_get::<String>("source")?, "git_source_id": row.try_get::<Option<String>>("git_source_id")?,
                }))
            }).transpose()
        }).collect::<laravel::Result<Vec<_>>>()?.into_iter().flatten().collect::<Vec<_>>();
    let environments = super::environments(&project.to_string(), role).await?;

    Ok(inertia::render(
        "Scenarios/Edit",
        props! {
            project => access, scenario => props, revisions => revisions, copies => copies, environments => environments,
        },
    ))
}

pub(super) async fn store(request: Request) -> laravel::Result<Redirect> {
    let slug = project_slug(&request)?;
    let access = project_auth::require(&request, slug, "author").await?;
    let project = project_id(&access)?;
    let input: Value = request.parse()?;
    let draft = Draft::read(&input)?;
    let selected = match input.get("scenario_id").filter(|value| !value.is_null()) {
        Some(value) => Some(
            value
                .as_str()
                .filter(|id| valid_name(id) && !id.contains(".."))
                .ok_or_else(|| invalid("scenario_id", "Enter a valid scenario ID."))?,
        ),
        None => None,
    };
    let stable_id = draft.selected_id(selected)?;
    let id = Uuid::new_v4();
    let name = draft.name;
    let format = draft.format.name();
    let text = draft.text;
    let inserted = db::query!("INSERT INTO scenarios
        (id, project_id, source, source_key, scenario_id, name, draft_format, draft_text, draft_version, created_at, updated_at)
        VALUES ({id}, {project}, 'admin', 'admin', {stable_id}, {name}, {format}, {text}, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT (project_id, source_key, scenario_id) DO NOTHING").statement().await?;
    if inserted.rows_affected() == 0 {
        return Err(invalid("scenario_id", "An admin scenario already uses this ID."));
    }
    Ok(Redirect::to(format!("/projects/{slug}/scenarios/{id}")).status(303))
}

async fn editable(project: Uuid, id: Uuid, expected: Option<i64>) -> laravel::Result<Scenario> {
    // A write first reserves the SQLite writer and locks this scenario in PostgreSQL.
    db::query!("UPDATE scenarios SET draft_version = draft_version WHERE project_id = {project} AND id = {id}")
        .update()
        .await?;
    let current = scenario(project, id).await?;
    if current.source != "admin" {
        return Err(laravel::abort_with(403, "Git scenarios are read-only."));
    }
    if expected.is_some_and(|version| version != current.draft_version) {
        return Err(invalid(
            "draft_version",
            "Reload the draft before editing or publishing.",
        ));
    }
    Ok(current)
}

pub(super) async fn update(request: Request) -> laravel::Result<Redirect> {
    let access = project_auth::require(&request, project_slug(&request)?, "author").await?;
    let project = project_id(&access)?;
    let id = route_uuid(&request, "scenario")?;
    let input: Value = request.parse()?;
    let draft = Draft::read(&input)?;
    let name = draft.name;
    let format = draft.format.name();
    let text = draft.text;

    db::transaction_with_attempts(5, async |_| {
        let current = editable(project, id, draft.version).await?;
        draft.selected_id(Some(&current.scenario_id))?;
        let version = current.draft_version;
        let changed = db::query!(
            "UPDATE scenarios SET name = {name}, draft_format = {format}, draft_text = {text},
            draft_version = draft_version + 1, updated_at = CURRENT_TIMESTAMP
            WHERE project_id = {project} AND id = {id} AND draft_version = {version}"
        )
        .statement()
        .await?;
        if changed.rows_affected() != 1 {
            return Err(invalid(
                "draft_version",
                "Reload the draft before editing or publishing.",
            ));
        }
        Ok(())
    })
    .await?;

    Ok(back(request.path(), "Draft saved."))
}

pub(super) async fn publish(request: Request) -> laravel::Result<Redirect> {
    let slug = project_slug(&request)?;
    let access = project_auth::require(&request, slug, "author").await?;
    let project = project_id(&access)?;
    let id = route_uuid(&request, "scenario")?;
    let input: Value = request.parse()?;
    let expected = draft_version(&input)?;
    let actor = access["actor_id"]
        .as_i64()
        .ok_or_else(|| laravel::abort_with(500, "Project access returned an invalid actor ID."))?;
    db::transaction_with_attempts(5, async |_| {
        let current = editable(project, id, expected).await?;
        let (Some(text), Some(format)) = (current.draft_text, current.draft_format) else {
            return Err(laravel::abort_with(422, "This scenario has no draft."));
        };
        let latest = db::query!(
            "SELECT name, format, sha256 FROM scenario_revisions
            WHERE scenario_id = {id} ORDER BY number DESC LIMIT 1"
        )
        .select_one()
        .await?;
        let sha256 = digest(&text);
        let name = current.name;
        if let Some(latest) = latest
            && latest.try_get::<String>("sha256")? == sha256
            && latest.try_get::<String>("format")? == format
            && latest.try_get::<String>("name")? == name
        {
            return Ok(());
        }
        published_record(id, &name, &format, &text, &sha256, Some(actor), None).await?;
        Ok(())
    })
    .await?;

    Ok(back(&format!("/projects/{slug}/scenarios/{id}"), "Revision published."))
}

pub(super) async fn published_record(
    scenario: Uuid,
    name: &str,
    format: &str,
    text: &str,
    sha256: &str,
    actor: Option<i64>,
    git: Option<(&str, &str)>,
) -> laravel::Result<()> {
    // All callers hold the write lock for this revision sequence.
    let revision = Uuid::new_v4();
    let (commit, path) = git.unzip();
    db::query!(
        "INSERT INTO scenario_revisions
        (id, scenario_id, number, name, format, scenario_text, sha256, created_by, git_commit, git_path, created_at)
        SELECT {revision}, {scenario}, COALESCE(MAX(number), 0) + 1, {name}, {format}, {text}, {sha256},
            {actor}, {commit}, {path}, CURRENT_TIMESTAMP FROM scenario_revisions WHERE scenario_id = {scenario}"
    )
    .insert()
    .await?;
    Ok(())
}

#[laravel::query]
struct ExportQuery {
    revision: Option<String>,
    draft: Option<String>,
}

pub(super) async fn export(request: Request) -> laravel::Result<Response> {
    let access = project_auth::require(&request, project_slug(&request)?, "reader").await?;
    let project = project_id(&access)?;
    let id = route_uuid(&request, "scenario")?;
    let query = request.query::<ExportQuery>().await?;
    let revision = query.revision.as_deref().filter(|value| !value.is_empty());
    if revision.is_some_and(|value| Uuid::parse_str(value).is_err()) {
        return Err(invalid("revision", "Choose a valid scenario revision."));
    }
    let draft = match query.draft.as_deref() {
        None | Some("0") => false,
        Some("1") => true,
        _ => return Err(invalid("draft", "Choose whether to export the draft.")),
    };
    if draft && access["role"] == "reader" {
        return Err(laravel::abort(403));
    }
    let snapshot = scenario_snapshot(&project.to_string(), &id.to_string(), revision, draft).await?;
    let stable_id = snapshot["scenario_id"].as_str().unwrap_or_default();
    let format = snapshot["format"].as_str().unwrap_or_default();
    let text = snapshot["scenario_text"]
        .as_str()
        .unwrap_or_default()
        .as_bytes()
        .to_vec();
    Ok(Response::new(text)
        .with_header(header::CONTENT_TYPE, "application/octet-stream")
        .with_header(
            header::CONTENT_DISPOSITION,
            format!("attachment; filename=\"{stable_id}.{format}\""),
        )
        .with_header(header::X_CONTENT_TYPE_OPTIONS, "nosniff"))
}

pub async fn scenario_snapshot(
    project_id: &str,
    scenario_id: &str,
    revision: Option<&str>,
    draft: bool,
) -> laravel::Result<Value> {
    let project = Uuid::parse_str(project_id).map_err(|_| laravel::abort(404))?;
    let id = Uuid::parse_str(scenario_id).map_err(|_| laravel::abort(404))?;
    let record = scenario(project, id).await?;

    if draft {
        let (Some(text), Some(format)) = (record.draft_text, record.draft_format) else {
            return Err(laravel::abort_with(422, "This scenario has no draft."));
        };
        return Ok(json!({
            "scenario": record.id, "scenario_id": record.scenario_id, "name": record.name,
            "source": "admin", "revision": format!("draft:{}:{}", record.id, record.draft_version),
            "format": format, "scenario_text": text, "scenario_sha256": digest(&text),
        }));
    }

    let revision_id = revision
        .map(Uuid::parse_str)
        .transpose()
        .map_err(|_| laravel::abort(404))?;
    let revision = db::query!(
        "SELECT id, name, format, scenario_text, sha256, git_commit, git_path
        FROM scenario_revisions WHERE scenario_id = {id} AND (CAST({revision_id} AS TEXT) IS NULL OR id = {revision_id})
        ORDER BY number DESC LIMIT 1"
    )
    .select_one()
    .await?
    .ok_or_else(|| laravel::abort_with(404, "Scenario revision does not exist."))?;

    Ok(json!({
        "scenario": record.id, "scenario_id": record.scenario_id, "name": revision.try_get::<String>("name")?,
        "source": record.source, "git_source_id": record.git_source_id,
        "git_commit": revision.try_get::<Option<String>>("git_commit")?, "git_path": revision.try_get::<Option<String>>("git_path")?,
        "revision": revision.try_get::<String>("id")?, "format": revision.try_get::<String>("format")?,
        "scenario_text": revision.try_get::<String>("scenario_text")?, "scenario_sha256": revision.try_get::<String>("sha256")?,
    }))
}
