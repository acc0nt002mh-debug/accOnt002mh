CREATE TABLE upload_sessions (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id TEXT,
    original_name TEXT NOT NULL,
    expected_size_bytes INTEGER NOT NULL CHECK (expected_size_bytes > 0),
    expected_sha256 TEXT CHECK (
        expected_sha256 IS NULL OR
        (length(expected_sha256) = 64 AND expected_sha256 NOT GLOB '*[^0-9a-f]*')
    ),
    chunk_size_bytes INTEGER NOT NULL CHECK (chunk_size_bytes > 0),
    chunk_count INTEGER NOT NULL CHECK (chunk_count > 0),
    state TEXT NOT NULL CHECK (
        state IN ('active', 'finalizing', 'completed', 'cancelled', 'failed', 'expired')
    ),
    idempotency_key TEXT,
    idempotency_method TEXT,
    idempotency_path TEXT,
    request_hash TEXT NOT NULL CHECK (
        length(request_hash) = 64 AND request_hash NOT GLOB '*[^0-9a-f]*'
    ),
    idempotency_expires_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, id),
    UNIQUE(project_id, source_id),
    CHECK (
        (idempotency_key IS NULL AND idempotency_method IS NULL AND idempotency_path IS NULL)
        OR
        (idempotency_key IS NOT NULL AND idempotency_method = 'POST' AND idempotency_path IS NOT NULL)
    ),
    FOREIGN KEY(project_id, source_id)
        REFERENCES source_files(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, job_id)
        REFERENCES jobs(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE UNIQUE INDEX ux_upload_sessions_idempotency
    ON upload_sessions(idempotency_key, idempotency_method, idempotency_path)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_upload_sessions_project_state
    ON upload_sessions(project_id, state, created_at DESC);
CREATE INDEX ix_upload_sessions_expiry
    ON upload_sessions(state, expires_at);

CREATE TABLE upload_chunks (
    project_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    sha256 TEXT NOT NULL CHECK (
        length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    stored_rel_path TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY(session_id, chunk_index),
    FOREIGN KEY(project_id, session_id)
        REFERENCES upload_sessions(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX ix_upload_chunks_project_session
    ON upload_chunks(project_id, session_id, chunk_index);
