//! Keep the recorded disk name and keys when using Laravel's SDK-free SigV4 driver.

use std::str::FromStr;

use laravel::config::filesystems::{Filesystems, LaravelCloudDisk};
use laravel::config::{self, Env};
use url::Url;

#[config::section]
fn filesystems(env: &Env) -> Filesystems {
    let mut filesystems = Filesystems::from_env(env);
    let selected = env.get::<String>("ARTIFACT_DISK").as_deref() == Some("s3") || filesystems.default == "s3";
    // Prior jobs can reference S3 even after new artifacts move to local storage.
    if !selected && env.get::<String>("AWS_BUCKET").is_none() {
        return filesystems;
    }

    env.require::<PathStyle>("AWS_USE_PATH_STYLE_ENDPOINT");
    let endpoint = env.require::<Endpoint>("AWS_ENDPOINT");
    let mut s3 = LaravelCloudDisk::new(
        env.require::<String>("AWS_BUCKET"),
        endpoint.0,
        env.require::<String>("AWS_ACCESS_KEY_ID"),
        env.require::<String>("AWS_SECRET_ACCESS_KEY"),
    );
    s3.region = env.get("AWS_DEFAULT_REGION").unwrap_or_else(|| "us-east-1".into());
    s3.credentials.session_token = env.get("AWS_SESSION_TOKEN");
    s3.public_url = env.get("AWS_URL");
    filesystems.add_disk("s3", s3);
    filesystems
}

#[derive(Default)]
struct PathStyle;

impl FromStr for PathStyle {
    type Err = &'static str;

    fn from_str(value: &str) -> Result<Self, Self::Err> {
        if value == "true" {
            Ok(Self)
        } else {
            Err("the build without aws-sdk requires true for S3 path-style addressing")
        }
    }
}

#[derive(Default)]
struct Endpoint(String);

impl FromStr for Endpoint {
    type Err = &'static str;

    fn from_str(value: &str) -> Result<Self, Self::Err> {
        let invalid =
            "the build without aws-sdk requires an explicit HTTP(S) endpoint without credentials, query, or fragment";
        let url = Url::parse(value).map_err(|_| invalid)?;
        if !matches!(url.scheme(), "http" | "https")
            || url.host_str().is_none()
            || !url.username().is_empty()
            || url.password().is_some()
            || url.query().is_some()
            || url.fragment().is_some()
        {
            return Err(invalid);
        }
        Ok(Self(url.into()))
    }
}

#[cfg(test)]
mod tests {
    use laravel::config::filesystems::DiskConfig;

    use super::*;

    const S3: [(&str, &str); 7] = [
        ("ARTIFACT_DISK", "s3"),
        ("AWS_BUCKET", "evidence-test"),
        ("AWS_ENDPOINT", "http://127.0.0.1:9000"),
        ("AWS_USE_PATH_STYLE_ENDPOINT", "true"),
        ("AWS_ACCESS_KEY_ID", "access-test"),
        ("AWS_SECRET_ACCESS_KEY", "secret-test"),
        ("AWS_DEFAULT_REGION", "us-west-2"),
    ];

    #[test]
    fn empty_compose_aws_settings_leave_the_local_disk_available() {
        let env = Env::from_iter([
            ("ARTIFACT_DISK", "local"),
            ("AWS_BUCKET", ""),
            ("AWS_ENDPOINT", ""),
            ("AWS_ACCESS_KEY_ID", ""),
            ("AWS_SECRET_ACCESS_KEY", ""),
            ("AWS_SESSION_TOKEN", ""),
        ]);
        let config = filesystems(&env);
        assert!(env.validate().is_ok());
        assert!(matches!(config.disks["local"], DiskConfig::Local(_)));
        assert!(matches!(config.disks["s3"], DiskConfig::S3(_)));
    }

    #[test]
    fn credentials_and_session_token_use_the_existing_s3_disk_name() {
        for token in ["", "session-test"] {
            let env = Env::from_iter(S3.into_iter().chain([("AWS_SESSION_TOKEN", token)]));
            let config = filesystems(&env);
            assert!(env.validate().is_ok());
            let DiskConfig::LaravelCloud(s3) = &config.disks["s3"] else {
                panic!("expected Laravel's lightweight S3 backend");
            };
            assert_eq!(s3.region, "us-west-2");
            assert_eq!(
                s3.credentials.session_token.as_deref(),
                Some(token).filter(|token| !token.is_empty())
            );
        }
    }

    #[test]
    fn lean_s3_rejects_virtual_hosts_and_missing_credentials() {
        let env = Env::from_iter(
            S3.into_iter()
                .filter(|(key, _)| *key != "AWS_SECRET_ACCESS_KEY")
                .chain([
                    ("AWS_USE_PATH_STYLE_ENDPOINT", "false"),
                    ("AWS_ROLE_ARN", "arn:aws:iam::111122223333:role/test"),
                ]),
        );
        filesystems(&env);
        let invalid = env.validate().unwrap_err().to_string();
        assert!(invalid.contains("AWS_USE_PATH_STYLE_ENDPOINT") && invalid.contains("requires true"));
        assert!(invalid.contains("AWS_SECRET_ACCESS_KEY"));
    }
}
