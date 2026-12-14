# X-AgenticDB — Dataset Lifecycle & Multi-Dataset Architecture Audit

## Executive verdict

**Evidence scope:** This is a source-only review of the current working tree at branch **codex/phase2-bigdata-pipeline**, HEAD **6429f1a47a54de9ca0b4522f73a03da2fd18dc9b**. Most Phase 2 implementation files inspected below are untracked, and many related tracked files are modified. The historical HEAD does not contain the full implementation described here. Findings refer to the dirty working-tree snapshot, not to the commit alone. No service, worker, runtime database, live workspace, protected CSV, or Parquet artifact was accessed. Tests were inspected, not run.

- **What works — code-confirmed:** The working tree has persisted Dataset and immutable Dataset Version entities, Project-scoped Jobs/APIs, resumable Source intake, a local DuckDB/PyArrow conversion pipeline, persisted schema/profile/context metadata, a version-scoped deterministic proposal endpoint, and a Project Workflow aggregate.
- **What is partial:** Dataset identity is automatically derived from one Source. Reprocessing that Source creates another Version on its Dataset; a different Source always maps to another Dataset. A replacement Source cannot be explicitly attached to an existing Dataset’s version history. Project Workflow derives Intake and Canonical, but later stages are placeholders. A baseline profile is produced during publication, but independent Profile work does not exist. Planner output is a transient deterministic proposal, not an LLM-backed Agent or executable plan.
- **What is missing:** Explicit Dataset creation/naming and source-to-dataset assignment; a Dataset Version history/list API and UI; ProfileRun, QualityResult, and cleaning proposal entities/Jobs; full lineage constraints at database level; and independent proof that a parser consumed every logical input record.
- **Multiple Datasets per Project? Yes** at schema/service level: converting separate Sources can create separate Datasets in one Project. This is implicit, source-keyed behavior, not a user-selectable Dataset identity workflow.
- **Independent Versions per Dataset? Yes:** Version numbering is keyed by Dataset ID, so different Datasets can each have Version 1. A new conversion Job for the same Source reuses its Dataset and increments its version.
- **Shortest safe path to Agent Planner v1:** First close data-integrity and lineage gaps; make Dataset identity and selected-Version retrieval explicit; strengthen the minimized-context policy/tests; then add a local-only provider behind a typed, version-authorized Planner interface. Keep planning separate from execution and require explicit persisted approval before any later execution feature.

### Finding labels

| Label | Meaning |
|---|---|
| **Code-confirmed** | Directly visible in current working-tree source or migration. |
| **Existing test assertion** | An inspected test asserts the behavior; it was not executed here. |
| **Static inference** | A consequence/risk inferred from source, not reproduced at runtime. |
| **Unknown** | Requires runtime data, a service, or an experiment prohibited by this task. |

## Part A — Actual domain model

| Question | Finding and evidence |
|---|---|
| Can a Project contain multiple Datasets? | **Yes, code-confirmed.** Migration 0003 gives each Dataset a Project FK and unique (project_id, source_id), not a unique Project row. DatasetRepository.publish_version creates a Dataset for a Source only if one for that Project/Source does not exist. Different Source IDs therefore create independent Datasets in one Project. There is no explicit Dataset creation route. See **backend/app/storage/migrations/0003_datasets.sql:4-12** and **backend/app/datasets/repository.py:140-181**. |
| Is Dataset first-class? | **Yes in the current working tree.** It has a table, ID, and DatasetSummary model. But it has no display name/description and its identity is constrained to one Source. The UI primarily presents Sources and Source conversion rows as the route to a Dataset Version. See **backend/app/datasets/models.py:30-60**, **backend/app/api/v1/datasets.py:23-60**, and **frontend/src/features/sources/SourceConversionPanel.tsx**. |
| Can one Dataset have multiple immutable Versions? | **Yes.** dataset_versions is append-only and unique by (dataset_id, version_number), with one unique job_id per Version. publish_version returns an existing Version for the same Job; otherwise it selects MAX(version_number)+1 for the Dataset. See **0003_datasets.sql:45-79,143-153** and **DatasetRepository.publish_version()** at **backend/app/datasets/repository.py:140-275**. |
| Can a Source create a Dataset or a new Version of an existing Dataset? | Current behavior is automatic and Source-keyed. First successful conversion creates its Dataset; later Jobs for that Source add Versions. A different Source cannot target that Dataset through the current service/API. The conversion route takes Project + Source, not Project + Dataset. See **backend/app/api/v1/jobs.py::create_source_conversion**, **DatasetRepository.publish_version()**, and **SourceConversionPanel.tsx**. |
| Can multiple Sources contribute to one Dataset? | **No** in current behavior. The unique Project/Source Dataset constraint and publish lookup by Source make one Source the Dataset identity. No Dataset/source membership or multi-input lineage relation exists. |
| Can one Source be reprocessed without duplicating Dataset identity? | **Yes.** A new conversion Job for the same Project/Source finds the existing Dataset and creates another version number. Same-Job publication is idempotent because publish_version first queries version_for_job. |
| How are versions numbered/scoped? | The repository runs SELECT COALESCE(MAX(version_number), 0) + 1 WHERE dataset_id = ?. A write Unit of Work uses BEGIN IMMEDIATE and the unique Dataset/version constraint adds a second guard. See **DatasetRepository.publish_version()**, **backend/app/storage/sqlite.py:47-84**, and **0003_datasets.sql:63**. |
| Can different Datasets each have Version 1? | **Yes by schema:** uniqueness is per dataset_id, not per Project. No focused test proving two Datasets each at Version 1 was found. |
| How are duplicates/retries/repeated publishes handled? | Same-Project stored-content duplicates keep separate Source rows but use the existing stored path and duplicate_of link, via SourceRepository.stored_by_hash(). The synchronous upload route has no idempotency key; repeating identical submissions can create separate Source IDs. Resumable session creation is idempotent by key/path/request hash; finalizing again returns its Job. Conversion Jobs require an idempotency key: same request replays the Job during the idempotency window; a new key creates a new Job. Same-Job publication is idempotent; a new Job for the same Source creates a new Version. See **backend/app/ingestion/repository.py:117-205**, **ingestion/service.py:641-770,988-1043**, **ingestion/resumable_service.py:70-159,328-385**, and **jobs/service.py:61-123**. |
| What prevents wrong Project, Source, Job, or Artifact links? | Composite FKs ensure each referenced row belongs to the same Project; the Version trigger requires its Parquet artifacts to be published. Service code assembles coherent references, and Canonical workflow validates detailed relationships. **The DB does not enforce all same-Project lineage equalities:** Dataset source, Version source, Job source, and artifact source/job/kind need not match each other if each independently belongs to the Project. Workflow checks many mismatches after publication, but that is not a database constraint. See **0003_datasets.sql:15-91** and **backend/app/datasets/workflow.py:269-429**. |

### Lineage and identity implications

Migration 0003 gives Dataset a unique Project/Source pair; Version separately references Project, Dataset, Source, Job, and artifacts. The service creates these consistently, but the database trigger only tests artifact publication state. It does not require the Version’s Source to equal the Dataset’s Source, Job’s Source, or Artifact’s Source, or validate artifact kind. CanonicalDataWorkflowProvider later checks those fields when it decides if a Version is valid.

Project counts have a semantics mismatch: **_ProjectCountsProvider** labels a raw COUNT(dataset_versions) as **valid_versions**. It does not invoke **CanonicalDataWorkflowProvider._is_valid_version()**, so invalid metadata rows can be counted as valid. See **backend/app/main.py:27-51** and **backend/app/datasets/service.py:372-398**.

Dataset listing and one Version detail endpoint exist, but there is no explicit Dataset-create, Dataset-detail, or Version-collection/history endpoint. DatasetSummary has only ID, Project ID, source ID, creation time, and version_count. The frontend routes to individual Version pages and back to Sources. Thus multiple Datasets exist in schema, but product-level naming, selection, and history are missing. See **backend/app/api/v1/datasets.py:23-60**, **backend/app/datasets/models.py:30-60**, and **frontend/src/app/router.tsx:10-24**.

## Part B — Dataset identity and versioning proposal (not implemented)

The target model **Project 1→N Dataset; Dataset 1→N DatasetVersion; Version→immutable canonical artifact; Source→original input/provenance** fits the core of the current tables, but the implementation must stop using Source ID as the only Dataset identity.

| User intent | Recommended explicit semantics |
|---|---|
| New independent Dataset in a Project | Create a named Dataset explicitly. Upload creates a Source; filename or hash must not silently choose Dataset identity. |
| New Source is a newer revision of an existing Dataset | User selects a Dataset and requests a Version from that Source. Record exact Source, source hash, config, and artifact lineage on the Version. |
| Reprocess the same Source | Create a new conversion Job for the selected Dataset/Source. A new Job may create a new immutable Version; same request key replays the existing Job. |
| Re-run profiling on the same Version | Create a ProfileRun bound to that immutable Version and algorithm/config fingerprint; do not create/mutate a Version. |
| Create a cleaned derivative | Create a new immutable output and lineage from an approved parent Version; never mutate the parent. Decide whether this is a new Version in the Dataset or a derived Dataset before implementation. |
| Identical content uploaded twice as independent Datasets | Keep independent Source/Dataset identities when explicitly selected, even if storage reuses one immutable file. SHA-256 dedupe is a storage optimization, not a Dataset identity rule. |
| Two Datasets with identical hashes | Allow separate Dataset IDs and independently scoped version numbering. |

### Minimum migration/API impact if approved

Use a new forward-only migration. Do not edit already-applied migrations because Migrator validates recorded checksums. At minimum:

1. Rebuild or migrate datasets to remove unique (project_id, source_id), add human-readable identity metadata, and preserve existing Dataset IDs. SQLite table rebuild requires FK and trigger recreation tests.
2. Keep source_id on a Version as exact provenance for the first one-Source-per-Version implementation, while adding DB-enforced Project and same-lineage constraints. Add multi-input lineage only when approved.
3. Add Dataset scope to conversion Jobs and DatasetVersion scope to profile/quality Jobs. Preserve old Source-only Jobs and define migration/backfill for queued work.
4. Add Dataset create/list/detail APIs and a Version list/history API; conversion Job creation should be scoped to a Dataset and chosen Source.
5. Add ProfileRun and QualityResult data, keyed to immutable Version and algorithm/rule version. Keep the current publication profile readable as a baseline.

This is a proposal only. Existing source-bound Datasets and Jobs need an explicit migration mapping before any schema change.

## Part C — Workflow scope and stages

### Scope and aggregate behavior

**Code-confirmed:** Workflow is a **Project-level aggregate** with Source-level details and Dataset Version references. WorkflowAggregator asks configured providers for stage states and defaults missing providers to not_started. create_app registers SourceService for Intake and CanonicalDataWorkflowProvider for Canonical. No general workflow_state table exists. Intake derives from Source/session/job rows; Canonical derives from Sources, Jobs, Dataset Versions, artifacts, and manifests. See **backend/app/projects/workflow.py:61-119,149-181**, **backend/app/main.py:105-121**, **backend/app/ingestion/service.py::stage_status**, and **backend/app/datasets/workflow.py:58-267**.

Project status can summarize Dataset A needing attention while Dataset B has a valid Version. That is useful as an aggregate, provided Source/Dataset details say which item is affected. Project Workflow must not own mutable status for every Dataset. Stage Jobs/results should be scoped to the selected Dataset Version.

| Stage | Actual backend, input/output and persisted evidence | State and frontend |
|---|---|---|
| **Intake** | Selected upload or explicit configured-folder import. SourceService streams into staging, hashes, detects format, writes a recovery manifest, atomically finalizes an immutable original, and persists Source state. Resumable upload persists session/chunk metadata and enqueues source_upload; Worker reassembles/hashes/checks the chunks and finalizes Source. Workspace paths are Project scoped. | Real, partly asynchronous. SourceService.stage_status derives aggregate status from Source and upload records. Resumable upload supports cancel/recovery; synchronous upload is not a durable Job. Source integrity is separate: insert_receiving initializes unverified; mark_stored does not set ok or verified_at. No application writer from unverified to ok was found. Conversion independently rehashes bytes, but does not persist that as Source integrity status. |
| **Canonical** | One stored Source is converted. DatasetService.handle_conversion writes Raw Text and typed Parquet to attempt-specific staging, validates, profiles, rehashes the original, then publishes artifacts/Version. Existing Parquet is fully validated/referenced without rewrite. | Real Job with lease/progress/cancel/recovery. Workflow is Project aggregate with per-Source details. _is_valid_version checks metadata and row_count ≥ 1 without reading files; it trusts successful conversion Job as evidence of validation. |
| **Explore** | No query/preview execution API or tool registry. The Planner route takes Project + Dataset + Version and intent, reads saved minimized context, returns a deterministic proposal. It neither persists nor executes a plan. | Partial, planning-only. No Workflow provider means Explore remains not_started despite the Dataset Version page’s Plan an analysis panel. |
| **Profile** | DuckDB _profile scans typed Parquet and builds aggregate metrics. Existing Parquet inspection computes a PyArrow profile while batch-decoding. One dataset_profiles row is inserted with Version publication. | Baseline publication profile is real and displayed. Independent Profile stage is not. JobKind includes source_profile, but runner registers only source_conversion and source_upload. No profile API/handler/run lifecycle exists, so Profile correctly remains not_started. |
| **Quality** | Profile contains limited warning summary and intelligence context includes warning codes. No rules engine, Job, QualityResult table, API, or results UI exists. | Not implemented. Planner’s quality_review is only a proposal. |
| **Cleaning Proposal** | No proposal entity, API, Job, approval persistence, or derived artifact flow. | Workflow explanatory placeholder only; no data is changed. |

### Why the displayed sequence occurs

- **Intake done:** Source/session aggregate; not proof of integrity_status=ok. A stored Source can remain unverified.
- **Canonical done:** every stored Source must be covered by Versions passing the Canonical metadata validator, with no invalid publication, mismatch, unresolved latest failed conversion, or successful Job missing a valid Version.
- **Explore not started:** no Explore provider records Planner proposal or query execution state; current Planner is proposal-only.
- **Profile not started:** publication creates a baseline profile, but independent Profile execution is a different stage with no Job handler/API.
- **Quality and Cleaning Proposal not started:** no providers or persisted stage results exist.

**Recommendation:** Explore, Profile, and Quality should be scoped to the selected immutable Dataset Version. Cleaning proposals should point to a parent Version and produce a new immutable artifact/Version after approval. Project Workflow should summarize per-Dataset/Version results and provide drill-down.

## Part D — Data movement, storage, and recovery

### Source → Dataset Version flow

1. **Intake request:** POST /projects/{pid}/sources calls SourceService.receive_upload(); configured Local Import calls import_from_path() after explicit request. Large uploads use upload-session routes and are finalized by source_upload Job. See **backend/app/api/v1/sources.py:113-219**, **backend/app/api/v1/uploads.py**, **backend/app/ingestion/service.py:503-640**, **backend/app/ingestion/resumable_service.py:70-159,328-385,466-588**.
2. **Original staging:** _receive() creates a Source intent, streams bytes to Workspace staging and hashes incrementally via copy_stream_to_staging/copy_and_hash, detects format, checks a completion manifest, then atomically finalizes. Originals live under projects/{project_id}/originals/{hash-prefix}/{sha256}/{name}. Workspace constrains resolved paths under its root; stored originals are made read-only. A same-Project duplicate keeps a Source row but may reuse the existing stored path.
3. **Conversion input/prehash:** DatasetService.handle_conversion() requires a stored Source and hashes it in 1 MiB chunks, comparing against persisted size/hash. It uses attempt-specific staging under projects/{project_id}/staging/{job_id}/attempt-{fencing_token}. No complete source is loaded into Python; the application import boundary forbids Pandas.
4. **CSV/TSV raw stage:** DuckDB sniff_csv samples; read_csv with auto_detect=false, VARCHAR columns, strict_mode=true, ignore_errors=false writes Raw Text Parquet. The footer is checked for zero rows. A Python cursor then re-runs the same read_csv options and compares 8,192-row batches with Raw Parquet. This proves two reads with the same parser settings agree, not that those settings recognized every source logical record.
5. **Census, typed output and profile:** One aggregate DuckDB census query scans Raw Text Parquet for row count/null/empty/type-conflict counts. Typed Parquet is written from a full Raw Parquet scan using explicit casts. One aggregate query profiles typed Parquet. DuckDB local memory/thread/temp settings are configured. Python holds schema and aggregate results plus bounded identity batches, not a whole-file Pandas/Table.
6. **Validation and source recheck:** PyArrow ParquetFile.iter_batches(batch_size=8192) fully decodes raw and typed outputs; service compares row/column counts and raw string schema. Source is rehashed. Existing Parquet Sources are fully batch-decoded by PyArrow without rewrite and their zero-row footer is rejected.
7. **Publication:** output artifacts are hashed; publishing artifact records are inserted; staged files are moved/linked to Project artifact paths; one SQLite transaction marks them published and inserts Dataset, immutable Version, profile and intelligence context. Job completion is recorded afterward. dataset_versions, profiles and contexts have append-only triggers; published artifacts cannot be updated/deleted.

### Properties and limitations

- **Streaming:** source copy/hash and resumable assembly use bounded chunks; conversion uses DuckDB scans and PyArrow batch decoding. This is static code evidence, not a measured memory guarantee.
- **Original preservation:** original is separately stored read-only; conversion hashes before and after. Derived artifacts have separate Project-scoped paths.
- **Repeated I/O:** CSV conversion hashes Source before/after; sniffs; parses Source into Raw Parquet; parses Source again for Raw identity; scans Raw for census; scans Raw for typed output; scans typed for profiling; fully decodes both through PyArrow; and hashes outputs. This is multiple full passes, with expected I/O cost. No benchmark was run.
- **Profile timing:** DuckDB profile is computed before the subsequent PyArrow validation calls. Publication waits for both validations, source revalidation and artifact hashing, then stores Version + Profile together. Profile failure therefore fails the conversion rather than an independent profile run.
- **Cleanup:** attempt staging is removed by _remove_owned_directory. Failure cleanup examines publishing artifacts for a Project/Job and deletes a file only if resolved path, size and hash match. Worker startup calls recover_pending_artifacts(). Cleanup is best-effort; no filesystem/runtime recovery was exercised.
- **Fencing risk — static inference:** conversion cleanup is scoped to Project + Job, not fencing token/attempt. A stale handler catching JobLeaseLost calls _cleanup_pending_for_job(); if a replacement attempt has already registered its own publishing artifacts for the same Job, stale cleanup can inspect/delete those newer pending rows/files. Pending artifact schema has no attempt owner. Also, the final context.checkpoint() is just before publication, while publish_version does not recheck the current Job fencing token in its transaction. These races were not reproduced. Add attempt ownership and transactionally fence publication before relying on concurrent recovery.
- **Completeness risk — static inference:** raw identity verification reuses the same reader options. It cannot prove the parser consumed every source logical record. Zero-row output is currently rejected and workflow also rejects row_count < 1; neither catches a nonzero partial parse when both reads agree. Prior empty-Version incident details supplied in conversation were not re-read or independently verified here.

## Part E — Data Engineering acceptance coverage

Inspected tests show intended assertions, not passing results; none were executed in this task.

| Scenario | Existing inspected coverage | Missing coverage |
|---|---|---|
| One synthetic CSV → Dataset/Version | **test_csv_job_publishes_verified_immutable_version_and_privacy_context** | It is one Source/one Dataset. |
| Empty/malformed input does not publish | **test_empty_csv_fails_closed_preserves_source_and_cleans_attempt**, **test_zero_row_raw_parquet_is_rejected_by_default_policy**, **test_malformed_csv_fails_without_publishing_dataset**; workflow tests legacy zero-row Version invalid | Independent nonzero logical-record completeness. |
| 95 columns LF/CRLF, loan-sized CSV | **test_95_column_csv_preserves_all_rows_for_lf_and_crlf**, **test_nonempty_loan_data_sized_csv_still_publishes_version** | Synthetic tests do not establish real-source completeness. |
| TSV, NDJSON, existing Parquet | TSV and NDJSON conversion tests; **test_existing_parquet_is_validated_and_referenced_without_rewrite** | Explicit Dataset selection/history. |
| Cross-Project Dataset/Planner isolation | Conversion integration test requests another Project’s Version and Plan and expects generic 404 | Cross-Dataset isolation within the same Project. |
| Workflow-derived status | Canonical workflow tests cover empty/stored-only/duplicate/valid/invalid/active/failed/cancelled/retry/missing-result scenarios | Multiple named Datasets and per-Dataset stage states. |
| Job idempotency/events/lease/cancel | Job tests cover scoping, replay/snapshot, fencing, lease recovery, cancellation, races, concurrent creation | Conversion artifact cleanup fenced by attempt. |
| Resumable upload recovery | Resumable tests cover restart persistence, cancel, disconnect retry, worker cancellation, expiry | Dataset identity assignment during upload. |
| Profile/context privacy | Conversion tests inspect profile/context and check synthetic names/values/paths are absent from Planner response/context; DatasetVersion page test checks proposal-only behavior | Per-field classification and full provider/log/history boundary tests. |
| Two Datasets, each Version 1 | No explicit test found | End-to-end API/Job/Worker test with two Dataset IDs and independent numbering. |
| Same filename in different Datasets | No explicit test found | Verify distinct labels, IDs, Jobs and history. |
| Identical bytes as independent Datasets | Duplicate Source tests/count logic exist, but no two converted Datasets | Assert dedupe shares bytes only, not identity or Version. |
| New Source revision of existing Dataset | No API/service path found | Explicit Dataset+Source binding and Version increment. |
| Reprocess same Source; failed→successful retry | Related idempotency/Job behavior tested separately | End-to-end same Dataset v1→v2 and new-key retry after failure. |
| Independent ProfileRun | No Job handler/API | Full scan, algorithm/config identity, retry, recovery, version isolation. |
| No full-dataset Pandas materialization | Static import-boundary rule in pyproject forbids Pandas | Add conversion architecture guard and measured bounded-memory target test. |
| Artifact/lineage consistency | Workflow tests exercise manifest mismatch/missing metadata and publication-failure cleanup | Database-level same-Project mismatched Source/Job/Artifact tests and stale-attempt race tests. |

## Part F — Agent Planner v1 readiness and privacy

### Existing capabilities

- **Selected Version authorization:** POST /projects/{pid}/datasets/{did}/versions/{vid}/plans takes all three IDs. PlannerService reads intelligence context by Project/Dataset/Version, verifies IDs match, and returns generic not-found for an out-of-scope Version.
- **Versioned minimized context:** publication stores dataset_intelligence_contexts beside the Version. It contains IDs, dimensions, generated column refs, logical types, null percentages, coarse cardinality, warning codes, lineage IDs, resource flags and privacy declarations. It omits source/file names, paths, column names, raw values, examples and rows. Construction is in **DatasetService._intelligence_context()**; schema is **backend/app/planner/models.py**.
- **Deterministic proposal:** **PlannerService._propose()** maps simple intent terms to templates. ProposedTool IDs are a literal allowlist and availability is proposal_only_not_executed. Plan declares not executed and approval required.
- **No model or tools:** system info declares llm_mode off. ADR-0006 says no LLM, remote, or embedding calls in this slice. There is no model client, embedding store, query executor, or remote fallback.
- **Frontend:** DatasetVersionPage loads the route-selected Version and posts intent to the planning-only endpoint. It renders the returned plan in component-local state; refresh loses it. No persisted Plan or approval endpoint exists.

### Readiness verdict

**Ready only for a deterministic, proposal-only metadata Planner demonstration. Not ready for an LLM-backed Planner relied on for engineering decisions or execution.** Before an LLM consumes context, close Version completeness and lineage gaps, make selection explicit, test authorization and privacy projection, and implement a local-only provider with no fallback if model use is included in v1. Validate model output against a strict schema and keep it proposal-only.

### Required privacy boundary

1. Conversion, profiling, quality and query execution remain local; do not add LLM calls to ingestion/conversion.
2. Dataset Intelligence Context is the only potential model boundary, with schema/policy versions and explicit allowlist/projection. A Pydantic shape alone is not a sensitivity policy.
3. Classify columns and metadata; default-deny names, category distributions, rare values and detailed stats unless approved. Current generated column refs are preferable to names.
4. Exclude raw/sampled rows, cell values, file fragments, rejected records, parser excerpts, exception text, paths and row-level embeddings from payloads/logs/memory/RAG by default.
5. Tools must be typed, allowlisted and local against the authorized Project/Version; no arbitrary path, DB connection or raw SQL. Enforce time/memory/row/output limits.
6. Local provider is default. Remote provider needs explicit opt-in and a reviewed sharing policy. Routing must fail closed, never silently fall back.
7. Audit context classes/tools/provider policy without recording sensitive rows. Test every serialization/provider/log/history boundary.

Independent Profile/Quality/cleaning execution can follow a proposal-only Planner if its current context is enough. Local query execution, tool registry, preview, approval persistence, Agent memory/RAG, remote models and Data Science/ML are separate later work.

## Part G — Prioritized implementation sequence

These are proposals only. No code, migration, API, frontend or tests were changed.

| Priority | Goal and likely areas | API/data impact and measurable acceptance | Dependencies/parallel work |
|---|---|---|---|
| **P0-A Conversion correctness** | **backend/app/datasets/conversion.py**, datasets/service.py, conversion/workflow tests | Establish independent bounded-memory logical-record completeness supporting quoted multiline fields. Fail closed on count/identity mismatch before profile/publication. Retain zero-row rejection for delimited/NDJSON/existing Parquet. Synthetic acceptance: empty/header-only fail; multiline, preamble/comment and parser edge cases produce expected counts; partial parse cannot publish. | First. Needs a focused experiment to choose an independent CSV record counter; physical newline-byte count is insufficient. No real source required. |
| **P0-B Lineage/fencing integrity** | New migration; datasets/repository.py and service.py; jobs/service.py and worker.py; concurrency/recovery tests | Add DB constraints for Dataset↔Version↔Source↔Job↔Artifact lineage, current fencing check inside publication transaction, and pending-artifact owner token. Acceptance: mismatched same-Project links rejected; stale worker cannot publish; stale cleanup cannot remove new attempt artifacts; restart cleanup preserves published artifacts. | Migration design may proceed alongside P0-A; implement only after schema/backfill review. |
| **P1 Explicit Dataset identity** | migrations; datasets models/repository/service/API; Project/Sources/Dataset UI | Create named Dataset explicitly and list/detail it. Keep Source upload distinct. Acceptance: two named Datasets; same filename or identical content remains separate when selected; dedupe only shares immutable bytes. | Depends on migration/backfill decision; backend contract and UI route planning can run in parallel. |
| **P1 Version history/revision** | Job schema/service/API; dataset API; Dataset UI | Conversion request targets Project + Dataset + Source; add Version collection/history and explicit latest selection. Acceptance: separate Datasets each v1; same Dataset with new Source v2; same-key replay; new-key retry; wrong Dataset/Source rejected. | Depends on explicit identity and P0-B constraints. |
| **P2 Workflow scope** | projects/workflow/models, datasets/workflow, API contract, Workflow/Dataset UI | Keep Project aggregate; expose per-Dataset/Version state and Jobs. Acceptance: Dataset A failure does not change Dataset B’s status while Project summary aggregates both. | Depends on P1 identity; frontend work parallel after contract. |
| **P2 Independent ProfileRuns** | New profile Job/service/repository/migration/API; worker; Version UI/Workflow | Job targets Dataset Version; immutable result stores algorithm/config/status/times/error. Acceptance: full Parquet scan, retry/recovery; profiling never creates Version; no raw values in logs/events/context. | Depends on Version-scoped Job conventions. Not required for current proposal-only Planner if stored baseline context suffices. |
| **P3 Explore execution** | New typed tool registry/query executor/API/UI | Allowlisted local declarative queries on selected Version; row/time/memory/output bounds. Acceptance: cannot access another Project/Version or issue arbitrary SQL/path; bounded output. | After identity, authorization and privacy policy; do not merge with model integration. |
| **P3 Quality results** | Quality service/models/migration/Job/API/provider/UI | QualityResult scoped to Version/ruleset with deterministic finding codes. Acceptance: synthetic checks, retries, no row-value errors, Dataset isolation. | Can parallelize with Profile after shared Version-scoped Job contract. |
| **P4 Cleaning proposal** | Proposal entity/Job/API/UI and later immutable transform | Store proposal against parent Version; review/approval; output is new artifact/Version, parent unchanged. Acceptance: rejecting proposal has no data effect; approval preserves lineage. | Requires a decision: same Dataset new Version or separate derived Dataset. Do not implement cleaning execution with proposal UI. |
| **Cross-cutting P0/P4 Privacy + local model** | Planner schema/service/provider config/client/logging/tests | Versioned allowlist/classification projection; local default; remote opt-in gate; no fallback; strict plan response validation. Acceptance: payload tests prove no raw row/value/file/path reaches provider; remote not contacted by default. | Must agree on context policy before expanding fields. Current deterministic Planner can continue without LLM. |
| **P5 Persisted plans and approval** | Planner migration/models/API/UI; executor later | Persist plan with exact Dataset Version/context/policy version; separate approval state. Approval does not execute until execution is independently built/approved. | After provider and tool contracts. No Agent orchestration, RAG or ML in earlier milestones. |

### Safe parallelization

- Independent logical-record completeness design and lineage/fencing review can proceed separately; migration implementation waits for both contracts.
- Dataset API contract and UI route/data needs can be designed in parallel; frontend mutation code waits for explicit identity semantics.
- Profile and Quality implementation can share the Version-scoped Job/result convention, then develop their rules separately.
- Tool execution, model provider, approval and memory work must not precede data-integrity, identity, privacy and authorization gates.

## Unresolved questions and limitations

1. Historical HEAD is the Phase 1B commit; much of the audited Phase 2 source is untracked, with many other tracked modifications. Independent review must use the full working-tree patch, not HEAD alone.
2. No runtime DB, Source, artifact, browser, service, test suite or benchmark was examined. Conversation-supplied empty-Version incidents were not independently revalidated.
3. No tests, lint, typecheck, API request, conversion or performance benchmark was executed; test assertions above are inspected only.
4. Decide whether the initial Version must accept one Source or multiple inputs. The smallest safe first slice is one selected Source per Version with complete provenance; multi-input derivation should be later explicit lineage.
5. Define Source integrity_status: intake hash, periodic verification, or external expected-digest comparison. Code hashes during intake and conversion but no application writer sets unverified→ok; Canonical allows unverified and blocks mismatch.
6. Define how source-bound existing Dataset IDs and old/queued Jobs map during a forward-only migration.
7. Establish an independent CSV logical-record completeness check with quoted-multiline support before trusting nonzero row counts.
8. Make cleanup attempt/fencing-scoped and reconcile crash states before operating multiple workers in one workspace.
9. Decide whether Planner v1 persists proposals and approvals. Current plan requires approval in its response but has no approval endpoint/table and disappears on page refresh.

## Audit boundary and changed files

This audit did not modify source, tests, migrations, API contracts, frontend files, configuration, Git index, runtime state, databases, artifacts, or services. The only authorized output is this report. Existing dirty changes were preserved; working-tree findings must not be attributed to historical HEAD without including those changes.
