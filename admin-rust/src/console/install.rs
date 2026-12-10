use laravel::Error;
use laravel::config::Section;
use laravel::console::{Console, command};

use crate::seeders::{self, InstallSettings};

/// Upgrade the database and initialize the administrator and project when configured.
#[command("initialize")]
async fn initialize(settings: Section<InstallSettings>, console: &mut Console) -> laravel::Result<()> {
    seeders::initialize(&settings, false).await?;
    console.info("Database initialized.");
    Ok(())
}

/// Initialize a project and local administrator using ADMIN_* settings.
#[command("app:bootstrap")]
async fn bootstrap(settings: Section<InstallSettings>, console: &mut Console) -> laravel::Result<()> {
    seeders::initialize(&settings, true).await?;
    console.info("Administrator and project are initialized.");
    Ok(())
}

/// Provision a local or corporate OIDC account.
#[command("app:user-create")]
async fn user_create(
    email: String,
    name: String,
    #[arg(long)] oidc_subject: Option<String>,
    settings: Section<InstallSettings>,
    console: &mut Console,
) -> laravel::Result<()> {
    if let Some(subject) = oidc_subject.as_deref() {
        let issuer = settings
            .oidc_issuer
            .as_deref()
            .ok_or_else(|| Error::msg("Set OIDC_ISSUER before provisioning an OIDC subject."))?;
        seeders::provision_user(&email, &name, None, Some((issuer, subject))).await?;
    } else {
        let password = match &settings.user_password {
            Some(password) => password.clone(),
            None => {
                console
                    .password("Password for this local account")
                    .required(true)
                    .await?
            }
        };
        seeders::provision_user(&email, &name, Some(&password), None).await?;
    }
    console.info("Account provisioned. Grant project access from Settings.");
    Ok(())
}

/// Issue or rotate a project-scoped token that reads published suite manifests.
#[command("app:ci-token")]
async fn ci_token(project: String, console: &mut Console) -> laravel::Result<()> {
    console.line(seeders::issue_ci_token(&project).await?);
    Ok(())
}

/// Import scenario revisions at an exact commit from a registered Git mirror.
#[command("app:git-import")]
async fn git_import(
    project: String,
    source: String,
    mirror: String,
    commit: String,
    path: String,
    console: &mut Console,
) -> laravel::Result<()> {
    let count = crate::catalog::import_git(&project, &source, &mirror, &commit, &path).await?;
    console.line(format!("Imported {count} scenario revisions."));
    Ok(())
}
