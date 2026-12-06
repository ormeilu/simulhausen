use std::collections::BTreeMap;

use laravel::db::{self, col};
use laravel::http::NoContent;
use laravel::prelude::*;
use serde_json::{Value, json};
use uuid::Uuid;

use super::{EVENT_BYTES, Runner, body_json, finish_input, parse_uuid, sha256, token_hash, touch};

#[derive(db::FromRow)]
struct Job {
    id: Uuid,
    status: String,
    payload: Value,
    finish_sha256: Option<String>,
}

pub(super) async fn claim(runner: &Runner, request_id: Uuid) -> laravel::Result<Option<Value>> {
    let assigned = assigned(runner);
    if let Some(payload) = assigned
        .clone()
        .filter(col("claim_request_id").eq(request_id))
        .value("payload")
        .await?
    {
        return Ok(Some(payload));
    }
    if runner.last_empty_request_id == Some(request_id) {
        return Ok(None);
    }
    if !assigned.filter(col("status").eq("claimed")).exists().await?
        && let Some(job) = db::table("jobs")
            .filter(
                col("project_id").eq(runner.project_id)
                    & col("environment_id").eq(runner.environment_id)
                    & col("status").eq("queued")
                    & col("operation").is_in(runner.operations.0.iter()),
            )
            .order_by("created_at")
            .order_by("run_id")
            .order_by("scenario_id")
            .order_by("attempt")
            .lock_for_update()
            .first::<Job>()
            .await?
    {
        db::table("jobs")
            .filter(col("id").eq(job.id))
            .update(db::values! {
                "runner_id": runner.id,
                "status": "claimed",
                "claimed_at": db::raw!("CURRENT_TIMESTAMP"),
                "claim_request_id": request_id,
            })
            .await?;
        return Ok(Some(job.payload));
    }
    db::table("runners")
        .filter(col("id").eq(runner.id))
        .update(db::values! {
            "last_empty_request_id": request_id,
        })
        .await?;
    Ok(None)
}

pub(super) async fn events(Params(job): Params<String>, request: Request) -> laravel::Result<NoContent> {
    let job = job_id(&job)?;
    let hash = token_hash(&request)?;
    laravel::abort_if(request.content().is_some_and(|body| body.len() > EVENT_BYTES), 413)?;
    let data = body_json(&request)?;
    let stream = data["stream_id"]
        .as_str()
        .filter(|s| valid_name(s, b"_.:-"))
        .or_abort(422)?;
    let offset = data["offset"]
        .as_i64()
        .or_else(|| data["offset"].as_str()?.parse().ok())
        .filter(|offset| (0..=i32::MAX as i64).contains(offset))
        .or_abort(422)?;
    let events = data["events"]
        .as_array()
        .filter(|events| !events.is_empty() && events.len() <= 500)
        .or_abort(422)?;
    laravel::abort_unless(events.iter().all(Value::is_object), 422)?;
    let events = events
        .iter()
        .map(|event| sha256(crate::evidence::canonical_json(event).as_bytes()))
        .zip(events)
        .collect::<Vec<_>>();
    let events = &events;

    db::transaction_with_attempts(5, async |_| {
        let assigned = assigned_job(&touch(&hash).await?, job).await?;
        let filter = col("job_id").eq(job) & col("stream_id").eq(stream);
        let next: i64 = db::table("job_streams")
            .filter(filter.clone())
            .value("next_offset")
            .await?
            .unwrap_or_default();
        if offset > next {
            return Err(laravel::abort_with(409, format!("Next expected offset is {next}.")));
        }
        let end = offset + events.len() as i64;
        let mut stored = BTreeMap::new();
        if offset < next {
            stored = db::table("job_events")
                .select(("offset", "sha256"))
                .filter(filter & col("offset").between(offset, next.min(end) - 1))
                .get::<(i64, String)>()
                .await?
                .into_iter()
                .collect();
        }
        let mut rows = Vec::new();
        for (index, (digest, event)) in events.iter().enumerate() {
            let position = offset + index as i64;
            if position < next {
                if stored.get(&position) != Some(digest) {
                    return Err(laravel::abort_with(409, format!("Event at offset {position} differs.")));
                }
                continue;
            }
            ensure_claimed(&assigned)?;
            rows.push(db::values! {
                "job_id": job,
                "stream_id": stream,
                "offset": position,
                "event": db::Value::json(event),
                "sha256": digest,
            });
        }
        if !rows.is_empty() {
            for chunk in rows.chunks(100) {
                db::table("job_events").insert(chunk.to_vec()).await?;
            }
            db::table("job_streams")
                .upsert(
                    db::values! {
                        "job_id": job, "stream_id": stream, "next_offset": end,
                    },
                    ["job_id", "stream_id"],
                    ["next_offset"],
                )
                .await?;
        }
        Ok(NoContent)
    })
    .await
}

pub(super) async fn artifact(
    Params((job, name)): Params<(String, String)>,
    request: Request,
    disk: String,
    limit: Option<usize>,
) -> laravel::Result<NoContent> {
    let job = job_id(&job)?;
    laravel::abort_unless(valid_name(&name, b"._-"), 404)?;
    let hash = token_hash(&request)?;
    let limit = limit.ok_or_else(|| laravel::Error::msg("Invalid artifact upload limit."))?;
    laravel::abort_if(
        request
            .header("content-length")
            .and_then(|length| length.parse::<usize>().ok())
            .is_some_and(|length| length > limit),
        413,
    )?;
    let bytes = request.content().or_abort(422)?;
    laravel::abort_if(bytes.len() > limit, 413)?;
    let digest = sha256(bytes);

    db::transaction_with_attempts(5, async |_| {
        let runner = touch(&hash).await?;
        let assigned = assigned_job(&runner, job).await?;
        let existing: Option<String> = db::table("job_artifacts")
            .filter(col("job_id").eq(job) & col("name").eq(&name))
            .value("sha256")
            .await?;
        if let Some(existing) = existing {
            if existing != digest {
                return Err(laravel::abort_with(409, "An artifact with that name already exists."));
            }
            return Ok(NoContent);
        }
        ensure_claimed(&assigned)?;
        let path = format!("artifacts/{}/{job}/{digest}", runner.project_id);
        crate::evidence::write(&disk, &path, bytes.clone()).await?;
        db::table("job_artifacts")
            .insert(db::values! {
                "id": Uuid::new_v4(),
                "job_id": job,
                "name": &name,
                "disk": &disk,
                "path": &path,
                "sha256": &digest,
                "size": bytes.len() as i64,
                "created_at": db::raw!("CURRENT_TIMESTAMP"),
            })
            .await?;
        Ok(NoContent)
    })
    .await
}

#[derive(db::FromRow)]
struct InputArtifact {
    disk: String,
    path: String,
}

pub(super) async fn input(
    Params((job, name)): Params<(String, String)>,
    request: Request,
) -> laravel::Result<Response> {
    let job = job_id(&job)?;
    laravel::abort_unless(valid_name(&name, b"._-"), 404)?;
    let hash = token_hash(&request)?;
    let artifact = db::transaction_with_attempts(5, async |_| {
        let runner = touch(&hash).await?;
        let assigned = assigned_job(&runner, job).await?;
        let payload = assigned.payload;
        let source = payload["source_job_id"].as_str().and_then(parse_uuid).or_abort(404)?;
        let inputs = &payload["inputs"];
        let names = [&inputs["artifact"], &inputs["scenario_artifact"]]
            .into_iter()
            .chain(inputs["evidence_artifacts"].as_array().into_iter().flatten());
        laravel::abort_unless(names.filter_map(Value::as_str).any(|allowed| allowed == name), 404)?;
        db::table("job_artifacts")
            .join("jobs", col("jobs.id").eq(col("job_artifacts.job_id")))
            .filter(
                col("jobs.id").eq(source)
                    & col("jobs.project_id").eq(runner.project_id)
                    & col("job_artifacts.name").eq(&name),
            )
            .select(("job_artifacts.disk", "job_artifacts.path"))
            .first::<InputArtifact>()
            .await?
            .or_abort(404)
    })
    .await?;
    crate::evidence::download(&artifact.disk, &artifact.path, &name).await
}

pub(super) async fn finish(Params(job): Params<String>, request: Request) -> laravel::Result<NoContent> {
    let job = job_id(&job)?;
    let hash = token_hash(&request)?;
    let mut data = body_json(&request)?;
    finish_input::normalize_finish_input(&mut data);
    let status = data["status"]
        .as_str()
        .filter(|status| matches!(*status, "pass" | "fail" | "unverified"))
        .or_abort(422)?;
    let reason = match &data["reason"] {
        Value::Null => None,
        Value::String(value) if value.chars().count() <= 8_000 => Some(value.as_str()),
        _ => return Err(laravel::abort(422)),
    };
    let metadata = &data["metadata"];
    laravel::abort_unless(
        match metadata {
            Value::Null => true,
            Value::Array(values) => values.len() <= 100,
            Value::Object(values) => values.len() <= 100,
            _ => false,
        },
        422,
    )?;
    let digest = sha256(
        crate::evidence::canonical_json(&json!({"status": status, "reason": reason, "metadata": metadata})).as_bytes(),
    );

    db::transaction_with_attempts(5, async |_| {
        let assigned = assigned_job(&touch(&hash).await?, job).await?;
        if let Some(existing) = assigned.finish_sha256 {
            if existing != digest {
                return Err(laravel::abort_with(409, "This job already has a different result."));
            }
            return Ok(NoContent);
        }
        db::table("jobs")
            .filter(col("id").eq(job))
            .update(db::values! {
                "status": status,
                "reason": reason,
                "finish_metadata": db::Value::json(metadata),
                "finish_sha256": &digest,
                "finished_at": db::raw!("CURRENT_TIMESTAMP"),
            })
            .await?;
        Ok(NoContent)
    })
    .await
}

fn assigned(runner: &Runner) -> db::Builder {
    db::table("jobs").filter(
        col("runner_id").eq(runner.id)
            & col("project_id").eq(runner.project_id)
            & col("environment_id").eq(runner.environment_id),
    )
}

async fn assigned_job(runner: &Runner, id: Uuid) -> laravel::Result<Job> {
    assigned(runner).filter(col("id").eq(id)).first().await?.or_abort(404)
}

fn ensure_claimed(job: &Job) -> laravel::Result<()> {
    if job.status != "claimed" {
        return Err(laravel::abort_with(409, "This job has finished."));
    }
    Ok(())
}

fn job_id(value: &str) -> laravel::Result<Uuid> {
    laravel::abort_if(value.bytes().any(|byte| byte.is_ascii_uppercase()), 404)?;
    parse_uuid(value).or_abort(404)
}

fn valid_name(value: &str, extra: &[u8]) -> bool {
    let mut bytes = value.bytes();
    value.len() <= 200
        && bytes.next().is_some_and(|b| b.is_ascii_alphanumeric())
        && bytes.all(|b| b.is_ascii_alphanumeric() || extra.contains(&b))
}
