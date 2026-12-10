use std::path::Path;
use std::time::Duration;

use laravel::db;
use tokio::process::Command;
use tokio::time::timeout;
use uuid::Uuid;

use super::scenarios::published_record;
use super::{Format, digest};

pub async fn import_git(project: &str, source: &str, mirror: &str, commit: &str, path: &str) -> laravel::Result<usize> {
    let source = db::query!(
        "SELECT s.id, s.project_id, s.repository FROM git_sources s
        INNER JOIN projects p ON p.id = s.project_id WHERE p.slug = {project} AND s.name = {source}"
    )
    .select_one()
    .await?
    .ok_or_else(|| laravel::abort_with(422, "Register the Git source in the project settings first."))?;
    let source_id: Uuid = source.try_get("id")?;
    let project_id: Uuid = source.try_get("project_id")?;
    let repository: String = source.try_get("repository")?;

    let (format, text) = read_blob(mirror, commit, path, &repository).await?;
    let cases = format.scenarios(&text)?;
    let checksum = digest(&text);
    let source_key = source_id.to_string();

    db::transaction_with_attempts(5, async |_| {
        // Serialize imports of one source and reserve the SQLite write lock before reading.
        let locked = db::query!(
            "UPDATE git_sources SET updated_at = updated_at
            WHERE id = {source_id} AND project_id = {project_id} AND repository = {repository}"
        )
        .update()
        .await?;
        if locked == 0 {
            return Err(laravel::abort_with(
                422,
                "The registered Git source changed during import.",
            ));
        }

        let mut count = 0;
        for (stable_id, name) in &cases {
            let new_id = Uuid::new_v4();
            db::query!(
                "INSERT INTO scenarios
                (id, project_id, source_key, scenario_id, source, git_source_id, name, created_at, updated_at)
                VALUES ({new_id}, {project_id}, {source_key}, {stable_id}, 'git', {source_id}, {name},
                        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                ON CONFLICT (project_id, source_key, scenario_id) DO NOTHING"
            )
            .statement()
            .await?;

            let id: Uuid = db::query!(
                "SELECT id FROM scenarios
                WHERE project_id = {project_id} AND source_key = {source_key} AND scenario_id = {stable_id}"
            )
            .scalar()
            .await?
            .ok_or_else(|| laravel::abort_with(500, "Imported scenario record is missing."))?;
            let duplicate: Option<String> = db::query!(
                "SELECT id FROM scenario_revisions
                WHERE scenario_id = {id} AND git_commit = {commit} AND git_path = {path} LIMIT 1"
            )
            .scalar()
            .await?;
            if duplicate.is_some() {
                continue;
            }

            db::query!(
                "UPDATE scenarios SET name = {name}, updated_at = CURRENT_TIMESTAMP
                WHERE project_id = {project_id} AND id = {id}"
            )
            .update()
            .await?;
            published_record(id, name, format.name(), &text, &checksum, None, Some((commit, path))).await?;
            count += 1;
        }
        Ok(count)
    })
    .await
}

async fn read_blob(mirror: &str, commit: &str, path: &str, repository: &str) -> laravel::Result<(Format, String)> {
    let format = Path::new(path)
        .extension()
        .and_then(|value| value.to_str())
        .and_then(|extension| Format::parse(&extension.to_ascii_lowercase()));
    let format = format
        .filter(|_| {
            object_id(commit)
                && path.len() <= 1000
                && !path.starts_with('/')
                && !path.split('/').any(|part| matches!(part, "." | ".."))
                && !path.contains('\0')
        })
        .ok_or_else(|| {
            laravel::abort_with(
                422,
                "Supply a full commit ID and a repository-relative .toml or .json path.",
            )
        })?;

    let origin = git(mirror, &["remote", "get-url", "origin"]).await?;
    if std::str::from_utf8(&origin)?.trim_end_matches(['\r', '\n']) != repository {
        return Err(laravel::abort_with(
            422,
            "The mirror origin URL differs from the registered repository.",
        ));
    }
    let kind = git(mirror, &["cat-file", "-t", commit]).await?;
    if std::str::from_utf8(&kind)?.trim() != "commit" {
        return Err(laravel::abort_with(422, "The Git object must be a commit."));
    }

    let tracked = || laravel::abort_with(422, "Choose one tracked regular file of up to 1 MB.");
    let entry = git(mirror, &["ls-tree", "-z", commit, "--", path]).await?;
    let entry = std::str::from_utf8(&entry)?.strip_suffix('\0').ok_or_else(tracked)?;
    let (metadata, filename) = entry.split_once('\t').ok_or_else(tracked)?;
    let object = metadata
        .strip_prefix("100644 blob ")
        .or_else(|| metadata.strip_prefix("100755 blob "))
        .filter(|object| object_id(object) && filename == path)
        .ok_or_else(tracked)?;
    let size = git(mirror, &["cat-file", "-s", object]).await?;
    if std::str::from_utf8(&size)?
        .trim()
        .parse::<usize>()
        .ok()
        .is_none_or(|size| size > 1_000_000)
    {
        return Err(tracked());
    }

    let text = git(mirror, &["cat-file", "blob", object]).await?;
    if text.len() > 1_000_000 {
        return Err(tracked());
    }
    let text = String::from_utf8(text).map_err(|_| laravel::abort_with(422, "The scenario file is invalid."))?;
    if text.contains('\0') {
        return Err(laravel::abort_with(422, "The scenario file is invalid."));
    }
    Ok((format, text))
}

fn object_id(value: &str) -> bool {
    matches!(value.len(), 40 | 64)
        && value
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

async fn git(mirror: &str, arguments: &[&str]) -> laravel::Result<Vec<u8>> {
    let failure = || laravel::abort_with(422, "Git could not read that commit or path from the mirror.");
    let mut command = Command::new("git");
    let output = timeout(
        Duration::from_secs(15),
        command
            .kill_on_drop(true)
            .env("GIT_NO_LAZY_FETCH", "1")
            .env("GIT_ALLOW_PROTOCOL", "")
            .args(["--no-replace-objects", "--literal-pathspecs", "-C", mirror])
            .args(arguments)
            .output(),
    )
    .await
    .map_err(|_| failure())?
    .map_err(|_| failure())?;
    if !output.status.success() {
        return Err(failure());
    }
    Ok(output.stdout)
}
