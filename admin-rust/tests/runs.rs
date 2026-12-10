use app::models::User;
use laravel::db;
use laravel::model::create;
use laravel::testing::{TestRequest, TestResponse, prelude::*};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use uuid::Uuid;

const BASE: &str = "/projects/runs";
const TOKEN: &str = "b123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
const REFUND: &str = " \n{\"id\":\"refund\",\"name\":\"Refund\"}\n";
const UPDATED_REFUND: &str = "{\"id\":\"refund\",\"name\":\"Changed\"}";
const DELIVERY: &str = "{\"id\":\"delivery\",\"name\":\"Delivery\"}";

fn web(request: TestRequest, user: &User) -> TestRequest {
    request
        .acting_as(user)
        .with_session(json!({"auth.session_version": user.session_version}))
}

fn inertia(request: TestRequest, user: &User, version: &str) -> TestRequest {
    web(request, user)
        .header("x-inertia", "true")
        .header("x-inertia-version", version)
        .header("accept", "text/html, application/xhtml+xml")
}

async fn asset_version(app: &Application) -> String {
    app.get("/login")
        .await
        .assert_ok()
        .assert_inertia()
        .page()
        .version
        .clone()
}

fn runner(request: TestRequest) -> TestRequest {
    request
        .header("authorization", format!("Bearer {TOKEN}"))
        .header("accept", "application/json")
}

fn location(response: &TestResponse) -> String {
    response.assert_redirect().header("location").unwrap().to_owned()
}

async fn project(slug: &str) -> Uuid {
    let id = Uuid::new_v4();
    db::query!("INSERT INTO projects (id, name, slug) VALUES ({id}, {slug}, {slug})")
        .insert()
        .await
        .unwrap();
    id
}

async fn setup() -> (User, User, Uuid) {
    laravel::storage::fake("local").unwrap();
    let project = project("runs").await;
    let author = create!(User {
        name: "Author",
        email: "author@runs.test",
        site_admin: false,
        session_version: 0,
    })
    .await
    .unwrap();
    let reader = create!(User {
        name: "Reader",
        email: "reader@runs.test",
        site_admin: false,
        session_version: 0,
    })
    .await
    .unwrap();
    db::query!("INSERT INTO project_members (project_id, user_id, role) VALUES ({project}, {author.id}, 'author'), ({project}, {reader.id}, 'reader')")
        .insert().await.unwrap();
    let environment = Uuid::new_v4();
    let registry = db::Json(json!({"suites": {"python-suite": {"description":"Suite"}}, "judges": ["candidate"]}));
    db::query!(
        "INSERT INTO environments (id, project_id, slug, name, registry, authors_can_run, application_version)
                VALUES ({environment}, {project}, 'test', 'Test', {registry}, TRUE, 'default-version')"
    )
    .insert()
    .await
    .unwrap();
    let runner = Uuid::new_v4();
    let token_hash = format!("{:x}", Sha256::digest(TOKEN.as_bytes()));
    let operations = db::Json(json!(["execute", "repeat", "regrade"]));
    db::query!(
        "INSERT INTO runners (id, project_id, environment_id, name, token_hash, operations)
                VALUES ({runner}, {project}, {environment}, 'Test runner', {token_hash}, {operations})"
    )
    .insert()
    .await
    .unwrap();
    (author, reader, environment)
}

async fn publish(app: &Application, author: &User, name: &str, text: &str) -> String {
    let scenario = location(
        &web(app.post(format!("{BASE}/scenarios")), author)
            .json(json!({"name": name, "format": "json", "scenario_text": text}))
            .await,
    );
    web(app.post(format!("{scenario}/publish")), author)
        .await
        .assert_redirect();
    scenario
}

async fn queue(app: &Application, actor: &User, input: Value) -> String {
    location(&web(app.post(format!("{BASE}/runs")), actor).json(input).await)
}

async fn claim(app: &Application) -> Value {
    let result = runner(app.post("/api/runner/claim"))
        .json(json!({"request_id": Uuid::new_v4()}))
        .await;
    result.assert_ok().json()
}

async fn finish(app: &Application, job: &str, status: &str, metadata: Value) {
    runner(app.post(format!("/api/runner/jobs/{job}/finish")))
        .json(json!({"status": status, "metadata": metadata}))
        .await
        .assert_no_content();
}

async fn upload(app: &Application, job: &str, name: &str, body: &str) {
    runner(app.put(format!("/api/runner/jobs/{job}/artifacts/{name}")))
        .header("content-type", "application/octet-stream")
        .body(body.to_owned())
        .await
        .assert_no_content();
}

fn id(path: &str) -> &str {
    path.rsplit('/').next().unwrap()
}

async fn upload_recorded_target(app: &Application, payload: &Value, application_version: Value) {
    let manifest = json!({
        "job_id": payload["job_id"], "source_job_id": payload["source_job_id"],
        "environment": payload["environment"], "application_version": application_version,
        "resolution": {"name":"refund", "sha256":"a".repeat(64), "repeat":{"contract":"refund/v1", "initial_snapshot":"initial", "initial_reader":"refund_transactions"}},
    });
    upload(
        app,
        payload["job_id"].as_str().unwrap(),
        "manifest.json",
        &manifest.to_string(),
    )
    .await;
}

#[laravel::test]
async fn follow_up_reports_compare_recorded_provenance_without_filling_historical_gaps(app: Application) {
    let version = asset_version(&app).await;
    let (author, reader, _) = setup().await;
    let scenario = publish(&app, &author, "Refund", REFUND).await;
    let run = queue(&app, &author, json!({"environment":"test", "scenario":id(&scenario)})).await;
    let source = claim(&app).await;
    let source_job = source["job_id"].as_str().unwrap();
    let transcript = |generated_inputs: Value| {
        json!({"format":"simulhausen-transcript/1", "world_seed":null, "generated_inputs":generated_inputs}).to_string()
    };
    let source_transcript = transcript(json!({"generated_rows":{}, "answer":" x "}));
    let metadata = json!({
        "world_seed": null, "generated_inputs": {"generated_rows":{}, "answer":" x "}, "initial_world": {"sha256":"b".repeat(64)},
        "provenance_version":1, "grading_settings_sha256":"c".repeat(64),
        "criteria": [], "checks": [], "judge": {"effective_model":"original", "score_threshold":null}, "repeatable":true,
    });
    upload_recorded_target(&app, &source, source["application_version"].clone()).await;
    upload(&app, source_job, "transcript.json", &source_transcript).await;
    finish(&app, source_job, "pass", metadata.clone()).await;
    let original = inertia(app.get(&run), &reader, &version).await;
    assert!(original.json()["props"]["jobs"][0].get("source_comparison").is_none());

    let actions = format!("{run}/jobs/{source_job}/actions");
    let mut execute_path = None;
    for (operation, case, expected) in [
        ("repeat", "repeat", ["same", "same", "same", "same", "same"]),
        (
            "regrade",
            "verified regrade",
            ["same", "same", "same", "changed", "changed"],
        ),
        (
            "regrade",
            "unverified recording",
            ["unknown", "same", "unknown", "changed", "changed"],
        ),
        (
            "execute",
            "partial history",
            ["unknown", "same", "unknown", "unknown", "unknown"],
        ),
        (
            "execute",
            "changed shape",
            ["changed", "same", "changed", "same", "same"],
        ),
        (
            "execute",
            "changed whitespace",
            ["changed", "same", "same", "same", "same"],
        ),
        (
            "execute",
            "missing transcript",
            ["unknown", "same", "same", "same", "same"],
        ),
        (
            "execute",
            "legacy grading metadata",
            ["same", "same", "same", "unknown", "unknown"],
        ),
    ] {
        let input = match operation {
            "regrade" => json!({"operation":operation, "judge_alias":"candidate", "application_version":"judge-build"}),
            _ => json!({"operation":operation}),
        };
        let path = location(&web(app.post(&actions), &author).json(input).await);
        let child = claim(&app).await;
        let child_id = child["job_id"].as_str().unwrap();
        let (recorded_version, mut child_metadata) = match case {
            "verified regrade" | "unverified recording" => (
                child["application_version"].clone(),
                json!({
                    "world_seed":null, "generated_inputs":{"generated_rows":{}, "answer":" x "}, "criteria":[], "checks":[],
                    "provenance_version":1, "grading_settings_sha256":"d".repeat(64),
                    "judge":{"effective_model":"candidate", "score_threshold":null},
                }),
            ),
            "partial history" => (
                Value::Null,
                json!({"world_seed":null, "generated_inputs":{"generated_rows":{}, "answer":" x "}, "criteria":[], "judge":{"model":null}}),
            ),
            "changed shape" => (json!("other-version"), metadata.clone()),
            _ => (child["application_version"].clone(), metadata.clone()),
        };
        if case == "legacy grading metadata" {
            child_metadata.as_object_mut().unwrap().remove("provenance_version");
            child_metadata["judge"] = json!({"model":"original", "score_threshold":null});
        }
        upload_recorded_target(&app, &child, recorded_version).await;
        if case == "verified regrade" {
            upload(&app, child_id, "source-transcript.json", &source_transcript).await;
        } else if case == "unverified recording" {
            upload(&app, child_id, "source-transcript.json", "{}").await;
        }
        if case == "changed shape" {
            upload(
                &app,
                child_id,
                "transcript.json",
                &transcript(json!({"generated_rows":[], "answer":" x "})),
            )
            .await;
        } else if case == "changed whitespace" {
            upload(
                &app,
                child_id,
                "transcript.json",
                &transcript(json!({"generated_rows":{}, "answer":"x"})),
            )
            .await;
        } else if case != "missing transcript" {
            upload(&app, child_id, "transcript.json", &source_transcript).await;
        }
        finish(&app, child_id, "pass", child_metadata).await;
        let report = inertia(app.get(format!("{path}?attempt={child_id}")), &reader, &version).await;
        let [world_inputs, scenario_revision, target, judge, settings] = expected;
        report.assert_ok().assert_json_path(
            "props.jobs.0.source_comparison",
            json!({
                "source_run_id": id(&run), "source_job_id": source_job, "world_inputs": world_inputs,
                "scenario_revision": scenario_revision, "target": target, "judge": judge, "settings": settings,
            }),
        );
        if case == "partial history" {
            execute_path = Some(path);
        }
    }

    // A lineage pointer that resolves only in a different project cannot provide evidence or a report link.
    let outside = project("other-provenance").await;
    let source_uuid = Uuid::parse_str(source_job).unwrap();
    db::query!("UPDATE jobs SET project_id = {outside} WHERE id = {source_uuid}")
        .update()
        .await
        .unwrap();
    inertia(app.get(execute_path.unwrap()), &reader, &version)
        .await
        .assert_ok()
        .assert_json_path("props.run.source_attempt_run_id", Value::Null)
        .assert_json_path(
            "props.jobs.0.source_comparison",
            json!({
                "source_run_id": null, "source_job_id": source_job, "world_inputs":"unknown",
                "scenario_revision":"unknown", "target":"unknown", "judge":"unknown", "settings":"unknown",
            }),
        );
}

#[laravel::test]
async fn suite_gate_and_repeat_keep_the_released_bytes_and_attempt_inventory(app: Application) {
    let version = asset_version(&app).await;
    let (author, reader, _) = setup().await;
    let refund = publish(&app, &author, "Refund", REFUND).await;
    let delivery = publish(&app, &author, "Delivery", DELIVERY).await;
    web(app.post(format!("{BASE}/suites")), &author)
        .json(json!({"name":"Shipping"}))
        .await
        .assert_redirect();
    let suite_id: Uuid = db::query!("SELECT id FROM suites WHERE name = 'Shipping'")
        .scalar()
        .await
        .unwrap()
        .unwrap();
    let suite = format!("{BASE}/suites/{suite_id}");
    web(app.put(&suite), &author)
        .json(json!({
            "name":"Shipping", "members":[{"scenario":id(&refund)}, {"scenario":id(&delivery)}],
            "policy":{"fail_below":0.5, "warn_below":1, "scenario":[{"scenario_id":"refund", "attempts":2}]},
        }))
        .await
        .assert_redirect();
    web(app.post(format!("{suite}/publish")), &author)
        .await
        .assert_redirect();
    update_refund(&app, &author, &refund).await;
    let run = queue(&app, &author, json!({"environment":"test", "suite":id(&suite)})).await;
    web(app.post(format!("{run}/repeat")), &reader).await.assert_status(403);
    let mut passing_attempt = Value::Null;
    for _ in 0..3 {
        let payload = claim(&app).await;
        let refunded = payload["scenario_id"] == "refund";
        if refunded {
            assert_eq!(payload["scenario_text"], REFUND);
            passing_attempt = payload["job_id"].clone();
        }
        finish(
            &app,
            payload["job_id"].as_str().unwrap(),
            if refunded { "pass" } else { "fail" },
            json!({}),
        )
        .await;
    }
    let view = inertia(app.get(&run), &author, &version).await;
    view.assert_ok()
        .assert_inertia()
        .component("Runs/Show")
        .has_count("jobs", 3);
    view.assert_json_path("props.run.status", "warn")
        .assert_json_path("props.run.gate.ordinary_verified", 2)
        .assert_json_path("props.run.can_repeat_suite", true);
    assert!(
        view.json()["props"]["run"]["manifest"]["scenarios"][0]
            .get("scenario_text")
            .is_none()
    );
    let selected = format!("{run}?attempt={}", passing_attempt.as_str().unwrap());
    inertia(app.get(selected), &author, &version)
        .await
        .assert_json_path("props.run.selected_job_id", &passing_attempt);

    let repeat = location(&web(app.post(format!("{run}/repeat")), &author).await);
    let manifest = web(app.get(format!("{repeat}/manifest")), &reader).await;
    manifest.assert_ok().assert_header("cache-control", "private, no-store");
    let manifest: Value = serde_json::from_str(&manifest.text()).unwrap();
    assert_eq!(manifest["source_run_id"], id(&run));
    assert_eq!(manifest["attempts"][id(&refund)], 2);
    assert_eq!(manifest["scenarios"][0]["scenario_text"], REFUND);
}

#[laravel::test]
async fn saved_evidence_drives_replay_comparisons_and_calibration(app: Application) {
    let version = asset_version(&app).await;
    let (author, reader, environment) = setup().await;
    let outside = project("outside").await;
    db::query!("INSERT INTO project_members (project_id, user_id, role) VALUES ({outside}, {reader.id}, 'reader')")
        .insert()
        .await
        .unwrap();
    let scenario = publish(&app, &author, "Refund", REFUND).await;
    let run = queue(&app, &author, json!({"environment":"test", "scenario":id(&scenario)})).await;
    let payload = claim(&app).await;
    let job = payload["job_id"].as_str().unwrap();
    let report = "{\"verdicts\":[{\"criterion\":\"Pay once\",\"status\":\"failed\"}]}";
    runner(app.post(format!("/api/runner/jobs/{job}/events")))
        .json(json!({"stream_id":"play", "offset":0, "events":[{"kind":"started"},{"kind":"finished"}]}))
        .await
        .assert_no_content();
    upload(&app, job, "manifest.json", "{}").await;
    upload(&app, job, "transcript.json", "[]").await;
    upload(&app, job, "result.json", report).await;
    finish(&app, job, "fail", json!({"repeatable":true})).await;

    let response = inertia(app.get(&run), &reader, &version).await;
    response
        .assert_ok()
        .assert_json_path("props.jobs.0.result.verdicts.0.status", "failed")
        .assert_json_path(
            "props.jobs.0.available_actions",
            json!(["execute", "repeat", "regrade"]),
        );
    let artifact = response.json()["props"]["artifacts"]
        .as_array()
        .unwrap()
        .iter()
        .find(|file| file["name"] == "result.json")
        .unwrap()["id"]
        .as_str()
        .unwrap()
        .to_owned();
    let download = format!("{run}/artifacts/{artifact}");
    assert_eq!(web(app.get(&download), &reader).await.text(), report);
    web(app.get(download.replace("/runs/runs/", "/outside/runs/")), &reader)
        .await
        .assert_status(404);
    let events = web(app.get(format!("{run}/events?after=1")), &reader).await;
    events
        .assert_ok()
        .assert_json_path("events.0.event.kind", "finished")
        .assert_json_path("has_more", false);
    web(app.get(format!("{run}/events?after=2")), &reader)
        .await
        .assert_json_path("next", Value::Null);

    let review = format!("{run}/jobs/{job}/reviews");
    let label =
        json!({"criterion":"Pay once", "verdict":"pass", "reason":"One credit", "expected_answer":"A single credit"});
    web(app.post(&review), &reader).json(&label).await.assert_status(403);
    inertia(app.post(&review).json(&label), &author, &version)
        .from(&run)
        .await
        .assert_redirect();
    let actions = format!("{run}/jobs/{job}/actions");
    inertia(
        app.post(&actions)
            .json(json!({"operation":"regrade", "judge_alias":"unknown"})),
        &author,
        &version,
    )
    .from(&run)
    .await
    .assert_redirect_back_with_errors(&["judge_alias"]);
    update_refund(&app, &author, &scenario).await;
    let scenario_id = Uuid::parse_str(id(&scenario)).unwrap();
    let revision: Uuid =
        db::query!("SELECT id FROM scenario_revisions WHERE scenario_id = {scenario_id} ORDER BY number DESC LIMIT 1")
            .scalar()
            .await
            .unwrap()
            .unwrap();
    let regrade = location(
        &web(app.post(&actions), &author)
            .json(json!({"operation":"regrade", "judge_alias":"candidate", "revision": revision}))
            .await,
    );
    let candidate = claim(&app).await;
    assert_eq!(candidate["source_job_id"], job);
    assert_eq!(candidate["inputs"]["judge_alias"], "candidate");
    assert_eq!(candidate["original_revision"], payload["revision"]);
    assert_eq!(candidate["scenario_text"], UPDATED_REFUND);
    let candidate = candidate["job_id"].as_str().unwrap();
    runner(app.get(format!("/api/runner/jobs/{candidate}/inputs/transcript.json")))
        .await
        .assert_ok();
    upload(
        &app,
        candidate,
        "result.json",
        "{\"verdicts\":[{\"criterion\":\"Pay once\",\"status\":\"passed\"}]}",
    )
    .await;
    finish(&app, candidate, "pass", json!({})).await;
    inertia(app.get(&regrade), &reader, &version)
        .await
        .assert_json_path("props.run.source_attempt_run_id", id(&run))
        .assert_json_path("props.jobs.0.source_comparison.scenario_revision", "changed");

    inertia(
        app.get(format!("{BASE}/calibration/compare?candidate={candidate}")),
        &reader,
        &version,
    )
    .await
    .assert_ok()
    .assert_json_path("props.comparison.rows.0.original", "fail")
    .assert_json_path("props.comparison.rows.0.candidate", "pass");
    inertia(
        app.get(format!(
            "{BASE}/calibration/dataset?environment={environment}&judge=candidate"
        )),
        &reader,
        &version,
    )
    .await
    .assert_ok()
    .assert_json_path("props.dataset.recordings", 1)
    .assert_json_path("props.dataset.paired", 1)
    .assert_json_path("props.dataset.original_matches", 0)
    .assert_json_path("props.dataset.candidate_matches", 1);
    inertia(
        app.get(format!("{BASE}/calibration?sort=human&direction=asc")),
        &reader,
        &version,
    )
    .await
    .assert_ok()
    .assert_json_path("props.reviewSort.key", "human")
    .assert_json_path("props.reviews.total", 1);
    let export = web(app.get(format!("{BASE}/calibration/export")), &reader).await;
    export.assert_ok().assert_header("content-type", "application/x-ndjson");
    let row: Value = serde_json::from_str(&export.text()).unwrap();
    assert_eq!(row["review"]["expected_answer"], "A single credit");
    let outside = web(app.get("/projects/outside/calibration/export"), &reader).await;
    outside.assert_ok();
    assert!(outside.text().is_empty());
    inertia(
        app.get(format!("{BASE}/compare?left={}&right={}", id(&run), id(&regrade))),
        &reader,
        &version,
    )
    .await
    .assert_ok()
    .assert_json_path("props.comparisons.0.transition", "changed_basis");

    web(app.post(&actions), &author)
        .json(json!({"operation":"repeat"}))
        .await
        .assert_redirect();
    let repeated = claim(&app).await;
    assert_eq!(repeated["operation"], "repeat");
    assert_eq!(repeated["source_job_id"], job);
    finish(&app, repeated["job_id"].as_str().unwrap(), "pass", json!({})).await;
    web(app.post(&actions), &author)
        .json(json!({"operation":"execute", "application_version":"new-version"}))
        .await
        .assert_redirect();
    let appended = claim(&app).await;
    assert_eq!(appended["source_job_id"], job);
    assert_eq!(appended["scenario_text"], REFUND);
    assert_eq!(appended["application_version"], "new-version");
    finish(&app, appended["job_id"].as_str().unwrap(), "pass", json!({})).await;
    queue(
        &app,
        &author,
        json!({"environment":"test", "registered_suite":"python-suite"}),
    )
    .await;
    let python = claim(&app).await;
    assert_eq!(python["manifest"]["suite"], "python-suite");
    assert_eq!(python["source"], "registered");
}

async fn update_refund(app: &Application, author: &User, scenario: &str) {
    web(app.put(scenario), author)
        .json(json!({
            "name":"Changed", "format":"json", "scenario_text":UPDATED_REFUND, "draft_version":1,
        }))
        .await
        .assert_redirect();
    web(app.post(format!("{scenario}/publish")), author)
        .await
        .assert_redirect();
}
