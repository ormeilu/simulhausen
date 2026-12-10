-- Business tables from 2026_12_03_000000_create_admin_schema.php.
CREATE TABLE users (
    id @ID@,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    password VARCHAR(255),
    site_admin BOOLEAN NOT NULL DEFAULT FALSE,
    remember_token VARCHAR(100),
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@
);

CREATE TABLE oidc_identities (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    issuer VARCHAR(255) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    PRIMARY KEY (issuer, subject)
);

CREATE TABLE projects (
    id @UUID@ PRIMARY KEY NOT NULL,
    slug VARCHAR(255) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@
);

CREATE TABLE project_members (
    project_id @UUID@ NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(255) NOT NULL,
    PRIMARY KEY (project_id, user_id)
);

CREATE TABLE environments (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    slug VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    authors_can_run BOOLEAN NOT NULL DEFAULT FALSE,
    registry @JSON@ NOT NULL,
    application_version VARCHAR(255),
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@,
    UNIQUE (project_id, slug)
);

CREATE TABLE runners (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    environment_id @UUID@ NOT NULL REFERENCES environments(id),
    name VARCHAR(255) NOT NULL,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    operations @JSON@ NOT NULL,
    last_empty_request_id @UUID@,
    last_contact_at @TIMESTAMP@,
    revoked_at @TIMESTAMP@,
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@
);

CREATE TABLE git_sources (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    name VARCHAR(255) NOT NULL,
    repository VARCHAR(1000) NOT NULL,
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@,
    UNIQUE (project_id, name)
);

CREATE TABLE scenarios (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    git_source_id @UUID@ REFERENCES git_sources(id),
    source VARCHAR(255) NOT NULL,
    source_key VARCHAR(255) NOT NULL,
    scenario_id VARCHAR(255) NOT NULL,
    name VARCHAR(255) NOT NULL,
    draft_format VARCHAR(255),
    draft_text TEXT,
    draft_version BIGINT NOT NULL DEFAULT 0,
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@,
    UNIQUE (project_id, source_key, scenario_id)
);

CREATE TABLE scenario_revisions (
    id @UUID@ PRIMARY KEY NOT NULL,
    scenario_id @UUID@ NOT NULL REFERENCES scenarios(id),
    number BIGINT NOT NULL,
    name VARCHAR(255) NOT NULL,
    format VARCHAR(255) NOT NULL,
    scenario_text TEXT NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    git_commit VARCHAR(64),
    git_path VARCHAR(1000),
    created_by BIGINT REFERENCES users(id),
    created_at @TIMESTAMP@ NOT NULL,
    UNIQUE (scenario_id, number)
);

CREATE TABLE suites (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    name VARCHAR(255) NOT NULL,
    members @JSON@ NOT NULL,
    policy @JSON@ NOT NULL,
    created_at @TIMESTAMP@,
    updated_at @TIMESTAMP@
);

CREATE TABLE suite_releases (
    id @UUID@ PRIMARY KEY NOT NULL,
    suite_id @UUID@ NOT NULL REFERENCES suites(id),
    manifest @JSON@ NOT NULL,
    created_at @TIMESTAMP@ NOT NULL
);

CREATE TABLE runs (
    id @UUID@ PRIMARY KEY NOT NULL,
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    environment_id @UUID@ NOT NULL REFERENCES environments(id),
    created_by BIGINT NOT NULL REFERENCES users(id),
    manifest @JSON@ NOT NULL,
    created_at @TIMESTAMP@ NOT NULL
);
CREATE INDEX runs_project_id_created_at_index ON runs (project_id, created_at);

CREATE TABLE jobs (
    id @UUID@ PRIMARY KEY NOT NULL,
    run_id @UUID@ NOT NULL REFERENCES runs(id),
    project_id @UUID@ NOT NULL REFERENCES projects(id),
    environment_id @UUID@ NOT NULL REFERENCES environments(id),
    runner_id @UUID@ REFERENCES runners(id),
    scenario_id VARCHAR(255) NOT NULL,
    operation VARCHAR(255) NOT NULL,
    payload @JSON@ NOT NULL,
    status VARCHAR(255) NOT NULL,
    reason TEXT,
    finish_metadata @JSON@,
    finish_sha256 VARCHAR(64),
    claim_request_id @UUID@,
    claimed_at @TIMESTAMP@,
    finished_at @TIMESTAMP@,
    created_at @TIMESTAMP@ NOT NULL,
    UNIQUE (runner_id, claim_request_id)
);
CREATE INDEX jobs_project_id_environment_id_status_created_at_index ON jobs (project_id, environment_id, status, created_at);

CREATE TABLE job_streams (
    job_id @UUID@ NOT NULL REFERENCES jobs(id),
    stream_id VARCHAR(200) NOT NULL,
    next_offset BIGINT NOT NULL,
    PRIMARY KEY (job_id, stream_id)
);

CREATE TABLE job_events (
    id @ID@,
    job_id @UUID@ NOT NULL REFERENCES jobs(id),
    stream_id VARCHAR(200) NOT NULL,
    "offset" BIGINT NOT NULL,
    event @JSON@ NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    UNIQUE (job_id, stream_id, "offset")
);

CREATE TABLE job_artifacts (
    id @UUID@ PRIMARY KEY NOT NULL,
    job_id @UUID@ NOT NULL REFERENCES jobs(id),
    name VARCHAR(200) NOT NULL,
    disk VARCHAR(255) NOT NULL,
    path VARCHAR(255) NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    size BIGINT NOT NULL,
    created_at @TIMESTAMP@ NOT NULL,
    UNIQUE (job_id, name)
);

CREATE TABLE reviews (
    id @UUID@ PRIMARY KEY NOT NULL,
    job_id @UUID@ NOT NULL REFERENCES jobs(id),
    user_id BIGINT NOT NULL REFERENCES users(id),
    criterion VARCHAR(255) NOT NULL,
    verdict VARCHAR(255) NOT NULL,
    reason TEXT NOT NULL,
    created_at @TIMESTAMP@ NOT NULL
);
