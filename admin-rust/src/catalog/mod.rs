mod git;
mod projects;
mod scenarios;
mod suites;

use laravel::http::middleware::LimitBody;
use laravel::http::{Redirect, Request, StatusCode};
use laravel::prelude::Router;
use laravel::validation::InvalidInput;
use serde_json::Value;
use sha2::{Digest, Sha256};
use uuid::Uuid;

pub use git::import_git;
pub use projects::environments;
pub use scenarios::scenario_snapshot;

pub fn routes(route: &mut Router) {
    route.get("/projects", projects::index);
    route.get("/projects/{project}", projects::show);
    route.get("/declaration-reference", scenarios::reference);

    // A million declaration characters can occupy up to 12 MB when JSON-escaped.
    let declaration_body = LimitBody::megabytes(16);
    route
        .post("/projects/{project}/scenarios", scenarios::store)
        .middleware(declaration_body);
    route.get("/projects/{project}/scenarios/{scenario}", scenarios::show);
    route
        .put("/projects/{project}/scenarios/{scenario}", scenarios::update)
        .middleware(declaration_body);
    route.post("/projects/{project}/scenarios/{scenario}/publish", scenarios::publish);
    route.get("/projects/{project}/scenarios/{scenario}/export", scenarios::export);

    route.post("/projects/{project}/suites", suites::store);
    route.put("/projects/{project}/suites/{suite}", suites::update);
    route.post("/projects/{project}/suites/{suite}/publish", suites::publish);
    route.get(
        "/projects/{project}/suites/{suite}/manifest/{release}",
        suites::manifest,
    );
}

pub fn api_routes(route: &mut Router) {
    route.get(
        "/projects/{project}/suites/{suite}/manifest/{release}",
        suites::ci_manifest,
    );
}

fn project_slug(request: &Request) -> laravel::Result<&str> {
    let slug = request.route("project").ok_or_else(|| laravel::abort(404))?;
    if slug.len() > 100
        || !slug.as_bytes().first().is_some_and(|byte| byte.is_ascii_alphanumeric())
        || !slug
            .bytes()
            .all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'-')
    {
        return Err(laravel::abort(404));
    }
    Ok(slug)
}

fn route_uuid(request: &Request, key: &str) -> laravel::Result<Uuid> {
    request
        .route(key)
        .and_then(|value| {
            let id = Uuid::parse_str(value).ok()?;
            (value == id.to_string()).then_some(id)
        })
        .ok_or_else(|| laravel::abort(404))
}

fn project_id(project: &Value) -> laravel::Result<Uuid> {
    Uuid::parse_str(project["id"].as_str().unwrap_or_default())
        .map_err(|_| laravel::abort_with(500, "Project access returned an invalid project ID."))
}

fn invalid(field: &str, message: impl Into<String>) -> laravel::Error {
    laravel::Error::new(
        StatusCode::UNPROCESSABLE_ENTITY,
        InvalidInput::new().with(field, message),
    )
}

fn field<'a>(input: &'a Value, key: &str, max: usize) -> laravel::Result<&'a str> {
    input[key]
        .as_str()
        .filter(|value| !value.trim().is_empty() && value.chars().count() <= max && !value.contains('\0'))
        .ok_or_else(|| invalid(key, format!("Enter {key} with at most {max} characters.")))
}

fn back(path: &str, status: &str) -> Redirect {
    Redirect::to(path).status(303).with("status", status)
}

fn digest(bytes: impl AsRef<[u8]>) -> String {
    format!("{:x}", Sha256::digest(bytes.as_ref()))
}

fn valid_name(value: &str) -> bool {
    let bytes = value.as_bytes();
    bytes.len() <= 100
        && bytes.first().is_some_and(|byte| byte.is_ascii_alphanumeric())
        && bytes
            .iter()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Format {
    Toml,
    Json,
}

impl Format {
    fn parse(value: &str) -> Option<Self> {
        match value {
            "toml" => Some(Self::Toml),
            "json" => Some(Self::Json),
            _ => None,
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::Toml => "toml",
            Self::Json => "json",
        }
    }

    fn scenarios(self, text: &str) -> laravel::Result<Vec<(String, String)>> {
        use std::collections::HashSet;

        let document: Value = match self {
            Self::Toml => toml::from_str::<toml::Value>(text)
                .ok()
                .and_then(|value| serde_json::to_value(value).ok()),
            Self::Json => serde_json::from_str(text).ok(),
        }
        .ok_or_else(|| invalid("scenario_text", "The scenario file is invalid."))?;

        let declarations = match document.get("scenarios").filter(|value| !value.is_null()) {
            Some(value) => value.as_array().filter(|values| !values.is_empty()).map(Vec::as_slice),
            None if document.get("id").is_some_and(|value| !value.is_null()) => Some(std::slice::from_ref(&document)),
            None => None,
        }
        .ok_or_else(|| invalid("scenario_text", "The file must contain at least one scenario."))?;

        let mut seen = HashSet::new();
        declarations
            .iter()
            .map(|declaration| {
                let id = declaration["id"]
                    .as_str()
                    .filter(|id| valid_name(id) && !id.contains("..") && seen.insert(*id));
                let name = declaration["name"]
                    .as_str()
                    .filter(|name| !name.trim().is_empty() && name.chars().count() <= 255 && !name.contains('\0'));
                match id.zip(name) {
                    Some((id, name)) => Ok((id.to_owned(), name.to_owned())),
                    None => Err(invalid(
                        "scenario_text",
                        "Each scenario needs a unique explicit ID and a name.",
                    )),
                }
            })
            .collect()
    }
}
