CREATE UNIQUE INDEX ux_source_files_project_id
    ON source_files(project_id, id);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('source_upload', 'source_conversion', 'source_profile')),
    state TEXT NOT NULL CHECK (
        state IN ('queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled')
    ),
    idempotency_key TEXT,
    idempotency_method TEXT,
    idempotency_path TEXT,
    request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),
    idempotency_expires_at TEXT,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    progress_json TEXT NOT NULL CHECK (json_valid(progress_json)),
    result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
    error_code TEXT CHECK (error_code IS NULL OR error_code GLOB '[A-Z_]*'),
    attempt INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    fencing_token INTEGER NOT NULL DEFAULT 0 CHECK (fencing_token >= 0),
    lease_owner TEXT,
    lease_expires_at TEXT,
    heartbeat_at TEXT,
    cancel_requested_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    CHECK (
        (idempotency_key IS NULL AND idempotency_method IS NULL AND idempotency_path IS NULL)
        OR
        (idempotency_key IS NOT NULL AND idempotency_method = 'POST' AND idempotency_path IS NOT NULL)
    ),
    CHECK (
        (state IN ('running', 'cancel_requested') AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
        OR (state NOT IN ('running', 'cancel_requested') AND lease_owner IS NULL AND lease_expires_at IS NULL)
    ),
    CHECK (
        (state IN ('succeeded', 'failed', 'cancelled') AND finished_at IS NOT NULL)
        OR (state NOT IN ('succeeded', 'failed', 'cancelled') AND finished_at IS NULL)
    ),
    FOREIGN KEY (project_id, source_id)
        REFERENCES source_files(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE UNIQUE INDEX ux_jobs_idempotency_scope
    ON jobs(idempotency_key, idempotency_method, idempotency_path)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_jobs_project_created
    ON jobs(project_id, created_at DESC, id ASC);
CREATE INDEX ix_jobs_state_lease
    ON jobs(state, lease_expires_at, created_at);

CREATE TABLE job_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    event_no INTEGER NOT NULL CHECK (event_no >= 1),
    event_type TEXT NOT NULL CHECK (
        event_type IN ('job.queued', 'job.started', 'job.recovered', 'job.progress',
                       'job.cancel_requested', 'job.cancelled', 'job.succeeded', 'job.failed')
    ),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_at TEXT NOT NULL,
    UNIQUE(job_id, event_no)
) STRICT;

CREATE INDEX ix_job_events_replay
    ON job_events(job_id, event_no);

CREATE TRIGGER job_events_no_update
BEFORE UPDATE ON job_events
BEGIN
    SELECT RAISE(ABORT, 'job_events is append-only');
END;

CREATE TRIGGER job_events_no_delete
BEFORE DELETE ON job_events
BEGIN
    SELECT RAISE(ABORT, 'job_events is append-only');
END;
