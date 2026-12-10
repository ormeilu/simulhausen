use laravel::testing::prelude::*;

#[laravel::test]
async fn a_runner_must_present_its_environment_credential(app: Application) {
    app.post("/api/runner/heartbeat").await.assert_status(401);
}
