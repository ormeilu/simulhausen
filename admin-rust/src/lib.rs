mod access;
mod catalog;
pub mod config;
mod console;
mod evidence;
pub mod http;
pub mod models;
mod project_auth;
mod runner_api;
mod runs;
#[path = "../database/seeders/mod.rs"]
pub mod seeders;
mod suite_policy;
pub mod testing;

use laravel::foundation::ApplicationBuilder;
use laravel::http::middleware::TrimStrings;
use laravel::{Application, inertia, model};

use crate::http::{middleware::HandleInertiaRequests, routes};
use crate::models::User;
use crate::project_auth::ActiveSession;

pub fn configure() -> ApplicationBuilder {
    crate::seeders::configure_install(Application::configure())
        .with_auth(|auth, _| {
            auth.session::<model::Users<User>>();
        })
        .with_routing(|routing, _| {
            routing.web(routes::web::routes).api(routes::api::routes).health("/up");
        })
        .with_middleware(|middleware, _| {
            middleware.replace(TrimStrings::except(["scenario_text", "subject"]));
            if let Ok(proxies) = std::env::var("TRUSTED_PROXIES") {
                middleware.trust_proxies(proxies.split(',').map(str::trim).filter(|s| !s.is_empty()));
            }
            middleware.web(|web| {
                web.append(ActiveSession)
                    .append(inertia::middleware(HandleInertiaRequests));
            });
        })
}

pub fn create() -> Application {
    configure().create()
}
