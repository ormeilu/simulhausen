# Install the scenario admin

The web application stores scenario drafts, revisions, suite releases, jobs and events in PostgreSQL. Evidence goes to a persistent volume or an S3-compatible bucket. A separate Python runner polls for jobs from the network where the agent is reachable. Installing the web application does not grant it Docker access.

## Compose on one machine

From the repository root, run:

```sh
./deploy/quickstart
```

Open <http://localhost:8080>. The first login and a generated application key are in `deploy/.env` (mode 0600). Sign in and open the Demo project. Run the same command after updating the checkout to build the new image and apply outstanding migrations. Keep the environment file, Compose project name and the two named volumes. The database contains the evidence index and review history. The evidence volume contains the associated files. Back them up together before upgrading an existing deployment. Sign in again after upgrading from the PHP application.

The image build needs Docker with BuildKit and Compose. On a memory-constrained builder, set `SIMULHAUSEN_CARGO_BUILD_JOBS=1` for `./deploy/quickstart` to compile with one Cargo job.

Set `SIMULHAUSEN_CARGO_LOW_MEMORY=1` for Compose or pass `--build-arg CARGO_LOW_MEMORY=1` to a direct Docker build to use the lightweight S3 transport. This mode supports local evidence and S3-compatible services configured with an explicit `AWS_ENDPOINT`, `AWS_USE_PATH_STYLE_ENDPOINT=true`, and an access key and secret key. The default image includes the AWS SDK.

To choose a different port, set both `ADMIN_PORT` and `APP_URL`. Compose binds loopback by default. To serve a team, configure `BIND_ADDRESS`, the external HTTPS `APP_URL` and your ingress or reverse proxy. For TLS termination, set `TRUSTED_PROXIES` to the proxy addresses or CIDRs (comma separated), configure the proxy to send the original host and scheme, and set `SESSION_SECURE_COOKIE=true`. These settings also apply to Swarm and Helm. `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_PROJECT_SLUG` and `ADMIN_PROJECT_NAME` initialize the first project. Changing the bootstrap password after installation preserves the existing login.

For external PostgreSQL, supply `DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_USERNAME` and `DB_PASSWORD` in the environment file. Set `DB_SSLMODE` when the external service requires a specific TLS mode. Set `ARTIFACT_DISK=s3` and configure the bucket as described below to store new evidence in S3. Keep the existing local evidence volume attached so earlier runs can still read their files. The external database override requires a Compose plugin with `!reset` support.

```sh
docker compose --env-file deploy/.env -f deploy/compose.yaml -f deploy/compose.external.yaml up --build --wait -d
```

For a standalone SQLite container, keep the application key, database file and evidence directory. Pass `DB_CONNECTION=sqlite` and `DB_DATABASE` through the container environment. Set `DB_DATABASE` to the path of the existing file inside the container. Mount its directory with write access for UID 33 so SQLite can update the database and create journal files. The image initializer upgrades the file in place.

## Multi-replica installations

Build the image from `admin-rust/Dockerfile` and make the same versioned image available on each node. The example tag `simulhausen/admin:rust-0.1.0` is a local build name. Set your registry and tag explicitly for a cluster. A single multi-platform tag can serve both AMD64 and ARM64 nodes.

```sh
docker buildx build --platform linux/amd64,linux/arm64 --tag registry.example/team/simulhausen-admin:rust-0.1.0 --push admin-rust
```

The build compiles the React assets with Node.js 24 and the application with Rust 1.99. The final image runs the application as UID and GID 33, matching the owner of existing local evidence volumes. Each replica uses the same application key, PostgreSQL database and S3 bucket. At startup, `simulhausen-admin initialize` takes a PostgreSQL advisory lock, applies migrations and bootstraps the configured project before the server listens on port 8080. The readiness endpoint is `/up`.

Configure the bucket with `AWS_BUCKET`, `AWS_DEFAULT_REGION`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. For an S3-compatible service, also set `AWS_ENDPOINT` and, if required, `AWS_USE_PATH_STYLE_ENDPOINT=true`. Create the bucket ahead of startup and grant the application read and write access. Keep the application key stable across replicas and upgrades.

For temporary S3 credentials, set `AWS_SESSION_TOKEN` in the Compose environment file or the Helm Secret alongside the access key and secret key.

`ARTIFACT_MAX_BYTES` sets the limit per uploaded artifact and defaults to 32 MiB (33,554,432 bytes) for both storage backends.

### Docker Swarm

On the manager, create the five external secrets referenced by [stack.yaml](stack.yaml). Each secret contains just the value. `app_key` is a Laravel key (the literal prefix `base64:` followed by 32 random bytes in base64), `db_password` is the database password, `admin_password` is the bootstrap credential, and `s3_key` and `s3_secret` are the storage access key and secret key. Docker supports `docker secret create NAME PATH` for each protected input file.

Export `APP_URL`, `DB_HOST`, `DB_DATABASE`, `DB_USERNAME`, `ADMIN_EMAIL`, `AWS_BUCKET` and `SIMULHAUSEN_ADMIN_IMAGE`. Set the S3 region and endpoint if needed. The default replica count is two. The service publishes port 8080 unless `ADMIN_PORT` is set.

```sh
docker stack deploy --with-registry-auth -c deploy/stack.yaml simulhausen
docker stack services simulhausen
```

Set `SIMULHAUSEN_ADMIN_IMAGE` to the new tag and redeploy the stack to upgrade. When using a confidential OIDC client, add an `oidc_secret` external secret and supply `-c deploy/stack-oidc.yaml` after the main file.

For temporary S3 credentials, create the `s3_session_token` external secret and add `-c deploy/stack-s3-session.yaml` after the main file.

### Kubernetes with Helm

Create a namespace and a Secret named `simulhausen-admin`. The Secret in that namespace holds the same settings as Compose using environment variable names, including `APP_KEY`, `DB_HOST`, `DB_DATABASE`, `DB_USERNAME`, `DB_PASSWORD`, `ADMIN_EMAIL`, `ADMIN_PASSWORD` and the S3 settings. An existing protected environment file can be used with `kubectl create secret generic simulhausen-admin --from-env-file=PATH`. Mounting the same Secret into each replica shares credentials for the database and bucket.

```sh
helm upgrade --install sim ./deploy/helm/simulhausen --namespace simulhausen --set image.repository=registry.example/team/simulhausen-admin --set-string image.tag=rust-0.1.0 --set appUrl=https://scenarios.example.org --wait
```

The chart creates a ClusterIP service and a deployment. Route your ingress to the service on port 80. For a private registry, configure `imagePullSecrets` in a values file. Use `existingSecret` to choose another Secret. Reuse the release, namespace, Secret, database and bucket when upgrading.

## Run the refund scenario

1. In **Project settings**, configure an environment with ID `refund`. Enable author access if QA will run it. Under **Register runner**, select that environment and issue a token. Store the token as `SIMULHAUSEN_RUNNER_TOKEN` on the runner.
2. On the runner, install the SDK in a Python 3.12+ environment and make the [example agent](../examples/refund_agent.py) importable. From a development checkout, `uv sync` installs the project. Set `PYTHONPATH` to the absolute path to the checkout's `examples` directory for this example. Save the registry shown below in a developer-owned file. Use an admin URL reachable from that host.
3. In the project, choose **Create scenario**. Import a copy of [refund-once.toml](../examples/refund-once.toml) with its target line replaced by `target = { type = "registered", name = "refund-desk" }`. Save the draft, publish a revision, and start a run in the refund environment.
4. Start `uv run python -m simulhausen.remote_runner --config registry.toml` on the runner. Add `--once` to claim at most one assignment. Reopen the run in the browser. The example with `allow_duplicate = true` acknowledges both requests and commits twice. The final state check fails. Change the registration to `allow_duplicate = false` and start a new attempt to see a single committed refund.

```toml
[runner]
url = "http://localhost:8080"
environment = "refund"
state_dir = "./spool"

[environments.refund]
backend = "local"

[environments.refund.targets.refund-desk]
type = "python"
factory = "refund_agent:refund_target"
scripted = true
allow_duplicate = true
repeat_contract = "refund-ledger-v1"
repeat_initial_reader = "refund_transactions"
repeat_initial_snapshot = "initial"
```

Keep the runner token and spool directory private. Reuse the same directory after a restart. The runner buffers events and artifacts when the application is unreachable. The runner registration controls target factories, test commands, judge aliases and the execution backend. QA selects names in a declaration. For Python suites add an alias to the environment registry metadata in Settings and define the corresponding command in the runner registry. A regrade reads the source evidence. A repeat with the same data requires the environment to support its declared initial-world contract.

## Team access and sources

Run the `simulhausen-admin` commands inside the admin container. In Compose, use `docker compose --env-file deploy/.env -f deploy/compose.yaml exec admin` before the command.

A reader can inspect runs and evidence. An author can edit admin-owned drafts, publish revisions and start permitted environments. An administrator manages members, environments, runners and Git sources. Configure `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_REDIRECT_URI` (the public `/login/oidc/callback` endpoint) and the secret for confidential clients. A site administrator can create the SSO account and assign its role in **Project settings → Access** using the provider’s subject. For CLI provisioning use `simulhausen-admin app:user-create EMAIL NAME --oidc-subject SUBJECT`, then assign its project role. The identity binding uses the issuer and subject. Local accounts use the same command without the OIDC option.

Git sources use a registered repository URL and a read-only mirror accessible to the container user. Use `simulhausen-admin app:git-import PROJECT SOURCE MIRROR FULL_COMMIT PATH`. Git-sourced scenarios remain read-only in the editor. An admin-owned draft can be published, exported and added to Git under the same stable scenario ID. Suites record which source and revision to run. The report's manifest contains the selected versions.

To issue a project read token for immutable suite downloads in CI, run `simulhausen-admin app:ci-token PROJECT`. This replaces the project's current CI token. Store the new token in your CI secret store and pass it as a bearer token when requesting `/api/projects/PROJECT/suites/SUITE_UUID/manifest/RELEASE_UUID`.
