mod calibration;
mod comparison;
mod data;
mod provenance;
mod queue;
mod views;

use laravel::routing::Router;

/// Registers the authenticated run and calibration routes.
pub fn routes(route: &mut Router) {
    route.post("/projects/{project}/runs", queue::store);
    route.get("/projects/{project}/runs/{run}", views::show);
    route.get("/projects/{project}/runs/{run}/events", views::events);
    route.get("/projects/{project}/runs/{run}/manifest", views::manifest);
    route.get("/projects/{project}/runs/{run}/artifacts/{artifact}", views::artifact);
    route.post("/projects/{project}/runs/{run}/repeat", queue::repeat_suite);
    route.post("/projects/{project}/runs/{run}/jobs/{job}/actions", queue::action);
    route.post("/projects/{project}/runs/{run}/jobs/{job}/reviews", queue::review);
    route.get("/projects/{project}/compare", comparison::compare);
    route.get("/projects/{project}/calibration", calibration::index);
    route.get("/projects/{project}/calibration/export", calibration::export);
    route.get("/projects/{project}/calibration/compare", calibration::compare);
    route.get("/projects/{project}/calibration/dataset", calibration::dataset);
}
