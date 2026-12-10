use laravel::http::header;
use laravel::inertia::{self, Page};
use laravel::prelude::*;
use laravel::str::Uuid;
use serde_json::{Value, json};

use super::data::{self, Scope, route_id};
use super::provenance;

pub(super) async fn show(request: Request) -> laravel::Result<Page> {
    let scope = Scope::require(&request, "reader").await?;
    let run = route_id(&request, "run")?;
    let record = data::run(scope.id(), run).await?;
    let selection = data::query_uuid(&request, "attempt")?.map(|id| id.to_string());
    let jobs = data::jobs(scope.id(), run).await?;
    let selected = match selection {
        Some(id) => Some(jobs.iter().find(|job| job["id"] == id).or_abort(404)?),
        None => jobs.iter().find(|job| job["status"] == "fail").or_else(|| jobs.first()),
    };
    let selected_id = selected.and_then(|job| job["id"].as_str());
    let mut summary = run_summary(&record, &jobs);
    summary["selected_job_id"] = json!(selected_id);
    let manifest_source = provenance::source_id(&summary["manifest"]);
    let selected_source = selected
        .and_then(|job| provenance::source_id(&job["payload"]))
        .or(manifest_source);
    let comparison = match (selected, selected_source) {
        (Some(child), Some(source)) if child["id"].as_str() != Some(&source.to_string()) => {
            provenance::compare(scope.id(), source, child).await?
        }
        _ => Value::Null,
    };
    summary["source_attempt_run_id"] = if let Some(source) = manifest_source {
        if !comparison.is_null() && selected_source == manifest_source {
            comparison["source_run_id"].clone()
        } else {
            json!(data::source_run(scope.id(), source).await?)
        }
    } else {
        Value::Null
    };
    summary["previous_passing_id"] = Value::Null;
    if summary["status"] == "fail"
        && summary["gate"].is_null()
        && let Some(case) = selected.and_then(|job| job["case_id"].as_str())
    {
        summary["previous_passing_id"] = json!(data::previous_pass(scope.id(), run, case).await?);
    }
    let environments = crate::catalog::environments(&scope.id().to_string(), scope.role()).await?;
    summary["can_repeat_suite"] = json!(
        !summary["manifest"]["suite_release"].is_null()
            && environments
                .iter()
                .any(|environment| environment["slug"] == summary["environment"])
    );
    let artifacts = data::artifacts(scope.id(), run).await?;
    let mut attempts = Vec::with_capacity(jobs.len());
    for job in &jobs {
        let id = job["id"].as_str().or_abort(500)?;
        if Some(id) != selected_id {
            attempts.push(json!({
                "id": id, "scenario_id": job["scenario_id"], "attempt": job["attempt"],
                "attempt_count": attempt_count(&job["payload"]), "status": job["status"], "case_id": job["case_id"],
            }));
            continue;
        }
        let names = artifacts
            .iter()
            .filter(|file| file["job_id"] == id)
            .filter_map(|file| file["name"].as_str());
        let actions = available_actions(job, names);
        let mut item = job_summary(job);
        if !comparison.is_null() {
            item["source_comparison"] = comparison.clone();
        }
        item["result"] = json!(crate::evidence::json(id, "result.json").await?);
        let scenario = item["scenario"]
            .as_str()
            .and_then(|scenario| Uuid::try_parse(scenario).ok());
        item["regrade_revisions"] = if actions.contains(&"regrade")
            && let Some(scenario) = scenario
        {
            json!(data::revisions(scope.id(), scenario).await?)
        } else {
            json!([])
        };
        item["available_actions"] = json!(actions);
        attempts.push(item);
    }
    let project = scope.id();
    let reviews = data::run_reviews(project, run).await?;
    Ok(inertia::render(
        "Runs/Show",
        json!({
            "project": scope.project(), "run": summary, "jobs": attempts, "artifacts": artifacts,
            "reviews": reviews, "environments": environments,
        }),
    )
    .with("events", inertia::try_lazy(move || data::events(project, run, None))))
}

pub(super) async fn events(request: Request) -> laravel::Result<Json<Value>> {
    let scope = Scope::require(&request, "reader").await?;
    let run = route_id(&request, "run")?;
    data::run(scope.id(), run).await?;
    let after = match data::query_field(&request, "after") {
        Some(value) => value
            .parse::<i64>()
            .ok()
            .filter(|after| *after >= 0)
            .ok_or_else(|| data::invalid("after", "Use a nonnegative event id."))?,
        None => 0,
    };
    let mut page = data::events(scope.id(), run, Some(after)).await?;
    let has_more = page.len() > 500;
    page.truncate(500);
    let next = page.last().map(|event| &event["id"]);
    Ok(Json(json!({"events": page, "next": next, "has_more": has_more})))
}

pub(super) async fn manifest(request: Request) -> laravel::Result<Response> {
    let scope = Scope::require(&request, "reader").await?;
    let run = route_id(&request, "run")?;
    let manifest = data::manifest(scope.id(), run).await?;
    Ok(Response::new(manifest)
        .with_header(header::CONTENT_TYPE, "application/json")
        .with_header(
            header::CONTENT_DISPOSITION,
            format!("attachment; filename=\"run-{run}.json\""),
        )
        .with_header(header::CACHE_CONTROL, "private, no-store"))
}

pub(super) async fn artifact(request: Request) -> laravel::Result<Response> {
    let scope = Scope::require(&request, "reader").await?;
    let run = route_id(&request, "run")?;
    let artifact = route_id(&request, "artifact")?;
    data::download(scope.id(), run, artifact).await
}

pub(super) fn run_summary(record: &Value, jobs: &[Value]) -> Value {
    let mut manifest = record["manifest"].clone();
    let gate = crate::suite_policy::gate(&manifest, jobs);
    if let Some(scenarios) = manifest.get_mut("scenarios").and_then(Value::as_array_mut) {
        for snapshot in scenarios.iter_mut().filter_map(Value::as_object_mut) {
            snapshot.remove("scenario_text");
        }
    }
    json!({
        "id": record["id"], "name": manifest["name"], "environment": manifest["environment"],
        "application_version": manifest["application_version"], "operation": manifest["operation"],
        "status": crate::suite_policy::status(gate.as_ref(), jobs), "gate": gate,
        "created_at": record["created_at"], "manifest": manifest,
    })
}

pub(super) fn job_summary(job: &Value) -> Value {
    let payload = &job["payload"];
    json!({
        "id": job["id"], "scenario": payload["scenario"], "attempt": job["attempt"],
        "attempt_count": attempt_count(payload), "scenario_id": job["scenario_id"], "case_id": job["case_id"],
        "name": payload["name"], "status": job["status"], "operation": job["operation"], "reason": job["reason"],
        "revision": payload["revision"], "scenario_sha256": payload["scenario_sha256"], "source": payload["source"],
        "source_job_id": payload["source_job_id"], "application_version": payload["application_version"],
        "inputs": payload["inputs"], "manifest": payload["manifest"], "claimed_at": job["claimed_at"],
        "finished_at": job["finished_at"], "last_contact_at": job["last_contact_at"],
        "finish_metadata": job["finish_metadata"], "result": null, "available_actions": available_actions(job, std::iter::empty()),
    })
}

fn attempt_count(payload: &Value) -> Value {
    if payload["attempt_count"].is_null() {
        1.into()
    } else {
        payload["attempt_count"].clone()
    }
}

pub(super) fn is_terminal(job: &Value) -> bool {
    matches!(job["status"].as_str(), Some("pass" | "fail" | "unverified"))
}

pub(super) fn available_actions<'a>(job: &Value, names: impl Iterator<Item = &'a str>) -> Vec<&'static str> {
    if !is_terminal(job) {
        return Vec::new();
    }
    let mut actions = vec!["execute"];
    let mut manifest = false;
    let mut transcript = false;
    for name in names {
        manifest |= name == "manifest.json";
        transcript |= name == "transcript.json";
    }
    if manifest && transcript {
        if job["operation"] != "regrade" && job["finish_metadata"]["repeatable"] == true {
            actions.push("repeat");
        }
        actions.push("regrade");
    }
    actions
}
