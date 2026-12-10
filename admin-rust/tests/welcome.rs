use laravel::testing::prelude::*;

#[laravel::test]
async fn landing_opens_the_project_directory(app: Application) {
    app.get("/").await.assert_redirect_to("/projects");
    app.get("/projects").await.assert_redirect_to("/login");
    app.get("/up").await.assert_ok();
}
