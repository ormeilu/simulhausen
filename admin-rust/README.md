# Simulhausen admin

The web application is built on the [Laravel Rust + Flux React starter](https://github.com/laravel/laravel-rust-flux-react/tree/83ece10746326977b546ec6a5320dcc3fac4e960). Laravel runs the HTTP server and authenticates requests. Inertia renders the React pages with project-scoped data. The Python SDK and team runner execute simulations.

## Run locally

Use Rust 1.99 or later and Node 24.11 or later on the Node 24 line. From this directory install the locked dependencies with `npm ci`, then build the web assets with `npm run build`. Copy `.env.example` to `.env`. Supply a persistent application key, the database connection, and the initial administrator credentials. `cargo run --locked -- initialize` creates the schema and initial project. `cargo run --locked` starts the web application. Preserve the application key, database and artifact store across restarts.

For containers, external PostgreSQL, S3-compatible storage, and the Python worker, follow the [deployment guide](../deploy/README.md). See the [adapter evidence matrix](../docs/adapter-evidence.md) for what the runner can observe.
