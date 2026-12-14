-- Preserve every legacy identity and provenance record while replacing the
-- source-bound Dataset table with an explicitly named Project-owned entity.
CREATE TEMP TABLE _p1_dataset_snapshot AS
SELECT id, project_id, source_id, created_at FROM datasets;

CREATE TEMP TABLE _p1_version_snapshot AS
SELECT * FROM dataset_versions;

CREATE TEMP TABLE _p1_profile_snapshot AS
SELECT * FROM dataset_profiles;

CREATE TEMP TABLE _p1_context_snapshot AS
SELECT * FROM dataset_intelligence_contexts;

CREATE TEMP TABLE _p1_dataset_map (
    dataset_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(project_id, source_id)
) STRICT;

INSERT INTO _p1_dataset_map(dataset_id, project_id, source_id, created_at)
SELECT id, project_id, source_id, created_at FROM _p1_dataset_snapshot;

-- A legacy conversion with a Version follows that Version's exact Dataset
-- lineage. Jobs without a Version retain the old source-to-Dataset mapping;
-- if none existed, they receive an independently named legacy Dataset.
INSERT INTO _p1_dataset_map(dataset_id, project_id, source_id, created_at)
SELECT s.id, s.project_id, s.id, MIN(s.created_at)
FROM jobs AS j
JOIN source_files AS s ON s.project_id = j.project_id AND s.id = j.source_id
LEFT JOIN _p1_dataset_snapshot AS d
  ON d.project_id = j.project_id AND d.source_id = j.source_id
LEFT JOIN _p1_version_snapshot AS v
  ON v.project_id = j.project_id AND v.job_id = j.id
WHERE j.kind = 'source_conversion' AND d.id IS NULL AND v.id IS NULL
GROUP BY s.project_id, s.id;

UPDATE jobs
SET payload_json = json_set(
    payload_json,
    '$.dataset_id',
    COALESCE(
        (SELECT v.dataset_id FROM _p1_version_snapshot AS v
         WHERE v.project_id = jobs.project_id AND v.job_id = jobs.id),
        (SELECT d.dataset_id FROM _p1_dataset_map AS d
         WHERE d.project_id = jobs.project_id AND d.source_id = jobs.source_id)
    )
)
WHERE kind = 'source_conversion';

DROP TABLE dataset_profiles;
DROP TABLE dataset_intelligence_contexts;
DROP TABLE dataset_versions;
DROP TABLE datasets;

CREATE TABLE datasets (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    name TEXT NOT NULL CHECK (
        length(name) BETWEEN 1 AND 120 AND name = trim(name)
    ),
    name_key TEXT NOT NULL CHECK (length(name_key) >= 1),
    description TEXT CHECK (description IS NULL OR length(description) <= 2000),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, id),
    UNIQUE(project_id, name_key)
) STRICT;

INSERT INTO datasets(id, project_id, name, name_key, description, created_at)
SELECT dataset_id, project_id,
       'Dataset ' || ROW_NUMBER() OVER (
           PARTITION BY project_id ORDER BY created_at, dataset_id
       ),
       lower('Dataset ' || ROW_NUMBER() OVER (
           PARTITION BY project_id ORDER BY created_at, dataset_id
       )),
       NULL, created_at
FROM _p1_dataset_map;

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

INSERT INTO dataset_versions SELECT * FROM _p1_version_snapshot;

CREATE INDEX ix_dataset_versions_dataset ON dataset_versions(dataset_id, version_number DESC);
CREATE INDEX ix_dataset_versions_project ON dataset_versions(project_id, created_at DESC);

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

INSERT INTO dataset_profiles SELECT * FROM _p1_profile_snapshot;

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

INSERT INTO dataset_intelligence_contexts SELECT * FROM _p1_context_snapshot;

CREATE TRIGGER dataset_versions_require_published_artifacts
BEFORE INSERT ON dataset_versions
WHEN NOT EXISTS (
        SELECT 1 FROM datasets AS d
        JOIN jobs AS j ON j.project_id = d.project_id
        JOIN source_files AS s ON s.project_id = j.project_id AND s.id = j.source_id
        WHERE d.project_id = NEW.project_id AND d.id = NEW.dataset_id
          AND j.id = NEW.job_id AND j.kind = 'source_conversion'
          AND j.source_id = NEW.source_id
          AND json_extract(j.payload_json, '$.dataset_id') = NEW.dataset_id
          AND s.detected_format IN ('csv', 'tsv', 'ndjson', 'parquet')
    )
    OR NOT EXISTS (
        SELECT 1 FROM artifacts AS p
        WHERE p.project_id = NEW.project_id AND p.id = NEW.parquet_artifact_id
          AND p.source_id = NEW.source_id AND p.job_id = NEW.job_id
          AND p.kind = 'typed_parquet' AND p.state = 'published'
    )
    OR (NEW.raw_text_artifact_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM artifacts AS r
        WHERE r.project_id = NEW.project_id AND r.id = NEW.raw_text_artifact_id
          AND r.source_id = NEW.source_id AND r.job_id = NEW.job_id
          AND r.kind = 'raw_text_parquet' AND r.state = 'published'
    ))
    OR (NEW.raw_text_artifact_id IS NULL AND EXISTS (
        SELECT 1 FROM source_files AS s
        WHERE s.project_id = NEW.project_id AND s.id = NEW.source_id
          AND s.detected_format IN ('csv', 'tsv', 'ndjson')
    ))
    OR (NEW.raw_text_artifact_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM source_files AS s
        WHERE s.project_id = NEW.project_id AND s.id = NEW.source_id
          AND s.detected_format = 'parquet'
    ))
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version lineage or canonical artifacts are inconsistent');
END;

CREATE TRIGGER datasets_name_immutable_identity
BEFORE UPDATE OF id, project_id, created_at ON datasets
BEGIN
    SELECT RAISE(ABORT, 'Dataset identity is immutable');
END;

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

CREATE TRIGGER jobs_conversion_dataset_required
BEFORE INSERT ON jobs
WHEN NEW.kind = 'source_conversion'
  AND NOT EXISTS (
      SELECT 1 FROM datasets AS d
      WHERE d.project_id = NEW.project_id
        AND d.id = json_extract(NEW.payload_json, '$.dataset_id')
  )
BEGIN
    SELECT RAISE(ABORT, 'source conversion Job requires an explicit Project Dataset');
END;

CREATE TRIGGER jobs_conversion_dataset_immutable
BEFORE UPDATE OF payload_json, project_id, source_id, kind ON jobs
WHEN OLD.kind = 'source_conversion'
  AND (NEW.kind != 'source_conversion'
       OR NEW.project_id != OLD.project_id
       OR NEW.source_id != OLD.source_id
       OR json_extract(NEW.payload_json, '$.dataset_id')
          IS NOT json_extract(OLD.payload_json, '$.dataset_id'))
BEGIN
    SELECT RAISE(ABORT, 'source conversion Dataset identity is immutable');
END;

DROP TABLE _p1_context_snapshot;
DROP TABLE _p1_profile_snapshot;
DROP TABLE _p1_version_snapshot;
DROP TABLE _p1_dataset_snapshot;
DROP TABLE _p1_dataset_map;
