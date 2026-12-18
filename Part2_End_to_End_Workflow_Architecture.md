# X-AgenticDB — Architecture Specification through AgenticAI-Planner
## Part 2 of 3 — End-to-End Workflow Architecture (primary deliverable)

Date: 2026-12-18 · Covers: Project creation/selection → Source Intake → Discovery → evidence review → Dataset/Version rules → readiness prerequisites → privacy-safe context → Local LLM / fallback → Planner → validation and policy → approval → **safe handoff to the existing Jobs/Worker**.
**Scope ends at stage S11 (handoff).** Downstream DE execution, Version publication, readiness evaluation and Data Science are shown as integration points only.

Tags: `[C]` committed · `[W]` working-tree-only · `[P]` proposed · `[O]` owner decision · `[U]` unknown. Evidence for `[C]`/`[W]` is in Part 1 §2–§4. No code, tests or migrations were executed or created.

**Processing-mode legend (used in every stage card)**

| Mode | Meaning |
|---|---|
| **DET** | Deterministic code. Same inputs → same outputs. No model involved. |
| **LLM** | Local-model-assisted. Output is a *proposal*, untrusted until DET validation. |
| **USER** | A human review, confirmation or decision is required. |
| **EXEC** | Actual execution of side-effecting work by the existing Job/Worker machinery. |

---

## 1. Workflow overview

### 1.1 End-to-end diagram (ASCII; not rendered by any tool)

```
 USER                         DETERMINISTIC (DET)                      LLM            EXEC (existing Jobs/Worker)
  │                                  │                                  │                       │
  │ S0 create/select Project ───────▶│ project row [C]                  │                       │
  │ S1 upload / import / resume ────▶│ intake: stage→hash→format→       │                       │
  │                                  │ read-only→manifest→finalize      │                       │
  │                                  │ source_files.status='stored' [C] │                       │
  │                                  │ (upload_sessions + source_upload │                       │
  │                                  │  job for resumable) [C]          │                       │
  │                                  ▼                                  │                       │
  │                         S2 validation + integrity facts [C]         │                       │
  │                                  │ (hash recheck is job-time only)  │                       │
  │                                  ▼                                  │                       │
  │                         S3 Metadata Discovery [P]                   │                       │
  │                                  │ job kind source_discovery ───────┼──────────────────────▶│ Worker runs
  │                                  │ ◀── immutable DiscoveryReport ───┼───────────────────────│ (read-only)
  │ S4 review evidence/confidence ◀──│ report + classification [P]      │                       │
  │    (only if blocking/low conf.)  │                                  │                       │
  │                                  ▼                                  │                       │
  │                         S5 DE prerequisites check [P]               │                       │
  │                                  ▼                                  │                       │
  │ objective text (optional) ──────▶│ S6 ContextPackage build +        │                       │
  │                                  │    pre-send validator [P]        │                       │
  │                                  ▼                                  │                       │
  │                         S7 provider selection / LM Studio probe [P] │                       │
  │                                  │──── context (validated) ────────▶│ S8 propose plan       │
  │                                  │◀─── structured JSON proposal ────│ (or deterministic     │
  │                                  │     fallback if unavailable)     │  baseline) [P]        │
  │                                  ▼                                  │                       │
  │                         S9 validation + policy classification [P]   │                       │
  │                                  │ immutable PlanRevision           │                       │
  │ S10 review & approve ◀───────────│ (digest, evidence refs, classes) │                       │
  │ (gated steps acknowledged) ─────▶│ PlanApproval (digest-bound) [P]  │                       │
  │                                  ▼                                  │                       │
  │                         S11 handoff: re-check, then ONE txn:        │                       │
  │                                  │  insert plan_step_execution +    │                       │
  │                                  │  create Job (existing JobService)│──── Job queued ──────▶│ claim/lease/fence
  │ ═════════════════════════════ CURRENT SCOPE ENDS HERE ═════════════════════════════════════│ convert → publish
  │                                  ▼  (integration points only)                              │ Version [C]
  │                      D3 readiness evaluation de-ready@v1 [P]  ◀── Version published [C] ───┘
  │                      D4 Data Science gate (require_ready) [P]
```

### 1.2 What is deterministic, LLM-assisted, user-approved and executed

| Concern | Who/what decides | Notes |
|---|---|---|
| Whether bytes are preserved, hashed, format-detected | DET `[C]` | Planner never controls upload or preservation. |
| Facts about the Source (structure, types, counts, estimates) | DET `[P]` | Every fact carries basis and confidence; sample never confirms a universal claim. |
| What goes into the model context | DET `[P]` | Allow-list projection plus pre-send validator; fail closed. |
| Which steps to propose, ordering, rationale | LLM `[P]` (or deterministic baseline) | Output is untrusted text/JSON. |
| Whether a proposal is acceptable | DET `[P]` | Schema, registry, evidence, DAG, preconditions, policy. |
| Whether a plan may run | USER + DET `[P]` | Digest-bound approval; gated steps explicitly acknowledged. |
| Running anything | EXEC `[C]` | Only through existing `JobService` and Worker. Planner never executes. |
| Whether a Version is DS-ready | DET `[P]` | Versioned contract `de-ready@v1`. |

---

## 2. Stage overview table

| ID | Stage | Mode | Component | Status |
|---|---|---|---|---|
| S0 | Project creation and selection | DET + USER | Projects module | `[C]` |
| S1 | Source registration and original preservation | DET + USER (upload) | Ingestion (direct, import, resumable) | `[C]` (+purge availability `[W]`) |
| S2 | Source validation and integrity verification | DET | Ingestion + Jobs (job-time re-hash) | `[C]` with gap N1 |
| S3 | Source Metadata Discovery and Discovery Report | DET (EXEC for the job) | `discovery` module + Worker | `[P]` |
| S4 | Evidence review and confidence classification | DET + USER | Discovery module + UI | `[P]` |
| S5 | DE prerequisites and readiness pre-check | DET | Planner orchestrator | `[P]` |
| S6 | Privacy-safe context construction | DET | `ContextBuilder` + validator | `[P]` |
| S7 | Local LLM availability and provider choice | DET | `PlannerProvider` registry | `[P]` |
| S8 | Planner invocation and plan proposal | LLM (or DET baseline) | Planner provider via Job `plan_proposal` | `[P]` |
| S9 | Plan validation, policy checks, classification | DET | `PlanValidator`, `PolicyEngine` | `[P]` |
| S10 | Approval boundary | USER + DET | `ApprovalService` | `[P]` |
| S11 | Execution handoff (scope ends) | DET → EXEC | `PlanExecutor` in Worker maintenance hook | `[P]` over `[C]` Jobs |
| D1 | DE execution (Dataset ensure, conversion) | EXEC | Existing Jobs/Worker/`DatasetService` | `[C]` |
| D2 | Version publication | EXEC | `DatasetRepository.publish_version` | `[C]` |
| D3 | Readiness evaluation | DET | `ReadinessService` | `[P]` |
| D4 | Data Science gate | DET | `require_ready` | `[P]` |

---

## 3. Stage cards (ten attributes each)

Common failure rules: every Job-backed stage uses existing Job semantics: lease 30 s, heartbeat, fencing, cooperative cancel, lease-expiry recovery with `attempt` and `fencing_token` increments `[C]`; no automatic retry, retry = new Job with new idempotency key `[C]`.

### S0 — Project creation and selection `[C]`

| Attribute | Specification |
|---|---|
| 1 Trigger | User creates or opens a Project (UI or API). |
| 2 Component | Projects module; audit service. |
| 3 Input | Project name/metadata; or existing `project_id`. |
| 4 Processing | DET: validate, insert, audit `project.created`. Selection loads the derived workflow (`CanonicalDataWorkflowProvider`). Archived Projects (audit actions `project.archived`/`project.unarchived` exist) are expected to refuse mutations `[U: enforcement not isolated]`. |
| 5 Output | Project record; derived `ProjectWorkflow` state. |
| 6 Persistence | `projects` row; `audit_events` (hash chained). Under Project writer lock for mutations `[C]`. |
| 7 Preconditions | Workspace path absolute `[W]`; migrations applied (contiguous, checksum-verified `[W]`). |
| 8 Success transition | Project `active` → Source intake available. |
| 9 Failure transition | Validation error → 4xx, nothing persisted. Archived Project → mutation expected to be refused `[U]`. Migration failure → app does not start. |
| 10 User interaction | User names/chooses the Project. No decision otherwise. |

### S1 — Source registration and original-file preservation `[C]`

| Attribute | Specification |
|---|---|
| 1 Trigger | User uploads a file (direct ≤ 50,000,000 B), imports (≤ 50,000,000 B), or starts a resumable upload (Source max 4,294,967,296 B, 16 MiB chunks). |
| 2 Component | `ingestion/service.py::_receive`, `resumable_service.py`, upload routes; `source_upload` Job for resumable sessions. |
| 3 Input | Byte stream; declared filename (never forwarded to the Planner/model); Project id. |
| 4 Processing | DET: write intent row `receiving` → stage with running hash → `detect_source_format` → read-only → manifest → content-lock finalize → `_store_completed` (sets `status='stored'`; `duplicate_of` shares the file path of an earlier identical Source in the same Project; blocked if that path is being purged). |
| 5 Output | `Source` (status `stored`), size, sha256, detected format, optional `duplicate_of`. |
| 6 Persistence | `sources` / `source_files` rows; original file in workspace content store (read-only); `upload_sessions` for resumable; audit `source.receive_started`, `source.stored` (allow-listed keys `source_id, sha256, size_bytes, detected_format, duplicate_of`) or `source.failed` (`source_id, code`). |
| 7 Preconditions | Project active; size within limit; no active purge on the same content path. |
| 8 Success transition | Source `stored` → eligible for discovery (S3). |
| 9 Failure transition | Size or format error → Source `failed` with code, staged bytes removed. Crash mid-receive → `receiving` intent row recovered by the maintenance hook (`recover_expired` for uploads). Cancellation of resumable upload → cleanup. Disk full → failure, no partial `stored`. Duplicate content → new Source references same file (`duplicate_of`). |
| 10 User interaction | User selects the file and may cancel/resume. A duplicate is informational. |

`[W]` Source Original Purge adds `source_original_content_state` (available / purge_pending / purged / missing / cleanup_failed). After purge the original is not usable for new conversions.

### S2 — Source validation and integrity verification `[C]` with a gap

| Attribute | Specification |
|---|---|
| 1 Trigger | Implicit at S1 finalize; explicit again at the start of every conversion and of every discovery job `[P]`. |
| 2 Component | Ingestion (hash at receive); `DatasetService._handle_conversion_locked` (hash and size verified before and after); Discovery job `[P]`. |
| 3 Input | `source_files` size and sha256; the original file on disk. |
| 4 Processing | DET: recompute size and sha256 and compare. Existing code raises `SOURCE_INTEGRITY_MISMATCH` at conversion time. `source_files.integrity_status` is inserted as `unverified` and is **never** set to `ok`/`mismatch` by app code (N1), so it is not usable as evidence. |
| 5 Output | Pass/fail fact with method and timestamp; for Discovery, an integrity fact inside the report `[P]`. |
| 6 Persistence | Conversion: failure in `jobs.result_json` / events `[C]`. Discovery: fact `source.integrity` in the report, basis `EXACT_FULL` `[P]`. Optionally write `integrity_status` `[O]` (default: do not, derive from reports). |
| 7 Preconditions | Source `stored`; `[W]` original content `available`. |
| 8 Success transition | Integrity fact `ok` → S3/S4/S11 may proceed. |
| 9 Failure transition | Mismatch → job fails with `SOURCE_INTEGRITY_MISMATCH`, no Version, Discovery report invalidated if one exists. Original missing/purged `[W]` → `SOURCE_CONTENT_UNAVAILABLE` / `SOURCE_ARTIFACT_UNAVAILABLE`. |
| 10 User interaction | None unless failure; then the user may re-import the Source (new Source). Nothing silently repairs integrity. |

### S3 — Source Metadata Discovery and Discovery Report `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Default `[O]`: a reconciler in the Worker maintenance hook enqueues one `source_discovery` Job for each `stored` Source lacking a report for the current `discovery_policy_version`, with idempotency key `discover:{source_id}:{policy_version}`. User can request a re-run. Not triggered from inside the intake transaction (keeps intake unchanged and crash-safe). |
| 2 Component | `discovery` module; `source_discovery` handler in the existing Worker. |
| 3 Input | Source id; original file (read-only); `DiscoveryPolicy` (budgets, tier policy, version). Never the model. |
| 4 Processing | DET. Tier 0: DB and file facts (size, hash, detected format, Parquet footer schema and row-group stats). Tier 1: bounded head/middle/tail windows → dialect, encoding, header presence, candidate types (sampled), null rates (sampled), size/time estimates. Tier 2 = the existing conversion census (exact, produced later by D1; discovery does not duplicate a full scan). Every fact: `basis ∈ {EXACT_STRUCTURAL, EXACT_FULL, APPROXIMATE_FULL, SAMPLED, USER_ASSERTED, NOT_COMPUTED}`, `confidence`, `coverage`, `method`, `tool_version`. A sample can falsify but never confirm universal claims (e.g., "all rows have 12 fields", "column is unique"). Budget overrun → report `partial`, affected facts `NOT_COMPUTED`, never silent truncation. |
| 5 Output | Immutable `DiscoveryReport` with `input_digest`, `report_digest`, full local `report_json`, and a model-safe `projection_json` + `projection_digest`. |
| 6 Persistence | `source_discovery_reports` (unique `(project_id, source_id, input_digest)`) written in one transaction with the job-success transition; Job event `discovery.completed`; audit `discovery.completed` (ids, digests, status). Does **not** write `dataset_versions`, artifacts or Parquet. |
| 7 Preconditions | Source `stored`, original `available` `[W]`, no purge barrier, hash/size verified at job start. |
| 8 Success transition | Report `complete` or `partial` → S4. |
| 9 Failure transition | Unsupported format (e.g., xlsx per `_SOURCE_FORMATS`) → report `unsupported` with `DISCOVERY_FORMAT_UNSUPPORTED`; no plan may assume facts. Budget exceeded → `partial`. Hash mismatch → job `failed` `SOURCE_INTEGRITY_MISMATCH`. Cancel → job `cancelled`, no report. Worker crash → lease expires, recovered claim re-runs with higher fencing token; report insert is fenced and idempotent by the unique key. File vanished → `SOURCE_CONTENT_UNAVAILABLE`. |
| 10 User interaction | None required. UI shows progress and the report when ready. |

### S4 — Discovery evidence review and confidence classification `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Report reaches `complete` or `partial`; user opens it or the Planner requests it. |
| 2 Component | Discovery classifier (DET) + review UI. |
| 3 Input | Report; policy thresholds. |
| 4 Processing | DET: derive per-fact confidence class (`exact`, `high`, `medium`, `low`, `unknown`) from basis and coverage; derive **assumptions** (statements the plan would rely on) and mark each `verified` (EXACT_FULL), `sampled` (needs a verify step), or `user_asserted`. Derive `blockers` (e.g., dialect ambiguous, header ambiguous, encoding unknown). |
| 5 Output | `EvidenceAssessment`: confidence classes, assumption list, blockers, review-required flag. |
| 6 Persistence | Derived on read from the immutable report (no mutable state). User overrides are separate insert-only `discovery_user_assertions` (`USER_ASSERTED`, bound to `report_digest`) `[P]`. |
| 7 Preconditions | Report exists and is not invalidated. |
| 8 Success transition | No blockers, or blockers resolved by assertion → S5. |
| 9 Failure transition | Unresolved blocker → planning allowed only for "resolve ambiguity" steps or refused with `PLAN_PREREQUISITE_MISSING` (default: refuse). Report invalidated (original purged, newer report) → evidence marked `stale`; dependent plans become stale (S10). |
| 10 User interaction | **Required** only for blockers or low-confidence facts that the plan would depend on (e.g., confirm delimiter or header). Optional otherwise. Assertions are explicit, attributable and auditable. |

### Dataset and Dataset Version creation — exact conditions

**Dataset `[C]`.** A Dataset is a user-created container (`POST datasets`, unique `name_key` per Project) and exists before conversion. A conversion Job cannot be created without a `dataset_id` (trigger `jobs_conversion_dataset_required`; `jobs_conversion_dataset_immutable`; the deprecated Source-only route returns 422 `DATASET_REQUIRED`). In the target design the Dataset is created either by the user or by an approved `dataset.ensure` step that calls the existing `create_dataset` inline `[P]`.

**A Dataset Version may exist if and only if all hold `[C]` (V1–V7):**

| # | Condition | Enforced by |
|---|---|---|
| V1 | A `source_conversion` Job bound to a Dataset of the same Project exists and is the Job that created it (`job_id UNIQUE`). | trigger + FK |
| V2 | Source status `stored`, format ∈ {csv, tsv, ndjson, parquet}; `[W]` original content state `available`. | service; `[W]` triggers |
| V3 | Source hash and size verified before and after conversion. | `_handle_conversion_locked` |
| V4 | Resource preflight passes. | service |
| V5 | Raw Parquet decoded in full: all-string check holds and row/column counts equal the census. (Publication-time enforcement of `row_count ≥ 1` is established by the workflow validity predicate; the exact publish-time check I did not isolate `[U]`.) | `validate_parquet` |
| V6 | Artifacts hashed; pending artifacts inserted in state `publishing`, fenced; `StagedCommit.finalize` succeeded. | service + repository |
| V7 | In one transaction: job is `running`, fencing token and lease owner equal, lease unexpired, not `cancel_requested`; version number allocated from `dataset_version_sequences`; artifacts `publishing → published`; Version, profile and intelligence context inserted. Triggers forbid a `succeeded` conversion Job without a complete Version and forbid a Version without published artifacts. | `publish_version`, triggers |

**Consequences.** Only a `source_conversion` Job's publication transaction can create a Version. Discovery, planning, approval and handoff never create one. Failed, cancelled, lease-lost, mismatched or empty-output conversions leave no Version. Versions are immutable (no update/delete triggers; deletion only via the R5 deletion operation).

### S5 — DE prerequisites and readiness pre-check `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | User or system requests a plan for a Source (or a Version). |
| 2 Component | `PlanPreflight` in the planner module. |
| 3 Input | Project, subject (Source or Version), latest report and assessment, registry version, policy version, purge/deletion state. |
| 4 Processing | DET checks: Project active; Source `stored`; original available `[W]`; no deletion/purge barrier; a non-stale report exists with status `complete`/`partial`; no unresolved blockers; registry loaded; policy loaded. For Version subjects: `de-ready@v1` evaluation (D3) is *consulted* but a non-ready Version may still be planned for DE repair steps (default `[O]`). |
| 5 Output | `PreflightResult` (pass / blocked with machine-readable reasons). |
| 6 Persistence | None for a pass; a blocked attempt is not stored (nothing to audit but a request). Optional audit `plan.request_blocked` with codes `[O]`. |
| 7 Preconditions | S3/S4 complete. |
| 8 Success transition | Pass → S6. |
| 9 Failure transition | `PLAN_PREREQUISITE_MISSING` with reasons (no report, stale report, blocker, original unavailable, barrier). No LLM call, no deterministic plan; the UI shows what to fix. |
| 10 User interaction | User sees the reasons and fixes them (e.g., confirm delimiter, re-run discovery). |

### S6 — Privacy-safe context construction `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Preflight passed and a planning run was requested. |
| 2 Component | `ContextBuilder` + `ContextValidator` (pure functions). |
| 3 Input | Report `projection_json` (never `report_json` raw), registry capability descriptors (planner-visible only), policy summary, user objective text (optional, ≤ 2000 chars). |
| 4 Processing | DET: assemble typed `ContextPackage` (`extra=forbid`). Columns appear as opaque refs only (`dc_…`), with type candidates, null-rate bins, cardinality classes, confidence. No raw rows, cell values, paths, filenames, source names, secrets. Pre-send validator: schema; path/secret/high-entropy patterns; **known Source names and paths of the Project**; size caps; computes `context_digest`. User objective is screened with the same validator: default **reject** with `CONTEXT_REJECTED` and a reason code (not the offending text) `[O]`. Free-form dict fields of `DatasetIntelligenceContext` are never passed through (G11). |
| 5 Output | `ContextPackage` + `context_digest`, or a rejection. |
| 6 Persistence | Digest, size and validator version recorded in `model_invocations` (metadata only, **not** the prompt text) `[P]`. |
| 7 Preconditions | S5 pass. |
| 8 Success transition | Validated package → S7. |
| 9 Failure transition | `CONTEXT_REJECTED`: nothing is sent anywhere; user told which rule class fired. Fail closed on any validator error. |
| 10 User interaction | If the objective is rejected, the user rewrites it. Per-project approval to expose real column names is a later opt-in `[O]`. |

### S7 — Local LLM availability and provider choice `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Validated context ready. |
| 2 Component | `PlannerProviderRegistry` (`deterministic_v1`, `lmstudio_openai_compat`). |
| 3 Input | Provider config (base URL, model id, timeouts); health probe `GET /v1/models` on LM Studio. |
| 4 Processing | DET: base URL must resolve to loopback; no redirects; no proxy env; probe the model list within a short timeout; check the configured model id is present. Nothing project-derived is sent in the probe. |
| 5 Output | Provider decision `{provider, reason}`. |
| 6 Persistence | Reason recorded on the revision (`provider`, `fallback_reason`). |
| 7 Preconditions | Config valid (no remote endpoint accepted). |
| 8 Success transition | LM Studio reachable and model present → S8 with LLM provider. |
| 9 Failure transition | `LLM_UNAVAILABLE` / `LLM_TIMEOUT` → deterministic baseline proposal labelled with the reason `[O]` automatic vs user-chosen (default: automatic, clearly labelled, never silent). **No remote fallback, ever, in this scope.** |
| 10 User interaction | UI shows which provider produced the plan and why; optional "retry with local model". |

### S8 — Planner invocation and plan proposal `[P]` (LLM or DET baseline)

| Attribute | Specification |
|---|---|
| 1 Trigger | Provider chosen. |
| 2 Component | `plan_proposal` Job (new kind) running `PlannerProvider.propose(context)`; or synchronous deterministic baseline for the legacy route (unchanged). |
| 3 Input | `ContextPackage`; response JSON schema derived from the registry; sampling parameters fixed in config. |
| 4 Processing | LLM: `POST /v1/chat/completions` with `response_format: {type:"json_schema", json_schema:{name, strict, schema}}` (LM Studio OpenAI-compatible `[U]` model-dependent behaviour). Strict, duplicate-key-rejecting JSON parse. At most 2 attempts: the second is a repair retry carrying error **codes only**. Timeouts per attempt. Output is a *proposal*: steps (capability id and version, args by evidence ref, dependencies, rationale text). The model never supplies classes, digests, ids or approvals. |
| 5 Output | Raw proposal object (in memory) → S9; or `LLM_INVALID_OUTPUT`. |
| 6 Persistence | `model_invocations` row: provider, model id, context digest, attempt count, outcome code, latency; no prompt/response bodies. |
| 7 Preconditions | S7 chosen provider; Worker slot available (head-of-line blocking behind conversions is a flagged trade-off `[O]`). |
| 8 Success transition | Parsed proposal → S9. |
| 9 Failure transition | Invalid output after retries → `LLM_INVALID_OUTPUT` → deterministic baseline (labelled) or no plan `[O]`. Cancel → Job `cancelled`, nothing stored. Crash → Job recovery re-runs; idempotent by `(subject, context_digest, provider)` key. |
| 10 User interaction | None during generation; user may cancel. |

### S9 — Plan validation, policy checks, classification `[P]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Proposal produced. |
| 2 Component | `PlanValidator`, `PolicyEngine`. |
| 3 Input | Proposal, registry (version/digest), policy version, evidence set, assessment. |
| 4 Processing | DET: schema; capability exists, subject kind and `planner_visible`; args typed; column refs exist in the evidence; DAG acyclic; step cap; preconditions satisfiable; every sampled universal assumption has a verify step; resource caps; planner-set fields forbidden; restricted-string scan on all text; server derives each step's class (destructive/sensitive/expensive/override/safe) from registry metadata + args; compute `step_digest`, `plan_digest`, `evidence_set_digest`. |
| 5 Output | `PlanRevision` (valid or invalid) with validation report and per-step classes. |
| 6 Persistence | One transaction: `plans` (if new), `plan_revisions` (immutable, supersedes pointer), `plan_steps`, `plan_evidence_refs`; audit `plan.proposed` (actor `agent` for the proposal, `system` for validation). Invalid revisions are stored and non-executable. |
| 7 Preconditions | Evidence still current at commit time (digest recheck inside the transaction). |
| 8 Success transition | `valid` → S10 `awaiting_approval`. |
| 9 Failure transition | `invalid` → stored with codes (`PLAN_INVALID`), never approvable. Evidence went stale mid-run → `PLAN_STALE`, discard. |
| 10 User interaction | None; user sees the validation report. |

### S10 — Approval boundary `[P]` (policy details `[O]`)

| Attribute | Specification |
|---|---|
| 1 Trigger | User opens a `valid` revision. |
| 2 Component | `ApprovalService`. |
| 3 Input | Revision id, digests, list of gated steps; confirmation payload with `explicit_confirmation: true` and acknowledged gated step keys. |
| 4 Processing | USER + DET. Recommended default: plan-level approval plus mandatory per-step acknowledgement of gated steps on the same screen. Facts are re-derived at confirm time and compared to the digests (precedent `[W]` Source Purge). Quarantine review is a separate, later interaction and cannot be pre-approved. |
| 5 Output | Immutable `PlanApproval` bound to `plan_revision_id`, `plan_digest`, `evidence_set_digest`, registry/policy versions, acknowledged steps, `expires_at`. |
| 6 Persistence | `plan_approvals` insert-only; audit `plan.approved`. |
| 7 Preconditions | Revision `valid`, current (not superseded), evidence not stale, not expired, original available `[W]`. |
| 8 Success transition | Approval → eligible for S11. |
| 9 Failure transition | Stale → 409 `PLAN_STALE`; superseded → 409 `PLAN_SUPERSEDED`; expired → `APPROVAL_EXPIRED`; missing acknowledgements → `APPROVAL_INCOMPLETE`. A new revision requires a new approval; nothing inherits. |
| 10 User interaction | **Required.** User approves the whole plan, acknowledges each gated step, or rejects/asks for a new revision. Auto-approval of harmless steps is a policy outcome, not a bypass `[O]`. |

### S11 — Execution handoff (current scope ends here) `[P]` over `[C]`

| Attribute | Specification |
|---|---|
| 1 Trigger | Worker maintenance hook (`PlanExecutor.tick`) finds an approved revision with undispatched ready steps; or an explicit user "run". |
| 2 Component | `PlanExecutor` (module in the existing monolith; not a service). Uses `JobService` in-transaction creation (precedent: `create_source_upload_in_transaction`). |
| 3 Input | Approved revision, step DAG, step execution rows, Job states. |
| 4 Processing | DET. Per step: re-check (revision current/approved/unexpired; evidence digest recomputed; capability version still supported; preconditions incl. `[W]` original available; deletion barrier; active-conversion policy `[O]`). Then in **one write transaction**: insert `plan_step_executions` (attempt_no, idempotency key from `hash(revision, step, attempt_no)`) and create the Job through `JobService`. Inline steps (`dataset.ensure`) execute through the existing service call in the same transaction. |
| 5 Output | `plan_step_executions` rows linked to Jobs; derived plan status. |
| 6 Persistence | `plan_step_executions` (insert-only; trigger: a retry row only after the prior Job is `failed`/`cancelled`); `jobs` row via existing API; audit `plan.step_dispatched` (actor `system`). |
| 7 Preconditions | Approval valid; step dependencies satisfied (predecessor Job `succeeded`). |
| 8 Success transition | Job `queued` → Worker claim → D1. Step state derived from Job state. |
| 9 Failure transition | Precondition fails → step `blocked` with code `DISPATCH_PRECONDITION_FAILED`, plan flagged `replan_recommended`. Idempotent duplicate dispatch → unique key returns the existing row. Crash between insert and Job create is impossible (single transaction). Job `failed` → dependents `skipped`; retry only by explicit user action → new attempt row and new Job. User cancel → `JobService.cancel` on active Jobs; dependents `skipped`. |
| 10 User interaction | Optional "run/cancel/retry". Failure of a step surfaces to the user; no automatic retry. |

---

## 4. Downstream integration points (not designed in detail)

| ID | Stage | Integration contract |
|---|---|---|
| D1 | DE execution | Existing `source_conversion` Job (`raw_text_first`, `malformed_record_policy: fail`). Worker semantics unchanged `[C]`. |
| D2 | Version publication | Existing atomic publication transaction (V1–V7). Result keys limited to `_safe_result` allow-list; the plan executor reads `dataset_version_id` from the Job result. |
| D3 | Readiness evaluation | `ReadinessService` evaluates `de-ready@v1` for a Version on publication and on demand; insert-only `readiness_evaluations` `[P]`. |
| D4 | Data Science gate | `require_ready(version_id, contract)` called at DS plan creation and at DS step dispatch; DB trigger for future DS job kinds (pattern of the 0012 triggers). **DS does not start before this passes.** The legacy `plan_dataset_analysis` route stays unchanged (proposal only, never executes). |

## 5. State-transition diagrams

### 5.1 Source `[C]` (verified states) + report linkage `[P]`

```
 receiving ──finalize ok──▶ stored ──(purge confirmed)[W]──▶ content: purge_pending ─▶ purged
     │                          │                                  └─▶ cleanup_failed
     └──error/abort──▶ failed   └──(duplicate content)──▶ stored(duplicate_of)
```
Source row states other than `receiving`/`stored`/`failed` are `[U]`. Content state (`[W]`): available / purge_pending / purged / missing / cleanup_failed.

### 5.2 Job `[C]`

```
 queued ──claim──▶ running ──ok──▶ succeeded
    │                │ ├──error──▶ failed            (terminal; retry = new Job)
    │                │ └──cancel──▶ cancel_requested ──▶ cancelled
    └──cancel──▶ cancelled   running/cancel_requested + lease expired ──reclaim(attempt+1, fencing+1)──▶ running
```
A successful return wins over a racing cancel.

### 5.3 DiscoveryReport `[P]`

```
 (job queued) ─▶ (job running) ─▶ complete | partial | unsupported      (immutable once written)
 any state ──▶ invalidated (derived: original purged / newer policy version / integrity mismatch)
```
No mutation; invalidation is derived from other rows.

### 5.4 Plan revision (derived lifecycle) `[P]`

```
 proposed ─validate─▶ valid ──approve──▶ approved ──dispatch──▶ executing ──all steps ok──▶ completed
     │                   │                  │                        ├──step failed──▶ failed (retry by new attempt)
     └──▶ invalid        └─new revision─▶ superseded                 └──cancel──▶ cancelled
 valid/approved ─evidence stale─▶ stale     approved ─ttl─▶ expired
```
Persisted facts are immutable rows (revision, validation result, approval, executions, lifecycle events). Displayed state is derived.

### 5.5 PlanStepExecution `[P]`

```
 pending ─deps ok & rechecks ok─▶ dispatched(Job queued) ─▶ running ─▶ succeeded
    │                                   │                        └──▶ failed | cancelled
    └─precondition fails─▶ blocked     predecessor failed ─▶ skipped
```
`dispatched/running/succeeded/failed/cancelled` are read from the linked Job; `pending/blocked/skipped` are derived.

### 5.6 Approval `[P]`

```
 (none) ─confirm ok─▶ active ──ttl──▶ expired       active ─revision superseded─▶ void
```

### 5.7 Readiness evaluation `[P]`

```
 (Version published) ─▶ ready | not_ready(blockers) | incomplete(unknown checks)   (immutable per evaluation; re-evaluate creates a new row)
```

## 6. Where user input is required (summary)

| Moment | Required? | Why |
|---|---|---|
| Choose/create Project; upload Source | yes | Starting inputs. |
| Resolve discovery blockers / low-confidence facts the plan depends on | yes, only when blocking | Samples cannot confirm ambiguity. |
| Rewrite a rejected objective | yes, only on `CONTEXT_REJECTED` | Privacy. |
| Approve plan; acknowledge gated steps | yes | Approval boundary. |
| Quarantine review (if ever opted in) | yes, separate | Needs the exact report; cannot be pre-approved. |
| Retry failed step; cancel | on demand | No automatic retry. |
| Destructive actions (Source purge, Version delete) | yes, existing commands | `planner_visible: false`; the Planner can never propose them. |
