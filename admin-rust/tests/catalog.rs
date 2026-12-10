use std::path::{Path, PathBuf};
use std::process::Command;

use app::models::User;
use laravel::db;
use laravel::model::create;
use laravel::testing::{TestRequest, prelude::*};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use uuid::Uuid;

const PROJECT: &str = "/projects/catalog";
const DRAFT: &str = concat!(
    " \n",
    r#"{"id":"refund","name":"Refund","description":"Refund a café order","target":{"type":"registered","name":"primary"},"script":[{"user":"Refund my order"},{"agent":true}],"checks":[{"type":"reply_contains","text":"refunded"}]}"#,
    "\r\n ",
);
const UPDATED: &str = r#"{"id":"refund","name":"Changed","description":"Refund a changed order","target":{"type":"registered","name":"primary"},"script":[{"user":"Refund my order"},{"agent":true}],"checks":[{"type":"reply_contains","text":"refunded"}]}"#;

fn web(request: TestRequest, user: &User) -> TestRequest {
    request
        .acting_as(user)
        .with_session(json!({ "auth.session_version": user.session_version }))
}

fn inertia(request: TestRequest, user: &User) -> TestRequest {
    web(request, user).header("accept", "text/html, application/xhtml+xml")
}

async fn project(slug: &str) -> Uuid {
    let id = Uuid::new_v4();
    db::query!("INSERT INTO projects (id, slug, name) VALUES ({id}, {slug}, {slug})")
        .insert()
        .await
        .unwrap();
    id
}

async fn user(email: &str, project: Uuid, role: &str) -> User {
    let user = create!(User {
        name: email,
        email: email,
        site_admin: false,
        session_version: 0,
    })
    .await
    .unwrap();
    db::query!("INSERT INTO project_members (project_id, user_id, role) VALUES ({project}, {user.id}, {role})")
        .insert()
        .await
        .unwrap();
    user
}

async fn create_draft(app: &Application, author: &User) -> String {
    let created = web(app.post(format!("{PROJECT}/scenarios")), author)
        .json(json!({"name":"Refund","format":"json","scenario_text":DRAFT}))
        .await;
    created.assert_status(303);
    created.header("location").unwrap().to_owned()
}

#[laravel::test]
async fn scenario_revisions_keep_bytes_and_reject_stale_author_edits(app: Application) {
    let project_id = project("catalog").await;
    project("outside").await;
    let author = user("author@example.test", project_id, "author").await;
    let reader = user("reader@example.test", project_id, "reader").await;
    let path = create_draft(&app, &author).await;
    let export = format!("{path}/export");
    let publish = format!("{path}/publish");

    inertia(app.get(&path), &reader).await.assert_status(404);
    inertia(app.get(PROJECT), &reader)
        .await
        .assert_ok()
        .assert_inertia()
        .has_count("scenarios", 0);
    web(app.get(format!("{export}?draft=1")), &author)
        .await
        .assert_ok()
        .assert_header("x-content-type-options", "nosniff");
    assert_eq!(web(app.get(format!("{export}?draft=1")), &author).await.text(), DRAFT,);

    web(app.post(&publish), &author)
        .json(json!({"draft_version":1}))
        .await
        .assert_status(303);
    let first = inertia(app.get(&path), &author).await;
    first
        .assert_ok()
        .assert_inertia()
        .component("Scenarios/Edit")
        .has_count("revisions", 1);
    let first = first.assert_inertia().page().props["scenario"]["latest_revision_id"]
        .as_str()
        .unwrap()
        .to_owned();
    web(app.post(&publish), &author)
        .json(json!({"draft_version":1}))
        .await
        .assert_status(303);

    web(app.put(&path), &author)
        .json(json!({
            "name":"New draft name", "format":"json", "scenario_text":UPDATED, "draft_version":1,
        }))
        .await
        .assert_status(303);
    web(app.post(&publish), &author)
        .json(json!({"draft_version":1}))
        .await
        .assert_status(422)
        .assert_json_path(
            "errors.draft_version.0",
            "Reload the draft before editing or publishing.",
        );
    inertia(
        app.put(&path).json(json!({
            "name":"Stale writer", "format":"json", "scenario_text":DRAFT,"draft_version":1,
        })),
        &author,
    )
    .header("x-inertia", "true")
    .from(&path)
    .await
    .assert_redirect_back_with_errors(&["draft_version"]);

    inertia(app.get(&path), &reader)
        .await
        .assert_ok()
        .assert_inertia()
        .has_count("revisions", 1);
    let hidden = inertia(app.get(&path), &reader).await.assert_inertia();
    let hidden = &hidden.page().props["scenario"];
    assert_eq!(hidden["name"], "Refund");
    assert_eq!(hidden["draft_version"], 0);
    assert_eq!(hidden["draft_text"], Value::Null);
    assert_eq!(hidden["scenario_text"], DRAFT);
    web(app.get(format!("{export}?draft=1")), &reader)
        .await
        .assert_status(403);
    web(app.get(path.replace("/catalog/", "/outside/")), &author)
        .await
        .assert_status(404);

    web(app.post(&publish), &author)
        .json(json!({"draft_version":2}))
        .await
        .assert_status(303);
    let pinned = web(app.get(format!("{export}?revision={first}")), &reader).await;
    pinned
        .assert_ok()
        .assert_header("content-disposition", "attachment; filename=\"refund.json\"");
    assert_eq!(pinned.text(), DRAFT);
    assert_eq!(web(app.get(&export), &reader).await.text(), UPDATED);
}

#[laravel::test]
async fn suite_manifests_pin_exact_published_bytes_and_isolate_ci_credentials(app: Application) {
    let project_id = project("catalog").await;
    let other_id = project("other").await;
    let author = user("author@example.test", project_id, "author").await;
    let path = create_draft(&app, &author).await;
    web(app.post(format!("{path}/publish")), &author)
        .await
        .assert_status(303);
    let scenario = path.rsplit('/').next().unwrap();

    web(app.post(format!("{PROJECT}/suites")), &author)
        .json(json!({"name":"Release suite"}))
        .await
        .assert_status(303);
    let suite: Uuid = db::query!("SELECT id FROM suites WHERE project_id = {project_id}")
        .scalar()
        .await
        .unwrap()
        .unwrap();
    let suite_path = format!("{PROJECT}/suites/{suite}");
    web(app.post(format!("{suite_path}/publish")), &author)
        .header("accept", "application/json")
        .await
        .assert_status(422);
    let invalid = web(app.put(&suite_path), &author)
        .json(json!({
            "name":"Release suite", "members":[{"scenario":scenario}],
            "policy":{"fail_below":0.8,"warn_below":0.5}
        }))
        .await;
    invalid.assert_status(422);
    assert_eq!(
        invalid.json()["errors"]["policy.fail_below"][0],
        "The fail threshold must be at most the warn threshold."
    );
    web(app.put(&suite_path), &author)
        .json(json!({
            "name":"Release suite", "members":[{"scenario":scenario}],
            "policy":{"attempts":2,"scenario":[{"case_id":scenario,"attempts":3}]}
        }))
        .await
        .assert_status(303);
    web(app.post(format!("{suite_path}/publish")), &author)
        .await
        .assert_status(303);

    let release: Uuid = db::query!("SELECT id FROM suite_releases WHERE suite_id = {suite} AND version = 1")
        .scalar()
        .await
        .unwrap()
        .unwrap();
    let manifest = format!("{suite_path}/manifest/{release}");
    let api = format!("/api{manifest}");
    let token = "b".repeat(64);
    let other_token = "c".repeat(64);
    for (project, token) in [(project_id, &token), (other_id, &other_token)] {
        let hash = format!("{:x}", Sha256::digest(token));
        db::query!("INSERT INTO suite_manifest_tokens (project_id, token_hash) VALUES ({project}, {hash})")
            .insert()
            .await
            .unwrap();
    }
    app.get(&api).await.assert_status(401);
    app.get(&api)
        .header("authorization", format!("Bearer {other_token}"))
        .await
        .assert_status(404);
    app.get(api.replace("/catalog/", "/other/"))
        .header("authorization", format!("Bearer {token}"))
        .await
        .assert_status(404);
    let first = app.get(&api).header("authorization", format!("Bearer {token}")).await;
    first.assert_ok().assert_header("cache-control", "private, no-store");
    let text = first.text();
    let decoded = first.json();
    assert_eq!(decoded["release_version"], 1);
    assert_eq!(decoded["scenarios"][0]["scenario_text"], DRAFT);
    assert_eq!(
        decoded["scenarios"][0]["scenario_sha256"],
        format!("{:x}", Sha256::digest(DRAFT))
    );
    assert_eq!(web(app.get(&manifest), &author).await.text(), text);

    web(app.put(&path), &author)
        .json(json!({
            "name":"Changed","format":"json","scenario_text":UPDATED,"draft_version":1,
        }))
        .await
        .assert_status(303);
    web(app.post(format!("{path}/publish")), &author)
        .await
        .assert_status(303);
    web(app.post(format!("{suite_path}/publish")), &author)
        .await
        .assert_status(303);

    assert_eq!(
        app.get(&api)
            .header("authorization", format!("Bearer {token}"))
            .await
            .text(),
        text
    );
    let newer: Uuid = db::query!("SELECT id FROM suite_releases WHERE suite_id = {suite} AND version = 2")
        .scalar()
        .await
        .unwrap()
        .unwrap();
    web(app.get(format!("{suite_path}/manifest/{newer}")), &author)
        .await
        .assert_ok()
        .assert_json_path("scenarios.0.scenario_text", UPDATED);
}

#[laravel::test]
async fn directory_and_run_history_disclose_only_project_data_and_sort_before_pagination(app: Application) {
    let project_id = project("catalog").await;
    let outside = project("outside").await;
    let user = user("author@example.test", project_id, "author").await;
    let environment = Uuid::new_v4();
    let registry = json!({"targets":{"target":{"config":"PRIVATE_TARGET_CONFIGURATION"}}});
    db::query!(
        "INSERT INTO environments (id, project_id, slug, name, authors_can_run, registry)
        VALUES ({environment}, {project_id}, 'test', 'Test', TRUE, {registry})"
    )
    .insert()
    .await
    .unwrap();
    let hidden_environment = Uuid::new_v4();
    db::query!(
        "INSERT INTO environments (id, project_id, slug, name, authors_can_run, registry)
        VALUES ({hidden_environment}, {project_id}, 'hidden', 'Hidden', FALSE, {registry})"
    )
    .insert()
    .await
    .unwrap();
    for index in 1..=101_i64 {
        let id = Uuid::new_v4();
        let manifest = json!({"name":format!("Run {index}"),"operation":"execute","environment":"test"});
        let created = format!("2026-01-01 00:{:02}:{:02}", index / 60, index % 60);
        db::query!(
            "INSERT INTO runs (id, project_id, environment_id, created_by, manifest, created_at)
            VALUES ({id}, {project_id}, {environment}, {user.id}, {manifest}, {created})"
        )
        .insert()
        .await
        .unwrap();
        if index == 17 {
            let job = Uuid::new_v4();
            let payload = json!({});
            let reason = "Execution failed; reason: check failed: an agent reply contains PRIVATE_PRODUCT_EVIDENCE";
            db::query!("INSERT INTO jobs
                (id, run_id, project_id, environment_id, scenario_id, operation, payload, status, reason, created_at)
                VALUES ({job}, {id}, {project_id}, {environment}, 'refund', 'execute', {payload}, 'fail', {reason}, {created})")
                .insert().await.unwrap();
        }
    }
    let directory = inertia(app.get("/projects"), &user).await;
    directory
        .assert_ok()
        .assert_inertia()
        .component("Projects/Index")
        .has_count("projects", 1);
    let directory = directory.assert_inertia();
    let activity = &directory.page().props["activity"];
    assert_eq!(activity[project_id.to_string()]["runs"], 101);
    assert_eq!(activity[project_id.to_string()]["latest_name"], "Run 101");
    assert!(activity.get(outside.to_string()).is_none());

    let first = inertia(app.get(format!("{PROJECT}?sort=name&direction=asc")), &user).await;
    first
        .assert_ok()
        .assert_inertia()
        .component("Projects/Show")
        .has_count("runs", 100)
        .has_count("environments", 1);
    assert!(!first.text().contains("PRIVATE_TARGET_CONFIGURATION"));
    let first = first.assert_inertia();
    let first = &first.page().props;
    assert_eq!(first["environments"][0]["registered_targets"], json!(["target"]));
    assert_eq!(first["runs"][0]["name"], "Run 1");
    assert_eq!(first["runs"][99]["name"], "Run 100");
    let next = first["runPages"]["next"].as_str().unwrap();
    let next = inertia(app.get(next), &user).await;
    next.assert_ok().assert_inertia().has_count("runs", 1);
    let next = next.assert_inertia();
    let next = &next.page().props;
    assert_eq!(next["runs"][0]["name"], "Run 101");
    assert_eq!(next["runPages"]["next"], Value::Null);

    let failures = inertia(app.get(format!("{PROJECT}?sort=status&direction=asc")), &user).await;
    failures.assert_ok();
    assert!(!failures.text().contains("PRIVATE_PRODUCT_EVIDENCE"));
    let failures = failures.assert_inertia();
    let first = &failures.page().props["runs"][0];
    assert_eq!(first["name"], "Run 17");
    assert_eq!(first["status"], "fail");
    assert_eq!(first["triage"], "Expected text missing from agent replies");
}

struct Mirror(PathBuf);

impl Mirror {
    fn new() -> Self {
        let path = std::env::temp_dir().join(format!("simulhausen-catalog-test-{}", Uuid::new_v4()));
        std::fs::create_dir(&path).unwrap();
        let mirror = Self(path);
        mirror.git(&["init", "-q"]);
        mirror
    }

    fn git(&self, args: &[&str]) -> String {
        let result = Command::new("git").arg("-C").arg(&self.0).args(args).output().unwrap();
        assert!(result.status.success(), "{}", String::from_utf8_lossy(&result.stderr));
        String::from_utf8(result.stdout).unwrap().trim().to_owned()
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Mirror {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[laravel::test]
async fn git_import_reads_the_registered_commit_and_keeps_related_copy_ids(app: Application) {
    let project_id = project("catalog").await;
    let author = user("author@example.test", project_id, "author").await;
    let path = create_draft(&app, &author).await;
    let source = Uuid::new_v4();
    let repo = "https://example.test/scenarios.git";
    db::query!(
        "INSERT INTO git_sources (id, project_id, name, repository)
        VALUES ({source}, {project_id}, 'Git source', {repo})"
    )
    .insert()
    .await
    .unwrap();
    let mirror = Mirror::new();
    mirror.git(&["remote", "add", "origin", repo]);
    let bytes = "\n[[scenarios]]\nid = \"refund\"\nname = \"Git refund\"\r\n";
    std::fs::write(mirror.path().join("scenario.toml"), bytes).unwrap();
    mirror.git(&["add", "scenario.toml"]);
    mirror.git(&[
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.test",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "Scenario fixture",
    ]);
    let commit = mirror.git(&["rev-parse", "HEAD"]);
    std::fs::write(mirror.path().join("scenario.toml"), "dirty checkout").unwrap();

    let args = [
        "app:git-import",
        "catalog",
        "Git source",
        mirror.path().to_str().unwrap(),
        &commit,
        "scenario.toml",
    ];
    app.command_args(args)
        .await
        .assert_successful()
        .assert_output_contains("Imported 1 scenario revisions.");
    app.command_args(args)
        .await
        .assert_successful()
        .assert_output_contains("Imported 0 scenario revisions.");
    let show = inertia(app.get(&path), &author).await;
    show.assert_ok().assert_inertia().has_count("copies", 1);
    let show = show.assert_inertia();
    let copy = &show.page().props["copies"][0];
    assert_eq!(copy["git_source_id"], source.to_string());
    assert_eq!(copy["source"], "git");
    let git_path = format!("{PROJECT}/scenarios/{}", copy["id"].as_str().unwrap());
    assert_ne!(git_path, path);
    let export = web(app.get(format!("{git_path}/export")), &author).await;
    export.assert_ok();
    assert_eq!(export.text(), bytes);
    web(app.put(&git_path), &author)
        .json(json!({
            "name":"Local edit","format":"json","scenario_text":UPDATED,
        }))
        .await
        .assert_status(403);

    let shortened = &commit[..12];
    app.command_args([
        "app:git-import",
        "catalog",
        "Git source",
        mirror.path().to_str().unwrap(),
        shortened,
        "scenario.toml",
    ])
    .await
    .assert_failed();
}
