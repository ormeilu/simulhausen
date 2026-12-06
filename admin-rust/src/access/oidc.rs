use std::time::Duration;

use base64::{Engine as _, engine::general_purpose::URL_SAFE_NO_PAD};
use jsonwebtoken::jwk::{Jwk, KeyOperations, PublicKeyUse};
use jsonwebtoken::{Algorithm, DecodingKey, Validation, decode, decode_header};
use laravel::config::Section;
use laravel::prelude::*;
use reqwest::{Client, Response, redirect::Policy};
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use sha2::{Digest, Sha256};
use subtle::ConstantTimeEq;
use url::Url;

use super::passwords::token;

const SESSION_KEY: &str = "oidc.flow";
const SIGNING_ALGORITHMS: [Algorithm; 5] = [
    Algorithm::RS256,
    Algorithm::RS384,
    Algorithm::RS512,
    Algorithm::ES256,
    Algorithm::ES384,
];

#[derive(Clone, Section)]
struct Environment {
    #[env("OIDC_ISSUER")]
    issuer: String,
    #[env("OIDC_CLIENT_ID")]
    client_id: String,
    #[env("OIDC_CLIENT_SECRET")]
    client_secret: String,
    #[env("OIDC_TOKEN_AUTH_METHOD")]
    #[section(default = "client_secret_basic".into())]
    auth_method: String,
    #[env("OIDC_REDIRECT_URI")]
    redirect_uri: Option<String>,
}

enum ClientAuthentication {
    Basic,
    Post,
    Public,
}

pub(super) struct Config {
    issuer: String,
    client_id: String,
    client_secret: String,
    auth_method: ClientAuthentication,
    redirect_uri: String,
}

fn web_url(url: &str) -> Option<Url> {
    Url::parse(url).ok().filter(|url| {
        matches!(url.scheme(), "http" | "https")
            && url.has_host()
            && url.username().is_empty()
            && url.password().is_none()
            && url.fragment().is_none()
    })
}

fn https(url: &str) -> Option<Url> {
    web_url(url).filter(|url| url.scheme() == "https")
}

pub(super) fn callback_url() -> String {
    let runtime = laravel::config();
    runtime
        .section::<Environment>()
        .redirect_uri
        .clone()
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| format!("{}/login/oidc/callback", runtime.app.url.trim_end_matches('/')))
}

pub(super) fn config() -> Option<Config> {
    let runtime = laravel::config();
    let env = runtime.section::<Environment>();
    let issuer = https(&env.issuer)?;
    if env.client_id.trim().is_empty() || issuer.query().is_some() {
        return None;
    }
    let auth_method = match env.auth_method.as_str() {
        "client_secret_basic" if !env.client_secret.is_empty() => ClientAuthentication::Basic,
        "client_secret_post" if !env.client_secret.is_empty() => ClientAuthentication::Post,
        "none" => ClientAuthentication::Public,
        _ => return None,
    };
    let redirect_uri = callback_url();
    web_url(&redirect_uri)?;
    Some(Config {
        issuer: env.issuer.clone(),
        client_id: env.client_id.clone(),
        client_secret: env.client_secret.clone(),
        auth_method,
        redirect_uri,
    })
}

pub(super) fn enabled() -> bool {
    config().is_some()
}

#[derive(Serialize, Deserialize)]
struct Flow {
    state: String,
    nonce: String,
    verifier: String,
    expires_at: i64,
}

#[derive(Deserialize)]
struct Discovery {
    issuer: String,
    authorization_endpoint: String,
    token_endpoint: String,
    jwks_uri: String,
}

#[derive(Deserialize)]
struct TokenResponse {
    id_token: String,
}

#[derive(Deserialize)]
struct Keys {
    keys: Vec<serde_json::Value>,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Audience {
    Single(String),
    Multiple(Vec<String>),
}

#[derive(Deserialize)]
struct Claims {
    aud: Audience,
    sub: String,
    iat: i64,
    exp: i64,
    nonce: String,
    azp: Option<String>,
}

#[laravel::query]
struct Callback {
    state: Option<String>,
    code: Option<String>,
}

fn provider_failure() -> laravel::Error {
    laravel::abort_with(502, "Invalid response from the OpenID Connect provider")
}

fn client() -> laravel::Result<Client> {
    Client::builder()
        .https_only(true)
        .redirect(Policy::none())
        .timeout(Duration::from_secs(10))
        .build()
        .map_err(|_| provider_failure())
}

async fn read<T: DeserializeOwned>(response: Response) -> laravel::Result<T> {
    if !response.status().is_success() {
        return Err(provider_failure());
    }
    response.json().await.map_err(|_| provider_failure())
}

impl Config {
    pub(super) fn issuer(&self) -> &str {
        &self.issuer
    }

    async fn discovery(&self, http: &Client) -> laravel::Result<Discovery> {
        let url = format!("{}/.well-known/openid-configuration", self.issuer.trim_end_matches('/'));
        let response = http
            .get(url)
            .header("accept", "application/json")
            .send()
            .await
            .map_err(|_| provider_failure())?;
        let discovery: Discovery = read(response).await?;
        if discovery.issuer != self.issuer {
            return Err(provider_failure());
        }
        Ok(discovery)
    }

    pub(super) async fn authorization_url(&self, session: &Session) -> laravel::Result<Url> {
        let discovery = self.discovery(&client()?).await?;
        let mut endpoint = https(&discovery.authorization_endpoint).ok_or_else(provider_failure)?;
        let flow = Flow {
            state: token()?,
            nonce: token()?,
            verifier: token()?,
            expires_at: laravel::now().timestamp().as_second() + 600,
        };
        let challenge = URL_SAFE_NO_PAD.encode(Sha256::digest(flow.verifier.as_bytes()));
        endpoint.query_pairs_mut().extend_pairs([
            ("scope", "openid"),
            ("response_type", "code"),
            ("client_id", &self.client_id),
            ("redirect_uri", &self.redirect_uri),
            ("state", &flow.state),
            ("nonce", &flow.nonce),
            ("code_challenge", &challenge),
            ("code_challenge_method", "S256"),
        ]);
        session.put(SESSION_KEY, flow);
        Ok(endpoint)
    }

    pub(super) async fn identity(&self, request: &Request) -> laravel::Result<String> {
        let flow = request
            .session()?
            .pull::<Flow>(SESSION_KEY)
            .ok_or_else(provider_failure)?;
        let Callback { state, code } = request.query().await?;
        let state = state.ok_or_else(provider_failure)?;
        let code = code.filter(|code| !code.is_empty()).ok_or_else(provider_failure)?;
        if flow.expires_at <= laravel::now().timestamp().as_second()
            || !bool::from(flow.state.as_bytes().ct_eq(state.as_bytes()))
        {
            return Err(provider_failure());
        }
        let http = client()?;
        let discovery = self.discovery(&http).await?;
        let endpoint = https(&discovery.token_endpoint).ok_or_else(provider_failure)?;
        let mut form = vec![
            ("grant_type", "authorization_code"),
            ("code", code.as_str()),
            ("redirect_uri", self.redirect_uri.as_str()),
            ("code_verifier", flow.verifier.as_str()),
        ];
        let mut exchange = http.post(endpoint).header("accept", "application/json");
        match self.auth_method {
            ClientAuthentication::Basic => {
                let encode = |input: &str| url::form_urlencoded::byte_serialize(input.as_bytes()).collect::<String>();
                exchange = exchange.basic_auth(encode(&self.client_id), Some(encode(&self.client_secret)));
            }
            ClientAuthentication::Post => {
                form.push(("client_id", &self.client_id));
                form.push(("client_secret", &self.client_secret));
            }
            ClientAuthentication::Public => form.push(("client_id", &self.client_id)),
        }
        let response = exchange.form(&form).send().await.map_err(|_| provider_failure())?;
        let TokenResponse { id_token } = read(response).await?;
        let jwks_uri = https(&discovery.jwks_uri).ok_or_else(provider_failure)?;
        let response = http
            .get(jwks_uri)
            .header("accept", "application/json")
            .send()
            .await
            .map_err(|_| provider_failure())?;
        let Keys { keys } = read(response).await?;
        verify(&id_token, keys, &self.issuer, &self.client_id, &flow.nonce)
    }
}

fn verify(
    token: &str,
    keys: Vec<serde_json::Value>,
    issuer: &str,
    client_id: &str,
    nonce: &str,
) -> laravel::Result<String> {
    let header = decode_header(token).map_err(|_| provider_failure())?;
    if !SIGNING_ALGORITHMS.contains(&header.alg) {
        return Err(provider_failure());
    }
    let mut keys = keys
        .into_iter()
        .filter_map(|value| serde_json::from_value::<Jwk>(value).ok())
        .filter(|key| {
            let common = &key.common;
            header
                .kid
                .as_ref()
                .is_none_or(|kid| common.key_id.as_ref() == Some(kid))
                && common
                    .public_key_use
                    .as_ref()
                    .is_none_or(|usage| *usage == PublicKeyUse::Signature)
                && common
                    .key_operations
                    .as_ref()
                    .is_none_or(|ops| ops.contains(&KeyOperations::Verify))
                && common
                    .key_algorithm
                    .as_ref()
                    .is_none_or(|algorithm| algorithm.to_string() == format!("{:?}", header.alg))
        })
        .filter_map(|key| DecodingKey::from_jwk(&key).ok());
    let key = keys.next().ok_or_else(provider_failure)?;
    if keys.next().is_some() {
        return Err(provider_failure());
    }
    let mut validation = Validation::new(header.alg);
    validation.leeway = 0;
    validation.validate_nbf = true;
    validation.set_issuer(&[issuer]);
    validation.set_audience(&[client_id]);
    validation.set_required_spec_claims(&["exp", "iss", "aud", "sub"]);
    let Claims {
        aud,
        sub,
        iat,
        exp,
        nonce: token_nonce,
        azp,
    } = decode::<Claims>(token, &key, &validation)
        .map_err(|_| provider_failure())?
        .claims;
    let audience_len = match aud {
        Audience::Single(audience) if audience == client_id => 1,
        Audience::Multiple(audiences) if audiences.iter().any(|audience| audience == client_id) => audiences.len(),
        _ => return Err(provider_failure()),
    };
    let now = laravel::now().timestamp().as_second();
    if (audience_len > 1 || azp.is_some()) && azp.as_deref() != Some(client_id)
        || sub.is_empty()
        || sub.len() > 255
        || sub.contains('\0')
        || iat > now
        || exp <= now
        || !bool::from(token_nonce.as_bytes().ct_eq(nonce.as_bytes()))
    {
        return Err(provider_failure());
    }
    Ok(sub)
}

#[cfg(test)]
mod tests {
    use super::*;
    use jsonwebtoken::{EncodingKey, Header, encode};
    use serde_json::json;

    const ISSUER: &str = "https://identity.example.test";
    const CLIENT_ID: &str = "simulhausen";
    const NONCE: &str = "browser-flow-nonce";
    // Disposable key used only in this test fixture.
    const TEST_KEY_PKCS8: &str = concat!(
        "MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgA+r/y6lawxeU2rFNZEO8u7M0poM+CaF60okc+Iogl1",
        "+hRANCAATcnngU6k09xY3hfqpl0SmQkkSJI/wyKA4UooBDX3jT02Y19GfTd1q9xNgx7I4MV5RO46TMyzCk3s05tEDX",
        "L4EJ",
    );

    fn verification_key() -> serde_json::Value {
        json!({
            "kty": "EC", "crv": "P-256", "kid": "test-key", "use": "sig", "alg": "ES256",
            "x": "3J54FOpNPcWN4X6qZdEpkJJEiSP8MigOFKKAQ19409M", "y": "ZjX0Z9N3Wr3E2DHsjgxXlE7jpMzLMKTezTm0QNcvgQk",
        })
    }

    #[tokio::test]
    async fn identity_token_must_belong_to_the_current_flow() {
        crate::testing::create()
            .scope(async || {
                let now = laravel::now().timestamp().as_second();
                let mut header = Header::new(Algorithm::ES256);
                header.kid = Some("test-key".into());
                let key_der = base64::engine::general_purpose::STANDARD
                    .decode(TEST_KEY_PKCS8)
                    .expect("fixture key data");
                let key = EncodingKey::from_ec_der(&key_der);
                let mut claims = json!({
                    "iss": ISSUER, "sub": "account-subject", "aud": CLIENT_ID,
                    "iat": now, "exp": now + 60, "nonce": NONCE,
                });
                let check = |claims: &serde_json::Value| {
                    let signed = encode(&header, claims, &key).expect("fixture token");
                    verify(&signed, vec![verification_key()], ISSUER, CLIENT_ID, NONCE)
                };
                assert_eq!(check(&claims).unwrap(), "account-subject");

                claims["nonce"] = json!("other-flow");
                assert!(check(&claims).is_err());
                claims["nonce"] = json!(NONCE);
                claims["aud"] = json!([CLIENT_ID, "other-client"]);
                assert!(check(&claims).is_err());
                claims["azp"] = json!(CLIENT_ID);
                assert_eq!(check(&claims).unwrap(), "account-subject");
                claims["exp"] = json!(now - 1);
                assert!(check(&claims).is_err());
            })
            .await;
    }
}
