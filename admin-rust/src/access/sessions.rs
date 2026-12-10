use laravel::auth::Auth;
use laravel::hash::{self, Password};
use laravel::inertia::{self, props};
use laravel::prelude::*;
use laravel::{db, validation::InvalidInput};

use crate::models::User;
use crate::project_auth::{SESSION_VERSION, active_user};

use super::{invalid, oidc, private_response, throttle};

const BAD_CREDENTIALS: &str = "The email or password is incorrect.";
// A valid bcrypt record gives absent accounts comparable password verification work.
const DUMMY_HASH: &str = "$2y$12$a00sXhTyLarJluVqJv6oIe39zZcRUDrmRAo3aeIuOn4SVlee0IjP2";

#[laravel::input]
#[validate(anyone)]
struct Credentials {
    #[validate(required, email, max_length(255))]
    email: String,
    #[validate(required)]
    password: Password,
}

#[laravel::auth::page(login)]
pub(super) async fn show(request: Request) -> laravel::Result<Response> {
    if active_user(&request).await?.is_some() {
        return Ok(Response::new(Redirect::to("/projects")));
    }
    let oidc_enabled = oidc::enabled();
    Ok(private_response(Response::new(inertia::render(
        "Auth/Login",
        props! { oidcEnabled => oidc_enabled },
    ))))
}

pub(super) async fn login(auth: Auth<User>, request: Request) -> laravel::Result<Redirect> {
    if active_user(&request).await?.is_some() {
        return Ok(Redirect::to("/projects"));
    }
    throttle(&request, "login", 10).await?;
    let Credentials { email, password } = request.validate().await?;
    let password = password.as_str();
    if password.len() > hash::MAX_PASSWORD_BYTES || password.contains('\0') {
        return Err(invalid("email", BAD_CREDENTIALS));
    }
    let email = email.to_lowercase();
    let user = User::query().filter(User::email.eq(email)).first().await?;
    let stored = user.as_ref().and_then(|user| user.password.as_ref());
    let matches = hash::check(password, stored.map_or(DUMMY_HASH, |password| password.as_str())).await;
    let has_password = stored.is_some();
    let user = user
        .filter(|user| matches && has_password && user.disabled_at.is_none())
        .ok_or_else(|| invalid("email", BAD_CREDENTIALS))?;
    let user_id = user.id;
    let has_oidc = db::query!("SELECT 1 FROM oidc_identities WHERE user_id = {user_id}")
        .select_one()
        .await?
        .is_some();
    if has_oidc {
        return Err(invalid("email", BAD_CREDENTIALS));
    }
    sign_in(&request, auth, &user).await
}

async fn sign_in(request: &Request, auth: Auth<User>, user: &User) -> laravel::Result<Redirect> {
    auth.login(user).await?;
    let session = request.session()?;
    session.put(SESSION_VERSION, user.session_version);
    let intended = session
        .pull::<String>("url.intended")
        .and_then(|url| url::Url::parse(&url).ok())
        .filter(|url| url.path().starts_with('/') && !url.path().starts_with("//"))
        .map(|url| url[url::Position::BeforePath..].to_owned());
    Ok(Redirect::to(intended.as_deref().unwrap_or("/projects")).status(303))
}

pub(super) async fn logout(auth: Auth<User>) -> laravel::Result<Redirect> {
    auth.logout().await?;
    Ok(Redirect::to("/login").status(303))
}

fn oidc_error(message: &str) -> Response {
    private_response(Response::new(
        Redirect::to("/login").with_errors(InvalidInput::new().with("sso", message)),
    ))
}

pub(super) async fn start_oidc(request: Request) -> laravel::Result<Response> {
    if active_user(&request).await?.is_some() {
        return Ok(Response::new(Redirect::to("/projects")));
    }
    let config = oidc::config().ok_or_else(|| laravel::abort(404))?;
    throttle(&request, "oidc", 15).await?;
    match config.authorization_url(request.session()?).await {
        Ok(url) => Ok(private_response(Response::from_http(
            inertia::location(url.as_str())?.map(laravel::axum::body::Body::from),
        ))),
        Err(_) => Ok(oidc_error("Single sign-on could not be started.")),
    }
}

pub(super) async fn finish_oidc(auth: Auth<User>, request: Request) -> laravel::Result<Response> {
    if active_user(&request).await?.is_some() {
        return Ok(private_response(Response::new(Redirect::to("/projects"))));
    }
    let config = oidc::config().ok_or_else(|| laravel::abort(404))?;
    throttle(&request, "oidc-callback", 15).await?;
    let Ok(subject) = config.identity(&request).await else {
        return Ok(oidc_error("Single sign-on could not verify your identity."));
    };
    let issuer = config.issuer();
    let user = db::query!("SELECT user_id FROM oidc_identities WHERE issuer = {issuer} AND subject = {subject}")
        .scalar::<i64>()
        .await?;
    let user = match user {
        Some(id) => User::find(id).await?,
        None => None,
    };
    let Some(user) = user else {
        return Ok(oidc_error(
            "Ask your administrator to provision your SSO identity before signing in.",
        ));
    };
    if user.disabled_at.is_some() {
        return Ok(oidc_error(
            "This account is deactivated. Contact your site administrator.",
        ));
    }
    Ok(private_response(Response::new(sign_in(&request, auth, &user).await?)))
}
