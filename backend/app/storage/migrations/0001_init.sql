CREATE TABLE schema_version (
    version INTEGER PRIMARY KEY CHECK (version >= 1),
    name TEXT NOT NULL,
    checksum TEXT NOT NULL CHECK (length(checksum) = 64),
    applied_at TEXT NOT NULL
) STRICT;

CREATE TABLE projects (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description TEXT CHECK (description IS NULL OR length(description) <= 2000),
    name_key TEXT NOT NULL CHECK (length(name_key) >= 1),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;

CREATE UNIQUE INDEX ux_projects_active_name_key
    ON projects(name_key) WHERE status = 'active';
CREATE INDEX ix_projects_status_created
    ON projects(status, created_at DESC, id DESC);

CREATE TABLE source_files (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    original_name TEXT NOT NULL,
    stored_rel_path TEXT,
    size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
    sha256 TEXT CHECK (sha256 IS NULL OR length(sha256) = 64),
    detected_format TEXT NOT NULL
        CHECK (detected_format IN ('csv', 'tsv', 'ndjson', 'parquet', 'xlsx', 'unknown')),
    imported_via TEXT NOT NULL CHECK (imported_via IN ('upload', 'local_path')),
    status TEXT NOT NULL CHECK (status IN ('receiving', 'stored', 'failed')),
    integrity_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (integrity_status IN ('unverified', 'ok', 'mismatch')),
    verified_at TEXT,
    duplicate_of TEXT REFERENCES source_files(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    CHECK (
        status != 'stored'
        OR (sha256 IS NOT NULL AND size_bytes IS NOT NULL AND stored_rel_path IS NOT NULL)
    )
) STRICT;

CREATE INDEX ix_source_project ON source_files(project_id, created_at DESC);
CREATE INDEX ix_source_sha ON source_files(project_id, sha256);

CREATE TABLE audit_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE CHECK (length(id) = 26),
    ts TEXT NOT NULL,
    actor_kind TEXT NOT NULL CHECK (actor_kind IN ('user', 'agent', 'system')),
    actor_ref TEXT,
    action TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    project_id TEXT REFERENCES projects(id) ON DELETE RESTRICT,
    details TEXT NOT NULL CHECK (json_valid(details)),
    prev_hash TEXT NOT NULL
        CHECK (length(prev_hash) = 64 AND prev_hash NOT GLOB '*[^0-9a-f]*'),
    hash TEXT NOT NULL
        CHECK (length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*'),
    hash_version INTEGER NOT NULL DEFAULT 1 CHECK (hash_version >= 1)
) STRICT;

CREATE INDEX ix_audit_project ON audit_events(project_id, seq);

CREATE TRIGGER audit_events_no_update
BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER audit_events_no_delete
BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit_events is append-only');
END;

CREATE TRIGGER audit_events_insert_guard
BEFORE INSERT ON audit_events
WHEN NEW.seq IS NOT COALESCE((SELECT MAX(seq) FROM audit_events), 0) + 1
    OR EXISTS (SELECT 1 FROM audit_events WHERE id = NEW.id)
    OR NEW.prev_hash IS NOT COALESCE(
        (SELECT hash FROM audit_events ORDER BY seq DESC LIMIT 1),
        '0000000000000000000000000000000000000000000000000000000000000000'
    )
BEGIN
    SELECT RAISE(ABORT, 'audit_events insert must extend the chain');
END;

CREATE TABLE idempotency_records (
    key TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),
    response_status INTEGER NOT NULL,
    response_body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (key, method, path)
) STRICT;

CREATE INDEX ix_idem_expires ON idempotency_records(expires_at);
