# X-AgenticDB — Architecture Specification through AgenticAI-Planner
## Part 3A of 3 — Specification sections 1–10

Companion files: Part 1 (evidence and G1–G11), Part 2 (end-to-end workflow, primary), Part 3B (sections 11–20).
Tags: `[C]` committed · `[W]` working-tree-only · `[P]` proposed · `[O]` owner decision · `[U]` unknown. Nothing here was executed; nothing was changed in the repo.

**Glossary (used consistently in all parts)**

| Term | Meaning |
|---|---|
| Source | A preserved original input file registered in a Project `[C]`. |
| Dataset | User-visible container of Versions of one logical table `[C]`. |
| Version | Immutable published conversion result (raw-text Parquet + profile + context) `[C]`. |
| Discovery Report | Immutable, pre-Version evidence about a Source `[P]`. |
| Projection | The minimized, model-safe subset of a report `[P]`. |
| ContextPackage | The only object ever sent to a model `[P]`. |
| Capability | A registry-defined, typed, versioned operation a plan step may name `[P]`. |
| Plan / Revision / Step | Aggregate / immutable proposal version / one capability invocation `[P]`. |
| Approval | Immutable record binding a user's consent to one revision's digests `[P]`. |
| Step execution | Insert-only link from a step attempt to the Job (or inline result) that ran it `[P]`. |
| Quarantine review | Separate per-run review of malformed records; not part of plan approval `[O]`/future. |
| Readiness contract | Versioned DE→DS gate, `de-ready@v1` `[P]`. |

---

## 1. Executive overview

**Purpose.** Specify, up to and including the AgenticAI-Planner and its safe execution-handoff, how X-AgenticDB turns a preserved Source into an auditable, approved plan that the existing Jobs/Worker can execute, without a second execution engine and without any project data leaving the machine.

**Verified starting point (Part 1).** Source Intake, Dataset/Version publication, Jobs/Worker with fencing and recovery, hash-chained audit, and a stateless deterministic analysis proposal exist `[C]`. There is no discovery entity, no persisted plan, no approval, no plan-to-job link, no named readiness gate, and no LLM settings. The planner can only look at an existing Version (G1).

**The design in twelve decisions `[P]`** (each justified in §16):

1. Discovery is a deterministic Worker Job producing an immutable **Discovery Report** *before* any Version exists. It never writes Versions or Parquet.
2. Evidence facts carry basis, confidence, coverage and method. A sample can falsify a universal claim but never confirm it.
3. The Planner receives only a typed, validated **ContextPackage** built from the report's **Projection**. Column names, values, paths, source names and secrets are excluded.
4. A **code-defined, versioned Capability Registry** is the only vocabulary a plan may use. Destructive operations are not planner-visible.
5. The LLM provider is **LM Studio via the OpenAI-compatible API on loopback only**, with strict JSON-schema output. A deterministic baseline provider exists for tests and as a labelled fallback. No remote provider.
6. A plan is an **immutable revision** with digests and evidence references; "current" is derived. Validation is deterministic and stored.
7. **Approval** is an immutable, digest-bound record. Plan-level with mandatory acknowledgement of gated steps is the recommended default. Plan approval, quarantine review and lifecycle are separate concepts.
8. **Handoff** is a `PlanExecutor` in the Worker maintenance hook that re-checks preconditions and, in one transaction, inserts a `plan_step_executions` row and creates the Job through the existing `JobService`. It never runs work itself.
9. Retry semantics: a step retry is a new attempt and a new Job. Lease recovery stays inside the Job.
10. Plans never create Versions; only the existing conversion publication transaction does.
11. **Readiness** is a versioned, deterministic, persisted evaluation; the DS gate is a single choke point plus a DB trigger.
12. No LangGraph, MCP, A2A, RAG or extra services. The state machine is code plus SQLite.

**What is reused vs new.**

| Reused `[C]` | New `[P]` |
|---|---|
| `JobService`, `JobWorker`, leases, fencing, cancel, recovery | `source_discovery` and `plan_proposal` job kinds |
| `DatasetService.create_dataset`, conversion, `publish_version` | Discovery module and report |
| Audit chain | `plan.*`, `discovery.*` actions |
| Source Purge digest-confirm pattern `[W]` | Plan approval service |
| Derived workflow provider | Readiness contract and evaluations |

**Current scope boundary.** The specification ends at S11: a validated, approved plan whose steps are dispatched as ordinary Jobs. Downstream DE execution, Version publication, readiness evaluation and Data Science are integration points only.

---

## 2. Functional and non-functional requirements

### 2.1 Functional

| ID | Requirement | Status |
|---|---|---|
| FR-01 | Originals are preserved, hashed, read-only, and never altered by discovery or planning. | `[C]` |
| FR-02 | Metadata Discovery runs on a stored Source before any Version exists and never creates one. | `[P]` |
| FR-03 | Each Discovery Report is immutable, digest-identified, and reproducible from its inputs. | `[P]` |
| FR-04 | Every evidence fact states basis, confidence, coverage and method. | `[P]` |
| FR-05 | Model context is built only from an allow-listed projection and validated before send. | `[P]` |
| FR-06 | Local LLM first; strict structured output; bounded retries; deterministic baseline/fallback labelled with reason. | `[P]` |
| FR-07 | Plans are persisted as immutable revisions bound to evidence and registry/policy versions. | `[P]` |
| FR-08 | Every revision is deterministically validated; invalid revisions are stored and non-executable. | `[P]` |
| FR-09 | Approval is digest-bound, expiring, and requires explicit acknowledgement of gated steps. | `[P]` |
| FR-10 | Execution is only through Jobs/Worker; each dispatch is idempotent and linked to approval, revision and step. | `[P]` |
| FR-11 | Plan status is derived from execution rows and Job states, never stored as a mutable flag. | `[P]` |
| FR-12 | Plan, approval and dispatch actions are audited with allow-listed fields only. | `[P]` |
| FR-13 | Data Science cannot start for a Version unless `de-ready@v1` passes. | `[P]` |
| FR-14 | The existing analysis-proposal route continues unchanged. | `[C]` |
| FR-15 | Destructive operations (Source purge, Version deletion) stay user-only commands. | `[C]` `[W]` |

### 2.2 Non-functional

| ID | Requirement |
|---|---|
| NFR-01 Privacy | Zero project-derived bytes leave the machine. Loopback-only LLM endpoint. Logs contain digests and codes, not values. |
| NFR-02 Local-first | No cloud service, no new daemon. LM Studio is an optional local dependency. |
| NFR-03 Determinism | Discovery, validation, classification, readiness: same inputs → same outputs. |
| NFR-04 Idempotency | Every create operation has a natural key; replays return the existing record. |
| NFR-05 Recovery | A crash at any point leaves no half-linked plan/job state; recovery uses existing lease expiry. |
| NFR-06 Bounded cost | Discovery has recorded budgets; LLM calls have timeouts and an attempt cap. |
| NFR-07 Compatibility | OpenAPI snapshot and generated TS client stay consistent; existing routes unchanged (N9). |
| NFR-08 Auditability | Hash-chained audit entries for proposals, approvals, dispatches, cancellations. |
| NFR-09 Testability | Every rule has a negative test; the provider is substitutable by a fake. |
| NFR-10 Minimal dependencies | Standard library + existing stack (`httpx`/`urllib` availability `[U]`). Each new dependency needs an ADR. |

---

## 3. Current architecture and verified gap analysis

### 3.1 Current architecture (summary of Part 1)

```
 API (FastAPI) ─▶ services ─▶ repositories ─▶ SQLite (WAL) + workspace files
                     │
                     ├─ ingestion (direct/import/resumable) ─▶ sources/source_files, originals (RO)
                     ├─ datasets  (create_dataset, conversion handler, publish_version, workflow derivation)
                     ├─ jobs      (JobService, JobWorker: single slot, 30 s lease, fencing, cancel, recovery)
                     ├─ deletion  (R5 Version deletion; [W] Source Original Purge)
                     ├─ planner   (stateless deterministic AnalysisPlan; not persisted; no Job)
                     └─ audit     (hash-chained; per-action allow-listed detail keys)
 Frontend (React/TS) generated from backend/openapi/openapi.json
```

### 3.2 Gap analysis

| Gap | Needed for | Closed by |
|---|---|---|
| G1 Planner subject is Version only | Source-level planning | §6 plan subject, §10 |
| G2 No persisted plan | Audit, approval binding | §6 tables, §10 |
| G3 No Discovery Report | Evidence | §8 |
| G4 Closed vocabularies | Registry-driven plans, new job kinds | §15, §17 (jobs rebuild migration) |
| G5 Monolithic conversion | Parametrization limits | §4 note: plan parametrizes only existing options |
| G6 No plan↔job link | Handoff | §12 |
| G7 No approval | Approval boundary | §11 |
| G8 Readiness precursor only | DS gate | §14 |
| G9 Two-store risk | State integrity | ADR-012 |
| G10 No concurrency guard | Duplicate work | §13 |
| G11 Free-form context fields | Privacy | §9 |
| N1–N11 | See Part 1 §4 | referenced inline |

**Non-gap constraint.** Conversion options are only `raw_text_first` and `malformed_record_policy: fail` `[C]`. The planner in this scope can parametrize nothing richer. Quarantine requires conversion-engine work outside this scope; it appears only as a future gated capability `convert.quarantine_opt_in` that is **not registered** in v1 `[O]`.

---

## 4. Target components and responsibilities `[P]`

All new components are modules inside the existing modular monolith. No new process or service.

| Module | Responsibility | Depends on | Must not |
|---|---|---|---|
| `discovery` | Run Tier 0/1 analyses, build report, projection, assessment; store reports; derive invalidation | `ingestion` (read Source), `storage`, `audit` | write Versions, call models |
| `capabilities` | Code-defined registry; typed schemas; metadata; registry digest | none (pure) | do I/O |
| `planner.context` | Build `ContextPackage`; pre-send validator | `discovery`, `capabilities` | read raw data |
| `planner.providers` | `PlannerProvider` protocol; `deterministic_v1`; `lmstudio_openai_compat` | `planner.context` | persist, execute |
| `planner.validator` / `planner.policy` | Deterministic validation and step classification | `capabilities`, `discovery` | call models |
| `planner.service` | Orchestrate request → preflight → context → provider → validate → persist | all above, `jobs` | execute capabilities |
| `planner.approval` | Digest-bound approval records and checks | `planner.service`, `audit` | dispatch |
| `planner.executor` | Dispatch approved steps through `JobService`; derive status | `jobs`, `datasets`, `planner.*` | run capability code itself |
| `readiness` | Evaluate `de-ready@v1`; enforce `require_ready` | `datasets` | mutate Versions |

**Import direction.** `jobs` never imports `planner`. The Worker receives the executor through a callback registered at startup (same pattern as the deletion maintenance call `[C]`).

**Legacy route.** `PlannerService.create_plan` / `plan_dataset_analysis` stays as is. New services live beside it under different routes (§7).

---

## 5. Architecture and data-flow diagrams

### 5.1 Component diagram (ASCII; not rendered)

```
                        ┌──────────────────────────── API layer ───────────────────────────┐
                        │ sources  discovery  plans  approvals  runs  readiness  (legacy plan)│
                        └──────┬──────────┬────────┬────────┬────────┬────────┬─────────────┘
                               │          │        │        │        │        │
   ingestion [C] ─────────────▶│ discovery│ planner.service │ approval│executor│ readiness
                               │ [P]      │  ├─context+validator      │        │ [P]
                               │          │  ├─providers: deterministic_v1 | lmstudio (loopback)
                               │          │  └─validator + policy     │        │
                               ▼          ▼        ▼                  ▼        ▼
                        ┌──────────────── SQLite (single store) ─────────────────────┐
                        │ sources… │ source_discovery_reports │ plans/revisions/steps │
                        │ jobs     │ plan_approvals │ plan_step_executions │ readiness │
                        └──────────────────────────────────────────────────────────────┘
                               ▲                                   ▲
                    JobWorker [C] ── handlers: source_upload, source_conversion, source_discovery [P], plan_proposal [P]
                         └─ maintenance hook: recover_*, deletion.process_pending [C], discovery reconciler [P], PlanExecutor.tick [P]
```

### 5.2 Data-flow summary

See Part 2 §1.1. Key rule: arrows into the LLM carry only `ContextPackage`; arrows out of the LLM end in the validator. There is no path from the model to Jobs.

### 5.3 Handoff sequence

```
 PlanExecutor.tick (Worker thread, maintenance hook)
   │ SELECT approved revisions with undispatched ready steps
   │ for each step:
   │   re-check: revision current ∧ approval active ∧ evidence_set_digest recomputed == approved
   │             ∧ capability supported ∧ preconditions ∧ [W] original available ∧ no deletion barrier
   │   BEGIN IMMEDIATE (Project writer lock where the existing path takes it)
   │     INSERT plan_step_executions(attempt_no, idempotency_key, approval_id)   -- UNIQUE key
   │     JobService.create_*_in_transaction(...)  OR  inline service call
   │     UPDATE nothing else (status is derived)
   │     audit.append('plan.step_dispatched')
   │   COMMIT
   ▼
 Job queued ──▶ existing claim/lease/fence/cancel/recovery
```

---

## 6. Domain model and ER `[P]`

### 6.1 Entity overview

```
 projects 1─* sources 1─* source_discovery_reports 1─* discovery_user_assertions
     │          │
     │          └─ 1─* plans (subject_kind='source')
     │ datasets 1─* dataset_versions 1─* plans (subject_kind='dataset_version')   [C]
     │
 plans 1─* plan_revisions 1─* plan_steps
              │  ├─* plan_evidence_refs ─▶ source_discovery_reports
              │  ├─* plan_approvals
              │  ├─* plan_step_executions ─▶ jobs (existing)
              │  └─* model_invocations
 plans 1─* plan_lifecycle_events
 dataset_versions 1─* readiness_evaluations
```

### 6.2 Tables (all insert-only unless stated; no UPDATE/DELETE triggers, following `dataset_versions`)

| Table | Key columns | Constraints |
|---|---|---|
| `source_discovery_reports` | `id`, `project_id`, `source_id`, `job_id`, `status` (`complete|partial|unsupported`), `policy_version`, `tool_versions_json`, `input_digest`, `report_digest`, `report_json`, `projection_json`, `projection_digest`, `created_at` | UNIQUE(`project_id`,`source_id`,`input_digest`); FK to `sources`, `jobs` |
| `discovery_user_assertions` | `id`, `report_id`, `report_digest`, `fact_key`, `value_json`, `actor_ref`, `created_at` | FK `report_id`; digest must equal the report's |
| `plans` | `id`, `project_id`, `subject_kind` (`source|dataset_version`), `source_id`, `dataset_id`, `dataset_version_id`, `parent_plan_id`, `target_json` (user-supplied Dataset target: existing id or new name; screened; never sent to the model), `created_at` | CHECK subject columns consistent with kind; subject immutable |
| `plan_revisions` | `id`, `plan_id`, `revision_no`, `supersedes_revision_id`, `plan_digest`, `evidence_set_digest`, `registry_version`, `registry_digest`, `policy_version`, `provider`, `model_id`, `fallback_reason`, `objective_digest`, `validation_status` (`valid|invalid`), `validation_report_json`, `created_by_job_id`, `created_at` | UNIQUE(`plan_id`,`revision_no`); UNIQUE(`supersedes_revision_id`) so a revision has one successor |
| `plan_steps` | `id`, `revision_id`, `step_key`, `ordinal`, `capability_id`, `capability_version`, `args_json`, `depends_on_json`, `risk_class`, `gated`, `step_digest`, `rationale_text` | UNIQUE(`revision_id`,`step_key`); acyclicity checked in code and re-verified at dispatch |
| `plan_evidence_refs` | `revision_id`, `step_key` (nullable), `report_id`, `fact_key`, `fact_digest` | FK |
| `plan_approvals` | `id`, `revision_id`, `approval_kind` (`user|policy_auto`), `plan_digest`, `evidence_set_digest`, `registry_version`, `policy_version`, `acknowledged_steps_json`, `actor_ref`, `created_at`, `expires_at` | digests must equal revision's (trigger or service check) |
| `plan_step_executions` | `id`, `revision_id`, `step_key`, `attempt_no`, `approval_id`, `job_id` (nullable for inline), `inline_result_json`, `idempotency_key`, `created_at` | UNIQUE(`revision_id`,`step_key`,`attempt_no`); UNIQUE(`job_id`) where not null; UNIQUE(`idempotency_key`); trigger: `attempt_no>1` only if prior attempt's Job is `failed` or `cancelled` |
| `plan_lifecycle_events` | `id`, `plan_id`, `revision_id`, `kind` (`cancelled|rejected`), `actor_ref`, `created_at` | |
| `model_invocations` | `id`, `job_id`, `revision_id` (nullable), `provider`, `model_id`, `context_digest`, `attempt_count`, `outcome_code`, `latency_ms`, `created_at` | no prompt or response columns by design |
| `readiness_evaluations` | `id`, `dataset_version_id`, `contract_id`, `contract_version`, `status`, `checks_json`, `input_digest`, `created_at` | UNIQUE(`dataset_version_id`,`contract_id`,`contract_version`,`input_digest`) |

Jobs table: `[P]` rebuild migration extends `kind` CHECK with `source_discovery` and `plan_proposal` (see §17). For Version-subject plans `source_id` comes from the Version.

### 6.3 Decision A — Source-bound vs Version-bound planning `[O]`

| Option | Description | Pros | Cons |
|---|---|---|---|
| **A1 (recommended)** One `plans` aggregate with discriminated subject | Source plan covers discovery-evidenced DE steps through conversion; a later Version plan is a **new** plan with `parent_plan_id` | One approval/lifecycle model; matches both stages; lineage explicit | Subject-dependent validation rules |
| A2 Two plan types | `source_plan` and `version_plan` tables | Simple per-type rules | Duplicated lifecycle, approval, executor |
| A3 Dataset-centred | Plan attaches to a Dataset across Versions | Natural for multi-version | Dataset may not exist yet (N7); blurs immutability |

Relationship rule (A1): a Source plan is never mutated when a Version appears. Its `plan_step_executions` record the Job; the Job result yields `dataset_version_id`, shown as the plan's derived **outcome**. A Version plan created afterwards references `parent_plan_id`. Evidence for the Version plan comes from the Version's profile/context plus the (still valid) Source report.

### 6.4 Invariants

1. A revision's digests never change; approvals reference them.
2. A revision has at most one successor.
3. A step execution row exists only for an approved revision (service check at insert; trigger on `approval_id` existence).
4. A step with `gated=true` can only execute if its key is in `acknowledged_steps_json` of the referenced approval.
5. Plans reference reports; reports never reference plans.
6. No table above references or writes `dataset_versions` except `readiness_evaluations` (read link) and `plans` (subject).

---

## 7. API and internal event contracts `[P]`

All routes are additive; each new route changes `openapi.json`, `schema.d.ts` and the snapshot test (N9). Error envelope: reuse the existing one `[U exact shape; mirror the current handlers]`. Paths below are under `/projects/{project_id}`.

### 7.1 Routes

| Operation id | Method & path | Request | Response | Errors |
|---|---|---|---|---|
| `get_source_discovery` | GET `/sources/{sid}/discovery` | — | latest report summary, assessment (confidence, assumptions, blockers), staleness | 404 |
| `get_discovery_report` | GET `/sources/{sid}/discovery/reports/{rid}` | — | full local report (no model use) | 404 |
| `request_source_discovery` | POST `/sources/{sid}/discovery` | `Idempotency-Key` | 202 + job ref | 409 `SOURCE_CONTENT_UNAVAILABLE` `[W]`, 422 |
| `assert_discovery_fact` | POST `/sources/{sid}/discovery/reports/{rid}/assertions` | `fact_key`, `value`, `report_digest` | assertion | 409 `REPORT_STALE`, 422 |
| `create_plan_request` | POST `/plans` | `subject{kind,ids}`, `objective?` (≤ 2000), `Idempotency-Key` | 202 + plan id + job ref | 409 `PLAN_PREREQUISITE_MISSING`, 422 `CONTEXT_REJECTED` |
| `get_plan` | GET `/plans/{plan_id}` | — | plan, current revision pointer, derived status | 404 |
| `get_plan_revision` | GET `/plans/{plan_id}/revisions/{n}` | — | steps, classes, evidence refs, validation report, digests, gated steps | 404 |
| `approve_plan_revision` | POST `/plans/{plan_id}/revisions/{n}/approvals` | `explicit_confirmation: true`, `plan_digest`, `evidence_set_digest`, `acknowledged_steps[]` | approval | 409 `PLAN_STALE`/`PLAN_SUPERSEDED`, 422 `APPROVAL_INCOMPLETE` (expiry is checked at use, not at creation) |
| `run_plan_revision` | POST `/plans/{plan_id}/revisions/{n}/run` | `Idempotency-Key` | 202 | 409 `APPROVAL_EXPIRED`, `PLAN_STALE`, `DISPATCH_PRECONDITION_FAILED` |
| `cancel_plan` | POST `/plans/{plan_id}/cancel` | — | derived status | 409 if terminal |
| `retry_plan_step` | POST `/plans/{plan_id}/steps/{key}/retry` | `Idempotency-Key` | 202 | 409 `ACTIVE_CONVERSION_EXISTS`, `PRIOR_ATTEMPT_ACTIVE` |
| `get_plan_status` | GET `/plans/{plan_id}/status` | — | per-step derived state, linked Job ids | 404 |
| `get_version_readiness` | GET `/datasets/{did}/versions/{vid}/readiness` | `?evaluate=true` optional | latest evaluation | 404 |

`run_plan_revision` is optional if the executor auto-dispatches after approval; default `[O]`: auto-dispatch after approval, with the endpoint present for resume after a blocked state.

### 7.2 Internal event contracts (no bus; two existing channels)

**Job events** (append-only `job_events`; payload keys validated by `_validate_event_payload` `[C]`, which must be extended): `discovery.started`, `discovery.progress {tier, percent}`, `discovery.completed {report_id, status}`, `discovery.failed {code}`, `plan.proposal.started`, `plan.proposal.completed {revision_id, provider}`, `plan.proposal.failed {code}`. New `JobPhase` values: `discovering`, `proposing`.

**Audit actions** (add to `_AUDIT_DETAIL_KEYS`; actor kind in brackets):

| Action | Detail keys | Actor |
|---|---|---|
| `discovery.completed` | `source_id, report_id, report_digest, status` | system |
| `discovery.assertion_recorded` | `report_id, fact_key` | user |
| `plan.proposed` | `plan_id, revision_id, plan_digest, provider, validation_status` | agent |
| `plan.approved` | `plan_id, revision_id, approval_id, plan_digest` | user |
| `plan.step_dispatched` | `plan_id, revision_id, step_key, attempt_no, job_id` | system |
| `plan.cancelled` | `plan_id, revision_id` | user |
| `readiness.evaluated` | `version_id, contract, status` | system |

No action carries names, paths, objective text, or column labels.

**Result allow-list.** `_safe_result` gains `report_id`, `revision_id`. Nothing else.

### 7.3 Idempotency headers

Create-type POSTs require `Idempotency-Key`, using the existing mechanism (same key+hash → replay; different hash → 422 `IDEMPOTENCY_KEY_REUSED`) `[C]`.

---

## 8. Discovery and evidence model `[P]` (Decision B)

### 8.1 Principles

1. Discovery reads the original read-only and never writes outside its report.
2. Every fact is `(key, scope, value, basis, confidence, coverage, method, tool_version)`.
3. Reproducibility: window positions are derived deterministically from file size and policy; same `input_digest` → same `report_digest`.
4. Honest incompleteness: a fact not computed is `NOT_COMPUTED`; budgets are recorded; `partial` status is explicit.
5. A sample can falsify but never confirm a universal claim.

### 8.2 Basis and confidence

| Basis | Meaning | Can support |
|---|---|---|
| `EXACT_STRUCTURAL` | Read from a format-defined structure (e.g., Parquet footer, file size) | Existential and universal claims about that structure |
| `EXACT_FULL` | Computed by a full scan (e.g., conversion census, D1) | Universal claims |
| `APPROXIMATE_FULL` | Full scan with an approximate algorithm | Estimates with stated error |
| `SAMPLED` | Bounded windows/records | Existential claims; falsification of universals; estimates with coverage |
| `USER_ASSERTED` | Explicit user statement bound to a report digest | Whatever the user states; flagged as unverified |
| `NOT_COMPUTED` | Budget, format or error | Nothing |

Confidence class (deterministic): `exact` (EXACT_*), `high` (SAMPLED with coverage ≥ policy threshold and no contradictions), `medium`, `low`, `unknown`. Thresholds are policy parameters `[O]` pending measurement `[U]`.

### 8.3 Tiers

| Tier | Content | Cost | Produced by |
|---|---|---|---|
| 0 | Source facts: size, sha256 (re-verified), detected format, Parquet footer schema/row count/row-group stats | O(1) / one hash pass | Discovery job |
| 1 | Windows (head, middle, tail by deterministic offsets): encoding validity, newline style, delimiter/quote candidates, header likelihood, field-count consistency, candidate type per column, null-rate estimate, NDJSON key set; size/time/memory estimates | bounded | Discovery job |
| 2 | Exact row/column counts, raw-text-validated Parquet | full scan | **existing conversion census (D1)**; not duplicated |

**Default budgets `[O]` (placeholders, to be measured `[U]`):** 3 windows × 1 MiB, ≤ 20,000 sampled records, ≤ 30 s wall time, bounded memory. Budgets and consumption are written into the report.

### 8.4 Fact catalogue (v1)

| Scope | Fact key | Typical basis |
|---|---|---|
| source | `source.integrity` (sha256/size recheck) | EXACT_FULL |
| source | `source.format` | EXACT_STRUCTURAL (parquet) / SAMPLED (text) |
| source | `text.encoding`, `text.newline` | SAMPLED |
| source | `csv.delimiter`, `csv.quote`, `csv.header_present` | SAMPLED |
| source | `csv.field_count_consistent` | SAMPLED → can only **falsify** |
| source | `row_count` | EXACT_STRUCTURAL (parquet) / NOT_COMPUTED or APPROXIMATE (text) |
| source | `cost.estimate` (time class, memory class) | APPROXIMATE |
| column | `column.ref` (`dc_NNNNNN`, bound to `header_digest`) | EXACT_STRUCTURAL / SAMPLED |
| column | `column.type_candidates` | SAMPLED (parquet: EXACT_STRUCTURAL) |
| column | `column.null_rate_bin` | SAMPLED / EXACT_STRUCTURAL stats |
| column | `column.cardinality_class` | SAMPLED (often `unknown`) |

### 8.5 Identity, digests, versioning, invalidation

- `input_digest = SHA-256(canonical_json{source sha256, size, detected_format, policy_version, tool_versions})`. Unique per Source. Same input → same row; re-requests return it.
- `report_digest = SHA-256(canonical_json(report_json))`; `projection_digest` likewise for the projection. Canonical JSON uses the existing `app.core.canonical_json` `[C]`.
- A policy or tool version change yields a new report; old reports remain (immutable) and are derived-`superseded`.
- Derived invalidation (no mutation): original purged/missing `[W]`; Source integrity mismatch; report policy version no longer supported; a newer report with higher-tier facts supersedes for planning.
- `evidence_set_digest` of a plan = hash of the sorted `(report_id, fact_key, fact_digest)` tuples it cited. Approval and dispatch recompute it.

### 8.6 Full local evidence vs model projection

| | Full report (`report_json`) | Projection (`projection_json`) |
|---|---|---|
| Audience | The local user and deterministic code | Model, via ContextPackage |
| Column identity | positional ref, header digest, optionally names (local only) | opaque ref only |
| Values | Type candidates, bins; **no raw sample values stored** (not even in the full report) `[O]` default | Bins and classes only |
| Paths/filenames | Never stored in report (the Source row has them) | Absent |

Design choice: the full report does not persist sampled cell values either. This removes a whole class of leakage and makes the report safe to export. Showing example values to the user would be a separate on-demand, non-persisted read `[O]`.

### 8.7 Column refs and conversion binding

Discovery refs are `dc_NNNNNN` (position-based) with a `header_digest` over the ordered header cells (or Parquet schema). A plan step naming columns carries `header_digest`. Dispatch compares with the Source's report digest. Conversion today assigns `column_id = column_{index+1:06d}` `[C]`; a header change between discovery and conversion cannot be detected by the existing code, so the executor verifies `header_digest` equality before dispatch and fails with `DISCOVERY_SCHEMA_MISMATCH` `[P]`. NDJSON key order cannot be inferred from windows (N6); refs for NDJSON are bound to the sorted key set and marked `SAMPLED`.

---

## 9. Privacy and trust boundaries `[P]`

### 9.1 Data classes

| Class | Examples | May enter model context? | May be logged? |
|---|---|---|---|
| L0 Secret | API keys, tokens, credentials | Never | Never |
| L1 Raw content | Rows, cell values, raw samples | Never | Never |
| L2 Identifying metadata | Source names, filenames, workspace paths, column names (default) | Never (column names: per-project opt-in later `[O]`) | Ids/digests only |
| L3 Local evidence | Full Discovery Report | No | Digest + status |
| L4 Model-safe projection | Opaque refs, type candidates, bins, confidence classes, capability descriptors | **Yes, only via ContextPackage** | Digest only |

### 9.2 Trust zones

```
 [Browser UI] ── localhost ──▶ [FastAPI backend + Worker + SQLite + workspace]  ── loopback ──▶ [LM Studio]
                                  trusted for L0–L4                                        receives L4 only
 Anything outside the machine: no path. No remote LLM, no remote embeddings, no telemetry carrying project data.
```

### 9.3 Controls

| # | Control |
|---|---|
| P1 | Base URL must resolve to a loopback address at config load and at each call; redirects disabled; proxy env ignored; any other host → provider refuses to start (`LLM_ENDPOINT_NOT_LOOPBACK`). |
| P2 | `ContextPackage` is a Pydantic model with `extra=forbid` and enumerated fields; free-form dicts from `DatasetIntelligenceContext` are never copied. |
| P3 | Pre-send validator (pure, fail closed): schema; patterns for paths, drive letters, URLs, e-mail-like strings, key-like and high-entropy tokens; exact-match scan for every Source filename, original name and workspace path of the Project; length caps; records `context_digest`. |
| P4 | The optional objective text passes the same scan; default **reject** with a rule class code, not the offending text `[O]` (alternative: redact). |
| P5 | Model output is untrusted: strict parse, schema, then deterministic validation; the model cannot set classes, digests, ids, approvals or Job parameters beyond typed capability args. Rationale text is display-only, scanned, never executed or interpolated into code/SQL. |
| P6 | Logging: provider calls log `context_digest`, sizes, outcome code and latency. Prompt and response bodies are not persisted or logged at any level. |
| P7 | Audit and Job event details use allow-listed keys (N5). |
| P8 | Capability args are typed; free text args are forbidden in v1 except bounded enums. |
| P9 | Destructive and privacy-weakening capabilities are `planner_visible: false` or gated. |

### 9.4 Threats

| Threat | Mitigation |
|---|---|
| Sensitive column names leak to the model | Opaque refs by default (P2, P3) |
| User pastes data into objective | P3/P4 |
| Model outputs a path or command | P5: no free-text execution surface; validator rejects restricted strings |
| Model suggests a destructive step | Registry visibility; validator rejects unknown capability |
| LM Studio endpoint reconfigured to remote | P1 |
| Prompt injection via report content | The report contains no free text from the file (no sample values, no names) |
| Stale approval used after evidence changed | Evidence digest recheck at approval and dispatch |
| Logs capture values | P6, P7 |

**Semantic-quality trade-off (honest note).** With opaque refs the model cannot reason about meaning of columns. In this scope the plans are structural (confirm dialect, ensure Dataset, convert, verify samples-assumed facts). Semantic cleaning proposals need name exposure or local-only deterministic rules and are out of scope `[O]`.

---

## 10. Planner lifecycle and state transitions `[P]`

### 10.1 Run sequence

1. `create_plan_request` validates subject and Project, runs preflight (Part 2 S5), and creates (or reuses by idempotency key) a `plan_proposal` Job. The response is 202 with ids.
2. The Job handler builds the context, validates it, selects the provider, invokes it (bounded), runs validation and policy, and persists plan, revision, steps, evidence refs and `model_invocations` in **one transaction** together with the Job-success transition (fenced like `publish_version`'s active-attempt check).
3. A lost lease or cancel before commit discards everything; nothing partial exists.

### 10.2 Revision rules

- First run creates `plans` + revision 1. A later run for the same subject creates revision `n+1` with `supersedes_revision_id = n`.
- Triggers for a new revision: user asks for a replan (optionally with a screened objective); evidence became stale (`replan_recommended` flag is derived and shown, never automatic); policy/registry version changed.
- LLM invocation is always user-triggered. Nothing re-plans in the background.
- A revision is never edited. "Edit" means request a new revision.

### 10.3 Stale and superseded detection (all derived)

| Condition | Formula |
|---|---|
| superseded | a row exists with `supersedes_revision_id = this.id` |
| stale evidence | recomputed `evidence_set_digest` ≠ stored, or any cited report invalidated (§8.5) |
| registry stale | `registry_version` not supported by current code |
| policy stale | `policy_version` not supported |
| expired approval | `now ≥ approval.expires_at` (clock via `app.core.clock`) |

### 10.4 Derived plan status

`proposed → valid | invalid`; `valid → approved` (an unexpired approval exists); `approved → executing` (≥1 execution row with an active Job); `executing → completed` (all steps succeeded) | `failed` (a step's latest attempt failed with no retry) | `cancelled`. Overlays: `superseded`, `stale`, `expired`. See Part 2 §5.4.

### 10.5 Cancel semantics

Cancel records a `plan_lifecycle_events` row (`cancelled`) and calls the existing `JobService.cancel` for each active linked Job. Steps not yet dispatched become `skipped` (derived). A step whose Job already `succeeded` stays succeeded (a successful return wins over a racing cancel `[C]`).

### 10.6 Fallback rules (Decision D, behaviour)

| Situation | Behaviour (default `[O]`) |
|---|---|
| LM Studio unreachable / model missing | Deterministic baseline plan labelled `fallback_reason=LLM_UNAVAILABLE`; user sees the label |
| Timeout | One bounded attempt per call; then baseline with `LLM_TIMEOUT` |
| Invalid structured output after retry | Baseline with `LLM_INVALID_OUTPUT` |
| Context rejected | No call, no plan; `CONTEXT_REJECTED` |
| Prerequisites missing | No call, no plan; `PLAN_PREREQUISITE_MISSING` |
| Baseline cannot produce a valid plan | No plan; error with reason codes |

The deterministic baseline emits only registry capabilities, so it passes through the same validator and approval path as an LLM plan.
