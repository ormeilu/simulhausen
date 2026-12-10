use laravel::db::{self, AnyRow};
use laravel::prelude::*;
use laravel::str::Uuid;
use laravel::validation::InvalidInput;
use serde_json::{Value, json};

pub(super) struct Scope {
    project: Value,
    id: Uuid,
}

impl Scope {
    pub(super) async fn require(request: &Request, minimum_role: &str) -> laravel::Result<Self> {
        let slug = request.route("project").or_abort(404)?;
        let mut bytes = slug.bytes();
        let slug_char = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit();
        if slug.len() > 100
            || !bytes.next().is_some_and(slug_char)
            || !bytes.all(|byte| slug_char(byte) || byte == b'-')
        {
            return Err(laravel::abort(404));
        }
        let project = crate::project_auth::require(request, slug, minimum_role).await?;
        Ok(Self {
            id: stored_uuid(&project, "id")?,
            project,
        })
    }

    pub(super) fn project(&self) -> Value {
        json!({
            "id": self.id, "slug": self.slug(), "name": self.project["name"], "role": self.role(),
        })
    }

    pub(super) fn id(&self) -> Uuid {
        self.id
    }

    pub(super) fn slug(&self) -> &str {
        self.project["slug"].as_str().unwrap_or_default()
    }

    pub(super) fn role(&self) -> &str {
        self.project["role"].as_str().unwrap_or_default()
    }

    pub(super) fn actor_id(&self) -> laravel::Result<i64> {
        self.project["actor_id"].as_i64().or_abort(500)
    }

    pub(super) fn run_url(&self, run: Uuid) -> String {
        format!("/projects/{}/runs/{run}", self.slug())
    }
}

pub(super) fn route_id(request: &Request, name: &str) -> laravel::Result<Uuid> {
    let raw = request.route(name).or_abort(404)?;
    let id = Uuid::try_parse(raw).map_err(|_| laravel::abort(404))?;
    if id.to_string() != raw {
        return Err(laravel::abort(404));
    }
    Ok(id)
}

pub(super) fn stored_uuid(value: &Value, key: &str) -> laravel::Result<Uuid> {
    value[key]
        .as_str()
        .and_then(|id| Uuid::try_parse(id).ok())
        .or_abort(500)
}

pub(super) fn invalid(field: &str, message: impl Into<String>) -> laravel::Error {
    InvalidInput::new().with(field, message).into()
}

pub(super) fn query_field(request: &Request, field: &str) -> Option<String> {
    url::form_urlencoded::parse(request.uri().query()?.as_bytes())
        .filter(|(key, _)| key == field)
        .last()
        .map(|(_, value)| value.trim().to_owned())
}

pub(super) fn query_uuid(request: &Request, field: &str) -> laravel::Result<Option<Uuid>> {
    query_field(request, field)
        .map(|value| {
            Uuid::try_parse(&value)
                .ok()
                .filter(|_| value.len() == 36)
                .ok_or_else(|| invalid(field, "Use a valid UUID."))
        })
        .transpose()
}

pub(super) fn required_query_uuid(request: &Request, field: &str) -> laravel::Result<Uuid> {
    query_uuid(request, field)?.ok_or_else(|| invalid(field, "This field is required."))
}

pub(super) fn valid_alias(name: &str) -> bool {
    let mut bytes = name.bytes();
    name.len() <= 100
        && bytes.next().is_some_and(|first| first.is_ascii_alphanumeric())
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
}

pub(super) fn array(value: &Value) -> &[Value] {
    value.as_array().map_or(&[], Vec::as_slice)
}

pub(super) fn read_json(row: &AnyRow, column: &str) -> laravel::Result<Value> {
    Ok(row
        .try_get::<Option<db::Json<Value>>>(column)?
        .map_or(Value::Null, |value| value.0))
}

pub(super) async fn run(project: Uuid, id: Uuid) -> laravel::Result<Value> {
    let row = db::query!(
        "SELECT id, environment_id, CAST(created_at AS TEXT) AS created_at, manifest FROM runs
         WHERE project_id = {project} AND id = {id}"
    )
    .select_one()
    .await?
    .or_abort(404)?;
    Ok(json!({
        "id": row.try_get::<Uuid>("id")?,
        "environment_id": row.try_get::<Uuid>("environment_id")?,
        "created_at": row.try_get::<Option<String>>("created_at")?,
        "manifest": read_json(&row, "manifest")?,
    }))
}

pub(super) async fn manifest(project: Uuid, id: Uuid) -> laravel::Result<String> {
    db::query!("SELECT CAST(manifest AS TEXT) AS manifest FROM runs WHERE project_id = {project} AND id = {id}")
        .select_one()
        .await?
        .or_abort(404)?
        .try_get("manifest")
}

pub(super) async fn jobs(project: Uuid, run: Uuid) -> laravel::Result<Vec<Value>> {
    db::query!(
        "SELECT j.*, CAST(j.claimed_at AS TEXT) AS claimed, CAST(j.finished_at AS TEXT) AS finished,
                CAST(r.last_contact_at AS TEXT) AS last_contact_at
         FROM jobs j LEFT JOIN runners r ON r.id = j.runner_id
         WHERE j.project_id = {project} AND j.run_id = {run}
         ORDER BY j.scenario_id, j.case_id, j.attempt"
    )
    .select()
    .await?
    .iter()
    .map(read_job)
    .collect()
}

pub(super) async fn job(project: Uuid, id: Uuid, run: Option<Uuid>) -> laravel::Result<Value> {
    find_job(project, id, run).await?.or_abort(404)
}

pub(super) async fn find_job(project: Uuid, id: Uuid, run: Option<Uuid>) -> laravel::Result<Option<Value>> {
    db::query!(
        "SELECT jobs.*, CAST(claimed_at AS TEXT) AS claimed, CAST(finished_at AS TEXT) AS finished,
                CAST(NULL AS TEXT) AS last_contact_at
         FROM jobs WHERE project_id = {project} AND id = {id} AND (CAST({run} AS TEXT) IS NULL OR run_id = {run})"
    )
    .select_one()
    .await?
    .as_ref()
    .map(read_job)
    .transpose()
}

fn read_job(row: &AnyRow) -> laravel::Result<Value> {
    Ok(json!({
        "id": row.try_get::<Uuid>("id")?,
        "run_id": row.try_get::<Uuid>("run_id")?,
        "scenario_id": row.try_get::<String>("scenario_id")?,
        "case_id": row.try_get::<Option<String>>("case_id")?,
        "attempt": row.try_get::<i64>("attempt")?,
        "status": row.try_get::<String>("status")?,
        "operation": row.try_get::<String>("operation")?,
        "payload": read_json(row, "payload")?,
        "reason": row.try_get::<Option<String>>("reason")?,
        "claimed_at": row.try_get::<Option<String>>("claimed")?,
        "finished_at": row.try_get::<Option<String>>("finished")?,
        "last_contact_at": row.try_get::<Option<String>>("last_contact_at")?,
        "finish_metadata": read_json(row, "finish_metadata")?,
    }))
}

pub(super) async fn source_run(project: Uuid, source_job: Uuid) -> laravel::Result<Option<Uuid>> {
    db::query!("SELECT run_id FROM jobs WHERE project_id = {project} AND id = {source_job}")
        .select_one()
        .await?
        .map(|row| row.try_get("run_id"))
        .transpose()
}

pub(super) async fn reuses_transcript(project: Uuid, source: Uuid, child: Uuid) -> laravel::Result<bool> {
    Ok(db::query!(
        "SELECT 1 FROM job_artifacts original
         JOIN jobs source_job ON source_job.id = original.job_id AND source_job.project_id = {project}
         JOIN job_artifacts retained ON retained.sha256 = original.sha256 AND retained.size = original.size
         JOIN jobs child_job ON child_job.id = retained.job_id AND child_job.project_id = {project}
         WHERE original.job_id = {source} AND original.name = 'transcript.json'
           AND retained.job_id = {child} AND retained.name = 'source-transcript.json' AND LENGTH(original.sha256) = 64"
    )
    .select_one()
    .await?
    .is_some())
}

pub(super) async fn previous_pass(project: Uuid, run: Uuid, case_id: &str) -> laravel::Result<Option<Uuid>> {
    db::query!(
        "SELECT r.id FROM runs r JOIN runs current_run ON current_run.id = {run}
         WHERE r.project_id = {project} AND r.environment_id = current_run.environment_id
           AND r.created_at < current_run.created_at AND r.manifest ->> 'suite_release' IS NULL
           AND EXISTS (SELECT 1 FROM jobs j WHERE j.run_id = r.id AND j.project_id = r.project_id AND j.case_id = {case_id})
           AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.run_id = r.id AND j.project_id = r.project_id
                           AND (j.status <> 'pass' OR j.case_id <> {case_id} OR j.case_id IS NULL))
         ORDER BY r.created_at DESC, r.id DESC LIMIT 1"
    ).select_one().await?.map(|row| row.try_get("id")).transpose()
}

pub(super) async fn revisions(project: Uuid, scenario: Uuid) -> laravel::Result<Vec<Value>> {
    db::query!(
        "SELECT r.id, r.scenario_id, r.number, r.name, CAST(r.created_at AS TEXT) AS created_at, r.git_commit
         FROM scenario_revisions r JOIN scenarios s ON s.id = r.scenario_id
         WHERE s.project_id = {project} AND s.id = {scenario} ORDER BY r.number DESC"
    )
    .select()
    .await?
    .into_iter()
    .map(|row| {
        Ok(json!({
            "id": row.try_get::<Uuid>("id")?, "scenario_id": row.try_get::<Uuid>("scenario_id")?,
            "number": row.try_get::<i64>("number")?, "name": row.try_get::<String>("name")?,
            "created_at": row.try_get::<Option<String>>("created_at")?,
            "git_commit": row.try_get::<Option<String>>("git_commit")?,
        }))
    })
    .collect()
}

pub(super) async fn artifact_names(job: Uuid) -> laravel::Result<Vec<String>> {
    db::query!("SELECT name FROM job_artifacts WHERE job_id = {job}")
        .select()
        .await?
        .into_iter()
        .map(|row| row.try_get("name"))
        .collect()
}

pub(super) async fn artifacts(project: Uuid, run: Uuid) -> laravel::Result<Vec<Value>> {
    db::query!(
        "SELECT a.id, a.job_id, a.name, a.sha256, a.size, CAST(a.created_at AS TEXT) AS created_at
         FROM job_artifacts a JOIN jobs j ON j.id = a.job_id WHERE j.project_id = {project} AND j.run_id = {run}
         ORDER BY a.name"
    )
    .select()
    .await?
    .into_iter()
    .map(|row| {
        Ok(json!({
            "id": row.try_get::<Uuid>("id")?, "job_id": row.try_get::<Uuid>("job_id")?,
            "name": row.try_get::<String>("name")?, "sha256": row.try_get::<String>("sha256")?,
            "size": row.try_get::<i64>("size")?, "created_at": row.try_get::<Option<String>>("created_at")?,
        }))
    })
    .collect()
}

pub(super) async fn download(project: Uuid, run: Uuid, artifact: Uuid) -> laravel::Result<Response> {
    let row = db::query!(
        "SELECT a.disk, a.path, a.name FROM job_artifacts a JOIN jobs j ON j.id = a.job_id
         JOIN runs r ON r.id = j.run_id AND r.project_id = j.project_id
         WHERE a.id = {artifact} AND j.project_id = {project} AND j.run_id = {run}"
    )
    .select_one()
    .await?
    .or_abort(404)?;
    let disk: String = row.try_get("disk")?;
    let path: String = row.try_get("path")?;
    let name: String = row.try_get("name")?;
    Ok(crate::evidence::download(&disk, &path, &name)
        .await?
        .with_header(laravel::http::header::X_CONTENT_TYPE_OPTIONS, "nosniff"))
}

pub(super) async fn events(project: Uuid, run: Uuid, after: Option<i64>) -> laravel::Result<Vec<Value>> {
    let rows = if let Some(after) = after {
        db::query!(
            "SELECT e.id, e.job_id, e.stream_id, e.\"offset\", e.event
             FROM job_events e JOIN jobs j ON j.id = e.job_id WHERE j.project_id = {project} AND j.run_id = {run}
               AND e.id > {after} ORDER BY e.id LIMIT 501"
        )
        .select()
        .await?
    } else {
        let mut rows = db::query!(
            "SELECT e.id, e.job_id, e.stream_id, e.\"offset\", e.event
             FROM job_events e JOIN jobs j ON j.id = e.job_id WHERE j.project_id = {project} AND j.run_id = {run}
             ORDER BY e.id DESC LIMIT 1000"
        )
        .select()
        .await?;
        rows.reverse();
        rows
    };
    event_values(rows)
}

fn event_values(rows: Vec<AnyRow>) -> laravel::Result<Vec<Value>> {
    rows.into_iter()
        .map(|row| {
            Ok(json!({
                "id": row.try_get::<i64>("id")?, "job_id": row.try_get::<Uuid>("job_id")?,
                "stream_id": row.try_get::<String>("stream_id")?, "offset": row.try_get::<i64>("offset")?,
                "event": read_json(&row, "event")?,
            }))
        })
        .collect()
}

pub(super) async fn run_reviews(project: Uuid, run: Uuid) -> laravel::Result<Vec<Value>> {
    db::query!(
        "SELECT r.*, CAST(r.created_at AS TEXT) AS review_date, u.name AS reviewer
         FROM reviews r JOIN jobs j ON j.id = r.job_id JOIN users u ON u.id = r.user_id
         WHERE j.project_id = {project} AND j.run_id = {run} ORDER BY r.created_at, r.id"
    )
    .select()
    .await?
    .iter()
    .map(read_review)
    .collect()
}

pub(super) fn read_review(row: &AnyRow) -> laravel::Result<Value> {
    Ok(json!({
        "id": row.try_get::<Uuid>("id")?, "job_id": row.try_get::<Uuid>("job_id")?,
        "user_id": row.try_get::<i64>("user_id")?, "criterion": row.try_get::<String>("criterion")?,
        "verdict": row.try_get::<String>("verdict")?, "reason": row.try_get::<String>("reason")?,
        "expected_answer": row.try_get::<Option<String>>("expected_answer")?,
        "created_at": row.try_get::<Option<String>>("review_date")?, "reviewer": row.try_get::<Option<String>>("reviewer")?,
    }))
}

// The original application decoded registry objects into PHP associative arrays before hashing.
pub(super) fn associative(value: &Value) -> Value {
    match value {
        Value::Object(entries) if (0..entries.len()).all(|index| entries.contains_key(&index.to_string())) => {
            Value::Array(
                (0..entries.len())
                    .map(|index| associative(&entries[&index.to_string()]))
                    .collect(),
            )
        }
        Value::Object(entries) => Value::Object(
            entries
                .iter()
                .map(|(key, value)| (key.clone(), associative(value)))
                .collect(),
        ),
        Value::Array(entries) => Value::Array(entries.iter().map(associative).collect()),
        value => value.clone(),
    }
}

pub(super) fn canonical(value: &Value) -> String {
    crate::evidence::canonical_json(&associative(value))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn registry_fingerprint_keeps_legacy_encoding() {
        let registry = json!({"targets":{"z":{},"a":{"label":"été 🔔", "temperature":1e-12}}, "judges":[]});
        assert_eq!(
            canonical(&registry),
            r#"{"judges":[],"targets":{"a":{"label":"\u00e9t\u00e9 \ud83d\udd14","temperature":1.0e-12},"z":[]}}"#
        );
    }
}
