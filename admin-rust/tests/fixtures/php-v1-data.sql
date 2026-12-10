CREATE TABLE migrations (id INTEGER PRIMARY KEY, migration VARCHAR(255) NOT NULL, batch INTEGER NOT NULL);
INSERT INTO migrations VALUES (1, '2026_12_03_000000_create_admin_schema', 1);
INSERT INTO users (name, email) VALUES ('Reviewer', 'reviewer@example.test');
INSERT INTO projects (id, slug, name) VALUES ('00000000-0000-0000-0000-000000000001', 'historic', 'Historic');
INSERT INTO environments (id, project_id, slug, name, registry) VALUES
    ('00000000-0000-0000-0000-000000000002', '00000000-0000-0000-0000-000000000001', 'target', 'Target', '{}');
INSERT INTO suites (id, project_id, name, members, policy) VALUES
    ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000001', 'Suite', '[]', '{}');
INSERT INTO suite_releases (id, suite_id, manifest, created_at) VALUES
    ('00000000-0000-0000-0000-000000000005', '00000000-0000-0000-0000-000000000003', '{ "pinned" : true }', '2026-10-01 10:00:00'),
    ('00000000-0000-0000-0000-000000000004', '00000000-0000-0000-0000-000000000003', '{ "pinned" : true }', '2026-10-01 10:00:00');
INSERT INTO runs (id, project_id, environment_id, created_by, manifest, created_at) VALUES
    ('00000000-0000-0000-0000-000000000006', '00000000-0000-0000-0000-000000000001',
     '00000000-0000-0000-0000-000000000002', 1, '{ "pinned" : true }', '2026-11-01 10:00:00');
INSERT INTO jobs (id, run_id, project_id, environment_id, scenario_id, operation, status, payload, created_at) VALUES
    ('00000000-0000-0000-0000-000000000007', '00000000-0000-0000-0000-000000000006',
     '00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002', 'refund', 'execute',
     'pass', '{ "case_id": null, "scenario": "refund", "attempt": 2 }', '2026-11-01 10:00:00');
INSERT INTO job_streams (job_id, stream_id, next_offset) VALUES ('00000000-0000-0000-0000-000000000007', 'run', 1);
INSERT INTO job_events (job_id, stream_id, "offset", event, sha256) VALUES
    ('00000000-0000-0000-0000-000000000007', 'run', 0, '{ "event" : "historic" }', 'event-sha');
INSERT INTO job_artifacts (id, job_id, name, disk, path, sha256, size, created_at) VALUES
    ('00000000-0000-0000-0000-000000000008', '00000000-0000-0000-0000-000000000007',
     'summary.json', 's3', 'historic-job/summary.json', 'artifact-sha', 123, '2026-11-01 10:00:00');
INSERT INTO reviews (id, job_id, user_id, criterion, verdict, reason, created_at) VALUES
    ('00000000-0000-0000-0000-000000000009', '00000000-0000-0000-0000-000000000007', 1,
     'Amount', 'pass', 'Preserved review.', '2026-11-01 10:01:00');
