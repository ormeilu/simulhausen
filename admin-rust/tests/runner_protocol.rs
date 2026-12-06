//! HTTP contract shared with the Python `remote_runner.client.AdminClient`.

use app::models::User;
use laravel::db::{self, col};
use laravel::model::create;
use laravel::testing::{TestRequest, prelude::*};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use uuid::Uuid;

const API: &str = "/api/runner";
const TOKEN: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
const OTHER_TOKEN: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

struct Queue {
    project: Uuid,
    environment: Uuid,
    run: Uuid,
}

impl Queue {
    async fn create(slug: &str, token: &str, operations: Value) -> Self {
        let user = create!(User {
            name: slug,
            email: format!("{slug}@runner.test"),
            site_admin: false,
            session_version: 0
        })
        .await
        .unwrap();
        let project = Uuid::new_v4();
        let environment = Uuid::new_v4();
        let run = Uuid::new_v4();
        db::table("projects")
            .insert(db::values! { "id": project, "slug": slug, "name": slug })
            .await
            .unwrap();
        db::table("environments")
            .insert(db::values! {
                "id": environment, "project_id": project, "slug": "test", "name": "Test",
                "registry": db::Value::json(json!({})),
            })
            .await
            .unwrap();
        db::table("runs")
            .insert(db::values! {
                "id": run, "project_id": project, "environment_id": environment, "created_by": user.id,
                "manifest": db::Value::json(json!({})), "created_at": db::raw!("CURRENT_TIMESTAMP"),
            })
            .await
            .unwrap();
        Self::register(project, environment, token, operations).await;
        Self {
            project,
            environment,
            run,
        }
    }

    async fn register(project: Uuid, environment: Uuid, token: &str, operations: Value) {
        db::table("runners")
            .insert(db::values! {
                "id": Uuid::new_v4(), "project_id": project, "environment_id": environment,
                "name": "test", "token_hash": digest(token.as_bytes()), "operations": db::Value::json(operations),
            })
            .await
            .unwrap();
    }

    async fn job(&self, operation: &str, extra: Value) -> Value {
        let id = Uuid::new_v4();
        let mut payload = json!({"job_id": id, "operation": operation, "scenario": "test"});
        payload
            .as_object_mut()
            .unwrap()
            .extend(extra.as_object().unwrap().clone());
        db::table("jobs")
            .insert(db::values! {
                "id": id, "project_id": self.project, "environment_id": self.environment, "run_id": self.run,
                "scenario_id": "test", "operation": operation, "status": "queued", "case_id": "test",
                "payload": db::Value::json(&payload), "created_at": db::raw!("CURRENT_TIMESTAMP"),
            })
            .await
            .unwrap();
        payload
    }
}

fn digest(content: &[u8]) -> String {
    format!("{:x}", Sha256::digest(content))
}

fn signed(request: TestRequest, token: &str) -> TestRequest {
    request.header("authorization", format!("Bearer {token}"))
}

fn claim(app: &Application, token: &str, id: Uuid) -> TestRequest {
    signed(app.post(format!("{API}/claim")), token).json(json!({"request_id": id}))
}

fn job_path(payload: &Value, suffix: &str) -> String {
    let id = payload["job_id"].as_str().unwrap();
    format!("{API}/jobs/{id}/{suffix}")
}

#[laravel::test]
async fn jobs_claim_once_and_replay_across_retries(app: Application) {
    let queue = Queue::create("primary", TOKEN, json!(["execute"])).await;
    Queue::register(queue.project, queue.environment, OTHER_TOKEN, json!(["execute"])).await;
    let empty = Uuid::new_v4();
    claim(&app, TOKEN, empty).await.assert_no_content();
    queue.job("regrade", json!({})).await;
    let payload = queue.job("execute", json!({"scenario_text": " \n{}\n"})).await;
    claim(&app, TOKEN, empty).await.assert_no_content();

    let first_id = Uuid::new_v4();
    let second_id = Uuid::new_v4();
    let (first, second) = tokio::join!(claim(&app, TOKEN, first_id), claim(&app, OTHER_TOKEN, second_id));
    let (winner, winner_id, loser) = if first.status() == StatusCode::OK {
        first.assert_exact_json(&payload);
        second.assert_no_content();
        (TOKEN, first_id, OTHER_TOKEN)
    } else {
        first.assert_no_content();
        second.assert_ok().assert_exact_json(&payload);
        (OTHER_TOKEN, second_id, TOKEN)
    };
    claim(&app, winner, winner_id)
        .await
        .assert_ok()
        .assert_exact_json(&payload);
    claim(&app, winner, Uuid::new_v4()).await.assert_no_content();
    signed(app.post(job_path(&payload, "finish")), loser)
        .json(json!({"status": "pass"}))
        .await
        .assert_status(404);
    signed(app.post(job_path(&payload, "finish")), winner)
        .json(json!({"status": "pass"}))
        .await
        .assert_no_content();
    claim(&app, winner, winner_id)
        .await
        .assert_ok()
        .assert_exact_json(&payload);

    db::table("runners")
        .filter(col("token_hash").eq(digest(winner.as_bytes())))
        .update(db::values! { "revoked_at": db::raw!("CURRENT_TIMESTAMP") })
        .await
        .unwrap();
    signed(app.post(format!("{API}/heartbeat")), winner)
        .await
        .assert_status(401);
}

#[laravel::test]
async fn events_artifacts_inputs_and_completion_match_python_wire_protocol(app: Application) {
    laravel::storage::fake("local").unwrap();
    let queue = Queue::create("primary", TOKEN, json!(["execute", "regrade"])).await;
    let other = Queue::create("other", OTHER_TOKEN, json!(["regrade"])).await;
    let payload = queue.job("execute", json!({})).await;
    claim(&app, TOKEN, Uuid::new_v4())
        .await
        .assert_ok()
        .assert_exact_json(&payload);
    let event_path = job_path(&payload, "events");
    let events = |offset, events| {
        signed(app.post(&event_path), TOKEN)
            .json(json!({"stream_id": "agent:main", "offset": offset, "events": events}))
    };
    events(1, json!([{}])).await.assert_status(409);
    events(0, json!([[]])).await.assert_status(422);
    let wire_event = json!({
        "z": "雪🌍", "a": 1.0, "e": 1e-10, "lower": 0.00001, "upper": 1e16,
        "decimal": 0.9761966045663055, "tie": -245777903432188.62,
    });
    events(0, json!([wire_event])).await.assert_no_content();
    let legacy_event = concat!(
        r#"{"a":1.0,"decimal":0.9761966045663055,"e":1.0e-10,"lower":1.0e-5,"#,
        r#""tie":-245777903432188.62,"upper":10000000000000000.0,"z":"\u96ea\ud83c\udf0d"}"#,
    );
    let event_sha256: String = db::table("job_events").value("sha256").await.unwrap().unwrap();
    assert_eq!(event_sha256, digest(legacy_event.as_bytes()));
    events(0, json!([wire_event, {}])).await.assert_no_content();
    events(0, json!([{"different": true}])).await.assert_status(409);

    let content = [0, 255, 10, 0, 13];
    let upload = |bytes: Vec<u8>| {
        signed(app.put(job_path(&payload, "artifacts/source.bin")), TOKEN)
            .header("content-type", "application/octet-stream")
            .body(bytes)
    };
    upload(content.to_vec()).await.assert_no_content();
    upload(content.to_vec()).await.assert_no_content();
    upload(vec![0]).await.assert_status(409);
    let sha256 = digest(&content);
    let (disk, path, stored_digest) = db::table("job_artifacts")
        .select(("disk", "path", "sha256"))
        .first::<(String, String, String)>()
        .await
        .unwrap()
        .unwrap();
    assert_eq!(disk, "local");
    assert_eq!(
        path,
        format!(
            "artifacts/{}/{}/{sha256}",
            queue.project,
            payload["job_id"].as_str().unwrap()
        )
    );
    assert_eq!(stored_digest, sha256);
    assert_eq!(
        laravel::storage::disk(&disk)
            .unwrap()
            .get(&path)
            .await
            .unwrap()
            .as_ref(),
        content
    );

    let finish_path = job_path(&payload, "finish");
    let finish = |data: Value| signed(app.post(&finish_path), TOKEN).json(data);
    finish(json!({"status":"pass", "reason":" ", "metadata":{"z": "雪🌍", "a":1.0}}))
        .await
        .assert_no_content();
    let job_id = Uuid::parse_str(payload["job_id"].as_str().unwrap()).unwrap();
    let finish_sha256: String = db::table("jobs")
        .filter(col("id").eq(job_id))
        .value("finish_sha256")
        .await
        .unwrap()
        .unwrap();
    let legacy_finish = br#"{"metadata":{"a":1.0,"z":"\u96ea\ud83c\udf0d"},"reason":null,"status":"pass"}"#;
    assert_eq!(finish_sha256, digest(legacy_finish));
    finish(json!({"status":"pass", "metadata":{"a":1.0, "z": "雪🌍"}}))
        .await
        .assert_no_content();
    finish(json!({"status":"fail"})).await.assert_status(409);
    events(1, json!([{}])).await.assert_no_content();
    events(2, json!([{}])).await.assert_status(409);
    upload(content.to_vec()).await.assert_no_content();
    signed(app.put(job_path(&payload, "artifacts/new.bin")), TOKEN)
        .body("new")
        .await
        .assert_status(409);

    let extra = json!({"source_job_id":payload["job_id"], "inputs":{"evidence_artifacts":["source.bin"]}});
    let allowed = queue.job("regrade", extra.clone()).await;
    let denied = other.job("regrade", extra).await;
    claim(&app, TOKEN, Uuid::new_v4()).await.assert_ok();
    claim(&app, OTHER_TOKEN, Uuid::new_v4()).await.assert_ok();
    let response = signed(app.get(job_path(&allowed, "inputs/source.bin")), TOKEN).await;
    response
        .assert_ok()
        .assert_header_contains("content-disposition", "source.bin");
    assert_eq!(response.text(), String::from_utf8_lossy(&content));
    signed(app.get(job_path(&allowed, "inputs/unpinned.bin")), TOKEN)
        .await
        .assert_status(404);
    signed(app.get(job_path(&denied, "inputs/source.bin")), OTHER_TOKEN)
        .await
        .assert_status(404);
}
