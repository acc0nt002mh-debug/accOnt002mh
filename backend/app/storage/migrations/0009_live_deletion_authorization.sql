-- Keep the immutable closure and transient authorization bound to the live
-- protecting operation at the exact point each protected row is deleted.

DROP TRIGGER dataset_versions_no_delete;
CREATE TRIGGER dataset_versions_no_delete
BEFORE DELETE ON dataset_versions
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_version' AND a.entity_id = OLD.id
      AND c.target_type = 'dataset_version' AND c.target_id = OLD.id
      AND c.dataset_id = OLD.dataset_id
      AND o.project_id = OLD.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Version deletion requires scoped authorization');
END;

DROP TRIGGER dataset_profiles_no_delete;
CREATE TRIGGER dataset_profiles_no_delete
BEFORE DELETE ON dataset_profiles
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_profile' AND a.entity_id = OLD.id
      AND c.target_type = 'dataset_version'
      AND o.project_id = OLD.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Profile deletion requires scoped authorization');
END;

DROP TRIGGER dataset_contexts_no_delete;
CREATE TRIGGER dataset_contexts_no_delete
BEFORE DELETE ON dataset_intelligence_contexts
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'dataset_intelligence_context' AND a.entity_id = OLD.id
      AND c.target_type = 'dataset_version'
      AND o.project_id = OLD.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Dataset Context deletion requires scoped authorization');
END;

DROP TRIGGER published_artifacts_no_delete;
CREATE TRIGGER published_artifacts_no_delete
BEFORE DELETE ON artifacts
WHEN OLD.state = 'published' AND NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'artifact' AND a.entity_id = OLD.id
      AND c.target_type = 'dataset_version'
      AND o.project_id = OLD.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Published Artifact deletion requires scoped authorization');
END;

DROP TRIGGER jobs_no_delete_without_deletion_authorization;
CREATE TRIGGER jobs_no_delete_without_deletion_authorization
BEFORE DELETE ON jobs
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = OLD.project_id
      AND a.entity_type = 'job' AND a.entity_id = OLD.id
      AND c.target_type = 'dataset_version'
      AND o.project_id = OLD.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Job deletion requires scoped authorization');
END;

DROP TRIGGER job_events_no_delete;
CREATE TRIGGER job_events_no_delete
BEFORE DELETE ON job_events
WHEN NOT EXISTS (
    SELECT 1
    FROM deletion_authorized_entities AS a
    JOIN deletion_authorization_closure AS c
      ON c.operation_id = a.operation_id AND c.project_id = a.project_id
     AND c.entity_type = a.entity_type AND c.entity_id = a.entity_id
    JOIN deletion_operations AS o ON o.id = c.operation_id
    WHERE a.operation_id = xadb_deletion_operation_id()
      AND a.project_id = (SELECT project_id FROM jobs WHERE id = OLD.job_id)
      AND a.entity_type = 'job_event' AND a.entity_id = CAST(OLD.event_id AS TEXT)
      AND c.target_type = 'dataset_version'
      AND o.project_id = a.project_id AND o.target_type = c.target_type
      AND o.target_id = c.target_id AND o.dataset_id = c.dataset_id
      AND o.state = 'protecting'
)
BEGIN
    SELECT RAISE(ABORT, 'Job Event deletion requires scoped authorization');
END;
