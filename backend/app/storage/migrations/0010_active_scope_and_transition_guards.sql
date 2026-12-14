-- Require the original, operation-bound scope barrier to remain active at the
-- exact point each protected Dataset Version lineage row is deleted.

CREATE TRIGGER dataset_versions_delete_requires_active_scope
BEFORE DELETE ON dataset_versions
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = OLD.project_id
      AND o.target_type = 'dataset_version'
      AND o.target_id = OLD.id
      AND o.dataset_id = OLD.dataset_id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version deletion requires scoped authorization');
END;

CREATE TRIGGER dataset_profiles_delete_requires_active_scope
BEFORE DELETE ON dataset_profiles
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    JOIN dataset_versions AS v
      ON v.project_id = o.project_id
     AND v.dataset_id = o.dataset_id
     AND v.id = o.target_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = OLD.project_id
      AND o.target_type = 'dataset_version'
      AND v.id = OLD.dataset_version_id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Profile deletion requires scoped authorization');
END;

CREATE TRIGGER dataset_contexts_delete_requires_active_scope
BEFORE DELETE ON dataset_intelligence_contexts
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    JOIN dataset_versions AS v
      ON v.project_id = o.project_id
     AND v.dataset_id = o.dataset_id
     AND v.id = o.target_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = OLD.project_id
      AND o.target_type = 'dataset_version'
      AND v.id = OLD.dataset_version_id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Context deletion requires scoped authorization');
END;

CREATE TRIGGER published_artifacts_delete_requires_active_scope
BEFORE DELETE ON artifacts
WHEN OLD.state = 'published' AND NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = OLD.project_id
      AND o.target_type = 'dataset_version'
      AND o.target_job_id = OLD.job_id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Published Artifact deletion requires scoped authorization');
END;

CREATE TRIGGER jobs_delete_requires_active_scope
BEFORE DELETE ON jobs
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = OLD.project_id
      AND o.target_type = 'dataset_version'
      AND o.target_job_id = OLD.id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Job deletion requires scoped authorization');
END;

CREATE TRIGGER job_events_delete_requires_active_scope
BEFORE DELETE ON job_events
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_operations AS o
    JOIN deletion_scope_barriers AS b
      ON b.operation_id = o.id
     AND b.project_id = o.project_id
     AND b.target_type = o.target_type
     AND b.target_id = o.target_id
     AND b.dataset_id = o.dataset_id
     AND b.target_job_id = o.target_job_id
    WHERE o.id = xadb_deletion_operation_id()
      AND o.project_id = (SELECT project_id FROM jobs WHERE id = OLD.job_id)
      AND o.target_type = 'dataset_version'
      AND o.target_job_id = OLD.job_id
      AND o.state = 'protecting'
      AND b.active = 1
)
BEGIN
    SELECT RAISE(ABORT, 'Job Event deletion requires scoped authorization');
END;

-- Authorization is transient and the Dataset Version remains protected until
-- both its dependent records have been removed and the active barrier is retired.
CREATE TRIGGER deletion_operations_exit_requires_consumed_authorizations
BEFORE UPDATE OF state ON deletion_operations
WHEN OLD.state = 'protecting'
  AND NEW.state != 'protecting'
  AND EXISTS (
      SELECT 1 FROM deletion_authorized_entities
      WHERE operation_id = OLD.id
  )
BEGIN
    SELECT RAISE(ABORT, 'deletion operation authorizations must be consumed before leaving protecting');
END;

CREATE TRIGGER deletion_operations_exit_requires_deleted_version
BEFORE UPDATE OF state ON deletion_operations
WHEN OLD.state = 'protecting'
  AND NEW.state != 'protecting'
  AND OLD.target_type = 'dataset_version'
  AND NOT EXISTS (
      SELECT 1 FROM deletion_authorized_entities
      WHERE operation_id = OLD.id
  )
  AND EXISTS (
      SELECT 1 FROM dataset_versions
      WHERE project_id = OLD.project_id
        AND dataset_id = OLD.dataset_id
        AND id = OLD.target_id
  )
BEGIN
    SELECT RAISE(ABORT, 'target Dataset Version must be deleted before leaving protecting');
END;
