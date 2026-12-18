# X-AgenticDB Architecture Baseline — Revision 2 Revalidation

Captured 2026-12-18 from the current Phase 2 working tree. This is an evidence baseline, not an architecture approval or implementation plan.

## Scope and method

Static source, tests, migration SQL, OpenAPI, and generated TypeScript declarations were inspected. No tests were run. No application service, Worker, frontend process, database, runtime workspace, dataset, or artifact was accessed. The package contains the current working-tree bytes for every source entry; the manifest distinguishes committed files from dirty-tree content.

The active implementation tree is identified by branch and commit below. Its local absolute path is deliberately omitted from this portable report. The separate canonical checkout is not the implementation baseline.

## Baseline identity and Git state

- Active Phase 2 branch: `codex/xagenticdb-development`
- Active HEAD: `d53e831aa8a705bb1ab2d03f0f57ff0edc96430c`
- Cited comparison revision: `5339149557db0f25898f454ee1a113cdd4086849`
- `merge-base(5339149, HEAD)`: `5339149557db0f25898f454ee1a113cdd4086849`
- `rev-list --left-right --count 5339149...HEAD`: `0 1`; HEAD is a direct child of 5339149.
- The only committed change between those commits is `backend/tests/integration/datasets/test_version_deletion.py` (+92 lines), commit `test: cover stale dataset deletion authorization`.
- Current expanded status: 32 modified tracked files, 55 untracked leaf files, zero staged files, zero deleted files. The ordinary collapsed status view groups untracked directories; counts here use `--untracked-files=all`.
- The canonical E: checkout is separate: branch `feature/phase1b-immutable-source-intake`, HEAD `1edb584889e2ef92a18c63c66bfae1fbabca85c5`. It is not merged with or used as the implementation baseline.

The Revision 2 reference is untracked in the active tree and absent from both active HEAD and 5339149. Two local copies have identical SHA-256 `92f7a8a19a99ce64dbbe4e54b86a74e3af9ae83c034c30c3fd9f0360ac3830cd`; the package includes only `docs/architecture/product-architecture-understanding.md`. Because no tracked or archived pre-review copy/hash is available in this baseline, changes since Claude's copy cannot be established. The reference's §0.1 and §7.2 statements that d53e831 ancestry/status remained unknown are superseded by the local Git evidence above.

## Committed versus working-tree implementation

The Planner, Planner models/route, dataset workflow provider, job schema/runner core, and migrations 0001–0011 are tracked and clean at HEAD; they are therefore verified at both committed HEAD and the current tree. The one commit after 5339149 changed only the deletion regression test, not these architecture components.

The current dirty tree also contains a Source Original Purge implementation. Its migration 0012 and `source_purge_*` modules/tests are untracked; related Source, DatasetService, JobService, deletion service/API/GC, app/worker wiring, OpenAPI snapshot, frontend API contracts and generated TypeScript declarations are modified. These are working-tree-only evidence, not part of d53e831. Migration 0012 was inspected as a file only; no database was opened and no migration was applied. These changes add original-content availability/purge state and maintenance handling, but do not close Planner gaps G1–G11.

## Current architecture trace

### Source intake and preservation

Direct upload and local-path import are implemented in `backend/app/ingestion/service.py` and exposed through `backend/app/api/v1/sources.py`; resumable intake is in `backend/app/ingestion/resumable_service.py` and `backend/app/api/v1/uploads.py`. Source identity, status, integrity metadata and lineage are represented in `ingestion/models.py`, `ingestion/repository.py`, migration 0001 and upload-session migration 0004. Intake finalization/recovery and duplicate-content handling are covered by the integration tests in the manifest. Dataset Versions preserve source/job/artifact linkage under migrations 0003, 0005 and 0006. Original Source bytes are not the same object as typed Parquet output.

In the dirty tree only, source original availability is exposed as `original_content_state`; Job creation and conversion gate on availability. Migration 0012 adds durable purge operation/barrier state. The new purge processor is invoked through the existing deletion maintenance path in `backend/app/deletion/service.py` and `backend/app/jobs/runner.py`. This is not committed at HEAD and must be reviewed as dirty implementation evidence.

### Metadata, profiles, and context

There is no durable Source-level Discovery Report or evidence-class model. Existing fragments include format detection during intake (`ingestion/service.py`), CSV sniff/census in `datasets/conversion.py`, and Version profile generation in `datasets/service.py`. Profile and intelligence context records are persisted with the published Version by `DatasetRepository.publish_version` (`datasets/repository.py`; schema in migrations 0003/0006). This is post-conversion Version evidence, not pre-planning Source discovery.

`DatasetService._intelligence_context` currently emits project/dataset/version identifiers, dimensions, opaque column IDs, logical types, null percentages, cardinality classes, warning codes, and source ID lineage. It does not include raw rows/cell values, source name, filesystem path, or column names. This is an observed producer property, not a validated LLM egress boundary: no LLM provider call exists, and several context sections are free-form dictionaries.

### Planner and consumers

`PlannerService.create_plan(project_id, dataset_id, version_id, request)` loads a persisted Version context through a read-only unit of work and verifies the Project/Dataset/Version triple (`backend/app/planner/service.py`, `backend/app/datasets/repository.py`). The only plan route is POST `/projects/{pid}/datasets/{did}/versions/{vid}/plans` (`backend/app/api/v1/planner.py`). `_propose` uses small keyword/type rules and returns a proposal only; it does not call a model, persist a Plan, execute tools, or enqueue a Job. Models use closed `Literal` values for task/tool/provider and fixed privacy flags (`backend/app/planner/models.py`). `user_approval_required=True` is a response constant, not an approval record or enforced policy.

Frontend API/client contracts and the generated schema contain the plan operation; `DatasetVersionPage` invokes it through the dataset hooks. Project and Version workflow APIs are consumed by `WorkflowView`, `WorkflowStepper`, and `DatasetVersionWorkflowPanel`. Relevant OpenAPI snapshot and frontend declarations are included. This confirms the current contract surface; no live API calls were made.

### Workflow, jobs, conversion, and storage

`CanonicalDataWorkflowProvider` derives Project and Version workflow nodes from persisted Dataset, Source, Version, profile and Job evidence (`backend/app/datasets/workflow.py`). It provides useful workflow/read-model behavior, including an unavailable Plan node. It is not a separately versioned Readiness Gate contract enforced by Data Science endpoints; no Data Science execution API exists in the inspected route set.

Jobs are persisted with event history and lease/fencing fields (migration 0002 and `jobs/models.py`, `repository.py`, `service.py`). The Worker renews leases, observes cancellation, fences stale attempts and delegates recoverable work (`jobs/worker.py`, `jobs/runner.py`). Conversion remains one `source_conversion` Job; `DuckDBConversionEngine.run` and `DatasetService.handle_conversion` expose internal phases but there are no durable PlanStep records or Job-to-PlanStep links. DatasetVersion publication and profile/context writes are transactionally tied through `DatasetRepository.publish_version`; migrations 0005–0006 add fencing/lineage constraints, and migrations 0007–0011 implement DatasetVersion deletion authorization/barrier protections. No plan/approval tables, columns, foreign keys, or migration references occur in migrations 0001–0012.

`JobService` supports request-key idempotency. The database has a unique index for the idempotency scope, but no partial unique index or equivalent constraint for one active conversion per Source. Different request keys therefore are not proven to coalesce semantically identical active work. The existing Project writer lock protects execution/publication critical sections but is not an enqueue-level duplicate-plan policy.

## Gap revalidation G1–G11

| Gap | Current evidence and status | Assessment at HEAD and current tree |
|---|---|---|
| G1 — plan subject | `PlannerService.create_plan` and route require an existing Dataset Version triple. No Source-bound plan endpoint/type. | **Gap verified; not implemented.** Version-bound planning exists; Stage 1 Source-bound planning does not. Intake itself is deterministic and outside the Planner. |
| G2 — persisted Plan lifecycle | Plan returned directly; no Plan repository/table, versions, predecessor/supersession, evidence-set reference, or approval record in migrations 0001–0012. | **Not implemented.** |
| G3 — Discovery Report | Intake detection, conversion sniff/census and Version profiling exist, but no durable Source-level report with evidence provenance classes/projections. | **Partial fragments only.** |
| G4 — capability/provider extensibility | `ProposedTool`, task IDs, provider/privacy are closed literals; `JobKind` is three-valued (`jobs/models.py`, migration 0002). No capability registry or model provider abstraction/call. | **Not implemented; current schema is closed.** |
| G5 — PlanStep execution boundaries | Conversion is one `source_conversion` Job with internal phases in `datasets/conversion.py`; no pause/review boundary or PlanStep result linkage. `ConversionOptions` has only raw-text-first and fail-on-malformed policies. | **Not implemented.** |
| G6 — PlanStep-to-Job linkage | No Plan/Step/Approval schema or FK in migrations 0001–0012; current Job payload is not a constrained lineage relation. | **Not implemented.** |
| G7 — Approval and policy | No persistent approval record or enforcement service. `user_approval_required` is fixed true in the response model. | **Not implemented; owner policy unresolved.** |
| G8 — Readiness Gate | Persisted-evidence workflow derivation exists, and publication has integrity constraints. No named/versioned DS readiness evaluation enforced at a DS API boundary; no DS routes exist. | **Partially implemented workflow/readiness precursor; target gate not implemented.** |
| G9 — planner state store | No LangGraph/checkpoint implementation was found in the inspected app/migration surface; so no current two-store inconsistency is evidenced. | **Conditional risk, not a current defect.** If a checkpoint framework is chosen, authoritative Plan/Approval/evidence state still needs an owner decision on one durable source of truth. |
| G10 — concurrency/idempotency | Same-key request replay is supported. No active-conversion-per-Source unique constraint or cross-plan duplicate guard found. | **Partially implemented idempotency; duplicate-plan/conversion policy not implemented.** |
| G11 — model context privacy | Current producer minimizes fields and excludes raw values/names/paths, but the model accepts free-form dictionaries; there is no pre-send allow-list/validator because no model provider exists. | **Partial producer minimization; future egress boundary not implemented.** |

The classifications for G1–G8, G10 and G11 are verified against clean-at-HEAD code and remain true in the current tree. G9 is a conditional architecture concern; absence of a live checkpoint deployment was checked in inspected application and migration code only.

## Decisions/dependencies to close before AgenticAI-Planner implementation

1. Choose whether Source-bound and Version-bound plans are one Plan type with a discriminated subject or separate types, and define how a Source plan transitions to a resulting Version plan. This determines API identifiers, context/evidence links and migration shape (G1).
2. Define Discovery Report and evidence contracts (method/version, exact versus sampled/approximate evidence, scope, input digest, local full view and minimized model projection). This must precede planner context and revision semantics (G3/G11).
3. Define a versioned Capability Registry and typed tool input/output schemas, with authorization, side-effect, cost, privacy and reversibility attributes controlled by deterministic code. This is needed before Plan validation/approval classification or execution (G4/G7).
4. Define the local model runtime/provider interface and deterministic fallback contract. The context allow-list and pre-send validator must be designed before any model call; fallback/provenance and bounded retry rules must not change policy silently (G4/G11).
5. Define immutable Plan versions, evidence digest, predecessor/supersession and validation record. Then define Approval records bound to exact Plan digest and, if selected, step/evidence. Approval policy choices (granularity, timing, expiry, reapproval on revision, gated classes and cost threshold) remain owner decisions (G2/G7).
6. Define PlanStep execution state and explicit PlanStep↔Job relation, including when new evidence/failure/stale assumptions trigger Plan revision. Preserve existing Job lease/fencing/retry/cancel semantics rather than creating an independent execution lifecycle (G5/G6).
7. Decide idempotency and concurrency at both request and semantic Plan/Source/Version scopes: duplicate Plan requests, same-step retries, one or multiple active conversions, and uniqueness/coalescing. Existing idempotency keys do not answer these policy cases (G10).
8. Specify failure, retry, cancellation, worker crash/recovery, stale Plan and approval behavior for each step, and derive user-facing execution status from durable Plan/Approval/Job records. Keep quarantine review separate from Plan lifecycle as Rev2 requires.
9. Define a versioned readiness gate separately from planning/execution and identify the exact downstream endpoint/service that must enforce it for one immutable Version. If a graph/checkpointer is adopted, decide whether it is only a disposable cache over SQLite or whether a different single source of truth is justified (G8/G9).

## Owner decisions still open

The Revision 2 document itself lists: approval granularity/timing/revision/binding/expiry/gated classes/expense threshold; accepted local model runtime and quality/fallback presentation; provider release sequencing; unified versus separate Source/Version Plan subject; interaction between open quarantine review and Plan supersession; discovery byte/time budget and automatic versus requested tiers; and conversational-layer authority. These remain unselected here. This report makes no product choice.

## Evidence/package limitations

- This is a static source audit; no tests were run and no runtime state was inspected.
- Source entries are exact current working-tree files. The manifest records SHA-256 for package bytes and working-tree bytes, plus HEAD hashes for tracked files.
- Two synthetic test files were omitted because they contain user-shaped absolute Windows path sentinel literals: `backend/tests/integration/api/test_sources_api.py` and `backend/tests/integration/ingestion/test_upload_abort_cleanup.py`. No actual user path data was accessed. Other included tests use synthetic in-memory or temporary fixtures; no fixture data file is bundled.
- A synthetic test fixture in `backend/tests/integration/datasets/test_conversion.py` uses the filename string `loan_data.csv`; its CSV bytes are constructed inline by the test and are not included as a data file.
- The UI/UX blueprint, recovery and verification reports, AppData content, runtime files, caches, virtual environments, node_modules, databases and real datasets are not included.