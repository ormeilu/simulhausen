//! Bearer-authenticated runner routes under `/api/runner`.

mod finish_input;
mod jobs;

use laravel::config::Env;
use laravel::db::{self, col};
use laravel::http::{Middleware, Next, NoContent, header, middleware::LimitBody};
use laravel::prelude::*;
use serde_json::Value;
use sha2::{Digest, Sha256};
use uuid::Uuid;

const EVENT_BYTES: usize = 4 * 1024 * 1024;
const DEFAULT_ARTIFACT_BYTES: usize = 32 * 1024 * 1024;

pub fn routes(route: &mut Router) {
    let env = Env::from_process();
    let artifact_limit = env.get::<usize>("ARTIFACT_MAX_BYTES").unwrap_or(DEFAULT_ARTIFACT_BYTES);
    let artifact_limit = env.validate().is_ok().then_some(artifact_limit);
    let artifact_disk = env.get::<String>("ARTIFACT_DISK").unwrap_or_else(|| "local".into());

    route.prefix("/runner").middleware(RunnerAccess).group(|route| {
        route.post("/heartbeat", heartbeat);
        route.post("/claim", claim).middleware(RawBody);
        route
            .post("/jobs/{job}/events", jobs::events)
            .middleware(RawBody)
            .middleware(LimitBody::megabytes(4));
        route
            .put("/jobs/{job}/artifacts/{name}", move |params, request| {
                jobs::artifact(params, request, artifact_disk.clone(), artifact_limit)
            })
            .middleware(RawBody)
            .middleware(LimitBody::bytes(artifact_limit.unwrap_or_default()));
        route.get("/jobs/{job}/inputs/{name}", jobs::input);
        // The PHP deployment accepts completion metadata under its 64 MiB POST limit.
        route
            .post("/jobs/{job}/finish", jobs::finish)
            .middleware(RawBody)
            .middleware(LimitBody::megabytes(64));
    });
}

struct RunnerAccess;

impl Middleware for RunnerAccess {
    async fn handle(&self, request: Request, next: Next) -> laravel::Result<Response> {
        let token_hash = token_hash(&request)?;
        let active = db::table("runners")
            .filter(col("token_hash").eq(token_hash) & col("revoked_at").is_null())
            .use_write_connection()
            .exists()
            .await?;
        if !active {
            return Err(laravel::abort(401));
        }
        Ok(next.run(request).await)
    }
}

// The protocol decodes wire JSON itself and stores arbitrary binary bytes. Skip Laravel's input
// parser while retaining the route body limit.
struct RawBody;

impl Middleware for RawBody {
    async fn handle(&self, mut request: Request, next: Next) -> laravel::Result<Response> {
        request.headers_mut().insert(
            header::CONTENT_TYPE,
            laravel::http::HeaderValue::from_static("application/octet-stream"),
        );
        Ok(next.run(request).await)
    }
}

#[derive(db::FromRow)]
struct Runner {
    id: Uuid,
    project_id: Uuid,
    environment_id: Uuid,
    operations: db::Json<Vec<String>>,
    last_empty_request_id: Option<Uuid>,
}

async fn touch(token_hash: &str) -> laravel::Result<Runner> {
    let active = db::table("runners").filter(col("token_hash").eq(token_hash) & col("revoked_at").is_null());
    // This must be the first statement in each mutation transaction. The row update serializes
    // requests for one runner on PostgreSQL and acquires SQLite's write lock before any reads.
    let changed = active
        .update(db::values! { "last_contact_at": db::raw!("CURRENT_TIMESTAMP") })
        .await?;
    laravel::abort_unless(changed == 1, 401)?;
    active.first().await?.or_abort(401)
}

async fn heartbeat(request: Request) -> laravel::Result<NoContent> {
    let hash = token_hash(&request)?;
    db::transaction_with_attempts(5, async |_| touch(&hash).await.map(|_| NoContent)).await
}

async fn claim(request: Request) -> laravel::Result<Response> {
    let hash = token_hash(&request)?;
    let data = body_json(&request)?;
    let id = data["request_id"].as_str().and_then(parse_uuid).or_abort(422)?;
    let payload = db::transaction_with_attempts(5, async |_| {
        let runner = touch(&hash).await?;
        jobs::claim(&runner, id).await
    })
    .await?;
    Ok(match payload {
        Some(value) => Json(value).into_response(),
        None => NoContent.into_response(),
    })
}

fn body_json(request: &Request) -> laravel::Result<Value> {
    let bytes = request.content().or_abort(422)?;
    let value = serde_json::from_slice::<Value>(bytes).map_err(|_| laravel::abort_with(422, "Invalid JSON."))?;
    laravel::abort_unless(value.is_object(), 422)?;
    Ok(value)
}

fn parse_uuid(value: &str) -> Option<Uuid> {
    let bytes = value.as_bytes();
    if bytes.len() != 36 || [8, 13, 18, 23].into_iter().any(|position| bytes[position] != b'-') {
        return None;
    }
    Uuid::parse_str(value).ok()
}

fn token_hash(request: &Request) -> laravel::Result<String> {
    let token = request
        .bearer_token()
        .filter(|value| value.len() == 64 && value.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)))
        .or_abort(401)?;
    Ok(sha256(token.as_bytes()))
}

fn sha256(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}
