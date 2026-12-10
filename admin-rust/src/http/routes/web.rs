use laravel::auth::Authenticate;
use laravel::prelude::*;

pub fn routes(route: &mut Router) {
    route.get("/", async || Redirect::to("/projects"));
    crate::access::routes(route);
    route.middleware(Authenticate).group(|route| {
        crate::catalog::routes(route);
        crate::runs::routes(route);
    });
}
