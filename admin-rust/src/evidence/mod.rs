//! Private evidence stored at the disk and object key recorded in `job_artifacts`.

mod canonical;
#[cfg(not(feature = "aws-sdk"))]
mod s3;

pub(crate) use canonical::canonical_json;

use laravel::db::{self, col};
use laravel::prelude::{IntoResponse, Response};
use laravel::storage::{self, Bytes};
use serde_json::Value;
use uuid::Uuid;

const PREVIEW_LIMIT: u64 = 1024 * 1024;

#[derive(db::FromRow)]
struct Location {
    disk: String,
    path: String,
}

/// Stream an authorized artifact as an attachment, using its original filename.
pub async fn download(disk: &str, path: &str, name: &str) -> laravel::Result<Response> {
    Ok(storage::disk(disk)?.download(path)?.name(name).into_response())
}

/// Read a JSON preview for a job already scoped and authorized by the caller.
pub async fn json(job_id: &str, name: &str) -> laravel::Result<Option<Value>> {
    let id = Uuid::parse_str(job_id).map_err(|_| laravel::abort(404))?;
    let location = db::table("job_artifacts")
        .select(("disk", "path"))
        .filter(col("job_id").eq(id) & col("name").eq(name) & col("size").le(PREVIEW_LIMIT as i64))
        .first::<Location>()
        .await?;
    let Some(location) = location else {
        return Ok(None);
    };
    let bytes = match storage::disk(&location.disk)?
        .get_with_limit(&location.path, PREVIEW_LIMIT)
        .await
    {
        Ok(bytes) => bytes,
        Err(error) if error.is::<storage::NotFound>() || error.is::<storage::TooLarge>() => return Ok(None),
        Err(error) => return Err(error),
    };
    Ok(serde_json::from_slice::<Value>(&bytes)
        .ok()
        .filter(|value| value.is_object() || value.is_array()))
}

/// Return the verdict when exactly one check matches the criterion.
pub fn verdict(report: Option<&Value>, criterion: &str) -> Option<&'static str> {
    let report = report?;
    let verdicts = rows(report, "verdicts")
        .filter(|row| row["criterion"].as_str() == Some(criterion))
        .map(|row| match row["status"].as_str() {
            Some("passed") => Some("pass"),
            Some("failed") => Some("fail"),
            Some("inconclusive") => Some("unverified"),
            _ => None,
        });
    let checks = rows(report, "checks")
        .filter(|row| row["name"].as_str() == Some(criterion) || row["label"].as_str() == Some(criterion))
        .map(|row| match row["passed"].as_bool() {
            Some(true) => Some("pass"),
            Some(false) => Some("fail"),
            None => Some("unverified"),
        });
    let mut matching = verdicts.chain(checks);
    let result = matching.next().flatten();
    result.filter(|_| matching.next().is_none())
}

fn rows<'a>(report: &'a Value, field: &str) -> impl Iterator<Item = &'a Value> {
    report[field].as_array().into_iter().flatten()
}

pub(crate) async fn write(disk: &str, path: &str, bytes: Bytes) -> laravel::Result<()> {
    storage::disk(disk)?.put(path, bytes).await
}
