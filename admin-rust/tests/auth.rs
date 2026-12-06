use laravel::db;
use laravel::testing::{TestResponse, prelude::*};
use serde_json::Value;
use sha2::{Digest, Sha256};
use uuid::Uuid;

// A real PHP bcrypt hash for "secret-password".
const PHP_HASH: &str = "$2y$04$a00sXhTyLarJluVqJv6oIe39zZcRUDrmRAo3aeIuOn4SVlee0IjP2";
const SETTINGS: &str = "/projects/alpha/settings";

async fn project(app: &Application, slug: &str) -> laravel::Result<Uuid> {
    let id = Uuid::new_v4();
    app.scope(async || {
        db::query!("INSERT INTO projects (id, slug, name) VALUES ({id}, {slug}, {slug})")
            .insert()
            .await?;
        Ok(id)
    })
    .await
}

async fn user(app: &Application, email: &str, site_admin: bool, member: Option<(Uuid, &str)>) -> laravel::Result<i64> {
    let password = PHP_HASH;
    app.scope(async || {
        let id = db::query!("
            INSERT INTO users (name, email, password, site_admin) VALUES ({email}, {email}, {password}, {site_admin}) RETURNING id
        ").insert_returning_id().await?.expect("inserted account");
        if let Some((project_id, role)) = member {
            db::query!("INSERT INTO project_members (project_id, user_id, role) VALUES ({project_id}, {id}, {role})")
                .insert().await?;
        }
        Ok(id)
    }).await
}

async fn login(app: &Application, email: &str, password: &str) -> TestResponse {
    app.post("/login")
        .form([("email", email), ("password", password)])
        .await
}

#[laravel::test]
async fn public_authentication_has_no_registration_or_unconfigured_sso(app: Application) {
    app.get("/login")
        .await
        .assert_ok()
        .assert_inertia()
        .component("Auth/Login")
        .equals("oidcEnabled", false);
    app.get("/register").await.assert_status(404);
    app.post("/register").await.assert_status(404);
    app.get("/login/oidc").await.assert_status(404);
    app.get("/password-setup")
        .await
        .assert_ok()
        .assert_header("cache-control", "no-store")
        .assert_header("referrer-policy", "no-referrer")
        .assert_inertia()
        .component("Auth/PasswordSetup");
}

#[laravel::test]
async fn php_credentials_login_with_an_intended_location_and_logout(app: Application) -> laravel::Result<()> {
    project(&app, "alpha").await?;
    user(&app, "admin@example.test", true, None).await?;
    let guest = app.get(SETTINGS).await;
    guest.assert_redirect_to("/login");
    let login = app
        .post("/login")
        .with_cookies_from(&guest)
        .form([("email", "ADMIN@example.test"), ("password", "secret-password")])
        .await;
    login.assert_redirect_to(SETTINGS);
    app.get(SETTINGS)
        .with_cookies_from(&login)
        .await
        .assert_ok()
        .assert_inertia()
        .component("Projects/Settings")
        .equals("auth.user.email", "admin@example.test")
        .equals("project.role", "admin")
        .missing("auth.user.password");
    app.get(SETTINGS)
        .with_cookies_from(&guest)
        .await
        .assert_redirect_to("/login");
    let logout = app.post("/logout").with_cookies_from(&login).await;
    logout.assert_redirect_to("/login");
    app.get(SETTINGS)
        .with_cookies_from(&login)
        .await
        .assert_redirect_to("/login");
    Ok(())
}

#[laravel::test]
async fn role_checks_conceal_other_projects_and_protect_last_admin(app: Application) -> laravel::Result<()> {
    let alpha = project(&app, "alpha").await?;
    project(&app, "private").await?;
    let administrator = user(&app, "admin@example.test", false, Some((alpha, "admin"))).await?;
    user(&app, "reader@example.test", false, Some((alpha, "reader"))).await?;
    let reader = login(&app, "reader@example.test", "secret-password").await;
    reader.assert_redirect_to("/projects");
    app.get(SETTINGS).with_cookies_from(&reader).await.assert_status(403);
    app.get("/projects/private/settings")
        .with_cookies_from(&reader)
        .await
        .assert_status(404);
    app.post(format!("{SETTINGS}/environments"))
        .with_cookies_from(&reader)
        .json(json!({"slug":"private", "name":"Private", "authors_can_run":true}))
        .await
        .assert_status(403);
    let admin = login(&app, "admin@example.test", "secret-password").await;
    app.put(format!("{SETTINGS}/members/{administrator}"))
        .with_cookies_from(&admin)
        .json(json!({ "role": "reader" }))
        .await
        .assert_status(422)
        .assert_invalid(&["role"]);
    app.post(format!("{SETTINGS}/accounts"))
        .with_cookies_from(&admin)
        .json(json!({ "name":"Other", "email":"other@example.test", "role":"reader", "method":"local" }))
        .await
        .assert_status(403);
    Ok(())
}

#[laravel::test]
async fn setup_links_are_one_time_and_deactivation_invalidates_sessions(app: Application) -> laravel::Result<()> {
    project(&app, "alpha").await?;
    user(&app, "admin@example.test", true, None).await?;
    let admin = login(&app, "admin@example.test", "secret-password").await;
    let issued = app
        .post(format!("{SETTINGS}/accounts"))
        .with_cookies_from(&admin)
        .json(json!({ "name":"Author", "email":"author@example.test", "role":"author", "method":"local" }))
        .await;
    issued
        .assert_status(201)
        .assert_header("cache-control", "no-store")
        .assert_header("referrer-policy", "no-referrer");
    let link = issued.json();
    let url = link["setup_url"].as_str().expect("password setup link");
    let (page, token) = url.split_once('#').expect("fragment token");
    assert!(page.ends_with("/password-setup"));
    assert_eq!(token.len(), 64);
    let digest = format!("{:x}", Sha256::digest(token));
    let author_id = app
        .scope(async || {
            db::query!("SELECT user_id FROM account_password_links WHERE token_hash = {digest}")
                .scalar::<i64>()
                .await
        })
        .await?
        .expect("digest persisted for the account");
    let body = json!({"token":token,"password":"new-passphrase","password_confirmation":"new-passphrase"});
    app.post("/password-setup")
        .json(&body)
        .await
        .assert_redirect_to("/login");
    app.post("/password-setup").json(&body).await.assert_invalid(&["token"]);
    let author = login(&app, "author@example.test", "new-passphrase").await;
    author.assert_redirect_to("/projects");
    let member = format!("{SETTINGS}/members/{author_id}");
    app.post(format!("{member}/deactivate"))
        .with_cookies_from(&admin)
        .await
        .assert_redirect();
    app.get("/projects")
        .with_cookies_from(&author)
        .await
        .assert_redirect_to("/login");
    login(&app, "author@example.test", "new-passphrase")
        .await
        .assert_invalid(&["email"]);
    app.post(format!("{member}/reactivate"))
        .with_cookies_from(&admin)
        .await
        .assert_redirect();
    app.get("/projects")
        .with_cookies_from(&author)
        .await
        .assert_redirect_to("/login");
    login(&app, "author@example.test", "new-passphrase")
        .await
        .assert_redirect_to("/projects");
    Ok(())
}

#[laravel::test]
async fn settings_preserve_registry_metadata_and_keep_runner_secrets_out_of_pages(
    app: Application,
) -> laravel::Result<()> {
    let alpha = project(&app, "alpha").await?;
    user(&app, "admin@example.test", true, None).await?;
    let admin = login(&app, "admin@example.test", "secret-password").await;
    app.post(format!("{SETTINGS}/environments"))
        .with_cookies_from(&admin)
        .json(json!({
            "name":"Production", "slug":"production", "authors_can_run":false,
            "registry":{"targets":{"live":{"provider":"managed"}},"private":{"value":"preserve"}}
        }))
        .await
        .assert_redirect();
    let environment = app
        .scope(async || {
            db::query!("SELECT id FROM environments WHERE project_id = {alpha}")
                .scalar::<Uuid>()
                .await
        })
        .await?
        .expect("environment configured");
    app.put(format!("{SETTINGS}/environments/{environment}"))
        .with_cookies_from(&admin)
        .json(json!({
            "name":"Production", "slug":"production", "authors_can_run":false,
            "registry_aliases":{"targets":[{"original":"live","alias":"current"}]}
        }))
        .await
        .assert_redirect();
    let registry = app
        .scope(async || {
            db::query!("SELECT registry FROM environments WHERE id = {environment}")
                .scalar::<db::Json<Value>>()
                .await
        })
        .await?
        .expect("metadata preserved")
        .0;
    assert_eq!(registry["targets"], json!({"current":{"provider":"managed"}}));
    assert_eq!(registry["private"]["value"], "preserve");
    let registration = app
        .post(format!("{SETTINGS}/runners"))
        .with_cookies_from(&admin)
        .json(json!({"name":"Worker", "environment":"production", "operations":["execute","regrade"]}))
        .await;
    registration
        .assert_status(201)
        .assert_header("cache-control", "no-store");
    let secret = registration.json();
    let token = secret["runnerToken"].as_str().expect("runner token");
    let settings = app.get(SETTINGS).with_cookies_from(&admin).await;
    settings
        .assert_ok()
        .assert_inertia()
        .equals("runners.0.operations", json!(["execute", "regrade"]));
    assert!(!settings.text().contains(token));
    app.post(format!("{SETTINGS}/git-sources"))
        .with_cookies_from(&admin)
        .json(json!({"name":"Release cases", "repository":"git@example.test:cases.git"}))
        .await
        .assert_redirect();
    app.get(SETTINGS)
        .with_cookies_from(&admin)
        .await
        .assert_ok()
        .assert_inertia()
        .equals("gitSources.0.repository", "git@example.test:cases.git");
    Ok(())
}
