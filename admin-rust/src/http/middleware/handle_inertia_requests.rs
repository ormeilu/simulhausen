use laravel::inertia::{self, Props, props};
use laravel::prelude::*;
use serde_json::json;

pub struct HandleInertiaRequests;

impl inertia::Middleware for HandleInertiaRequests {
    async fn share(&self, request: &Request) -> laravel::Result<Props> {
        let user = crate::project_auth::actor_optional(request).await?;
        let projects = if user.is_some() {
            crate::project_auth::memberships(request).await?
        } else {
            json!([])
        };
        let status = request.session()?.get::<String>("status");
        Ok(props! {
            name => "Simulhausen",
            auth => json!({ "user": user }),
            projects => projects,
            status => status.clone(),
            flash => json!({ "status": status }),
        })
    }

    fn error_page(&self) -> Option<&str> {
        Some("Error")
    }
}
