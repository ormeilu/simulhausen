use laravel::prelude::*;

pub fn routes(route: &mut Router) {
    crate::catalog::api_routes(route);
    crate::runner_api::routes(route);
}
