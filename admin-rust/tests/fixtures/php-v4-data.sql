ALTER TABLE suite_releases ADD COLUMN version BIGINT NOT NULL DEFAULT 1;
UPDATE suite_releases SET version = 2 WHERE id = '00000000-0000-0000-0000-000000000005';
CREATE UNIQUE INDEX suite_releases_suite_id_version_unique ON suite_releases (suite_id, version);
ALTER TABLE jobs ADD COLUMN attempt SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE jobs ADD COLUMN case_id VARCHAR(255);
UPDATE jobs SET attempt = 7;
ALTER TABLE reviews ADD COLUMN expected_answer TEXT;
ALTER TABLE users ADD COLUMN disabled_at DATETIME;
ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0;
CREATE TABLE suite_manifest_tokens (
    project_id VARCHAR(36) NOT NULL PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE
);
INSERT INTO suite_manifest_tokens VALUES ('00000000-0000-0000-0000-000000000001', 'legacy-token-hash');
CREATE TABLE account_password_links (
    user_id BIGINT NOT NULL PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    project_id VARCHAR(36) NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL UNIQUE,
    expires_at DATETIME NOT NULL
);
INSERT INTO account_password_links VALUES (1, '00000000-0000-0000-0000-000000000001', 'legacy-link-hash', '2027-01-01');
CREATE TABLE sessions (id VARCHAR(255) PRIMARY KEY, user_id BIGINT, ip_address VARCHAR(45),
    user_agent TEXT, payload TEXT NOT NULL, last_activity INTEGER NOT NULL);
INSERT INTO sessions (id, user_id, payload, last_activity) VALUES ('php-session', 1, 'php-encoded', 100);
INSERT INTO migrations VALUES
    (2, '2026_12_03_000100_add_suite_versions_and_attempt_metadata', 1),
    (3, '2026_12_03_000200_allow_full_criterion_text_in_reviews', 1),
    (4, '2026_12_04_000001_add_account_access_controls', 1);
