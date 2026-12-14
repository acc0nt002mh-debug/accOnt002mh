CREATE TABLE deletion_authorization_closure (
    operation_id TEXT NOT NULL REFERENCES deletion_operations(id) ON DELETE RESTRICT,
    project_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type = 'dataset_version'),
    target_id TEXT NOT NULL CHECK (length(target_id) = 26),
    dataset_id TEXT NOT NULL CHECK (length(dataset_id) = 26),
    entity_type TEXT NOT NULL CHECK (entity_type IN (
        'dataset_version', 'dataset_profile', 'dataset_intelligence_context',
        'artifact', 'job', 'job_event'
    )),
    entity_id TEXT NOT NULL CHECK (length(entity_id) BETWEEN 1 AND 128),
    PRIMARY KEY(operation_id, entity_type, entity_id)
) STRICT;

CREATE INDEX ix_deletion_authorization_closure_target
    ON deletion_authorization_closure(project_id, target_type, target_id, entity_type, entity_id);

CREATE TRIGGER deletion_authorization_closure_insert_guard
BEFORE INSERT ON deletion_authorization_closure
WHEN xadb_deletion_operation_id() IS NOT NEW.operation_id
  OR NOT EXISTS (
      SELECT 1 FROM deletion_operations AS o
      WHERE o.id = NEW.operation_id AND o.project_id = NEW.project_id
        AND o.target_type = NEW.target_type AND o.target_id = NEW.target_id
        AND o.dataset_id = NEW.dataset_id AND o.state = 'protecting'
  )
  OR NOT (
      (NEW.entity_type = 'dataset_version' AND NEW.entity_id = NEW.target_id
       AND EXISTS (
           SELECT 1 FROM dataset_versions AS v
           WHERE v.project_id = NEW.project_id AND v.dataset_id = NEW.dataset_id
             AND v.id = NEW.target_id
       ))
      OR (NEW.entity_type = 'dataset_profile' AND EXISTS (
          SELECT 1 FROM dataset_profiles AS p
          WHERE p.project_id = NEW.project_id AND p.dataset_version_id = NEW.target_id
            AND p.id = NEW.entity_id
      ))
      OR (NEW.entity_type = 'dataset_intelligence_context' AND EXISTS (
          SELECT 1 FROM dataset_intelligence_contexts AS c
          WHERE c.project_id = NEW.project_id AND c.dataset_version_id = NEW.target_id
            AND c.id = NEW.entity_id
      ))
      OR (NEW.entity_type = 'artifact' AND EXISTS (
          SELECT 1 FROM artifacts AS a
          JOIN dataset_versions AS v ON v.project_id = NEW.project_id
            AND v.dataset_id = NEW.dataset_id AND v.id = NEW.target_id
          WHERE a.project_id = NEW.project_id AND a.id = NEW.entity_id
            AND (v.raw_text_artifact_id = a.id OR v.parquet_artifact_id = a.id)
            AND NOT EXISTS (
                SELECT 1 FROM dataset_versions AS other
                WHERE other.project_id = a.project_id AND other.id != v.id
                  AND (other.raw_text_artifact_id = a.id OR other.parquet_artifact_id = a.id)
            )
      ))
      OR (NEW.entity_type = 'job' AND EXISTS (
          SELECT 1 FROM jobs AS j
          JOIN dataset_versions AS v ON v.project_id = NEW.project_id
            AND v.dataset_id = NEW.dataset_id AND v.id = NEW.target_id AND v.job_id = j.id
          WHERE j.project_id = NEW.project_id AND j.id = NEW.entity_id
            AND NOT EXISTS (
                SELECT 1 FROM dataset_versions AS other
                WHERE other.project_id = j.project_id AND other.id != v.id
                  AND other.job_id = j.id
            )
            AND NOT EXISTS (
                SELECT 1 FROM upload_sessions AS u
                WHERE u.project_id = j.project_id AND u.job_id = j.id
            )
            AND NOT EXISTS (
                SELECT 1 FROM artifacts AS a
                WHERE a.project_id = j.project_id AND a.job_id = j.id
                  AND NOT EXISTS (
                      SELECT 1 FROM deletion_authorization_closure AS ac
                      WHERE ac.operation_id = NEW.operation_id
                        AND ac.entity_type = 'artifact' AND ac.entity_id = a.id
                  )
            )
      ))
      OR (NEW.entity_type = 'job_event' AND NEW.entity_id NOT GLOB '*[^0-9]*'
          AND EXISTS (
              SELECT 1 FROM job_events AS e
              JOIN jobs AS j ON j.id = e.job_id
              JOIN dataset_versions AS v ON v.project_id = NEW.project_id
                AND v.dataset_id = NEW.dataset_id AND v.id = NEW.target_id
                AND v.job_id = j.id
              WHERE j.project_id = NEW.project_id
                AND CAST(e.event_id AS TEXT) = NEW.entity_id
                AND EXISTS (
                    SELECT 1 FROM deletion_authorization_closure AS ac
                    WHERE ac.operation_id = NEW.operation_id
                      AND ac.entity_type = 'job' AND ac.entity_id = j.id
                )
          ))
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion entity is outside the immutable target closure');
END;

CREATE TRIGGER deletion_authorization_closure_no_update
BEFORE UPDATE ON deletion_authorization_closure
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization closure is immutable');
END;

CREATE TRIGGER deletion_authorization_closure_no_delete
BEFORE DELETE ON deletion_authorization_closure
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization closure is retained for audit');
END;

DROP TRIGGER deletion_authorized_entities_insert_guard;
CREATE TRIGGER deletion_authorized_entities_insert_guard
BEFORE INSERT ON deletion_authorized_entities
WHEN xadb_deletion_operation_id() IS NOT NEW.operation_id
  OR NOT EXISTS (
      SELECT 1 FROM deletion_authorization_closure AS c
      JOIN deletion_operations AS o ON o.id = c.operation_id
      WHERE c.operation_id = NEW.operation_id AND c.project_id = NEW.project_id
        AND c.entity_type = NEW.entity_type AND c.entity_id = NEW.entity_id
        AND o.project_id = c.project_id AND o.target_type = c.target_type
        AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
        AND o.state = 'protecting'
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion authorization is outside the immutable target closure');
END;

CREATE TRIGGER dataset_version_sequences_update_guard
BEFORE UPDATE ON dataset_version_sequences
WHEN NEW.project_id IS NOT OLD.project_id
  OR NEW.dataset_id IS NOT OLD.dataset_id
  OR NEW.last_version_number < OLD.last_version_number
  OR (NEW.last_version_number > OLD.last_version_number AND (
      NEW.last_version_number != OLD.last_version_number + 1
      OR NOT EXISTS (
          SELECT 1 FROM dataset_versions AS v
          WHERE v.project_id = OLD.project_id AND v.dataset_id = OLD.dataset_id
            AND v.version_number = NEW.last_version_number
      )
  ))
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version high-water sequence cannot decrease or skip');
END;

CREATE TRIGGER dataset_version_sequences_no_delete
BEFORE DELETE ON dataset_version_sequences
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version high-water sequences are permanent');
END;

CREATE TRIGGER source_files_path_update_not_being_unlinked
BEFORE UPDATE OF stored_rel_path ON source_files
WHEN NEW.stored_rel_path IS NOT NULL
  AND NEW.stored_rel_path IS NOT OLD.stored_rel_path
  AND EXISTS (
      SELECT 1 FROM deletion_file_tasks AS t
      WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
        AND t.state IN ('unlinking', 'done')
  )
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

CREATE TRIGGER artifacts_path_update_not_being_unlinked
BEFORE UPDATE OF stored_rel_path ON artifacts
WHEN NEW.stored_rel_path IS NOT OLD.stored_rel_path
  AND EXISTS (
      SELECT 1 FROM deletion_file_tasks AS t
      WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
        AND t.state IN ('unlinking', 'done')
  )
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

CREATE TRIGGER upload_chunks_path_update_not_being_unlinked
BEFORE UPDATE OF stored_rel_path ON upload_chunks
WHEN NEW.stored_rel_path IS NOT NULL
  AND NEW.stored_rel_path IS NOT OLD.stored_rel_path
  AND EXISTS (
      SELECT 1 FROM deletion_file_tasks AS t
      WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
        AND t.state IN ('unlinking', 'done')
  )
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

DROP TRIGGER deletion_file_task_path_not_referenced;
CREATE TRIGGER deletion_file_task_path_not_referenced
BEFORE UPDATE OF state ON deletion_file_tasks
WHEN NEW.state = 'unlinking'
  AND (
      EXISTS (SELECT 1 FROM source_files
              WHERE stored_rel_path = OLD.stored_rel_path COLLATE NOCASE)
      OR EXISTS (SELECT 1 FROM artifacts
                 WHERE stored_rel_path = OLD.stored_rel_path COLLATE NOCASE)
      OR EXISTS (SELECT 1 FROM upload_chunks
                 WHERE stored_rel_path = OLD.stored_rel_path COLLATE NOCASE)
  )
BEGIN
    SELECT RAISE(ABORT, 'referenced paths cannot be unlinked');
END;

DROP TRIGGER source_files_path_not_being_unlinked;
CREATE TRIGGER source_files_path_not_being_unlinked
BEFORE INSERT ON source_files
WHEN NEW.stored_rel_path IS NOT NULL AND EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
      AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

DROP TRIGGER artifacts_path_not_being_unlinked;
CREATE TRIGGER artifacts_path_not_being_unlinked
BEFORE INSERT ON artifacts
WHEN EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
      AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;

DROP TRIGGER upload_chunks_path_not_being_unlinked;
CREATE TRIGGER upload_chunks_path_not_being_unlinked
BEFORE INSERT ON upload_chunks
WHEN NEW.stored_rel_path IS NOT NULL AND EXISTS (
    SELECT 1 FROM deletion_file_tasks AS t
    WHERE t.stored_rel_path = NEW.stored_rel_path COLLATE NOCASE
      AND t.state IN ('unlinking', 'done')
)
BEGIN
    SELECT RAISE(ABORT, 'artifact path cleanup is in progress');
END;
