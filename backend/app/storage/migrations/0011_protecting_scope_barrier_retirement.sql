-- A version deletion operation must retire its active scope barrier before
-- leaving the protecting state. This prevents a completed record removal
-- from leaving a stale barrier that blocks later writes to the Dataset.
CREATE TRIGGER deletion_operations_exit_requires_retired_scope
BEFORE UPDATE OF state ON deletion_operations
WHEN OLD.state = 'protecting'
  AND NEW.state != 'protecting'
  AND NOT EXISTS (
      SELECT 1 FROM deletion_authorized_entities
      WHERE operation_id = OLD.id
  )
  AND (
      OLD.target_type != 'dataset_version'
      OR NOT EXISTS (
          SELECT 1 FROM dataset_versions
          WHERE project_id = OLD.project_id
            AND dataset_id = OLD.dataset_id
            AND id = OLD.target_id
      )
  )
  AND EXISTS (
      SELECT 1 FROM deletion_scope_barriers
      WHERE operation_id = OLD.id AND active = 1
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion scope barrier must be retired before leaving protecting');
END;
