CREATE TABLE dataset_version_sequences (
    project_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    last_version_number INTEGER NOT NULL CHECK (last_version_number >= 0),
    PRIMARY KEY (project_id, dataset_id),
    FOREIGN KEY (project_id, dataset_id)
        REFERENCES datasets(project_id, id) ON DELETE RESTRICT
) STRICT;

INSERT INTO dataset_version_sequences(project_id, dataset_id, last_version_number)
SELECT d.project_id, d.id, COALESCE(MAX(v.version_number), 0)
FROM datasets AS d
LEFT JOIN dataset_versions AS v
  ON v.project_id = d.project_id AND v.dataset_id = d.id
GROUP BY d.project_id, d.id;

CREATE TRIGGER datasets_create_version_sequence
AFTER INSERT ON datasets
BEGIN
    INSERT INTO dataset_version_sequences(project_id, dataset_id, last_version_number)
    VALUES (NEW.project_id, NEW.id, 0);
END;

CREATE TRIGGER dataset_versions_require_monotonic_number
BEFORE INSERT ON dataset_versions
WHEN NEW.version_number != COALESCE((
    SELECT last_version_number + 1 FROM dataset_version_sequences
    WHERE project_id = NEW.project_id AND dataset_id = NEW.dataset_id
), 1)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version number must advance monotonically');
END;

CREATE TRIGGER dataset_versions_advance_sequence
AFTER INSERT ON dataset_versions
BEGIN
    INSERT INTO dataset_version_sequences(project_id, dataset_id, last_version_number)
    VALUES (NEW.project_id, NEW.dataset_id, NEW.version_number)
    ON CONFLICT(project_id, dataset_id) DO UPDATE
      SET last_version_number = MAX(last_version_number, excluded.last_version_number);
END;

CREATE TABLE deletion_operations (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    target_type TEXT NOT NULL CHECK (target_type IN ('dataset_version', 'artifact_gc')),
    target_id TEXT NOT NULL CHECK (length(target_id) = 26),
    dataset_id TEXT CHECK (dataset_id IS NULL OR length(dataset_id) = 26),
    target_job_id TEXT CHECK (target_job_id IS NULL OR length(target_job_id) = 26),
    state TEXT NOT NULL CHECK (state IN (
        'previewed', 'protecting', 'cleanup_pending', 'cleanup_failed', 'completed', 'expired'
    )),
    impact_digest TEXT NOT NULL CHECK (
        length(impact_digest) = 64 AND impact_digest NOT GLOB '*[^0-9a-f]*'
    ),
    impact_json TEXT NOT NULL CHECK (json_valid(impact_json)),
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    confirmed_at TEXT,
    completed_at TEXT,
    failure_code TEXT CHECK (failure_code IS NULL OR failure_code GLOB '[A-Z_]*'),
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    FOREIGN KEY(project_id, dataset_id)
        REFERENCES datasets(project_id, id) ON DELETE RESTRICT,
    CHECK ((target_type = 'dataset_version' AND dataset_id IS NOT NULL AND target_job_id IS NOT NULL)
        OR (target_type = 'artifact_gc' AND dataset_id IS NULL AND target_job_id IS NULL))
) STRICT;

CREATE INDEX ix_deletion_operations_state ON deletion_operations(state, created_at);
CREATE INDEX ix_deletion_operations_project ON deletion_operations(project_id, created_at DESC);

CREATE TRIGGER deletion_operations_update_guard
BEFORE UPDATE ON deletion_operations
WHEN NEW.id IS NOT OLD.id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.target_type IS NOT OLD.target_type
  OR NEW.target_id IS NOT OLD.target_id
  OR NEW.dataset_id IS NOT OLD.dataset_id
  OR NEW.target_job_id IS NOT OLD.target_job_id
  OR NEW.impact_digest IS NOT OLD.impact_digest
  OR (OLD.state != 'protecting' AND NEW.impact_json IS NOT OLD.impact_json)
  OR NEW.expires_at IS NOT OLD.expires_at
  OR NEW.created_at IS NOT OLD.created_at
  OR NOT (
      (OLD.state = 'previewed' AND NEW.state IN ('previewed', 'protecting', 'expired'))
      OR (OLD.state = 'protecting' AND NEW.state IN ('protecting', 'cleanup_pending', 'cleanup_failed', 'completed'))
      OR (OLD.state = 'cleanup_pending' AND NEW.state IN ('cleanup_pending', 'cleanup_failed', 'completed'))
      OR (OLD.state = 'cleanup_failed' AND NEW.state IN ('cleanup_pending', 'cleanup_failed', 'completed'))
      OR (OLD.state = 'completed' AND NEW.state = 'completed')
      OR (OLD.state = 'expired' AND NEW.state = 'expired')
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion operation transition is invalid');
END;

CREATE TRIGGER deletion_operations_no_delete
BEFORE DELETE ON deletion_operations
BEGIN
    SELECT RAISE(ABORT, 'deletion operations are retained for recovery and audit');
END;

CREATE TABLE deletion_scope_barriers (
    operation_id TEXT PRIMARY KEY REFERENCES deletion_operations(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type = 'dataset_version'),
    target_id TEXT NOT NULL CHECK (length(target_id) = 26),
    dataset_id TEXT NOT NULL CHECK (length(dataset_id) = 26),
    target_job_id TEXT NOT NULL CHECK (length(target_job_id) = 26),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    UNIQUE(project_id, target_type, target_id, operation_id)
) STRICT;

CREATE UNIQUE INDEX ux_deletion_active_scope
    ON deletion_scope_barriers(project_id, target_type, target_id) WHERE active = 1;

CREATE TRIGGER deletion_scope_barrier_insert_guard
BEFORE INSERT ON deletion_scope_barriers
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_operations AS o
    WHERE o.id = NEW.operation_id AND o.project_id = NEW.project_id
      AND o.target_type = NEW.target_type AND o.target_id = NEW.target_id
      AND o.dataset_id = NEW.dataset_id AND o.target_job_id = NEW.target_job_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'deletion barrier requires its protecting operation');
END;

CREATE TRIGGER deletion_scope_barrier_identity_immutable
BEFORE UPDATE ON deletion_scope_barriers
WHEN NEW.operation_id IS NOT OLD.operation_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.target_type IS NOT OLD.target_type
  OR NEW.target_id IS NOT OLD.target_id
  OR NEW.dataset_id IS NOT OLD.dataset_id
  OR NEW.target_job_id IS NOT OLD.target_job_id
  OR NEW.created_at IS NOT OLD.created_at
  OR NOT (OLD.active = 1 AND NEW.active IN (0, 1))
BEGIN
    SELECT RAISE(ABORT, 'deletion barrier identity is immutable');
END;

CREATE TRIGGER deletion_scope_barrier_no_delete
BEFORE DELETE ON deletion_scope_barriers
BEGIN
    SELECT RAISE(ABORT, 'deletion barriers are retained for recovery and audit');
END;

CREATE TABLE deletion_authorized_entities (
    operation_id TEXT NOT NULL REFERENCES deletion_operations(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN (
        'dataset_version', 'dataset_profile', 'dataset_intelligence_context',
        'artifact', 'job', 'job_event'
    )),
    entity_id TEXT NOT NULL CHECK (length(entity_id) BETWEEN 1 AND 128),
    PRIMARY KEY(operation_id, entity_type, entity_id)
) STRICT;

CREATE TRIGGER deletion_authorized_entities_insert_guard
BEFORE INSERT ON deletion_authorized_entities
WHEN xadb_deletion_operation_id() IS NOT NEW.operation_id
  OR NOT EXISTS (
      SELECT 1 FROM deletion_operations AS o
      WHERE o.id = NEW.operation_id AND o.project_id = NEW.project_id
        AND o.state = 'protecting'
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization is not active');
END;

CREATE TRIGGER deletion_authorized_entities_no_update
BEFORE UPDATE ON deletion_authorized_entities
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization is immutable');
END;

CREATE TRIGGER deletion_authorized_entities_delete_guard
BEFORE DELETE ON deletion_authorized_entities
WHEN xadb_deletion_operation_id() IS NOT OLD.operation_id
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization requires its operation');
END;

CREATE TABLE deletion_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT NOT NULL REFERENCES deletion_operations(id) ON DELETE RESTRICT,
    event_no INTEGER NOT NULL CHECK (event_no >= 1),
    event_type TEXT NOT NULL CHECK (event_type IN (
        'deletion.previewed', 'deletion.protecting', 'deletion.records_removed',
        'deletion.cleanup_progress', 'deletion.cleanup_failed', 'deletion.completed',
        'deletion.expired'
    )),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_at TEXT NOT NULL,
    UNIQUE(operation_id, event_no)
) STRICT;

CREATE INDEX ix_deletion_events_replay ON deletion_events(operation_id, event_no);

CREATE TRIGGER deletion_events_no_update
BEFORE UPDATE ON deletion_events
BEGIN
    SELECT RAISE(ABORT, 'deletion events are append-only');
END;

CREATE TRIGGER deletion_events_no_delete
BEFORE DELETE ON deletion_events
BEGIN
    SELECT RAISE(ABORT, 'deletion events are append-only');
END;

CREATE TABLE deletion_file_tasks (
    id TEXT PRIMARY KEY CHECK (length(id) = 26),
    operation_id TEXT NOT NULL REFERENCES deletion_operations(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL,
    task_kind TEXT NOT NULL CHECK (task_kind IN ('owned_artifact', 'orphan_artifact')),
    artifact_id TEXT,
    job_id TEXT,
    stored_rel_path TEXT NOT NULL CHECK (
        length(stored_rel_path) > 0 AND substr(stored_rel_path, 1, 1) != '/'
        AND instr(stored_rel_path, '..') = 0 AND instr(stored_rel_path, ':') = 0
    ),
    canonical_path_key TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'unlinking', 'done', 'shared', 'failed')),
    failure_code TEXT CHECK (failure_code IS NULL OR failure_code GLOB '[A-Z_]*'),
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(operation_id, canonical_path_key)
) STRICT;

CREATE INDEX ix_deletion_file_tasks_state ON deletion_file_tasks(state, updated_at);
CREATE INDEX ix_deletion_file_tasks_operation ON deletion_file_tasks(operation_id, state);
CREATE UNIQUE INDEX ux_deletion_active_file_path
    ON deletion_file_tasks(canonical_path_key)
    WHERE state IN ('pending', 'unlinking', 'failed');

CREATE TRIGGER deletion_file_task_update_guard
BEFORE UPDATE ON deletion_file_tasks
WHEN NEW.id IS NOT OLD.id
  OR NEW.operation_id IS NOT OLD.operation_id
  OR NEW.project_id IS NOT OLD.project_id
  OR NEW.task_kind IS NOT OLD.task_kind
  OR NEW.artifact_id IS NOT OLD.artifact_id
  OR NEW.job_id IS NOT OLD.job_id
  OR NEW.stored_rel_path IS NOT OLD.stored_rel_path
  OR NEW.canonical_path_key IS NOT OLD.canonical_path_key
  OR NEW.created_at IS NOT OLD.created_at
  OR NOT (
      (OLD.state = 'pending' AND NEW.state IN ('pending', 'unlinking', 'shared', 'failed'))
      OR (OLD.state = 'unlinking' AND NEW.state IN ('unlinking', 'done', 'shared', 'failed'))
      OR (OLD.state = 'failed' AND NEW.state IN ('pending', 'failed', 'unlinking', 'shared'))
      OR (OLD.state = 'shared' AND NEW.state = 'shared')
      OR (OLD.state = 'done' AND NEW.state = 'done')
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion file task transition is invalid');
END;

CREATE TRIGGER deletion_file_task_no_delete
BEFORE DELETE ON deletion_file_tasks
BEGIN
    SELECT RAISE(ABORT, 'deletion file tasks are retained for recovery and audit');
END;

CREATE TRIGGER deletion_file_task_path_not_referenced
BEFORE UPDATE OF state ON deletion_file_tasks
WHEN NEW.state = 'unlinking'
  AND (
      EXISTS (SELECT 1 FROM source_files WHERE stored_rel_path = OLD.stored_rel_path)
      OR EXISTS (SELECT 1 FROM artifacts WHERE stored_rel_path = OLD.stored_rel_path)
      OR EXISTS (SELECT 1 FROM upload_chunks WHERE stored_rel_path = OLD.stored_rel_path)
  )
BEGIN
    SELECT RAISE(ABORT, 'referenced paths cannot be unlinked');
END;

CREATE TRIGGER source_files_path_not_being_unlinked
BEFORE INSERT ON source_files
WHEN NEW.stored_rel_path IS NOT NULL AND EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

CREATE TRIGGER artifacts_path_not_being_unlinked
BEFORE INSERT ON artifacts
WHEN EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

CREATE TRIGGER upload_chunks_path_not_being_unlinked
BEFORE INSERT ON upload_chunks
WHEN NEW.stored_rel_path IS NOT NULL AND EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

CREATE TRIGGER jobs_insert_blocked_by_deletion
BEFORE INSERT ON jobs
WHEN EXISTS (
    SELECT 1
    FROM deletion_scope_barriers AS b
    JOIN dataset_versions AS v
      ON v.project_id = b.project_id AND v.id = b.target_id
    WHERE b.active = 1 AND b.project_id = NEW.project_id
      AND b.dataset_id = json_extract(NEW.payload_json, '$.dataset_id')
      AND v.source_id = NEW.source_id
)
BEGIN
    SELECT RAISE(ABORT, 'Job creation is blocked by Dataset Version deletion');
END;

CREATE TRIGGER jobs_claim_blocked_by_deletion
BEFORE UPDATE OF state ON jobs
WHEN NEW.state = 'running' AND OLD.state != 'running'
  AND EXISTS (
      SELECT 1
      FROM deletion_scope_barriers AS b
      JOIN dataset_versions AS v
        ON v.project_id = b.project_id AND v.id = b.target_id
      WHERE b.active = 1 AND b.project_id = NEW.project_id
        AND (b.target_job_id = NEW.id
             OR (b.dataset_id = json_extract(NEW.payload_json, '$.dataset_id')
                 AND v.source_id = NEW.source_id))
  )
BEGIN
    SELECT RAISE(ABORT, 'Job claim is blocked by Dataset Version deletion');
END;

CREATE TRIGGER jobs_attempt_blocked_by_deletion
BEFORE UPDATE ON jobs
WHEN EXISTS (
    SELECT 1 FROM deletion_scope_barriers AS b
    WHERE b.active = 1 AND b.target_job_id = OLD.id
)
  AND (NEW.fencing_token != OLD.fencing_token
       OR (NEW.state = 'running' AND OLD.state != 'running'))
  AND NOT EXISTS (
      SELECT 1 FROM deletion_scope_barriers AS b
      JOIN deletion_operations AS o ON o.id = b.operation_id
      WHERE b.active = 1 AND b.target_job_id = OLD.id
        AND o.state = 'protecting'
        AND xadb_deletion_operation_id() = o.id
  )
BEGIN
    SELECT RAISE(ABORT, 'Job attempt is blocked by Dataset Version deletion');
END;

CREATE TRIGGER artifacts_insert_blocked_by_deletion
BEFORE INSERT ON artifacts
WHEN EXISTS (
    SELECT 1
    FROM deletion_scope_barriers AS b
    JOIN dataset_versions AS v
      ON v.project_id = b.project_id AND v.id = b.target_id
    JOIN jobs AS j ON j.project_id = NEW.project_id AND j.id = NEW.job_id
    WHERE b.active = 1 AND b.project_id = NEW.project_id
      AND (b.target_job_id = NEW.job_id
           OR (b.dataset_id = json_extract(j.payload_json, '$.dataset_id')
               AND v.source_id = NEW.source_id))
)
BEGIN
    SELECT RAISE(ABORT, 'Artifact registration is blocked by Dataset Version deletion');
END;

CREATE TRIGGER artifacts_publish_blocked_by_deletion
BEFORE UPDATE OF state ON artifacts
WHEN NEW.state = 'published' AND EXISTS (
    SELECT 1
    FROM deletion_scope_barriers AS b
    JOIN dataset_versions AS v
      ON v.project_id = b.project_id AND v.id = b.target_id
    WHERE b.active = 1 AND b.project_id = NEW.project_id
      AND (b.target_job_id = NEW.job_id
           OR (b.dataset_id = (
                    SELECT json_extract(j.payload_json, '$.dataset_id')
                    FROM jobs AS j
                    WHERE j.project_id = NEW.project_id AND j.id = NEW.job_id
               )
               AND v.source_id = NEW.source_id))
)
BEGIN
    SELECT RAISE(ABORT, 'Artifact publication is blocked by Dataset Version deletion');
END;

CREATE TRIGGER dataset_version_insert_blocked_by_deletion
BEFORE INSERT ON dataset_versions
WHEN EXISTS (
    SELECT 1
    FROM deletion_scope_barriers AS b
    JOIN dataset_versions AS v
      ON v.project_id = b.project_id AND v.id = b.target_id
    WHERE b.active = 1 AND b.project_id = NEW.project_id
      AND (b.target_job_id = NEW.job_id
           OR (b.dataset_id = NEW.dataset_id AND v.source_id = NEW.source_id))
)
BEGIN
    SELECT RAISE(ABORT, 'Version publication is blocked by Dataset Version deletion');
END;

DROP TRIGGER dataset_versions_no_delete;
CREATE TRIGGER dataset_versions_no_delete
BEFORE DELETE ON dataset_versions
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_version' AND a.entity_id = OLD.id
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version deletion requires scoped authorization');
END;

DROP TRIGGER dataset_profiles_no_delete;
CREATE TRIGGER dataset_profiles_no_delete
BEFORE DELETE ON dataset_profiles
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_profile' AND a.entity_id = OLD.id
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Profile deletion requires scoped authorization');
END;

DROP TRIGGER dataset_contexts_no_delete;
CREATE TRIGGER dataset_contexts_no_delete
BEFORE DELETE ON dataset_intelligence_contexts
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_intelligence_context' AND a.entity_id = OLD.id
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Context deletion requires scoped authorization');
END;

DROP TRIGGER published_artifacts_no_delete;
CREATE TRIGGER published_artifacts_no_delete
BEFORE DELETE ON artifacts
WHEN OLD.state = 'published' AND NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'artifact' AND a.entity_id = OLD.id
)
BEGIN
    SELECT RAISE(ABORT, 'Published Artifact deletion requires scoped authorization');
END;

CREATE TRIGGER jobs_no_delete_without_deletion_authorization
BEFORE DELETE ON jobs
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'job' AND a.entity_id = OLD.id
)
BEGIN
    SELECT RAISE(ABORT, 'Job deletion requires scoped authorization');
END;

DROP TRIGGER job_events_no_delete;
CREATE TRIGGER job_events_no_delete
BEFORE DELETE ON job_events
WHEN NOT EXISTS (
    SELECT 1 FROM deletion_authorized_entities AS a
    JOIN jobs AS j ON j.project_id = a.project_id AND j.id = a.entity_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = (SELECT project_id FROM jobs WHERE id = OLD.job_id)
      AND a.entity_type = 'job' AND j.id = OLD.job_id
      AND EXISTS (
          SELECT 1 FROM deletion_authorized_entities AS e
          WHERE e.operation_id = a.operation_id AND e.entity_type = 'job_event'
            AND e.entity_id = CAST(OLD.event_id AS TEXT)
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Job Event deletion requires scoped authorization');
END;
