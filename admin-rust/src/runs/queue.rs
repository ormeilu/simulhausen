use std::collections::BTreeMap;

use laravel::db;
use laravel::prelude::*;
use laravel::str::{self, Uuid};
use laravel::validation::Validate;
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::data::{self, Scope, array, invalid, route_id, stored_uuid, valid_alias};
use super::views::{available_actions, is_terminal};

#[derive(Deserialize, Validate)]
#[validate(anyone)]
struct Launch {
    #[validate(required, max_length(100))]
    environment: String,
    #[validate(uuid)]
    scenario: Option<String>,
    #[validate(uuid)]
    revision: Option<String>,
    draft: Option<bool>,
    #[validate(uuid)]
    suite: Option<String>,
    registered_suite: Option<String>,
    #[validate(uuid)]
    release: Option<String>,
    #[validate(between(1, 100))]
    attempts: Option<u32>,
    #[validate(max_length(255))]
    application_version: Option<String>,
}

pub(super) async fn store(request: Request) -> laravel::Result<Redirect> {
    let scope = Scope::require(&request, "author").await?;
    let input = request.validate::<Launch>().await?;
    if input.scenario.is_some() && (input.suite.is_some() || input.registered_suite.is_some()) {
        return Err(invalid("scenario", "Choose one run source."));
    }
    if input.suite.is_some() && input.registered_suite.is_some() {
        return Err(invalid("suite", "Choose one run source."));
    }
    if input.revision.is_some() && input.draft.is_some() {
        return Err(invalid("revision", "Choose a revision or a draft."));
    }

    let environment = environment(&scope, &input.environment).await?;
    let mut launch = if let Some(alias) = input.registered_suite.as_deref() {
        if !registered(&environment["registry"], "suites", alias) {
            return Err(invalid(
                "registered_suite",
                "Select a registered pytest suite for this environment.",
            ));
        }
        let content = json!({"registered_suite": alias}).to_string();
        let digest = hash(&content);
        let snapshot = json!({
            "scenario": format!("pytest:{}:{alias}", stored_uuid(&environment, "id")?),
            "scenario_id": alias, "name": alias, "source": "registered",
            "revision": format!("registration:{digest}"), "format": "json", "scenario_text": content,
            "scenario_sha256": digest,
        });
        Plan::single(snapshot, Some(alias))
    } else if let Some(suite) = input.suite.as_deref() {
        let suite = parse_id(suite, "suite")?;
        let release = input.release.as_deref().map(|id| parse_id(id, "release")).transpose()?;
        published_suite(scope.id(), suite, release).await?
    } else if let Some(scenario) = input.scenario.as_deref() {
        let snapshot = crate::catalog::scenario_snapshot(
            &scope.id().to_string(),
            scenario,
            input.revision.as_deref(),
            input.draft.unwrap_or(false),
        )
        .await?;
        Plan::single(snapshot, None)
    } else {
        return Err(invalid(
            "scenario",
            "Choose a scenario, suite, or registered pytest suite.",
        ));
    };
    launch.application_version = input.application_version;
    launch.counts = crate::suite_policy::attempt_counts(&launch.policy, &launch.snapshots, input.attempts)?;
    let run = launch.enqueue(&scope, &environment).await?;
    Ok(Redirect::to(scope.run_url(run)))
}

pub(super) async fn repeat_suite(request: Request) -> laravel::Result<Redirect> {
    let scope = Scope::require(&request, "author").await?;
    let run = route_id(&request, "run")?;
    let original = data::run(scope.id(), run).await?;
    let manifest = &original["manifest"];
    let suite_release = manifest["suite_release"]
        .as_str()
        .ok_or_else(|| laravel::abort_with(422, "Only a suite run can be repeated as a whole."))?;
    let previous_environment = manifest["environment"].as_str().or_abort(500)?;
    let environment = environment(&scope, previous_environment).await?;
    let jobs = data::jobs(scope.id(), run).await?;
    let snapshots = array(&manifest["scenarios"]);
    let mut counts = BTreeMap::new();
    for snapshot in snapshots {
        let case = snapshot["scenario"].as_str().or_abort(500)?;
        let count = jobs
            .iter()
            .filter(|job| job["case_id"].as_str().or_else(|| job["payload"]["scenario"].as_str()) == Some(case))
            .count();
        if count == 0 {
            return Err(laravel::abort_with(
                409,
                "The original attempt inventory is incomplete.",
            ));
        }
        counts.insert(case.to_owned(), u32::try_from(count).map_err(|_| laravel::abort(500))?);
    }
    let launch = Plan {
        name: manifest["name"].clone(),
        snapshots: snapshots.to_vec(),
        policy: manifest["policy"].clone(),
        application_version: manifest["application_version"].as_str().map(str::to_owned),
        suite_release: Some(parse_id(suite_release, "suite")?),
        counts,
        source_run: Some(run),
        previous_registry: manifest["registry_sha256"].as_str().map(str::to_owned),
        ..Plan::default()
    };
    let created = launch.enqueue(&scope, &environment).await?;
    Ok(Redirect::to(scope.run_url(created)))
}

#[derive(Deserialize, Validate)]
#[validate(anyone)]
struct Action {
    #[validate(required)]
    operation: String,
    judge_alias: Option<String>,
    #[validate(uuid)]
    revision: Option<String>,
    #[validate(max_length(100))]
    environment: Option<String>,
    #[validate(max_length(255))]
    application_version: Option<String>,
}

pub(super) async fn action(request: Request) -> laravel::Result<Redirect> {
    let scope = Scope::require(&request, "author").await?;
    let run = route_id(&request, "run")?;
    let job = route_id(&request, "job")?;
    data::run(scope.id(), run).await?;
    let original = data::job(scope.id(), job, Some(run)).await?;
    let input = request.validate::<Action>().await?;
    let operation = match input.operation.as_str() {
        "execute" => Operation::Execute,
        "repeat" => Operation::Repeat,
        "regrade" => Operation::Regrade,
        _ => return Err(invalid("operation", "Choose an available operation.")),
    };
    let payload = &original["payload"];
    let slug = input
        .environment
        .as_deref()
        .or_else(|| payload["environment"].as_str())
        .or_abort(500)?;
    let environment = environment(&scope, slug).await?;
    let names = data::artifact_names(job).await?;
    if !available_actions(&original, names.iter().map(String::as_str)).contains(&operation.name()) {
        return Err(laravel::abort_with(409, "Required saved evidence is unavailable."));
    }

    let mut inputs = match operation {
        Operation::Repeat => {
            json!({"artifact":"manifest.json", "evidence_artifacts":["transcript.json", "snapshots.json"]})
        }
        Operation::Regrade => json!({
            "artifact":"manifest.json", "evidence_artifacts":["transcript.json", "snapshots.json", "events.jsonl"],
            "scenario_artifact": format!("scenario.{}", payload["format"].as_str().or_abort(500)?),
        }),
        Operation::Execute => json!([]),
    };
    if let Some(alias) = input.judge_alias {
        if operation != Operation::Regrade {
            return Err(invalid("judge_alias", "A judge can only be selected for a regrade."));
        }
        if !registered(&environment["registry"], "judges", &alias) {
            return Err(invalid(
                "judge_alias",
                "Select a registered judge for this environment.",
            ));
        }
        inputs["judge_alias"] = alias.into();
    }
    let mut snapshot = snapshot_from_job(payload);
    if let Some(revision) = input.revision.as_deref() {
        if operation != Operation::Regrade {
            return Err(invalid(
                "revision",
                "A different revision can only be selected for a regrade.",
            ));
        }
        let scenario = snapshot["scenario"].as_str().or_abort(404)?;
        Uuid::try_parse(scenario).map_err(|_| laravel::abort(404))?;
        snapshot = crate::catalog::scenario_snapshot(&scope.id().to_string(), scenario, Some(revision), false).await?;
        snapshot["original_revision"] = payload["revision"].clone();
    }
    let registered_suite = payload["manifest"]["suite"].as_str();
    if registered_suite.is_some_and(|alias| !registered(&environment["registry"], "suites", alias)) {
        return Err(invalid(
            "environment",
            "The pytest suite is not registered in this environment.",
        ));
    }

    let mut launch = Plan::single(snapshot, registered_suite);
    launch.counts = crate::suite_policy::attempt_counts(&launch.policy, &launch.snapshots, None)?;
    launch.operation = operation;
    launch.application_version = input.application_version;
    launch.source_job = Some(job);
    launch.inputs = inputs;
    let created = launch.enqueue(&scope, &environment).await?;
    Ok(Redirect::to(scope.run_url(created)))
}

#[derive(Deserialize, Validate)]
#[validate(anyone)]
struct Review {
    #[validate(required, max_length(65535))]
    criterion: String,
    #[validate(required)]
    verdict: String,
    #[validate(required, max_length(8000))]
    reason: String,
    #[validate(max_length(8000))]
    expected_answer: Option<String>,
}

pub(super) async fn review(request: Request) -> laravel::Result<Redirect> {
    let scope = Scope::require(&request, "author").await?;
    let run = route_id(&request, "run")?;
    let job = route_id(&request, "job")?;
    data::run(scope.id(), run).await?;
    let original = data::job(scope.id(), job, Some(run)).await?;
    if !is_terminal(&original) {
        return Err(laravel::abort_with(409, "Only a completed attempt can be reviewed."));
    }
    let Review {
        criterion,
        verdict,
        reason,
        expected_answer,
    } = request.validate().await?;
    if !matches!(verdict.as_str(), "pass" | "fail" | "unverified") {
        return Err(invalid("verdict", "Choose a review verdict."));
    }
    let id = str::uuid();
    let actor = scope.actor_id()?;
    db::query!(
        "INSERT INTO reviews (id, job_id, user_id, criterion, verdict, reason, expected_answer, created_at)
         VALUES ({id}, {job}, {actor}, {criterion}, {verdict}, {reason}, {expected_answer}, CURRENT_TIMESTAMP)"
    )
    .insert()
    .await?;
    Ok(Redirect::back().with("status", "Review saved."))
}

fn parse_id(raw: &str, field: &str) -> laravel::Result<Uuid> {
    Uuid::try_parse(raw).map_err(|_| invalid(field, "Use a valid UUID."))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
enum Operation {
    #[default]
    Execute,
    Repeat,
    Regrade,
}

impl Operation {
    const fn name(self) -> &'static str {
        match self {
            Self::Execute => "execute",
            Self::Repeat => "repeat",
            Self::Regrade => "regrade",
        }
    }
}

struct Plan {
    name: Value,
    snapshots: Vec<Value>,
    policy: Value,
    operation: Operation,
    application_version: Option<String>,
    suite_release: Option<Uuid>,
    registered_suite: Option<String>,
    source_job: Option<Uuid>,
    source_run: Option<Uuid>,
    previous_registry: Option<String>,
    inputs: Value,
    counts: BTreeMap<String, u32>,
}

impl Default for Plan {
    fn default() -> Self {
        Self {
            name: Value::Null,
            snapshots: Vec::new(),
            policy: json!([]),
            operation: Operation::Execute,
            application_version: None,
            suite_release: None,
            registered_suite: None,
            source_job: None,
            source_run: None,
            previous_registry: None,
            inputs: json!([]),
            counts: BTreeMap::new(),
        }
    }
}

impl Plan {
    fn single(snapshot: Value, registered_suite: Option<&str>) -> Self {
        Self {
            name: snapshot["name"].clone(),
            snapshots: vec![snapshot],
            registered_suite: registered_suite.map(str::to_owned),
            ..Self::default()
        }
    }

    async fn enqueue(self, scope: &Scope, environment: &Value) -> laravel::Result<Uuid> {
        let run = str::uuid();
        let project = scope.id();
        let actor = scope.actor_id()?;
        let environment_id = stored_uuid(environment, "id")?;
        let application_version = self
            .application_version
            .as_deref()
            .or_else(|| environment["application_version"].as_str());
        let registry = data::associative(&environment["registry"]);
        let operation = self.operation.name();
        let common = json!({
            "version": 1, "run_id": run, "project_id": project, "environment": environment["slug"],
            "application_version": application_version, "registry": registry, "registry_sha256": hash(&crate::evidence::canonical_json(&registry)),
            "operation": operation, "source_job_id": self.source_job, "source_run_id": self.source_run,
            "previous_registry_sha256": self.previous_registry, "inputs": self.inputs, "suite_release": self.suite_release,
            "suite": self.registered_suite, "policy": self.policy, "attempts": self.counts, "name": self.name,
        });
        let mut manifest = common.clone();
        manifest["scenarios"] = json!(self.snapshots);
        let manifest = db::Json(manifest);
        db::transaction_with_attempts(5, async |tx| {
            db::query!(tx,
                "INSERT INTO runs (id, project_id, environment_id, created_by, manifest, created_at)
                 VALUES ({run}, {project}, {environment_id}, {actor}, {manifest}, CURRENT_TIMESTAMP)"
            ).insert().await?;
            for snapshot in &self.snapshots {
                let case = snapshot["scenario"].as_str().or_abort(500)?;
                let scenario = snapshot["scenario_id"].as_str().or_abort(500)?;
                let count = *self.counts.get(case).or_abort(500)?;
                let mut job_manifest = common.clone();
                let mut scenario_header = snapshot.clone();
                scenario_header.as_object_mut().or_abort(500)?.remove("scenario_text");
                job_manifest["scenario"] = scenario_header;
                for attempt in 1..=count {
                    let job = str::uuid();
                    let attempt = i32::try_from(attempt).map_err(|_| laravel::abort(500))?;
                    let mut payload = snapshot.clone();
                    let values = json!({
                        "job_id": job, "attempt_id": job, "attempt": attempt, "case_id": case, "attempt_count": count,
                        "run_id": run, "project_id": project, "environment": environment["slug"],
                        "application_version": application_version, "operation": operation, "source_job_id": self.source_job,
                        "inputs": self.inputs, "manifest": job_manifest,
                    });
                    payload.as_object_mut().or_abort(500)?.extend(values.as_object().or_abort(500)?.clone());
                    let payload = db::Json(payload);
                    let created_at = laravel::time::tz::Offset::UTC.to_datetime(laravel::now().timestamp());
                    db::query!(tx,
                        "INSERT INTO jobs (id, run_id, project_id, environment_id, scenario_id, case_id, attempt, operation, payload, status, created_at)
                         VALUES ({job}, {run}, {project}, {environment_id}, {scenario}, {case}, {attempt}, {operation}, {payload}, 'queued', {created_at})"
                    ).insert().await?;
                }
            }
            Ok(())
        }).await?;
        Ok(run)
    }
}

async fn published_suite(project: Uuid, suite: Uuid, release: Option<Uuid>) -> laravel::Result<Plan> {
    db::query!("SELECT id FROM suites WHERE project_id = {project} AND id = {suite}")
        .select_one()
        .await?
        .or_abort(404)?;
    let stored = db::query!(
        "SELECT id, manifest FROM suite_releases WHERE suite_id = {suite} AND (CAST({release} AS TEXT) IS NULL OR id = {release})
         ORDER BY version DESC LIMIT 1"
    )
    .select_one()
    .await?
    .ok_or_else(|| invalid("suite", "Publish the suite before running it."))?;
    let manifest = data::read_json(&stored, "manifest")?;
    Ok(Plan {
        name: manifest["name"].clone(),
        snapshots: array(&manifest["scenarios"]).to_vec(),
        policy: manifest["policy"].clone(),
        suite_release: Some(stored.try_get("id")?),
        ..Plan::default()
    })
}

async fn environment(scope: &Scope, slug: &str) -> laravel::Result<Value> {
    let project = scope.id();
    let row = db::query!(
        "SELECT id, slug, authors_can_run, application_version, registry FROM environments WHERE project_id = {project} AND slug = {slug}"
    ).select_one().await?.ok_or_else(|| invalid("environment", "Choose an environment in this project."))?;
    if scope.role() != "admin" && !row.try_get::<bool>("authors_can_run")? {
        return Err(laravel::abort(403));
    }
    Ok(json!({
        "id": row.try_get::<Uuid>("id")?, "slug": row.try_get::<String>("slug")?,
        "application_version": row.try_get::<Option<String>>("application_version")?, "registry": data::read_json(&row, "registry")?,
    }))
}

fn registered(registry: &Value, group: &str, alias: &str) -> bool {
    valid_alias(alias)
        && match &registry[group] {
            Value::Array(values) => values.iter().any(|name| name.as_str() == Some(alias)),
            Value::Object(values) => values.contains_key(alias),
            _ => false,
        }
}

fn snapshot_from_job(payload: &Value) -> Value {
    Value::Object(
        [
            "scenario",
            "scenario_id",
            "name",
            "source",
            "git_source_id",
            "git_commit",
            "git_path",
            "revision",
            "format",
            "scenario_text",
            "scenario_sha256",
        ]
        .into_iter()
        .filter_map(|key| Some((key.to_owned(), payload.get(key)?.clone())))
        .collect(),
    )
}

fn hash(content: &str) -> String {
    format!("{:x}", Sha256::digest(content.as_bytes()))
}
