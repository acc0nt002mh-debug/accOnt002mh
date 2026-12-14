-- Refuse to infer ownership for interrupted artifacts from pre-fencing versions.
-- Published history is retained; only rows that cannot be safely attributed block upgrade.
CREATE TABLE _p0b_lineage_preflight (
    check_name TEXT PRIMARY KEY
) STRICT;

CREATE TRIGGER _p0b_lineage_preflight_guard
BEFORE INSERT ON _p0b_lineage_preflight
WHEN (NEW.check_name = 'pending artifacts without attempt ownership'
      AND EXISTS (SELECT 1 FROM artifacts WHERE state = 'publishing'))
  OR (NEW.check_name = 'artifact Source/Job mismatch'
      AND EXISTS (
          SELECT 1 FROM artifacts AS a
          WHERE NOT EXISTS (
                    SELECT 1 FROM jobs AS j
                    WHERE j.project_id = a.project_id AND j.id = a.job_id
                      AND j.source_id = a.source_id AND j.kind = 'source_conversion'
                )
             OR NOT EXISTS (
                    SELECT 1 FROM source_files AS s
                    WHERE s.project_id = a.project_id AND s.id = a.source_id
                )
      ))
  OR (NEW.check_name = 'successful conversion Job missing a complete Version'
      AND EXISTS (
          SELECT 1 FROM jobs AS j
          WHERE j.kind = 'source_conversion' AND j.state = 'succeeded'
            AND NOT EXISTS (
                SELECT 1 FROM dataset_versions AS v
                JOIN artifacts AS p ON p.project_id = v.project_id
                  AND p.id = v.parquet_artifact_id AND p.state = 'published'
                JOIN dataset_profiles AS dp ON dp.project_id = v.project_id
                  AND dp.dataset_version_id = v.id
                JOIN dataset_intelligence_contexts AS dc ON dc.project_id = v.project_id
                  AND dc.dataset_version_id = v.id
                WHERE v.project_id = j.project_id AND v.job_id = j.id
                  AND v.source_id = j.source_id
            )
      ))
  OR (NEW.check_name = 'inconsistent published Dataset Version lineage'
      AND EXISTS (
          SELECT 1
          FROM dataset_versions AS v
          JOIN source_files AS s ON s.project_id = v.project_id AND s.id = v.source_id
          WHERE NOT EXISTS (
                    SELECT 1 FROM datasets AS d
                    WHERE d.project_id = v.project_id AND d.id = v.dataset_id
                )
             OR NOT EXISTS (
                    SELECT 1 FROM jobs AS j
                    WHERE j.project_id = v.project_id AND j.id = v.job_id
                      AND j.kind = 'source_conversion' AND j.source_id = v.source_id
                )
             OR NOT EXISTS (
                    SELECT 1 FROM artifacts AS p
                    WHERE p.project_id = v.project_id AND p.id = v.parquet_artifact_id
                      AND p.source_id = v.source_id AND p.job_id = v.job_id
                      AND p.kind = 'typed_parquet' AND p.state = 'published'
                )
             OR (s.detected_format IN ('csv', 'tsv', 'ndjson') AND NOT EXISTS (
                    SELECT 1 FROM artifacts AS r
                    WHERE r.project_id = v.project_id AND r.id = v.raw_text_artifact_id
                      AND r.source_id = v.source_id AND r.job_id = v.job_id
                      AND r.kind = 'raw_text_parquet' AND r.state = 'published'
                ))
             OR (s.detected_format = 'parquet' AND v.raw_text_artifact_id IS NOT NULL)
             OR s.detected_format NOT IN ('csv', 'tsv', 'ndjson', 'parquet')
             OR NOT EXISTS (
                    SELECT 1 FROM dataset_profiles AS p
                    WHERE p.project_id = v.project_id AND p.dataset_version_id = v.id
                )
             OR NOT EXISTS (
                    SELECT 1 FROM dataset_intelligence_contexts AS c
                    WHERE c.project_id = v.project_id AND c.dataset_version_id = v.id
                )
      ))
BEGIN
    SELECT RAISE(ABORT, 'P0-B migration refused: historical lineage requires manual reconciliation');
END;

INSERT INTO _p0b_lineage_preflight(check_name)
VALUES ('pending artifacts without attempt ownership');
INSERT INTO _p0b_lineage_preflight(check_name)
VALUES ('artifact Source/Job mismatch');
INSERT INTO _p0b_lineage_preflight(check_name)
VALUES ('successful conversion Job missing a complete Version');
INSERT INTO _p0b_lineage_preflight(check_name)
VALUES ('inconsistent published Dataset Version lineage');

DROP TRIGGER _p0b_lineage_preflight_guard;
DROP TABLE _p0b_lineage_preflight;

ALTER TABLE artifacts ADD COLUMN attempt_fencing_token INTEGER
    CHECK (attempt_fencing_token IS NULL OR attempt_fencing_token >= 1);
ALTER TABLE artifacts ADD COLUMN cleanup_in_progress INTEGER NOT NULL DEFAULT 0
    CHECK (cleanup_in_progress IN (0, 1));

CREATE INDEX ix_artifacts_attempt_state
    ON artifacts(project_id, job_id, attempt_fencing_token, state, cleanup_in_progress);

CREATE TRIGGER artifacts_insert_requires_active_attempt
BEFORE INSERT ON artifacts
WHEN NEW.state != 'publishing'
  OR NEW.attempt_fencing_token IS NULL
  OR NEW.cleanup_in_progress != 0
  OR NOT EXISTS (
      SELECT 1 FROM jobs AS j
      WHERE j.project_id = NEW.project_id AND j.id = NEW.job_id
        AND j.source_id = NEW.source_id AND j.kind = 'source_conversion'
        AND j.state = 'running' AND j.fencing_token = NEW.attempt_fencing_token
  )
BEGIN
    SELECT RAISE(ABORT, 'pending artifacts require the current conversion attempt');
END;

CREATE TRIGGER artifacts_pending_ownership_immutable
BEFORE UPDATE ON artifacts
WHEN OLD.state = 'publishing'
  AND (NEW.id IS NOT OLD.id
       OR NEW.project_id IS NOT OLD.project_id
       OR NEW.source_id IS NOT OLD.source_id
       OR NEW.job_id IS NOT OLD.job_id
       OR NEW.kind IS NOT OLD.kind
       OR NEW.stored_rel_path IS NOT OLD.stored_rel_path
       OR NEW.size_bytes IS NOT OLD.size_bytes
       OR NEW.sha256 IS NOT OLD.sha256
       OR NEW.owns_file IS NOT OLD.owns_file
       OR NEW.attempt_fencing_token IS NOT OLD.attempt_fencing_token
       OR NEW.created_at IS NOT OLD.created_at
       OR (NEW.cleanup_in_progress IS NOT OLD.cleanup_in_progress
           AND NOT (OLD.cleanup_in_progress = 0 AND NEW.cleanup_in_progress = 1
                    AND NEW.state = 'publishing'))
       OR NEW.state NOT IN ('publishing', 'published'))
BEGIN
    SELECT RAISE(ABORT, 'pending artifact ownership and metadata are immutable');
END;

CREATE TRIGGER artifacts_publish_not_being_cleaned
BEFORE UPDATE ON artifacts
WHEN OLD.state = 'publishing' AND NEW.state = 'published'
  AND NEW.cleanup_in_progress != 0
BEGIN
    SELECT RAISE(ABORT, 'artifact cleanup has already claimed this attempt artifact');
END;

CREATE TRIGGER artifacts_publish_requires_current_attempt
BEFORE UPDATE ON artifacts
WHEN OLD.state = 'publishing' AND NEW.state = 'published'
  AND NOT EXISTS (
      SELECT 1 FROM jobs AS j
      WHERE j.project_id = NEW.project_id AND j.id = NEW.job_id
        AND j.source_id = NEW.source_id AND j.kind = 'source_conversion'
        AND j.state = 'running' AND j.fencing_token = NEW.attempt_fencing_token
  )
BEGIN
    SELECT RAISE(ABORT, 'stale conversion attempt cannot publish artifacts');
END;

DROP TRIGGER dataset_versions_require_published_artifacts;
CREATE TRIGGER dataset_versions_require_published_artifacts
BEFORE INSERT ON dataset_versions
WHEN NOT EXISTS (
        SELECT 1 FROM source_files AS s
        JOIN jobs AS j ON j.project_id = s.project_id AND j.source_id = s.id
        JOIN datasets AS d ON d.project_id = s.project_id
        WHERE s.project_id = NEW.project_id AND s.id = NEW.source_id
          AND j.id = NEW.job_id AND j.kind = 'source_conversion'
          AND s.detected_format IN ('csv', 'tsv', 'ndjson', 'parquet')
          AND d.id = NEW.dataset_id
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

CREATE TRIGGER jobs_succeeded_conversion_requires_version_insert
BEFORE INSERT ON jobs
WHEN NEW.kind = 'source_conversion' AND NEW.state = 'succeeded'
BEGIN
    SELECT RAISE(ABORT, 'source conversion cannot succeed without a complete Dataset Version');
END;

CREATE TRIGGER jobs_succeeded_conversion_requires_version_update
BEFORE UPDATE ON jobs
WHEN NEW.kind = 'source_conversion' AND NEW.state = 'succeeded'
  AND (OLD.kind != 'source_conversion' OR OLD.state != 'succeeded')
  AND NOT EXISTS (
      SELECT 1 FROM dataset_versions AS v
      JOIN artifacts AS p ON p.project_id = v.project_id
        AND p.id = v.parquet_artifact_id AND p.state = 'published'
      JOIN dataset_profiles AS dp ON dp.project_id = v.project_id
        AND dp.dataset_version_id = v.id
      JOIN dataset_intelligence_contexts AS dc ON dc.project_id = v.project_id
        AND dc.dataset_version_id = v.id
      WHERE v.project_id = NEW.project_id AND v.job_id = NEW.id
        AND v.source_id = NEW.source_id
  )
BEGIN
    SELECT RAISE(ABORT, 'source conversion cannot succeed without a complete Dataset Version');
END;
