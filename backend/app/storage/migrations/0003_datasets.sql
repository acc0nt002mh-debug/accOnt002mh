CREATE UNIQUE INDEX ux_jobs_project_id
    ON jobs(project_id, id);

CREATE TABLE datasets (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, id),
    UNIQUE(project_id, source_id),
    FOREIGN KEY(project_id, source_id)
        REFERENCES source_files(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE artifacts (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('raw_text_parquet', 'typed_parquet')),
    stored_rel_path TEXT NOT NULL CHECK (
        length(stored_rel_path) > 0 AND
        substr(stored_rel_path, 1, 1) != '/' AND
        instr(stored_rel_path, '..') = 0 AND
        instr(stored_rel_path, ':') = 0
    ),
    size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL CHECK (
        length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    state TEXT NOT NULL CHECK (state IN ('publishing', 'published')),
    owns_file INTEGER NOT NULL CHECK (owns_file IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, id),
    UNIQUE(stored_rel_path),
    FOREIGN KEY(project_id, source_id)
        REFERENCES source_files(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, job_id)
        REFERENCES jobs(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX ix_artifacts_project_source ON artifacts(project_id, source_id, created_at);
CREATE INDEX ix_artifacts_job_state ON artifacts(job_id, state);

CREATE TABLE dataset_versions (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id TEXT NOT NULL UNIQUE,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    raw_text_artifact_id TEXT,
    parquet_artifact_id TEXT NOT NULL,
    source_sha256 TEXT NOT NULL CHECK (
        length(source_sha256) = 64 AND source_sha256 NOT GLOB '*[^0-9a-f]*'
    ),
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    column_count INTEGER NOT NULL CHECK (column_count >= 1),
    schema_json TEXT NOT NULL CHECK (json_valid(schema_json)),
    conversion_manifest_json TEXT NOT NULL CHECK (json_valid(conversion_manifest_json)),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, id),
    UNIQUE(dataset_id, version_number),
    CHECK (raw_text_artifact_id IS NULL OR raw_text_artifact_id != parquet_artifact_id),
    FOREIGN KEY(project_id, dataset_id)
        REFERENCES datasets(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, source_id)
        REFERENCES source_files(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, job_id)
        REFERENCES jobs(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, raw_text_artifact_id)
        REFERENCES artifacts(project_id, id) ON DELETE RESTRICT,
    FOREIGN KEY(project_id, parquet_artifact_id)
        REFERENCES artifacts(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE INDEX ix_dataset_versions_dataset ON dataset_versions(dataset_id, version_number DESC);
CREATE INDEX ix_dataset_versions_project ON dataset_versions(project_id, created_at DESC);

CREATE TRIGGER dataset_versions_require_published_artifacts
BEFORE INSERT ON dataset_versions
WHEN NOT EXISTS (
        SELECT 1 FROM artifacts
        WHERE project_id = NEW.project_id AND id = NEW.parquet_artifact_id AND state = 'published'
    )
    OR (NEW.raw_text_artifact_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM artifacts
        WHERE project_id = NEW.project_id AND id = NEW.raw_text_artifact_id AND state = 'published'
    ))
BEGIN
    SELECT RAISE(ABORT, 'dataset versions require published artifacts');
END;

CREATE TABLE dataset_profiles (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL,
    dataset_version_id TEXT NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    profile_json TEXT NOT NULL CHECK (json_valid(profile_json)),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, dataset_version_id),
    FOREIGN KEY(project_id, dataset_version_id)
        REFERENCES dataset_versions(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE TABLE dataset_intelligence_contexts (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL,
    dataset_version_id TEXT NOT NULL,
    schema_version INTEGER NOT NULL CHECK (schema_version >= 1),
    policy_version INTEGER NOT NULL CHECK (policy_version >= 1),
    context_json TEXT NOT NULL CHECK (json_valid(context_json)),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, dataset_version_id),
    FOREIGN KEY(project_id, dataset_version_id)
        REFERENCES dataset_versions(project_id, id) ON DELETE RESTRICT
) STRICT;

CREATE TRIGGER dataset_profiles_no_update
BEFORE UPDATE ON dataset_profiles
BEGIN
    SELECT RAISE(ABORT, 'dataset_profiles is append-only');
END;

CREATE TRIGGER dataset_profiles_no_delete
BEFORE DELETE ON dataset_profiles
BEGIN
    SELECT RAISE(ABORT, 'dataset_profiles is append-only');
END;

CREATE TRIGGER dataset_contexts_no_update
BEFORE UPDATE ON dataset_intelligence_contexts
BEGIN
    SELECT RAISE(ABORT, 'dataset_intelligence_contexts is append-only');
END;

CREATE TRIGGER dataset_contexts_no_delete
BEFORE DELETE ON dataset_intelligence_contexts
BEGIN
    SELECT RAISE(ABORT, 'dataset_intelligence_contexts is append-only');
END;

CREATE TRIGGER dataset_versions_no_update
BEFORE UPDATE ON dataset_versions
BEGIN
    SELECT RAISE(ABORT, 'dataset_versions is append-only');
END;

CREATE TRIGGER dataset_versions_no_delete
BEFORE DELETE ON dataset_versions
BEGIN
    SELECT RAISE(ABORT, 'dataset_versions is append-only');
END;

CREATE TRIGGER published_artifacts_no_update
BEFORE UPDATE ON artifacts
WHEN OLD.state = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published artifacts are immutable');
END;

CREATE TRIGGER published_artifacts_no_delete
BEFORE DELETE ON artifacts
WHEN OLD.state = 'published'
BEGIN
    SELECT RAISE(ABORT, 'published artifacts are immutable');
END;
