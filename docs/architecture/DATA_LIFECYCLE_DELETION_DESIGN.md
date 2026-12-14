# X-AgenticDB Data Lifecycle Deletion Design

**Status:** D1-T1 Dataset Version deletion is implemented in this worktree. The broader Project, Dataset, and Source deletion sections remain proposals; this status does not imply runtime activation.

**Inspected snapshot:** branch codex/phase2-bigdata-pipeline, HEAD 6429f1a47a54de9ca0b4522f73a03da2fd18dc9b.

## 1. Executive summary

The application currently supports Project archive and restore, but has no permanent-delete API or repository workflow for Projects, Sources, Datasets, or Dataset Versions. The schema uses restrictive foreign keys and append-only triggers for historical records. Ordinary cascading SQL or immediate filesystem unlinking would violate lineage and immutable-artifact rules.

Recommend an asynchronous, durable deletion operation with a persisted scope barrier, transactional record purge, and reference-aware file garbage collection. New work must be blocked and active Workers fenced before records or files are removed. Database references are purged transactionally before eligible paths are unlinked. File cleanup must be restartable and idempotent.

Recommended semantics:

- **Project:** remove all Project-owned Datasets, Versions, Sources, Jobs, upload state, results, and exclusively owned files. Retain only global audit history and temporary deletion-operation state. The current audit foreign key blocks Project deletion and the existing append-only chain can retain Source hashes; see the owner decision in Section 15.
- **Dataset:** remove its Versions, conversion Jobs, and exclusive derived artifacts. Preserve Project-owned Sources, even when currently unused, because they are reusable.
- **Source:** remove every Version whose provenance cites that Source across Datasets in the Project, and its dependent Jobs/results. Preserve the Dataset and Versions from other Sources. Delete original bytes only when no Source alias or Artifact references the path.
- **Dataset Version:** remove only that Version and exclusive results/artifacts. Current schema has no parent/derived-Version edge. If one is introduced later, block deletion with descendants by default and require explicit preview/confirmation for any cascade.

These are recommendations, not current behavior. No deletion code or migration was added.

## 2. Evidence categories and verified schema

“Verified” means visible in the inspected migration or implementation. “Inference” means a consequence of those facts. “Recommendation” is proposed future behavior. “Owner decision” denotes a product/privacy choice not settled by code.

Relevant migration history:

- 0001_init.sql: Projects, Source files, audit_events, idempotency_records.
- 0002_jobs.sql: Jobs and append-only job_events.
- 0003_datasets.sql: initial Dataset, Artifact, Version, Profile, Context tables and immutability triggers.
- 0004_upload_sessions.sql: upload_sessions and upload_chunks.
- 0005_lineage_attempt_fencing.sql: current-attempt artifact ownership, cleanup, and publication fencing.
- 0006_explicit_dataset_identity.sql: Project-owned Dataset identity and current Version lineage constraints.

Relevant foreign keys use ON DELETE RESTRICT; no deletion cascade is currently defined. Version/Profile/Context/Job Event/audit/published Artifact triggers prohibit direct deletion.

| Parent → child | Current relationship and FK behavior | Disk relationship |
|---|---|---|
| Project → source_files | source_files.project_id → projects.id, RESTRICT | Project-owned original bytes |
| Source → duplicate Source | source_files.duplicate_of → source_files.id, RESTRICT; nullable | Same-Project duplicate Sources can reuse one path |
| Project → datasets | datasets.project_id → projects.id, RESTRICT | No Dataset-specific conversion directory is used |
| Dataset → dataset_versions | composite Project/Dataset FK, RESTRICT; unique Dataset/version number | Version references raw/typed Artifact records |
| Source → jobs | jobs requires source_id with Project/Source FK, RESTRICT | Upload/conversion staging associated by IDs |
| Dataset → conversion Job | No Dataset FK column; dataset_id is in jobs.payload_json. Migration 0006 triggers require and freeze it | Attempt staging is Job/fencing-attempt scoped |
| Job → job_events | job_events.job_id → jobs.id, RESTRICT; events append-only | No direct file path |
| Project/Source/Job → artifacts | composite FKs, RESTRICT; artifact stored path unique within artifacts | Generated files have artifact-specific paths |
| Version → raw/typed artifacts | RESTRICT FKs; migration 0006 validates Source/Job/kind/state | Published files required for a published Version |
| Version → dataset_profiles | one row per Project/Version, RESTRICT FK; append-only | No separate path |
| Version → dataset_intelligence_contexts | one row per Project/Version, RESTRICT FK; append-only | No separate path |
| Project/Source/Job → upload_sessions | Project/Source and Project/Job FKs, RESTRICT | Session assembly under staging |
| Upload session → upload_chunks | Project/Session FK, RESTRICT | Chunk paths stored under Project staging |
| Project → audit_events | audit_events.project_id → projects.id, RESTRICT; global append-only hash chain | No direct file |
| Entity → audit_events.object_id/details | Plain text/JSON, no FK to Source/Dataset/Version/Job | No direct file |
| Request → idempotency_records | Global key/method/path; no Project/entity FK; cached response body; default 24-hour TTL | No direct file |

Dataset Versions currently have Source, Dataset, Job, and Artifact lineage. There is no parent_version_id or other parent/derived edge. Version number is a sequence label, not an ancestry link.

Migrations 0001–0006 contain no Profile Run, Quality Run/Finding, Cleaning Proposal/Plan, Agent memory, or backend Session table. There is one dataset_profiles row and one dataset_intelligence_contexts row per Version. The planner returns a deterministic proposal; no persisted plan entity was found. A source_profile Job kind exists but does not imply a separate Profile Run table.

The UI term “Sessions” maps to Projects, not a backend Session entity: frontend/src/app/shell/views/SessionsView.tsx calls useProjects("active"); SessionSwitcher and SessionManagementModal operate on ProjectOut; useActiveProjectId reads the route Project ID.

## 3. Current code paths and symbols

### Project

- backend/app/api/v1/projects.py exposes create/list/get/PATCH routes; no DELETE route.
- backend/app/projects/service.py: ProjectService.create, update, require_active. update supports reversible active/archived status. Archive checks ActiveWorkProvider and rejects active work; it retains Sources/history.
- backend/app/projects/repository.py has no permanent-delete operation.

### Dataset and Version

- backend/app/api/v1/datasets.py exposes create/list/get and Version list/detail, no DELETE.
- backend/app/datasets/service.py: DatasetService.create_dataset, list_datasets, get_dataset, list_dataset_versions, get_version_detail, handle_conversion.
- backend/app/datasets/repository.py handles reads, artifact registration, publication, and pending-attempt cleanup; no Version delete method.
- Migration 0006 triggers validate explicit Dataset identity and Source/Job/artifact lineage at publication.

### Source and storage

- backend/app/api/v1/sources.py exposes upload, path import, list, and Project-scoped detail; no DELETE.
- backend/app/ingestion/service.py: SourceService receive/finalize/recovery methods. _initial_manifest constructs originals/<first-two-SHA>/<full-SHA>/<sanitized-name> below that Project. _finalize_filesystem and _store_completed use stored_by_hash within one Project and reuse a verified path for same-Project duplicate content.
- backend/app/ingestion/repository.py: stored_by_hash and stored_path_is_referenced. Duplicate Source rows may point at the same stored_rel_path.
- backend/app/storage/workspace.py: Workspace.originals_dir, staging_dir, versions_dir, artifacts_dir, quarantine_dir, project_ingestion_lock_path, relative_path, resolve_relative. The helper defines versions_dir, but conversion writes derived files under artifacts_dir.
- backend/app/storage/commit.py: StagedCommit.finalize uses an atomic hard link and refuses overwrite.
- Workspace.ensure_layout creates a global logs/jobs directory. The inspected backend application code has no writer targeting that directory; runtime/launcher log retention is therefore outside this deletion implementation and must be separately inventoried before claiming all logs are purged.

### Jobs, leases, and uploads

- backend/app/jobs/service.py: JobService.create_conversion, cancel, claim_next, heartbeat, report_progress, complete.
- backend/app/jobs/worker.py: JobWorker.run_once starts a heartbeat thread; JobExecutionContext supplies checkpoint/cancel/lease-lost behavior.
- backend/app/jobs/repository.py persists claims, states, lease, and fencing-token data.
- backend/app/ingestion/resumable_service.py: UploadSessions.create, finalize, cancel, recover_expired. Chunks are under Workspace.staging_dir(project_id, session_id)/chunks.
- backend/app/datasets/service.py: DatasetService.handle_conversion writes per-attempt staging, registers pending Artifacts, finalizes Raw/Typed files, rechecks attempt, then transactionally publishes Version/Profile/Context. Failure cleanup is scoped to current attempt-owned pending artifacts/staging.
- Migrations 0005/0006 fence stale conversion publication. They do not block new Jobs or all writes when an entity is being deleted.

### Audit, idempotency, frontend

- backend/app/audit/repository.py and backend/app/audit/service.py implement the append-only global audit chain. Migration 0001 defines its hash guard and Project RESTRICT FK.
- backend/app/idempotency/store.py handles replay/expiry. Existing records do not carry Project/entity ownership.
- frontend/src/app/router.tsx mounts Project, Dataset, and Version pages. frontend/src/api/queryKeys.ts defines scoped Project/Source/Job/Dataset/Version/upload keys.
- frontend/src/features/projects/hooks.ts handles archive/restore and invalidates Project lists/detail/workflow. frontend/src/features/datasets/hooks.ts invalidates Dataset list/Project detail after create. frontend/src/features/sources/DatasetVersionProgress.tsx reconciles Job events and invalidates related Source/Workflow/Dataset data.
- frontend/src/app/shell/SessionManagementModal.tsx exposes Archive; it explicitly describes that as retaining Sources/history and being restorable. OpenAPI/generated contracts have no permanent-delete operations.

## 4. Recommended deletion semantics

### Project deletion

Remove all Project-owned Datasets, Versions, Sources, Jobs, Job Events, Upload Sessions/Chunks, Artifacts, Profiles, Contexts, staging/quarantine files, and Project-scoped files. Keep other Projects, global config/schema records, and a minimized global audit trail. Project storage paths are Project-scoped under Workspace.project_dir; current Source path construction does not share files across Projects.

Remove scoped idempotency response records after ownership has been added to the schema. Do not confuse reversible archive with permanent deletion.

### Dataset deletion

Delete the Dataset, its Versions, version results, and conversion Jobs identified by immutable payload_json.dataset_id. Delete their Job Events and eligible Artifacts. Preserve every Source and original in the Project, including currently unreferenced Sources. A later explicit “delete unused Sources” action can show reference counts; it is not part of Dataset deletion.

### Source deletion

Delete every Version whose source_id is the selected Source across all Datasets in its Project, plus each Version’s Profiles/Contexts, conversion Jobs/Events, and derived Artifacts. Preserve affected Dataset rows and every unrelated Version and Source.

Original file eligibility requires all Source aliases for the path to be removed or safely re-pointed, zero Artifact references, no active intake/finalization writer, no deletion operation holding it, and successful workspace-containment validation. Migration 0001’s duplicate_of FK is RESTRICT; when deleting a canonical Source with surviving aliases, transactionally re-point aliases to a surviving equivalent Source or clear nullable duplicate_of. Never delete an alias as a side effect.

### Dataset Version deletion

Delete exactly the Version and its Profile, Context, associated Job/Job Events, and exclusive Raw/Typed Artifacts. Keep the Dataset and Source.

Current schema cannot express descendants. If a Version graph is added later, default to blocking with VERSION_HAS_DESCENDANTS and show the complete transitive impact, including cross-Dataset descendants if permitted. Any cascade must be an explicit opt-in after that full preview.

Version numbers must not be reused. Current publication derives MAX(version_number)+1; deleting the highest Version could cause reuse. Add a transactional per-Dataset monotonic high-water sequence initialized from current maxima.

## 5. Shared Source/artifact and file rules

Source paths are Project-scoped content-addressed paths with SHA shard/full digest and filename. _finalize_filesystem/_store_completed reuse verified paths for duplicate content in the same Project. Two Source records may alias one physical original.

Generated conversion Parquet is written to Project/artifacts/<kind>/<artifact-id>/data.parquet. Artifacts has owns_file. For an existing Parquet Source, DatasetService._publish_existing_parquet creates a Typed Artifact with owns_file=false and stored_rel_path equal to the original Source path. Deleting that Artifact row must not unlink original bytes.

Garbage collection must operate on canonical workspace-relative paths, deduplicate path tasks, and recheck live Source, Artifact, upload_chunks, ownership, and operation references before unlinking. If any reference remains, retain the path and classify it as shared. Never equate deleting a metadata row with owning its file.

## 6. Worker races and stale-writer fencing

### Verified limitation

Job leases/fencing protect current conversion publication: the migration 0005 artifact publication trigger requires a running Job and matching fencing token; JobWorker renews its lease in a heartbeat thread. Migration 0007 adds a temporary Version-scoped barrier covering the selected Version's conversion Job and matching Dataset/Source conversion work. It does not implement a universal Project/Source barrier or block unrelated uploads, Dataset creation, or other Project work. Cancellation alone does not prove a native DuckDB call or upload writer has stopped.

### Recommended protocol

1. **Preview:** calculate a stable impact snapshot/digest, with aggregate counts and shared-reference information; never return file paths or cell values.
2. **Protect:** in one BEGIN IMMEDIATE transaction, persist an operation and scope barrier. Reject overlapping deletions, new Jobs, uploads, Dataset creation, and any publication for the protected Project/Source/Dataset/Version.
3. **Fence:** cancel queued work and mark active work cancel_requested; fence its execution generation so stale heartbeats/checkpoints/publication fail. Add database trigger checks as well as service checks. Wait for active upload finalization and Worker attempts to acknowledge or expire.
4. **Drain:** do not delete attempt/session staging while a writer may hold it. Process death is not the correctness boundary; committed DB scope barriers and fencing are.
5. **Purge records:** atomically delete dependent rows child-first under a narrowly scoped deletion authorization and insert durable GC tasks for paths now proven unreferenced.
6. **Collect files:** retryable worker validates path containment and live references, then removes eligible paths. Windows sharing violations remain retryable; never kill a process to force unlink.
7. **Complete:** report completion only after eligible physical cleanup. If cleanup fails, expose cleanup_pending/cleanup_failed and allow idempotent retry.
8. **Recover:** preserve barriers and resume from durable state after a crash. Repeated execution uses the same operation/task IDs.

The barrier must cover Job create/claim, upload chunks/finalization, Source publication, pending Artifact registration, Artifact publish, Dataset Version insertion, and any path commit. Existing current-attempt fencing is a necessary layer, not a substitute for deletion scope.

## 7. Database/filesystem consistency state machine

Proposed states, not current schema:

| State | Meaning | UI wording |
|---|---|---|
| previewed | Read-only impact snapshot with short expiry | Review impact |
| protecting | Scope barrier committed; new work blocked | Preparing deletion |
| cancelling | Affected work is being fenced/cancelled | Stopping active work |
| draining | Waiting for active writers/leases | Waiting for active writes |
| purging_records | Dependent rows and GC tasks committed atomically | Removing records |
| cleaning_storage | Unreferenced paths are removed idempotently | Removing files |
| cleanup_pending | Logical deletion committed; physical tasks remain | File cleanup pending |
| completed | Records removed and eligible file cleanup done | Deleted |
| failed_blocked | A safety/reference condition prevents progress | Deletion needs attention |

After record purge commits, user cancellation is no longer offered; cleanup is a durable obligation. A failed Job is not a deletion operation.

## 8. Audit, idempotency, and privacy

Migration 0001 makes audit_events global, append-only, and hash chained, but audit_events.project_id has a RESTRICT FK to projects. A hard Project delete would still fail. Recommendation: rebuild audit_events in a new migration to remove only that FK while copying all existing seq/id/prev_hash/hash/hash_version and row content unchanged. This preserves the existing chain but lets the Project row be removed. Do not rewrite historical events during ordinary deletion.

New deletion audit entries should retain only opaque operation ID, target type, coarse outcome, timestamps, and aggregate counts. Exclude names, hashes, relative paths, schemas, raw values, and arbitrary exception messages.

**Owner privacy decision:** existing source.stored audit details include Source identifiers, SHA-256, size, format, and duplicate linkage. The append-only chain cannot scrub these and retain current hashes. Decide whether this metadata retention is acceptable or authorize a separate audited cryptographic-erasure/re-keyed retention design. No audit rows were accessed or modified.

Current idempotency_records has no Project/entity scope and cached response bodies may contain resource metadata. Add typed Project/object ownership fields for new writes; purge records inside the deleting scope. Keep deletion's own idempotency mapping until terminal, then retain only a minimal operation result for an approved period. Legacy rows must be classified by a safe known response schema or allowed to expire under the existing 24-hour TTL; do not infer scope from arbitrary JSON/text or log cached bodies.

## 9. API and error contracts

No deletion route exists. Proposed routes using current Project-scoped Problem conventions:

### Preview

POST /api/v1/projects/{pid}/deletion-previews

Request: target_type (project, dataset, source, dataset_version), target_id for non-Project targets, and future descendants policy if Version lineage exists.

Response 200: opaque preview_id, target type, impact_digest, expires_at, aggregate counts (Datasets, Versions, Sources, Jobs by state, upload sessions/chunks, Profiles/Contexts, owned/shared files and estimated bytes), necessary display identifiers, and warnings for reused Sources, active work, and descendants. The server derives the closure; clients cannot submit paths or descendant IDs.

### Confirm

POST /api/v1/projects/{pid}/deletions with Idempotency-Key

Request: preview_id, impact_digest, explicit_confirmation=true. Recompute under the write transaction. Return 409 DELETION_PREVIEW_STALE if scope changed; otherwise 202 with operation_id, state, status_url, events_url.

Stable errors: 404 absent/out-of-Project target; 409 DELETION_PREVIEW_STALE, DELETION_IN_PROGRESS, ACTIVE_WORK_UNFENCEABLE, VERSION_HAS_DESCENDANTS, or SHARED_REFERENCE_CONFLICT; 422 invalid target/confirmation; 503 database busy. Errors must not expose unrelated Project data.

### Status/events

GET /api/v1/deletions/{operation_id} returns safe state, aggregate counts, timestamps, retryability, and public error code.

GET /api/v1/deletions/{operation_id}/events supports Last-Event-ID and durable monotonic event IDs. Responses contain no paths, raw values, source fragments, or arbitrary exceptions.

Cleanup failure remains cleanup_pending with retry status, never a claim of completed physical deletion. Repeated confirmation returns the same operation. Deleted entities use generic Project-scoped 404 after completion; avoid 410 if it reveals historical existence.

## 10. Frontend UX and cache behavior

Add contextual Delete actions to Project management, Dataset catalog/detail, Source row/detail, and Version detail. Keep Archive and Delete distinct. Use one accessible confirmation dialog with exact target, dependent counts, reused-Source/cross-Dataset consequences, estimated bytes, descendant closure, and explicit permanent confirmation.

After 202, show durable operation progress and retryable cleanup failure. On completion, navigate away from removed entities and remove their rows. Invalidate only affected cache scopes: Project lists/detail/workflow, Sources, Jobs, Dataset list/detail, Version list/detail, upload sessions, and deletion operation. Reconcile SSE by monotonic event IDs and operation snapshot after reconnect. Use existing key/mutation patterns in frontend/src/api/queryKeys.ts and frontend/src/features/{projects,datasets,sources}.

## 11. Migration requirements

A future additive migration after 0006 is required. Proposed objects below are new proposals, not existing tables:

1. Durable deletion operation/events readable after the target Project is removed.
2. Deletion scope barriers with overlap prevention.
3. File-GC tasks with transient path/ownership fields, retry status, and path/hash clearing after completion.
4. Narrow deletion authorization that allows scoped removal while ordinary DELETE remains rejected.
5. DB enforced checks blocking Job creation/claim, uploads/finalization, Artifact publish, and Version publication inside a deleting scope.
6. Idempotency Project/object ownership plus safe legacy expiration/classification.
7. Dataset Version high-water sequence.
8. Rebuilt audit_events without Project FK, preserving current chain rows exactly.
9. Reverse-reference indexes for Source aliases, Versions, Jobs, Artifacts, uploads, and paths.

Avoid broad ON DELETE CASCADE. Explicit child-first deletion order and scoped authorization keep each edge reviewable and leave shared-file decisions in application logic. Test SQLite table-rebuild/trigger ordering against synthetic DBs at every supported schema version; never edit applied migrations.

## 12. Acceptance test matrix

All future tests use synthetic records and isolated DB/storage.

| # | Test | Acceptance |
|---:|---|---|
| 1 | Project cascade | Only target Project-owned records/files removed; other Projects/global config remain |
| 2 | Dataset with multiple Versions | Selected Versions/results/jobs removed |
| 3 | Dataset Source reused elsewhere | Source bytes and other Dataset Version remain |
| 4 | Source in multiple Datasets | All Versions from that Source appear in impact and are removed |
| 5 | Preserve unrelated Source/Version | IDs, artifacts, profiles remain unchanged |
| 6 | Single Version | Only selected Version and exclusive children removed |
| 7 | Version descendants | Default blocks; explicit cascade only removes previewed closure |
| 8 | Shared path/artifact | No unlink while any reference remains |
| 9 | Active Job | Barrier and cancel/fence prevent publication |
| 10 | Stale Worker | Old fencing token cannot insert/publish after barrier |
| 11 | Crash during cleanup | Restart resumes durable state |
| 12 | Partial cleanup retry | Removed files are harmlessly skipped; remaining tasks finish |
| 13 | Idempotent repeat | Same request returns same operation; changed impact requires new preview |
| 14 | Audit integrity | Existing chain remains valid; new event is minimized |
| 15 | FK integrity | foreign_key_check is empty after completion |
| 16 | Unrelated scope | Other Project/Dataset counts, IDs, hashes and paths unchanged |
| 17 | Preview UI | Accessible exact impact and shared-Source warning |
| 18 | Cache/SSE | Correct scoped invalidation and snapshot reconciliation |
| 19 | Storage failure | No false completed state; safe retry exposed |
| 20 | Concurrent deletion | One barrier owner; overlapping request idempotent or stable 409 |
| 21 | Upload race | Chunks/finalization cannot publish after scope barrier |
| 22 | Version sequence | Deleted maximum Version number is never reused |
| 23 | Immutable guard | Ordinary SQL DELETE remains blocked outside authorized operation |
| 24 | Privacy | Events/logs contain no names, hashes, paths, rows, or exception text |

## 13. Implementation sequence

1. Add synthetic relationship and migration-upgrade tests; finalize privacy and product semantics.
2. Add migration operation/event/scope/GC objects, scoped authorization, idempotency ownership, Version sequence, audit FK rebuild, and indexes.
3. Implement read-only impact closure, counts, reference checks, impact digest, and stale-preview rejection.
4. Add barriers to Job submission/claim, Source/upload writes, and artifact/version publication; fence and drain active work.
5. **D1-T1 implemented:** Dataset Version deletion and idempotent artifact GC. Further scope coverage and the remaining sequence below are future work.
6. Implement Dataset deletion while preserving reusable Sources.
7. Implement Source deletion across Datasets and duplicate-alias repair.
8. Implement Project deletion only after narrower operations and audit/idempotency policy are stable.
9. Add crash/recovery and cleanup retry worker plus progress status.
10. Add API/OpenAPI and accessible frontend preview/confirmation/progress/cache/SSE.
11. Run migration, concurrency/failure injection, API, accessibility, and synthetic storage release gates. Do not use user datasets as destructive test fixtures.

Each increment should be independently reviewable and preserve local-only processing and the privacy boundary: no raw rows or source fragments in logs or LLM context.

## 14. Risks, unknowns, and owner decisions

### Verified limits

- Project, Dataset, and Source permanent deletion remain unavailable. Version-only service, routes, generated contracts, and UI exist under D1-T1.
- Current restrictive FKs and append-only triggers reject broad deletes.
- No Version parent/derived edge exists.
- Idempotency records have no Project/resource ownership.
- Duplicate Sources can share a Project-scoped original path; existing-Parquet Artifacts can non-owningly reference that path.
- Migration 0007 adds Version-scoped Job/artifact/publication barriers; broader Project/Source/upload write barriers remain unimplemented.
- No separate Profile Run, Quality Run, Cleaning Plan, or backend Session table exists in migrations 0001–0006.

### Not verifiable from source-only review

- Whether external OS handles keep files open on every supported platform.
- Whether external backups/replicas retain removed bytes.
- Maximum impact-preview size and pagination needs.
- Whether archived Projects may be deleted.
- Retention period/visibility for minimal deletion operation history.
- Whether existing audit SHA/size metadata may remain after deletion.
- Whether future Version derivation can cross Datasets.
- Future actor authorization beyond the current local-client guard.

### Owner decisions before implementation

1. Accept immutable audit-chain retention of historical Source hashes/sizes, or authorize a separate privacy-preserving audit redesign.
2. Decide whether entities are hidden immediately after barrier or visibly marked “Deleting.”
3. Confirm Dataset deletion retains currently unreferenced Project Sources.
4. Decide whether archived Projects can be deleted.
5. Set retention for minimal deletion-operation history.
6. Confirm block-on-descendants as the default if Version lineage is introduced.
7. Approve whether approximate aggregate disk usage may be shown in previews.

## 15. Explicit limitations

The original audit was read-only. D1-T1 was subsequently exercised only with synthetic temporary databases and storage through migration, API, writer-fencing, recovery, and cleanup-failure tests. No runtime Workspace, live service, operational database, user Source, or Artifact was accessed. Version-only permanent deletion exists in this worktree; broader deletion scopes remain unimplemented. Migrations 0007 and 0008 are additive; a future migration must use 0009 or later.

## 16. D1-T1 implementation addendum

- `backend/app/storage/migrations/0007_dataset_version_deletion.sql` adds durable deletion operations/events, active Version barriers, retryable file tasks, canonical-path de-duplication, and a per-Dataset Version high-water sequence. `0008_deletion_closure_and_gc_guards.sql` persists the operation-specific immutable SQL authorization closure, prevents sequence decrement/deletion, and blocks new path references while a file is unlinking. Migrations 0001–0006 remain unchanged.
- Version routes are Project-scoped: `POST /projects/{pid}/datasets/{did}/versions/{vid}/deletion-preview`, `GET /projects/{pid}/datasets/{did}/versions/{vid}/deletion-operation`, `POST /projects/{pid}/deletion-operations/{operation_id}/confirm`, `GET /projects/{pid}/deletion-operations/{operation_id}`, `GET /projects/{pid}/deletion-operations/{operation_id}/events`, and `POST /projects/{pid}/deletion-operations/{operation_id}/retry`. Event retrieval returns a snapshot plus durable events after `Last-Event-ID`; it is not an SSE stream.
- The closure is restricted to one Version, its Profile/Context, its exclusively referenced Artifact rows/files, and its associated Job/events only when no other entity references that Job. Source bytes, the Dataset, the Project, and sibling Versions remain. Unrelated orphan files are not part of the Version preview. The periodic `artifact_gc` operation records unreferenced artifact-tree candidates for review; the seven-day grace period ends in `ORPHAN_REVIEW_REQUIRED` and never automatically unlinks these candidates because filesystem metadata alone cannot distinguish a true orphan from an incompletely restored file.
- Confirmation persists the barrier and requests cancellation for the selected Job. Conversion writes and deletion cleanup coordinate through a per-Project OS lock; database triggers fence the selected Job and matching Dataset/Source conversion publication while the barrier is active. The worker waits for the lock before removing records/files. Deploy all API/Worker processes with this barrier-aware code before enabling Version deletion; older workers do not honor the shared lock contract.
- Physical cleanup rechecks Source, Artifact, and upload-chunk references immediately before claiming an unlink. Windows uses validated, pinned ancestor and target handles with reparse-point rejection and handle-based deletion; the same open file object receives the delete disposition. POSIX uses pinned directory descriptors and no-follow opens. Sharing failures remain retryable, and unsupported handle deletion fails closed. Deletion status remains pending/failed until eligible files are removed. Deletion audit details contain the opaque operation ID and aggregate counts only.
- The Version page exposes a contextual modal preview, explicit confirmation, progress/failure status, retry, scoped cache invalidation, and navigation after full completion. No Project, Dataset, or Source delete actions are enabled.
- The 0007/0008 migrations, SQL closure denials, integrity/FK, Project isolation/preservation, active Job barrier, restart cleanup, partial unlink retry, non-owning Source artifact, version sequence across database reopen, API, and UI recovery tests use synthetic temporary data only. Windows junction, handle substitution, real share-violation, normal deletion, and cross-process lock tests ran on the Windows host; the separate ordinary symlink test skips when the host denies symlink creation.
