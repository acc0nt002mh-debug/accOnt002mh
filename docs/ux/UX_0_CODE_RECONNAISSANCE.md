# UX-0 Code Reconnaissance

**Date:** 2026-12-12 (Africa/Cairo)

**Scope:** Read-only comparison of the supplied implementation specification with the current Phase 2 source tree.

**Disposition:** UX-0 report only. No UX-1 work was started.

## 1. Scope, authority, and evidence limits

The operative task is the user's pasted **“UX-0 Code Reconnaissance Against the 52-Screenshot Implementation Specification”**. It authorizes a read-only code/API/test/document review and creation of this one file. It explicitly prohibits application edits, test edits/runs, runtime/API activity, database access, data access, and Git state changes.

`the project worktree folder (2)\implementation.md` is the product/design reference. Its UX-1 through UX-8 roadmap describes future work; it does not authorize starting that work. The current report treats its severity labels, screenshot numbers, and stated visual observations as claims in the specification, not as independently observed evidence.

The actual 52 screenshot image files referenced in `implementation.md` were not present in the checked locations. A separate file named `job_diagnostics_privacy_review.md` was also not found in the checked attachments/Downloads locations. The existing `docs/ux/SCREENSHOT_REVIEW_MATRIX.md` and `docs/ux/PRIVACY_FINDINGS_VERIFICATION_2026-12-12.md` are useful prior notes, but neither substitutes for those missing inputs. Consequently:

- No current browser screenshot was captured or inspected.
- No visual symptom is independently marked “confirmed by screenshot” below. Screenshot IDs are the references used by the design spec.
- Code-level contradictions and current implementation behavior are assessed from source and tests only.
- The requested independent Claude privacy review findings cannot be mapped item-for-item because that source report is unavailable. Current privacy observations below are independently checked against selected current code paths, not a complete privacy audit.
- No runtime database, service, API, real dataset, source artifact, or Parquet file was accessed. No tests, builds, or benchmarks were run.

The report uses **Confirmed** for behavior directly established by current code/API contracts; **Unresolved** for claims that require missing screenshots, runtime/job records, or owner semantics; **Refuted by current code** only where the current implementation contradicts a claim. These are not claims about what was visible in the historical screenshots.

## 2. Verified worktree state

The selected worktree is:

`the project worktree`

Before this report was created:

- Branch: `codex/phase2-bigdata-pipeline`
- HEAD: `6429f1a47a54de9ca0b4522f73a03da2fd18dc9b`
- `git status --short`: 104 entries: 67 tracked paths modified and 37 untracked entries.
- `git diff --stat`: 67 tracked files, 11,614 insertions and 1,464 deletions.
- The requested report path did not exist.
- Root `AGENTS.md` was read; no nested `AGENTS.md` appeared in the worktree file search.

This is a materially dirty worktree containing the Phase 2 implementation and prior UX work. No existing path was overwritten, staged, reset, stashed, or removed. The status captured before this report was:

```text
 M backend/app/api/v1/deps.py
 M backend/app/api/v1/router.py
 M backend/app/api/v1/sources.py
 M backend/app/config.py
 M backend/app/ingestion/repository.py
 M backend/app/ingestion/service.py
 M backend/app/main.py
 M backend/app/projects/models.py
 M backend/app/projects/service.py
 M backend/app/projects/workflow.py
 M backend/openapi/openapi.json
 M backend/tests/conftest.py
 M backend/tests/integration/api/test_sources_api.py
 M backend/tests/integration/ingestion/test_upload_crash_injection.py
 M backend/tests/integration/storage/test_app_lifespan.py
 M backend/tests/integration/storage/test_migrator.py
 M backend/tests/unit/test_bind_loopback.py
 M backend/tests/unit/test_get_is_side_effect_free.py
 M backend/tests/unit/test_no_auth_artifacts.py
 M backend/tests/unit/test_openapi_snapshot.py
 M docs/dev-setup.md
 M frontend/src/api/client.test.ts
 M frontend/src/api/client.ts
 M frontend/src/api/contracts.ts
 M frontend/src/api/generated/schema.d.ts
 M frontend/src/api/queryKeys.ts
 M frontend/src/app/WorkflowStepper.test.tsx
 M frontend/src/app/WorkflowStepper.tsx
 M frontend/src/app/queryClient.ts
 M frontend/src/app/router.test.tsx
 M frontend/src/app/router.tsx
 M frontend/src/app/shell/ActivityBar.test.tsx
 M frontend/src/app/shell/ActivityBar.tsx
 M frontend/src/app/shell/ActivityButton.tsx
 M frontend/src/app/shell/AppShell.tsx
 M frontend/src/app/shell/SessionManagementModal.test.tsx
 M frontend/src/app/shell/SessionManagementModal.tsx
 M frontend/src/app/shell/SessionSwitcher.tsx
 M frontend/src/app/shell/Sidebar.tsx
 M frontend/src/app/shell/TopBar.test.tsx
 M frontend/src/app/shell/TopBar.tsx
 M frontend/src/app/shell/activityRegistry.ts
 M frontend/src/app/shell/useActiveSessionId.ts
 M frontend/src/app/shell/views/SessionsView.tsx
 M frontend/src/app/shell/views/WorkflowView.tsx
 M frontend/src/app/theme.test.ts
 M frontend/src/components/QueryBoundary.test.tsx
 M frontend/src/components/QueryBoundary.tsx
 M frontend/src/features/home/ArchivedSessionRow.tsx
 M frontend/src/features/home/ArchivedSessionsPanel.tsx
 M frontend/src/features/home/CreateSessionForm.test.tsx
 M frontend/src/features/home/CreateSessionForm.tsx
 M frontend/src/features/home/HomePage.tsx
 M frontend/src/features/projects/ArchivedBanner.tsx
 M frontend/src/features/projects/NextStepCard.tsx
 M frontend/src/features/projects/SessionOverviewPage.tsx
 M frontend/src/features/projects/hooks.ts
 M frontend/src/features/sources/ImportPathDialog.tsx
 M frontend/src/features/sources/SourceTable.test.tsx
 M frontend/src/features/sources/SourceTable.tsx
 M frontend/src/features/sources/SourceUploader.tsx
 M frontend/src/features/sources/SourcesPage.test.tsx
 M frontend/src/features/sources/SourcesPage.tsx
 M frontend/src/features/sources/hooks.ts
 M frontend/src/index.css
 M frontend/vite.config.ts
?? AGENTS.md
?? backend/app/api/v1/datasets.py
?? backend/app/api/v1/jobs.py
?? backend/app/api/v1/planner.py
?? backend/app/api/v1/uploads.py
?? backend/app/datasets/
?? backend/app/ingestion/resumable_models.py
?? backend/app/ingestion/resumable_repository.py
?? backend/app/ingestion/resumable_service.py
?? backend/app/jobs/
?? backend/app/planner/
?? backend/app/storage/migrations/0002_jobs.sql
?? backend/app/storage/migrations/0003_datasets.sql
?? backend/app/storage/migrations/0004_upload_sessions.sql
?? backend/tests/integration/api/test_canonical_workflow_api.py
?? backend/tests/integration/datasets/
?? backend/tests/integration/ingestion/test_resumable_upload.py
?? backend/tests/integration/jobs/
?? backend/tests/unit/test_conversion_parser.py
?? backend/tests/unit/test_job_diagnostics.py
?? docs/decisions/ADR-0005-persistent-jobs.md
?? docs/decisions/ADR-0006-dataset-privacy-boundary.md
?? docs/ux/
?? frontend/src/api/querySync.test.ts
?? frontend/src/api/querySync.ts
?? frontend/src/app/queryClient.test.ts
?? frontend/src/components/DisclosureDialog.tsx
?? frontend/src/components/ModalDialog.tsx
?? frontend/src/features/datasets/
?? frontend/src/features/projects/NextStepCard.test.tsx
?? frontend/src/features/sources/DatasetVersionProgress.test.tsx
?? frontend/src/features/sources/DatasetVersionProgress.tsx
?? frontend/src/features/sources/ImportPathDialog.test.tsx
?? frontend/src/features/sources/LargeSourceUploader.test.tsx
?? frontend/src/features/sources/LargeSourceUploader.tsx
?? frontend/src/features/sources/SourceConversionPanel.tsx
?? frontend/src/features/sources/SourceIntakeDialog.tsx
```

The status inventory is from the pre-report check. This report is the only new file created by this task; the pre-existing `docs/ux/` content and all other dirty paths remain in place.

## 3. Executive summary

The current implementation already has a functioning Project-centered shell, unified Sources intake, direct and resumable upload routes, persistent Jobs with SSE replay, deterministic conversion-time profiling, a persisted Dataset Intelligence Context, and a deterministic local planner. Those capabilities and the privacy boundary in ADR-0006 should be preserved.

The highest-confidence code findings are:

1. **F-01 is a real presentation ambiguity, but not evidence that a Job re-enters `queued`.** The backend recovers expired running work as recovered work; it does not normally transition a running Job back to queued between phases. The progress component can render a remembered current stage and “Waiting for a Worker” together when the current Job state is queued.
2. **F-03 needs terminology more than a wholesale status rewrite.** The Canonical Data provider maps an active conversion to `running` and a stored source awaiting an explicit conversion to `not_started` plus a `canonical_not_started` reason. Global `needs_attention` is derived from recorded failures, mismatches, invalid metadata, and uncovered cancellations/successes. Missing providers still default planned stages to `not_started`.
3. **F-04 is a product-definition decision.** A deterministic profile is generated and persisted during publication, while Workflow explicitly describes Profile as a separate operation. There is no contradiction if those mean distinct things, but the UI must explain that distinction consistently.
4. **F-06 has a code-level count semantics issue.** `DatasetService.project_counts()` counts all `dataset_versions` rows, and `main._ProjectCountsProvider` assigns that value to a field named `valid_versions`. The stricter Workflow validator uses `_is_valid_version()`. A particular screenshot's “first conversion became Version 2” cause remains unresolved without its job/version history.
5. **F-08 can show “may be out of date” during ordinary idle time.** `QueryBoundary` shows its stale banner whenever `query.isStale` after a 30-second stale time, if not fetching and not in refetch error. This does not prove how often it appeared in the historical capture.
6. Project Overview omits active operation details even though it fetches Workflow data. The Source table always renders a Previous Page button, including when disabled on the first/only page. Project search is a client-side filter of at most the loaded page (50 by default).
7. The shell retains the earlier intrinsic-width safeguard (`.app-shell__workspace { min-width: 0; }`), but CSS still gives its direct children automatic vertical margins, which can center short pages. Actual visual impact requires a safe synthetic browser review, not static inference.
8. Performance findings are mostly **measurement hypotheses**. The code shows polling plus per-active-Job SSE, one DOM row per Source (default page size 50, API accepts up to 200), an all-column schema table, and pretty-printed whole-profile JSON. No current performance baseline or request/paint trace was obtained.
9. Current diagnostics code uses a qualified exception class and omits exception text in the dedicated Job failure payload, but ingestion still has `logger.exception` call sites that emit tracebacks. Event field validation is at the JobService boundary, not `JobRepository.append_event`. The referenced standalone privacy report is missing; system-wide privacy cannot be certified from this review.

## 4. Six critical operational questions

### Q1 — Can a Job legitimately re-enter `queued` between stages? What does the screenshot mean?

**No normal phase transition back to queued is present in the inspected backend path.** In `backend/app/jobs/repository.py`, `claimable()` selects queued Jobs and expired leased Jobs in running/cancel-requested states. `claim()` changes a queued Job to running; expired work is claimed as recovery, preserving the non-queued state. `JobService.claim_next()` emits `job.started` for queued work and `job.recovered` for recovered work. Phase changes are recorded through `JobExecutionContext.report_phase()` / `JobService.report_phase()` and progress events.

The authoritative lifecycle state is the Job row/API `JobOut.state`. `progress_json` and the durable event history supply stage/phase/progress detail; they are not a separate stage state machine that independently owns the Job lifecycle. `JobRepository._record()` assembles a Job API snapshot from the row and latest relevant event metadata.

The frontend does combine a Job snapshot with SSE-derived phase history in `DatasetVersionProgress.tsx`, but it does not simply combine two independent HTTP queries for “Job” and “stages.” It can display a current/remembered stage and the queued-state waiting message at the same time (`Current: …` and `Waiting for a Worker.`). That is a confirmed UI ambiguity; it does not establish a backend requeue or prove that the historical “Infer schema” was the next stage. Current Job state must decide whether a phase is active. A stale last phase while queued should be described as previous progress/next work, not as current execution.

**Smallest safe UX-1 slice:** a shared pure Job presentation selector that takes the current Job state plus persisted progress/event phase and returns one consistent label in Sources, Workflow, and Job details. When queued, show queued/waiting and optionally “last completed” or “next” only if event ordering proves it. Keep the API unchanged unless a focused contract test finds it omits necessary ordering data.

### Q2 — Upload controls during finalization

`SourceIntakeDialog.tsx` selects direct versus resumable upload from the runtime `system/info` `limits.max_upload_bytes`; this is a capability the server advertises. The file is a separate Source per upload. `LargeSourceUploader.tsx` persists a session ID and selected-file metadata in project-scoped local storage, fetches saved session/Job state on mount, and uses upload-session/Job APIs for resume. Its mount effects are reads; they do not submit chunks or finalize automatically. Submission/finalization is user-initiated. Chunk progress is based on server-acknowledged chunks/bytes, not an ETA.

Backend `UploadSessionService.finalize()` transitions an active session to finalizing and enqueues an upload Job. Cancellation in `cancel()` is phase-sensitive: an active incomplete session can be cancelled directly; a finalizing session requests cancellation of its Job and can remain cancel-requested until the worker cooperates. The source is assembled/hashed by the worker before it is stored. The UI should therefore use this control matrix:

| Backend-confirmed phase | Valid primary controls |
|---|---|
| Active session with missing chunks | Select/reselect matching file; resume/continue missing chunks; cancel the session |
| Finalizing with queued/running upload Job | Show finalizing and real Job progress; do not offer Resume; request cancellation only if the Job API accepts it; allow closing the dialog while durable work continues |
| Cancel requested | Show cancellation pending; no resume or duplicate finalize; keep state until terminal result |
| Succeeded / Source stored | Show stored completion; no resume/cancel; clear transient selection or begin a new explicit upload |
| Failed / cancelled / expired | Show terminal outcome; no resume against a terminal session; offer a new explicit intake with a new idempotency identity |

Current gap: the `Resume upload` label is based on the saved session and `!sourceReady`; it can remain visible during finalization even when `busy` disables the button. The dialog parent also prevents close while its activity callback reports busy, which can trap the user in a view of durable work that should be allowed to continue in the background. Existing `LargeSourceUploader.test.tsx` covers retries, chunk upload, finalization, accepted bytes, hash validation, and cancellation, but the complete phase/control matrix needs explicit tests.

### Q3 — Workflow “Needs Attention” and source awaiting action

Workflow is computed, not a separate user-edited workflow-state record. `ProjectService.workflow()` invokes a `WorkflowAggregator`; `main.py` wires `SourceService` and `CanonicalDataWorkflowProvider`. The canonical provider reads Project Sources, Dataset Versions, artifacts and conversion Jobs through a read-only DB unit of work, then checks persisted metadata consistency.

For one source, the current provider assigns an active conversion `running`; a stored source with no valid Version and no latest conversion `not_started` with `canonical_not_started` and an actionable Sources route; failed conversion, integrity mismatch, invalid publication metadata, or uncovered cancelled/successful Jobs can produce `needs_attention`. Global `needs_attention` can be triggered by any unresolved problem in the project-level counters. Thus the spec’s claim that an ordinary waiting Source or active conversion is itself mapped to `needs_attention` is **refuted by the current source logic**. A historical project could still be globally `needs_attention` for another unresolved record; without runtime data the screenshot cause is unknown.

Missing providers are defaulted to `not_started` by `WorkflowAggregator`; that is an API semantics choice, not evidence the capability exists. UX should distinguish “Waiting for you” and “Not available yet” in presentation, but avoid adding new status enum values without deciding whether they belong in the shared API contract.

### Q4 — Does Workflow Profile mean the same thing as the Version page profile?

Conversion creates a `ConversionReport` including profile metadata; `DatasetService.handle_conversion()` passes it into `DatasetRepository.publish_version()`, which inserts `dataset_profiles` in the same transaction as the Dataset Version. The Version detail API returns the profile with the Version. This is a conversion-time deterministic profile, not evidence of a separate Profile Job.

There is no `Profile` workflow provider wired in `backend/app/main.py`; the aggregator defaults it to `not_started`. `WorkflowStepper.tsx` explicitly says the baseline profile written during publication does not complete its **independent** Profile stage. Therefore the contradiction is resolved by the present UI’s explicit semantics if Profile is intended as a later independent operation. What remains unresolved is the product definition: whether users expect the conversion-time profile to count as that stage. Do not silently mark Profile done. Either keep “Independent Profile” and label the Version block “Conversion-time profile,” or define a separately persisted profiling operation whose result completes the stage.

### Q5 — Why Version 2 / counts of 2?

`DatasetRepository.publish_version()` is idempotent for the same Job via `version_for_job()`. A new conversion Job can create a new immutable Version; the version number is derived from the existing maximum plus one. The conversion API uses an idempotency key, and the frontend mutation persists/reuses its key for transport retries; a later explicit conversion can have a new key and validly make another Version.

There is one confirmed naming/count mismatch: `DatasetService.project_counts()` counts every row in `dataset_versions`; `main._ProjectCountsProvider` assigns it to `ProjectCounts.valid_versions`. By contrast, `CanonicalDataWorkflowProvider._is_valid_version()` performs stricter consistency checks. `DatasetRepository.list_datasets()` also reports `COUNT(v.id)` rather than a validity-filtered count. These counts do not prove the rows are valid in the same sense as Workflow’s “valid Version.”

The screenshots’ alleged “first conversion” and changing KPI cannot be tied to actual Jobs or Versions without the runtime records, which are out of scope. It is **unresolved** whether there were two explicit Jobs, a retry with a new idempotency key, a count issue, or a UI timing issue. Do not assume version numbers start at 1 for a user’s first visible attempt if hidden/previous Versions exist.

Recommended: align `valid_versions` with the same validation predicate used by Workflow (or rename the field if it truly counts published rows); add a Dataset Version history/list API and UI so numbering and counts are explainable. Regression tests should cover same-Job publication replay, two distinct Job publications, invalid metadata exclusion, Project counts, and frontend idempotency-key reuse. A new API contract is needed for a Versions list; the count semantics correction should preserve or explicitly version the existing `ProjectOut.counts` contract.

### Q6 — Is Explore available?

`WORKFLOW_STAGES` includes `explore`; no stage provider is wired for it. `WorkflowAggregator` returns `not_started` for provider-less stages and picks the first not-done stage as `next_stage`. `NextStepCard` displays this stage and a note if it has no route. The current Dataset Version page exposes a deterministic Planner form, but it does not execute queries or data tools. Dataset API routes expose Dataset listing and Version detail only; no Explore/query-execution API was found. Therefore Explore is not ready as an executable next stage. Keep the planner as a proposal-only capability; mark Explore as unavailable or gate it until a local, authorized, bounded query executor and its contract exist.

## 5. Finding-by-finding map F-01–F-26

In the “screen evidence” column, `spec-only` means the listed screenshot reference and its `[C]` label came from `implementation.md`; its image was not available for this review. **Code confirms** means the behavior/contradiction itself follows from source. No row claims a fresh browser observation.

| ID / priority | Spec screenshot reference; visual confirmation | Current code, state/query/API, and existing tests | Root-cause assessment; smallest safe next step; contract/test needs |
|---|---|---|---|
| **F-01 P0** queued Job with old stage progress | `024458`, `025330`; spec-only. | Backend: `jobs/repository.py::claimable/claim`, `jobs/service.py::claim_next/report_phase`, `jobs/worker.py::JobExecutionContext`. UI: `SourceConversionPanel.tsx::progressText`, `DatasetVersionProgress.tsx` (Job snapshot + SSE phase reducer). Tests: `DatasetVersionProgress.test.tsx`, `WorkflowStepper.test.tsx`. | **Confirmed UI ambiguity; backend re-queue theory refuted by current normal claim/recovery path.** Queued can coexist with remembered phase text. UX-1: shared Job presenter; stage is not “Current” while Job state is queued. No contract change initially. Extend unit/component tests for queued-with-previous-phase, running, recovered snapshot, terminal events and same label across views. |
| **F-02 P0** Resume during finalization | `024807`; spec-only. | `LargeSourceUploader.tsx`, `SourceIntakeDialog.tsx`; localStorage restore + session query + Job SSE; `UploadSessionService.finalize/cancel`; tests `LargeSourceUploader.test.tsx`, `SourcesPage.test.tsx`. | **Confirmed by render conditions.** `Resume upload` may remain the label during finalizing; disabled state depends on busy status. The parent can block closing while durable finalization runs. UX-1: phase-to-control selector; no resume at finalizing/terminal, allow close without cancelling durable Job. No API change if current session/Job states suffice. Add tests for every state in the control table above, project switch, refresh, and terminal recovery. |
| **F-03 P0** Needs Attention for waiting/running work | `024820`, `024828`, `024847`, `024859`, running comparison `025013`; spec-only. | `datasets/workflow.py::CanonicalDataWorkflowProvider.stage_status`; `projects/workflow.py::WorkflowAggregator`; `main.py` provider wiring; `WorkflowStepper.tsx`, `NextStepCard.tsx`. Tests `test_project_workflow_api.py`, `test_canonical_workflow_api.py`, `WorkflowStepper.test.tsx`. | **Ordinary waiting/active misclassification refuted by current per-source provider.** Active is running; waiting stored Source is not_started + explicit reason/action. Project-level issues may still set global Needs Attention. UX-1: translate expected waiting and unavailable stages without hiding recorded issues. API enum change only if status itself must be shared; add aggregate and per-source counter fixtures, history edge cases. |
| **F-04 P0** Profile Not Started alongside profile shown | `024551`, `024626`; spec-only. | `DatasetService.handle_conversion`; `DatasetRepository.publish_version`; `dataset_profiles`; `DatasetVersionPage.tsx`; no Profile provider wired in `main.py`; stage copy in `WorkflowStepper.tsx`. Tests `test_conversion.py`, `DatasetVersionPage.test.tsx`, `WorkflowStepper.test.tsx`. | **Code confirms two different semantics, not a runtime inconsistency:** conversion-time profile exists; Workflow Profile is currently explicitly independent and unavailable. Owner must keep that distinction or redefine it. Minimal copy: “Conversion-time profile” and “Independent Profile — not available yet.” Separate Profile Job/result API and DB entity only if the product wants an independent operation. Test both semantics, no fake completion. |
| **F-05 P1** Source “Not checked” vs integrity stages | `024509`, `024828`, `024807`; spec-only. | `SourceOut` integrity fields in source models/contracts; `SourceRepository.insert_receiving/mark_stored`; `SourceService` and resumable assembly; conversion integrity check/revalidation in `DatasetService`; `SourceTable.tsx::integrityLabel`; upload success copy in `SourceUploader.tsx`. Tests `test_sources_api.py`, `test_upload_hash_equality.py`, resumable and conversion tests. | **Confirmed semantic distinction.** Chunk SHA checks, whole-file SHA recorded on intake, conversion-time pre/post source hash checks, and Parquet validation are different facts. Conversion hash checks do not update persisted `integrity_status/verified_at`; current table can remain “Not checked” after conversion. Do not merge them. Clarify UI as recorded checksum vs conversion recheck; if durable verification is to be shown, add method/timestamp contract and test state transitions. |
| **F-06 P1** Version number/count seems to skip or duplicate | `024519`, `024535`, `024648`, `024712`; spec-only. | `datasets/repository.py::publish_version/list_datasets`; `datasets/service.py::project_counts`; `main.py::_ProjectCountsProvider`; `datasets/workflow.py::_is_valid_version`; `jobs.py::create_source_conversion`; Sources `SourceConversionPanel`. Tests `backend/tests/integration/datasets/test_conversion.py`, `backend/tests/integration/jobs/test_jobs.py`, `SourcesPage.test.tsx`, `DatasetVersionPage.test.tsx`. | **Count semantic defect confirmed:** total version row count is labelled `valid_versions`, unlike Workflow’s consistency validation. Screenshot’s particular cause remains unresolved. Align count semantics; add paginated Version history. Tests: same Job idempotent, distinct Jobs produce distinct numbered versions, invalid Version excluded, exact count, duplicate POST same idempotency key returns same Job. Count field contract should keep meaning or be renamed deliberately; history requires new read API. |
| **F-07 P1** Explore says Not Started / no blockers / dead end | `024657`, `024712`; spec-only. | `projects/workflow.py::WORKFLOW_STAGES/WorkflowAggregator`; `WorkflowStepper.tsx::stageCopy`; `NextStepCard.tsx`; dataset API routes in `backend/app/api/v1/datasets.py`; deterministic planner in `features/datasets/DatasetVersionPage.tsx` and `backend/app/planner/`. Tests `WorkflowStepper.test.tsx`, `NextStepCard.test.tsx`, planner API tests. | **Unavailable execution confirmed.** Planner proposal is not Explore execution. Current Next Step can choose provider-less Explore and has only explanatory “no available action” copy. Mark unavailable or skip in “next actionable step”; no execution API today. A future local tool/query contract and authorization/rate/resource limits are required. |
| **F-08 P2** Stale banner during healthy idle time | `024657`, `024859`, `024908`; spec-only. | `frontend/src/components/QueryBoundary.tsx`; default QueryClient stale time 30 seconds in `app/queryClient.ts`; covered by `QueryBoundary.test.tsx`. | **Code confirms a stale-age banner path** after `query.isStale` and no fetch/refetch error; it may appear in a healthy idle view. Existing tests intentionally cover stale cached Workflow. Whether the screenshot was healthy is unverified. Change only after choosing policy: distinguish stale age from failed sync, show timestamp/last success, or gate to failed refetch. Tests for healthy aging, active fetch, failed refresh, recovery and cached content. No API change. |
| **F-09 P1** Activity/sidebar context and duplicate Project navigation | `024316`…`024617`; spec-only. | `AppShell.tsx`, `ActivityBar.tsx`, `Sidebar.tsx`, `SessionsView.tsx`, `TopBar.tsx`, `SessionSwitcher.tsx`; 40px Activity Bar, Projects view and Workflow view; search fetches active Projects with limit 50 and filters loaded names. Tests `ActivityBar.test.tsx`, `router.test.tsx`, `TopBar.test.tsx`. | **Navigation duplication is code-confirmed; label clipping/contrast is not visually rechecked.** Header switcher plus sidebar Projects view are two entry points; label CSS permits wrapping/anywhere at 40px. UX-2: one contextual navigation model and no-wrap accessible labels. Search scope should remain explicit or be server-backed. Tests route state, active Project, keyboard/screen-reader names, widths/scrim. No backend contract unless server search/pagination is chosen. |
| **F-10 P1** Vertical alignment/unstable width | All 1919px pages per spec; spec-only. | `frontend/src/index.css` shell: `.app-shell__workspace` has `min-width:0` (preserve the prior blank-page fix), but is a flex column with `align-items:center`, and direct children get `margin-block:auto`. `AppShell.tsx` places `<Outlet>` inside that main element. | **Intrinsic-width safeguard confirmed in code.** Automatic block-axis margins can vertically center short outlet pages; long content generally consumes free space, so actual occurrence depends on rendered height. Screenshot claim not rechecked. Small CSS task: top-align workspace children while retaining `min-width:0`; verify Sources, Overview, Version at listed widths using synthetic mock/browser capture. No API change. |
| **F-11 P1** Dataset Version page information architecture | `024535`, `024551`; spec-only. | `features/datasets/DatasetVersionPage.tsx`: metrics, complete schema table, pretty-printed profile JSON, Plan form/results in one route. API `GET /projects/{pid}/datasets/{did}/versions/{vid}` returns version/profile. Tests `DatasetVersionPage.test.tsx`. | **Long-page structure confirmed by component; visual density not independently seen.** UX-4: tabs/sections with accessible navigation, column profile table, raw JSON behind a disclosure, formatted sizes, compact/copyable hashes, clear conversion-time profile provenance. Preserve accuracy labels and planner's proposal-only/privacy wording. No contract change for tabs; pagination/API may be needed for very large schema. Test 14/95/500 columns, keyboard tab semantics, long hashes and context privacy. |
| **F-12 P1** Sources rows are heavy/raw | `024458`, `024519`, `024828`, `024847`, `024908`; spec-only. | `SourcesPage.tsx`, `SourceTable.tsx`, `SourceConversionPanel.tsx`, `DatasetVersionProgress.tsx`; one Source per row, state badges, details modal, inline progress summary and full 14-stage modal. Tests `SourcesPage.test.tsx`, `SourceTable.test.tsx`, `DatasetVersionProgress.test.tsx`. | **Structure confirmed; the spec’s exact perceived density is not visually revalidated.** Raw lifecycle states are shown in parts; table has many columns and inline Job summary. UX-3: compact status vocabulary and progressive details; retain one Source per file and high-signal status/action. API remains same if labels derive safely from existing data. Test failure/cancel/success, accessible table labels, pagination and 50/200 row fixtures. |
| **F-13 P1** Upload dialog clarity | `024421`–`024820`; spec-only. | `SourceIntakeDialog.tsx` single Add sources entry, file-type accept list, system-info limit-based direct/resumable selection, conditional configured Local Import; `SourceUploader.tsx`, `LargeSourceUploader.tsx`. Tests `SourcesPage.test.tsx`, `LargeSourceUploader.test.tsx`, `ImportPathDialog.test.tsx`, `SourceUploader.test.tsx`. | **Unified entry and automatic route selection already exist.** The dialog explains direct boundary but does not clearly display the maximum source-file limit; backend is left to enforce it. Progress is percent/acknowledged bytes without ETA. Success separates storage and integrity only vaguely. UX-3: expose only server-advertised limits, clear transfer/finalizing/stored/verified states, reset/next action, nonblocking close. Requires `system/info` limit field only if not already advertised; inspect current generated schema before adding. Test boundary selection, 413, network fail, cancel, stored/unverified and no auto-conversion. |
| **F-14 P1** Dense dialogs/nested scrolling | `024509`, `024648`, `025043`, `025050`; spec-only. | `components/ModalDialog.tsx` uses native `<dialog>`, `showModal()`, initial focus, Escape close, Tab wrapping, focus restore. `DisclosureDialog.tsx` is used by Source details and stage details; CSS gives timeline a bounded scroll region. Tests `DatasetVersionProgress.test.tsx`, `SourceTable.test.tsx`, `WorkflowStepper.test.tsx`, `SessionManagementModal.test.tsx`. | **Non-expanding modal behavior is structurally implemented.** Nested scroll and visual density remain unverified; do not replace with route/drawer until a browser issue is reproduced. Follow-up: one scroll owner per dialog at narrow viewport; test 14 stages/long text, focus return, Escape, viewport height, background scroll. No API change. |
| **F-15 P1** Responsive defects | `025151`, `025200`, `025207`, `025330`, `025221`, `025242`, `025251`, `025258`, `025336`; spec-only. | `index.css` has 58rem breakpoint: sidebar becomes absolute overlay and Source table switches to block/card rows with data labels; 40rem breakpoint reduces spacing/topbar; source names/details support wrapping. Existing tests are primarily DOM/component tests; no viewport screenshot matrix identified. | **Responsive rules exist; actual overlap and 943/930px behavior are unverified.** At 58rem (~928 CSS px), a 943 CSS px viewport stays in desktop layout; 930 too. Verify exact viewport/device scale, sidebar scrim/close behavior, card label/value alignment and horizontal overflow. Add Playwright/browser matrix only if existing infrastructure supports it, otherwise a documented manual synthetic capture. Do not claim WCAG/responsive pass from CSS or component tests. |
| **F-16 P2** Duplicate/self-referential actions, link styles, hover | `024355`, `024408`, `024635`, `025058`; spec-only. | `ProjectOverviewPage` header has Open Sources; `NextStepCard` may provide the same route when Intake/Canonical next action is Sources. `SourcesPage` includes project-name back link while `TopBar` has breadcrumbs. Global link/button token rules in `index.css`; shell tests include TopBar. | **Duplicate action paths are code-confirmed for conditions where next action is Sources.** The exact hover contrast is not measured. UX-2: one primary action per task/context; remove redundant back/self links when breadcrumb provides navigation; verify hover foreground/background contrast with actual tokens. Tests conditional duplicate absence and accessible link names; automated contrast/token checks. |
| **F-17 P2** Project switcher/archive UX | `024324`, `024617`, `025310`; spec-only. | `SessionSwitcher.tsx`, `SessionManagementModal.tsx`, `SessionListItem.tsx`, `useProjects()`; active Project modal list, selection/navigation, explicit archive confirmation. Current modal permits archiving the active Project, then returns Home on success. Tests `SessionManagementModal.test.tsx` cover confirmation, navigation and focus. | **Active-Project archive is intentionally possible after confirmation, unlike the spec’s desired block.** Whether that is a defect is product policy, not backend failure. UX-2: decide if switcher should prohibit active archive or clearly confirm consequences; one filter/scope and whole-row selection. Test current vs other Project archive and in-flight mutation. No API change. |
| **F-18 P1** Overview lacks active operations | `024712`, `025358`; spec-only. | `ProjectOverviewPage` fetches Project and Workflow, then shows Project name/status, counts, archived banner and `NextStepCard`; no active Job list/progress or latest Version link. `WorkflowOut` contains stage summaries/counts/Job details, but Overview renders only next stage/action. Tests `NextStepCard.test.tsx`, `router.test.tsx`. | **Omission confirmed by component.** Add a concise active/failed operation section and latest Version link from existing Workflow/Jobs data, not duplicated query if the current Workflow payload suffices. If more detail is needed, reuse project Jobs hook/query key. No new contract unless Workflow is too truncated; test running/failed/empty/archived and link to Source/Version. |
| **F-19 P2** Source detail contents | `024526`; spec-only. | `SourceTable.tsx` opens “Source details” dialog and displays SHA-256, import method and raw ISO `created_at`; size/format/integrity are only in row, not detail. `HashText` wraps/collapses hash; no copy action shown here. Tests `SourceTable.test.tsx`, `ModalDialog` consumers. | **Detail content gap confirmed by component; screenshot-specific visual claim unavailable.** UX-3: filename in dialog title; local formatted time while preserving machine-readable datetime; size/format/integrity facts; accessible copy hash. No API change if existing `SourceOut` fields suffice; tests for long hash, clipboard failure, focus and date formatting. |
| **F-20 P2** Pagination shown on one page | `024449`; spec-only. | `SourcesPage.tsx` always renders `<nav>` and a Previous Page button; it is disabled at cursor depth zero. Next appears only for `next_cursor`. Source API accepts a cursor/limit; query key includes page cursor. Tests `SourcesPage.test.tsx`. | **Confirmed small UI defect.** Hide pagination when first page and `next_cursor` is absent; preserve Previous when on later cursor pages. No API change. Test 0/1/multiple pages and async navigation. |
| **F-21 P2** Sidebar Project search | `024602`; spec-only. | `SessionsView.tsx` labels “Search Projects,” says “Search loaded Projects,” uses `useProjects("active")` (limit 50) and local `.filter()` on names. It has one conditional Clear button and “No matching Projects.” Tests `router.test.tsx`. | **Scope is explicit in code; behavior is client-only over the loaded first page.** The spec’s claim that label/empty state is unclear is not image-confirmed. UX-2: keep explicit “loaded” caption or add server search/pagination; avoid implying global results. Server search would require API contract and cursor semantics; tests >50 Projects if backend capability is added. |
| **F-22 P3** Bidirectional names | Arabic example in spec (`ك ب ث`); no specific screenshot number assigned. | `Project`/Source names are rendered as normal text; `rg 'dir=' frontend/src` found only root HTML `dir="ltr"` in theme test, no per-user-content `dir="auto"`. | **Missing bidi isolation confirmed by source search; no mixed-direction visual test.** Apply `dir="auto"` to user-controlled Project/Source names and long identifiers where appropriate, preserving app shell direction; test Arabic+Latin filenames, punctuation, hashes, truncation and screen readers. No API change. |
| **F-23 P1** Planner placement/gating | `024551`; spec-only. | `DatasetVersionPage.tsx` places Plan an analysis below Schema and Profile. Copy correctly says deterministic, local, metadata-only, no LLM/query/data change, execution/approval not started. Planner APIs/services use allowlisted `DatasetIntelligenceContext`; ADR-0006 defines privacy boundary. Tests `DatasetVersionPage.test.tsx` and planner tests. | **Privacy/proposal behavior is already well-scoped; placement/readiness context is unverified visually.** UX-7 can move to a Plan tab, add explicit readiness/provenance and unavailable tools without implying Agent execution. No LLM or execution endpoint. No API change if existing plan response provides facts; test no raw values, no provider calls, no execution, incomplete readiness. |
| **F-24 P1** Long stages lack sub-stage progress | `025122`→`025242`, `024746`, `024807`; spec-only. | Job model/events support stage/phase plus numeric progress units; `JobService.report_progress` persists/coalesces and SSE replays via `Last-Event-ID`; worker context has heartbeat/checkpoints. `DatasetVersionProgress.tsx` displays elapsed and phase history but no “updated N seconds ago.” Existing `DatasetVersionProgress.test.tsx` verifies no fabricated percentage and history gaps. | **Code supports progress where emitted; not all long DuckDB stages emit byte/row subprogress.** Historical duration cannot be re-attributed from source. UX-3/UX-8: instrument only phases with a correct denominator; otherwise use indeterminate activity plus last heartbeat/update. Optional event fields require API/generated-types updates and event privacy allowlist. Tests event with/without progress, monotonicity, snapshot replay, no false percent, long phase staleness. |
| **F-25 P2** Visible accessibility issues | `024316`, `025058`; spec says sampled contrast; keyboard evidence is explicitly unverified. | Native buttons/links; `SourceTable` uses caption and header scope; `ModalDialog` handles focus/Escape; focus-visible rules and reduced-motion CSS exist. Activity labels use 0.625rem and can wrap; disabled state uses opacity 0.45. Tests cover some focus/keyboard interactions (`SessionManagementModal`, `WorkflowStepper`, upload dialogs). | **No compliance claim.** Contrast ratios in spec cannot be independently confirmed without image/tokens sampling; no axe/contrast run, live keyboard pass, or screen-reader pass. Add token contrast tests and browser keyboard/zoom/forced-color checks as separate UX-6 work; fix any measured failure, not by assertion. |
| **F-26 P2 performance hypotheses** `025013` and the spec's whole-page/profile/job observations; all marked `[H]` by the spec. | Spec-only; no fresh performance capture. | `queryClient.ts` default stale time 30s/refetch focus/reconnect. `useProjectJobs()` polls active jobs every 2.5s with background polling off. `DatasetVersionProgress` opens EventSource per active Job; backend sends replay/snapshot; this is a second channel, not proven duplicate HTTP fetching. Source paging defaults to 50 (API maximum 200); table maps loaded rows; schema maps every column; Version page `JSON.stringify(profile,null,2)` creates/renders the full profile string. | **Plausible costs, not measured inefficiencies.** Polling + SSE may be deliberate list/detail split. Large schemas/profile JSON and many active SSE streams are risk hypotheses. First collect request counts, payload sizes, render/long-task timings with synthetic 50/200 Sources and 14/95/500 columns. Only optimize above noise with accuracy and replay behavior unchanged. Do not add memoization/virtualization without measured cause. |

## 6. Current implementation map: preserve versus change

| Area | Existing implementation and dependencies | Preserve | Remaining UX/spec work; API dependency |
|---|---|---|---|
| App Shell/routing | `AppShell.tsx` provides TopBar, ActivityBar, Sidebar and Outlet; `router.tsx` owns Project and Source/Version routes. | Direct URL navigation; route-derived Project ID; shell's `.app-shell__workspace { min-width:0; }` blank-page safeguard; per-project query keys. | Top-align outlet content without undoing min-width safeguard; unify/clarify contextual nav; responsive scrim and visual capture. No API change. |
| Projects/Overview | `ProjectOverviewPage`, Project hooks, `ProjectOut` counts, Workflow query. | Durable Project boundary, archived read-only messaging, explicit Project URL, counts. | Show active operations and latest Version; resolve `valid_versions` count semantics; remove duplicate Open Sources action. Count correction may be backend-only; operations can reuse existing workflow/jobs payload. |
| Sources/list | `SourcesPage`, `SourceTable`, `SourceConversionPanel`, Source API, paged query keys. | One Source per selected file; one Add sources control; loading/error/empty states; project-scoped rows; safe stored/failed distinction; duplicate indicator; conversion status. | Compact rows/details, pagination only when useful, truthful shared Job text, clearer integrity meanings, searchable/filterable server-backed list only if justified. Version list API missing. |
| Direct/resumable intake | `SourceIntakeDialog`, `SourceUploader`, `LargeSourceUploader`, upload session API, system-info limits, Job SSE. | Runtime-boundary route selection; server-authoritative limit; bounded chunk route; user-initiated submit/finalize; progress based on acknowledged bytes; source per file; no automatic conversion. | Correct finalizing controls/close behavior; show advertised max-source cap if API supplies it; distinguish transfer, stored, integrity verification. Do not invent ETA or infer a verification status. |
| Jobs/SSE | `JobOut` + durable event table/API; `/projects/{pid}/jobs`, detail, cancel and events; SSE snapshot/replay and `Last-Event-ID`; React Query list refresh + EventSource progress. | Durable monotonic per-job event IDs, replay/snapshot, project-scoped cache, safe error code/stage/category, terminal invalidation. | One shared presentation selector; optional truthful byte/row progress and last-update time; evaluate polling/SSE cost by measurement. Optional event changes require OpenAPI and TS contract generation. |
| Workflow | `WorkflowAggregator` and providers; GET project workflow; `WorkflowStepper`, `WorkflowView`, `NextStepCard`. | Status derived from persisted evidence; no manual “complete” toggles; explicit reason codes and next actions; independent Profile distinction if product-approved. | Unavailable stages should not masquerade as actionable “Not Started”; no blockers copy should reflect provider evidence; overview should show active work. API enum changes only by explicit contract decision. |
| Source details/stage disclosure | `ModalDialog`, `DisclosureDialog`, details and stages in modal. | Native dialog, focus return, Escape, scroll containment; no inline row expansion for 14 stages. | Add missing source facts/copy hash; visual nested-scroll/accessibility validation. No backend change for existing SourceOut fields. |
| Dataset Version/schema/profile | Version detail API returns immutable metadata + profile; page renders metrics/schema/profile. | Source and Parquet hashes; full schema; deterministic local profile and accuracy labels; immutable publication; local minimization/privacy statement. | Datasets/Versions history route and accessible tabs; demote JSON; format bytes and hashes; manage many columns. New list/pagination API likely needed for full history/large schema. |
| Planner | Deterministic local planner consumes allowlisted intelligence context; Version page makes POST plan request. | Proposal-only semantics; no LLM, raw rows, query execution, or mutation; explicit approval boundary; ADR-0006. | Readiness/provenance UI and placement; keep future model/tool policy separate; no execution affordance until a deterministic local executor and authorization/resource limits exist. |
| Design system/responsive | Tokens and CSS in `frontend/src/index.css`; modal/dialog and responsive table rules. | Existing token system, focus-visible styles, reduced motion, responsive table card treatment. | Validate actual breakpoints, contrast, focus, zoom, nested scrolling, short/long pages with screenshots; no claims based on CSS alone. |

### Current API and contract inventory

Relevant current routes/contracts found in `backend/app/api/v1/` and `backend/openapi/openapi.json`:

- Projects: create/list/get/patch/archive/restore and Project workflow.
- Sources: Project-scoped list/detail, synchronous upload, Local Import; resumable upload-session create/get/chunk/finalize/cancel.
- Jobs: Project job list/detail, cancel, and SSE events.
- Datasets: Project Dataset list and a single Dataset Version detail route.
- Planner: deterministic analysis-plan proposal for a Dataset Version.
- System info: configured limits and import-root metadata.

There is no Dataset Versions history/list endpoint, Explore query execution endpoint, separate Profile Job/result API, Quality execution API, or Cleaning operation API in the inspected route set. Those should not be represented as active UI controls until implemented. `frontend/src/api/contracts.ts` and `frontend/src/api/generated/schema.d.ts` are in the dirty worktree; any justified API change must update OpenAPI and generated TS consistently.

## 7. Performance reconnaissance

No performance run or runtime instrumentation was performed. The table distinguishes code facts from hypotheses:

| Proposal/concern | Classification | Evidence and safe next measurement |
|---|---|---|
| Job list polling overlaps SSE | **Plausible hypothesis, not confirmed inefficiency.** | Active Job list polls every 2.5s while each visible active progress panel can have an EventSource. They provide different data and events; record requests/bytes and number of streams for 1, 10, 50 active Jobs before changing. |
| Source rows need memoization/virtualization | **Not established.** | Default list page is 50, API limit max 200. Capture React render count/long tasks at 50 and 200 synthetic rows, including updates to one Job. Only optimize if unrelated rows rerender materially. |
| Profile JSON is heavy | **Plausible risk.** | Entire `profile` object is pretty-stringified and mounted; size and browser render cost scale with columns/stats. Measure JSON byte length, paint/long task and memory with 14/95/500-column synthetic profiles; better table view may be a product improvement irrespective of measured speed. |
| Schema table size | **Plausible risk.** | All schema columns are mapped to DOM in one table with horizontal scroll region. Measure 14/95/500 columns for initial paint and keyboard table navigation; add API pagination only if needed. |
| Event history caching/replay | **Unknown.** | SSE endpoint replays events or snapshot after a gap and clients reconnect; no retained network trace or load test. Measure payload sizes and database query cost under reconnects. |
| Route chunking / build size | **Not assessed.** | No build run is authorized in this read-only UX-0 task; historical build outputs are not a current performance baseline. Use current build analyzer only in a later approved measured task. |
| Stale refetches | **Behavior known, frequency unknown.** | 30s stale time plus focus/reconnect; no telemetry of refetch frequency or failure rate. Instrument query outcome/timing without logging sensitive values. |

Do not add `memo`, virtualization, or longer polling intervals on intuition. Establish reproducible synthetic baselines and ensure event replay, status accuracy, and privacy remain intact.

## 8. Privacy and diagnostics review (partial, current-worktree evidence)

The separate `job_diagnostics_privacy_review.md` was not available, so its findings and IDs cannot be reconciled. The following selected checks are based on current code:

- `backend/app/jobs/diagnostics.py::capture_failure()` builds a fully-qualified exception identity (`module.qualname`) and allowlisted `module.function:line` frame strings; it deliberately excludes exception message and source values. `backend/tests/unit/test_job_diagnostics.py` includes a test that a synthetic `csv.Error` message is not present and `_csv.Error` identity is retained.
- `safe_phase()` uses membership in a frozen allowlist. Its annotation is `str | None` and Worker callers provide a string; a non-string unhashable value could raise `TypeError` if an internal caller violated that contract. No broad caller-input path was observed. Add defensive type test if treating the helper as a trust boundary.
- `JobService._append()` validates event keys against `_EVENT_FIELDS` and logs selected safe fields. `JobRepository.append_event()` itself serializes the supplied payload and has no independent allowlist validation. Current call graph uses the service boundary, but repository-boundary validation would be defense in depth. Add tests that unknown keys and sensitive-looking values cannot persist/stream at both boundaries.
- `JobWorker` logs failure codes, phase, category, qualified exception type, and sanitized frame list through `_log_failure`; it does not log `str(error)` there. The heartbeat thread has no local `try/except`; a heartbeat database/runtime exception can escape through Python's thread exception hook and print a traceback to the terminal. This is a potential diagnostic/privacy exposure and failure-observability concern; verify the exact logging policy in a focused task before changing it.
- `backend/app/ingestion/service.py` contains multiple `_LOGGER.exception(...)` sites for intake, failed-state updates and artifact/staging cleanup. `logger.exception` writes traceback/exception details, so the “no arbitrary exception text or paths” requirement is not established for those paths. Replace only after safe structured diagnostics preserve debuggability; tests must inject exceptions containing synthetic secrets and assert they are absent from captured logs.
- `frontend/src/api/errors.ts::getApiErrorMessage()` may render a server Problem message/detail. Whether that can contain sensitive values depends on every backend error constructor; no system-wide proof was made. Job row/SSE UI is narrower and renders allowlisted error code/stage/category, not stack frames.
- Planner behavior remains deterministic and local. The Version page says no LLM, query execution or mutation; ADR-0006 defines the minimized Dataset Intelligence Context. No LLM/network calls were made or added.

**Privacy verdict:** selected Job diagnostic and Planner paths have meaningful safeguards, but application-wide privacy cannot be certified while ingestion `logger.exception` paths and repository-level event payload validation remain unresolved and the referenced independent review is unavailable. This is a separate hardening workstream, not part of the UX-1 visual/status change.

## 9. Existing tests and evidence gaps

Relevant current tests found by source search include:

- Route and shell: `frontend/src/app/router.test.tsx`, `TopBar.test.tsx`, `ActivityBar.test.tsx`, `SessionManagementModal.test.tsx`.
- Workflow: `frontend/src/app/WorkflowStepper.test.tsx`, `frontend/src/features/projects/NextStepCard.test.tsx`, `backend/tests/integration/api/test_project_workflow_api.py`, `test_canonical_workflow_api.py`.
- Sources/intake: `SourcesPage.test.tsx`, `SourceTable.test.tsx`, `SourceUploader.test.tsx`, `LargeSourceUploader.test.tsx`, `ImportPathDialog.test.tsx`.
- Job stage replay/progress: `DatasetVersionProgress.test.tsx`, `backend/tests/integration/jobs/test_jobs.py`.
- Version/planner: `DatasetVersionPage.test.tsx`, `backend/tests/integration/datasets/test_conversion.py`, planner tests.
- Query states: `frontend/src/components/QueryBoundary.test.tsx`, `frontend/src/app/queryClient.test.tsx`.

These tests cover many semantic/component states but do not prove browser layout, responsive behavior, contrast, real focus behavior across browsers, loading paint stability, or large-schema/profile performance. This task did not execute them. The supported next evidence step is a synthetic-data browser matrix in an approved isolated preview that obeys the fixed-port/listener identity rules. Do not use the currently open localhost app as evidence; its project is not established as synthetic and this task forbids live access.

## 10. Updated priorities

1. **UX-1a, P0:** one truthful Job presentation model (queued versus active phase) and valid resumable-upload control states. Avoid API changes until tests prove one is necessary.
2. **UX-1b, P0/P1 semantic decision:** preserve the explicit distinction between conversion-time profile and independent Profile; settle owner meaning for Source integrity labels, then align wording/fields without conflating checks.
3. **Correctness contract follow-up, P1:** fix `ProjectCounts.valid_versions` to use the same validity semantics as Workflow; add version history endpoint/UI before using counts to explain version numbers.
4. **UX-2 shell, P1/P2:** preserve min-width safeguard, remove auto-centering for short pages, simplify duplicate Project navigation, audit sidebar label width and scrim at target viewport sizes.
5. **UX-3 Sources, P1:** phase-aware upload controls and close behavior; compact Source/Job status; accurate integrity semantics; details and pagination polish.
6. **UX-4 Version, P1:** Schema/Profile presentation and Version history; retain full validation and statistic accuracy labels.
7. **UX-5 Workflow/Overview, P1:** active operations/latest Version in Overview, distinguish waiting from attention, mark unsupported stages unavailable, no false profile completion.
8. **UX-6 accessibility/responsive, P1/P2:** viewport, keyboard, contrast, zoom, reduced-motion and screen-reader tests from actual browser evidence.
9. **UX-7 Planner, P2:** improve placement/readiness/provenance only; remain deterministic, local, proposal-only.
10. **UX-8 performance, P2:** measure synthetic baselines, then optimize only confirmed bottlenecks.
11. **Separate privacy hardening, P0 safety:** resolve unsafe exception logging, event repository boundary, heartbeat thread failure handling, and sanitized API error rendering before claiming application-wide privacy safety.

## 11. Exact smallest next UX-1 implementation task (recommendation only)

**Task:** implement and test a pure shared Job presentation selector for a single source conversion Job, beginning with the queued-plus-previous-phase case. Do not implement other roadmap items in that patch.

**Expected frontend paths:**

- New `frontend/src/features/sources/jobPresentation.ts` (or a shared `frontend/src/features/jobs/` module if one is introduced deliberately).
- `frontend/src/features/sources/SourceConversionPanel.tsx`.
- `frontend/src/features/sources/DatasetVersionProgress.tsx`.
- `frontend/src/app/WorkflowStepper.tsx` only if its compact Job line currently formats state/phase independently; otherwise keep the task narrower and use this selector in Sources and stage detail only.
- `frontend/src/features/sources/SourceConversionPanel.test.tsx` (new if absent), `DatasetVersionProgress.test.tsx`, and `WorkflowStepper.test.tsx` for shared output.

**No backend or API change is expected** if `JobOut.state`, `phase`, `progress`, and ordered replay/snapshot data are sufficient. First assert this with fixtures; do not infer a “next stage” by ordering a stage-plan array if persisted events do not prove it.

**Acceptance criteria:**

1. `queued` always reads as waiting/queued; it never claims a stage is currently executing.
2. A remembered phase is labeled as prior progress or a next step only when the event/history contract proves that relationship.
3. `running` may show its active phase; `cancel_requested` has explicit cancellation-pending wording.
4. Terminal states use stable user copy and safe error codes; no raw internal enum leaks.
5. Sources, Workflow detail and stage-progress UI use one formatter and cannot display conflicting state sentences for the same Job.
6. SSE reconnect/snapshot and terminal fixtures cannot regress stage completion or invent progress.
7. Tests are synthetic and require no runtime DB or source files; a later approved browser check confirms visible wording.

This is a proposal only. Implementation remains on hold until the owner reviews this reconnaissance and the independent privacy review is reconciled.

## 12. Work not performed

- Source code, tests, OpenAPI/types, and documentation were read for this reconnaissance but not modified. No runtime database, Source record, Job, artifact, CSV/Parquet contents, or other user dataset was accessed or changed.
- No branch, commit, index, PR or remote state was changed.
- No application or test process was started or stopped; no HTTP request or browser action was issued.
- No tests, lint, type checks, build, benchmarks or performance profiling were run.
- The only authorized output created by this task is `docs/ux/UX_0_CODE_RECONNAISSANCE.md`.
