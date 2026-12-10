//! Sign-in and project administration routes.

mod accounts;
mod oidc;
mod passwords;
mod registry;
mod sessions;
mod settings;

use laravel::auth::Authenticate;
use laravel::prelude::*;
use laravel::rate_limit::{self, Limit};
use laravel::validation::InvalidInput;

pub fn routes(route: &mut Router) {
    route.get("/login", sessions::show);
    route.post("/login", sessions::login);
    route.get("/login/oidc", sessions::start_oidc);
    route.get("/login/oidc/callback", sessions::finish_oidc);
    route.get("/password-setup", passwords::show);
    route.post("/password-setup", passwords::redeem);

    route.middleware(Authenticate).group(|route| {
        route.post("/logout", sessions::logout);
        route.get("/projects/{project}/settings", settings::show);
        route.post(
            "/projects/{project}/settings/environments",
            settings::create_environment,
        );
        route.put(
            "/projects/{project}/settings/environments/{environment}",
            settings::update_environment,
        );
        route.post("/projects/{project}/settings/runners", settings::create_runner);
        route.put(
            "/projects/{project}/settings/runners/{runner}/operations",
            settings::update_operations,
        );
        route.post(
            "/projects/{project}/settings/runners/{runner}/rotate",
            settings::rotate_runner,
        );
        route.delete("/projects/{project}/settings/runners/{runner}", settings::revoke_runner);
        route.post("/projects/{project}/settings/git-sources", settings::create_git_source);
        route.post("/projects/{project}/settings/accounts", accounts::create);
        route.put("/projects/{project}/settings/members", accounts::add_member);
        route.put("/projects/{project}/settings/members/{user}", accounts::update_member);
        route.delete("/projects/{project}/settings/members/{user}", accounts::remove_member);
        route.post(
            "/projects/{project}/settings/members/{user}/password-link",
            accounts::password_link,
        );
        route.post(
            "/projects/{project}/settings/members/{user}/deactivate",
            accounts::deactivate,
        );
        route.post(
            "/projects/{project}/settings/members/{user}/reactivate",
            accounts::reactivate,
        );
    });
}

fn invalid(field: &str, message: impl Into<String>) -> laravel::Error {
    laravel::Error::new(422, InvalidInput::new().with(field, message))
}

async fn throttle(request: &Request, action: &str, per_minute: u32) -> laravel::Result<()> {
    let key = format!("access:{action}:{}", request.ip());
    let limit = Limit::per_minute(per_minute);
    rate_limit::attempt(&key, limit).await??;
    Ok(())
}

fn private_response(response: Response) -> Response {
    response
        .with_header("cache-control", "no-store")
        .with_header("referrer-policy", "no-referrer")
}

fn secret_response(body: impl serde::Serialize) -> Response {
    private_response(Response::new(Json(body)).with_status(201))
}
