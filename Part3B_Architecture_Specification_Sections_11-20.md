# X-AgenticDB — Architecture Specification through AgenticAI-Planner
## Part 3B of 3 — Specification sections 11–20

Companion files: Part 1, Part 2, Part 3A (sections 1–10). Tags and glossary as in Part 3A. Nothing here was executed; nothing was changed in the repo.

---

## 11. Capability registry, approval and policy model `[P]`

### 11.1 Capability Registry (Decision C)

**Form.** Code-defined (a Python module of frozen Pydantic descriptors), not a database table. Versioned: `registry_version` (semver string) and `registry_digest` (hash of canonical descriptors). Plans store both. Adding a capability is a code change plus review, never a runtime action. This also answers the open "Registry/Tool" item with a recommendation `[O]`.

**Descriptor fields**

| Field | Meaning |
|---|---|
| `id`, `version` | e.g., `source.convert@1` |
| `subject_kinds` | `source`, `dataset_version` |
| `input_schema`, `output_schema` | Pydantic models; **no free-text fields** except bounded enums |
| `execution_kind` | `job` (names existing kind), `inline` (service call in the dispatch transaction), `read` |
| `side_effect` | `none`, `additive`, `destructive` |
| `reversibility` | `n/a`, `reversible_by_user_command`, `irreversible` |
| `cost_class` | `trivial`, `moderate`, `high` (derived from discovery estimate for job capabilities) |
| `privacy_effect` | `none`, `exposes_data`, `weakens_validation` |
| `preconditions` | Named deterministic predicates (e.g., `source_stored`, `original_available`, `report_current`, `header_digest_matches`) |
| `planner_visible` | Whether a plan may name it |
| `compat` | Supported predecessor versions; `deprecated_after` |

**Version 1 capabilities**

| Capability | Kind | Class | Notes |
|---|---|---|---|
| `source.discover@1` | job `source_discovery` | safe | Re-run discovery under the current policy |
| `dataset.ensure@1` | inline | safe | Calls existing `create_dataset` or verifies the existing Dataset. Name/target comes from the **user-supplied plan target**, never from the model |
| `source.convert@1` | job `source_conversion` `[C]` | safe, or expensive if `cost_class=high` | Args: `schema_policy ∈ {raw_text_first}`, `malformed_record_policy ∈ {fail}`, `header_digest`. Additive and reversible only via the user's R5 Version deletion |
| `version.verify_against_discovery@1` | inline read | safe | Compares the Version's exact census with sampled discovery facts; records per-fact match/mismatch |

**Not registered in v1 (cannot appear in a plan):** Source purge `[W]`, Version deletion `[C]`, quarantine opt-in, anything Data Science, anything that changes policy or privacy settings, any capability that executes arbitrary SQL/Python/shell. Registry visibility is the enforcement; the validator rejects unknown ids (`PLAN_INVALID: CAPABILITY_UNKNOWN`).

### 11.2 Risk classification (deterministic, server-derived)

| Class | Rule | Gated? |
|---|---|---|
| `safe` | `side_effect ∈ {none, additive}`, reversible by user command, `cost_class < high`, `privacy_effect=none` | No |
| `expensive` | `cost_class=high` (threshold `[O]`, default: estimated memory class ≥ high **or** estimated runtime ≥ 10 min **or** Source ≥ 1 GiB) | Yes |
| `sensitive` | `privacy_effect ≠ none` or `weakens_validation` | Yes |
| `destructive` | `side_effect=destructive` or `irreversible` | Yes (not registered in v1) |
| `override` | Any step that sets a value outside the policy default (e.g., future non-`fail` malformed policy) | Yes |

The model never supplies a class. The server derives it from registry metadata plus args, and stores it on the step with `step_digest`.

### 11.3 Policy decision (Decision F; **not finalized**)

Owner objective: no prompts for harmless operations; explicit control over destructive, sensitive, expensive or irreversible ones.

| Dimension | Options | Recommended default | Why |
|---|---|---|---|
| Granularity | (a) plan-level only; (b) step-level for every step; (c) **plan-level plus mandatory acknowledgement of gated steps** | (c) | One decision for a coherent plan, but gated steps cannot be approved implicitly |
| Timing | (a) at review; (b) just-in-time per step | (a) | Just-in-time prompts fragment the flow and weaken digest binding |
| Harmless-only plans | (a) always require approval; (b) policy auto-approval record by `system`; (c) user-selectable per Project | Default `propose_only` (a); (c) available | Conservative default, but "run safe plans automatically" is a setting that satisfies the no-prompt objective without removing the approval record `[O]` |
| Revision rule | New revision → new approval; no inheritance | same | UI may show a diff only |
| Binding | `revision_id`, `plan_digest`, `evidence_set_digest`, `registry_version`, `policy_version`, acknowledged gated step keys | same | Any change invalidates the approval |
| Expiry | TTL | 24 h `[O]` | Bounds stale intent; Source purge precedent uses TTL `[W]` |
| Re-approval | On expiry, new approval record on the same revision if evidence is unchanged | same | |
| Quarantine review | Separate interaction with the exact report; cannot be pre-approved by plan approval | same (owner confirmed) | |
| Who may approve | The single local user; `actor_ref` from the existing actor mechanism `[U exact]`. A chat/conversational layer may call the same API only if the UI-supplied confirmation fields are produced by an explicit user action `[O]` | | No multi-user role model was found |

**What needs approval (default policy table)**

| Operation | Gated? | Reason |
|---|---|---|
| Read-only discovery/verify steps | No | Harmless |
| `dataset.ensure` | No (but plan-level approval applies unless auto-run is on) | Additive |
| `source.convert` below the cost threshold | No (plan-level approval) | Additive, reversible by R5 |
| `source.convert` at/above threshold | Yes | Expensive |
| Anything with `privacy_effect≠none` | Yes | Sensitive |
| Quarantine opt-in | Not available in v1; when added: gated plus separate run-time review | Weakens strictness |
| Purge/deletion | Never in plans | User commands only |

### 11.4 Approval check algorithm (service, DET)

1. Load revision; require `validation_status=valid`.
2. Require no successor (`PLAN_SUPERSEDED`).
3. Recompute `evidence_set_digest` from cited reports and compare to the revision and to the request (`PLAN_STALE`).
4. Require `plan_digest` equality with the request.
5. Require every `gated` step key in `acknowledged_steps` (`APPROVAL_INCOMPLETE`).
6. Require `explicit_confirmation: true`.
7. Require the original available `[W]`, no deletion barrier.
8. Insert `plan_approvals` (`expires_at = now + TTL`) and audit, in one transaction.

---

## 12. Plan-to-Job handoff (Decision G) `[P]`

### 12.1 Boundary

The Planner persists and validates plans. The executor translates **approved** steps into existing Jobs. The Planner never calls `JobService`; the executor never calls a model. The Worker runs Jobs exactly as today `[C]`. There is no second execution engine: `PlanExecutor` owns *dispatch bookkeeping* only.

### 12.2 Step → execution mapping

| Capability | Execution | Mechanism |
|---|---|---|
| `source.discover` | Job `source_discovery` | New in-transaction creator in `JobService` |
| `dataset.ensure` | Inline, same transaction | Existing `DatasetService.create_dataset` (or existence check) |
| `source.convert` | Job `source_conversion` | New `JobService.create_conversion_in_transaction` mirroring `create_conversion` checks (dataset, source, deletion barrier, `[W]` content availability, idempotency); precedent `create_source_upload_in_transaction` `[C]` |
| `version.verify_against_discovery` | Inline read after the predecessor Job succeeded | Reads Job result `dataset_version_id` (allow-listed) and the Version's census |

### 12.3 Linkage and idempotency

- `plan_step_executions` is the sole link: `(revision_id, step_key, attempt_no)` unique; `job_id` unique; `idempotency_key = sha256("plan-step" | revision_id | step_key | attempt_no)` unique.
- The Job idempotency tuple `(key, method, path)` `[C]` is satisfied with a synthetic method/path (`INTERNAL`, `/plans/{plan_id}/steps/{step_key}`) `[U: confirm the in-transaction API can accept it]`.
- Duplicate dispatch (two ticks, a tick plus a manual `run`) collides on the unique key; the loser reads the existing row and returns it.
- Step attempt ≠ Job attempt: lease recovery increments the Job's `attempt` and `fencing_token` inside one Job `[C]`; a step retry always means a new attempt row and a new Job.

### 12.4 Dispatch transaction

One write transaction contains: precondition re-checks (revision current, approval active/unexpired, evidence digest recomputed, `header_digest` compared, capability supported, original available `[W]`, no deletion barrier, active-conversion guard), the `plan_step_executions` insert, the Job (or inline) creation, and the audit append. Commit makes the step durably *dispatched*; rollback leaves nothing. Because both rows are written together, the "plan thinks it dispatched but no Job exists" and "Job exists with no plan link" states cannot occur.

### 12.5 Dependencies, results and status

- A dependent step is dispatchable only when each predecessor's latest attempt's Job is `succeeded` (or inline result recorded).
- Results flow through the Job's allow-listed `result_json` (`dataset_version_id`, `row_count`, …) `[C]`.
- Derived step state: `pending` (no row), `blocked` (precondition failure recorded by executor event), `dispatched/running/succeeded/failed/cancelled` (from Job), `skipped` (predecessor terminal-failed or plan cancelled).
- Plan status is the fold of step states (§10.4). Nothing stores a mutable plan status.

### 12.6 Cancel and retry

- Cancel: lifecycle event + `JobService.cancel` on active Jobs (cooperative, as today).
- Retry: user action only. Allowed if the latest attempt's Job is `failed` or `cancelled` (trigger-enforced) and the approval is still valid. A retry never changes args (the step is immutable); changed intent requires a new revision.
- No automatic retries anywhere, consistent with `[C]` Job semantics.

### 12.7 Worker crash and recovery

| Crash point | Result | Recovery |
|---|---|---|
| Before dispatch commit | No rows | Next tick re-evaluates |
| After commit, Job queued | Durable | Normal claim |
| During Job run | Lease expires | Existing recovered claim (attempt+1, fencing+1, event `job.recovered`); executor only observes state |
| Executor tick dies mid-loop | Each step is its own transaction | Next tick continues |

### 12.8 Active-conversion guard (G10; `[O]`)

Recommended: a DB-level guard so only one conversion Job per `(source_id, dataset_id)` may be in `queued/running/cancel_requested`, implemented as a partial unique index (expression on `json_extract(payload_json,'$.dataset_id')`) or an insert trigger following the 0012 trigger style. This is a **behaviour change** for the existing `create_conversion` route (new 409 `ACTIVE_CONVERSION_EXISTS`, OpenAPI change). Fallback default if the owner declines: guard only in the executor, accepting that manual duplicate conversions stay possible.

---

## 13. Idempotency, concurrency, failure and recovery `[P]`

### 13.1 Transaction boundaries

| ID | Transaction | Contents | Fencing/lock |
|---|---|---|---|
| T1 | Discovery commit | Insert report (unique on `input_digest`); Job→succeeded; Job event; audit | Active-attempt check as in `publish_version`; Source/Project lock as existing readers do `[U]` |
| T2 | Plan commit | Insert `plans` (if new), revision, steps, evidence refs, `model_invocations`; Job→succeeded; audit | Active-attempt check; evidence digest recheck inside the transaction |
| T3 | Approval | Recheck + insert approval + audit | Single writer transaction |
| T4 | Dispatch | See §12.4 | Single writer transaction |
| T5 | Readiness | Insert evaluation (unique on input digest) | Idempotent |

All use the existing unit-of-work / writer-lock conventions `[C]`. Cross-process exclusion of the Worker and API is already provided by SQLite writer semantics and `ProjectWriterLock` `[C]`.

### 13.2 Idempotency keys

| Operation | Natural key |
|---|---|
| Discovery run | `(project_id, source_id, input_digest)` |
| Plan proposal | `(subject, context_digest, provider)` plus API `Idempotency-Key` |
| Approval | Replay of identical confirm returns the existing active approval |
| Dispatch | `idempotency_key` above |
| Readiness | `(version, contract, contract_version, input_digest)` |

### 13.3 Failure matrix

| Failure | Detected by | Outcome | Recovery |
|---|---|---|---|
| LLM unreachable/timeout/malformed/non-schema | Provider, validator | `fallback_reason` set; baseline plan or none | User retries; nothing sent elsewhere |
| LLM output includes unknown capability | Validator | Revision stored `invalid`; not approvable | Request new revision |
| Worker crash during proposal | Lease expiry | Recovered claim reruns; unique keys prevent duplicates; no partial plan (T2) | Automatic via existing recovery |
| Worker crash during discovery | Lease expiry | Same; report insert is unique-keyed | Automatic |
| Lease lost before T1/T2 | Active-attempt check | `PublicationAttemptLost`-style failure; no rows | New Job by user/reconciler |
| Cancel during discovery/proposal | `cancel_requested` | Job `cancelled`; no rows | |
| Evidence stale between proposal and commit | Digest recheck | Discard, `PLAN_STALE` | Re-run |
| Evidence stale between proposal and approval | Approval check | 409 `PLAN_STALE` | New revision |
| Approval expired before dispatch | Executor re-check | Step `blocked: APPROVAL_EXPIRED` | Re-approve (same revision if evidence unchanged) |
| Original purged after approval `[W]` | Executor re-check; DB triggers on Job insert/claim `[W]` | Step blocked `SOURCE_CONTENT_UNAVAILABLE`; no Job | New discovery impossible; plan marked stale |
| Source hash mismatch | Job-time re-hash | Job fails `SOURCE_INTEGRITY_MISMATCH` | New Source |
| Version deleted (R5) after plan completion | Derived | Outcome link shows deleted; plan unaffected (immutable) | |
| Double click/duplicate API call | Unique keys | Same result returned | |
| SQLite busy/locked | Existing retry/busy handling `[U details]` | Transaction fails cleanly | Retry |
| App restart | Maintenance hook | Executor resumes from persisted rows | |
| Conversion Job failed | Job state | Step `failed`; dependents `skipped` | User retry or new revision |
| Header changed between discovery and dispatch | `header_digest` check | `DISCOVERY_SCHEMA_MISMATCH`; step blocked | Re-run discovery, new plan |

### 13.4 Concurrency rules

1. The Worker is single-slot `[C]`: discovery and proposal Jobs queue behind conversions (head-of-line blocking; accepted trade-off `[O]`, see ADR-013).
2. Executor ticks are serialized per process; multi-process safety comes from unique constraints plus transactions.
3. One active conversion per `(source, dataset)` per §12.8.
4. A Source purge `[W]` takes a Project writer lock and blocks via barrier; executor re-checks and the 0012 triggers are the last line.

---

## 14. DE readiness contract (Decision H) `[P]`

### 14.1 Definition

`de-ready@v1` is a code-defined, versioned contract evaluated per Dataset Version into an immutable `readiness_evaluations` row. Statuses: `ready`, `not_ready` (with blocker codes), `incomplete` (a required check could not be computed).

### 14.2 Checks (v1) — all derivable from `[C]` data

| ID | Check | Source of truth | Required in v1 |
|---|---|---|---|
| R1 | Canonical validity | Reuse `_is_valid_version` predicate (source stored and not `mismatch`, hashes, sizes, `row_count ≥ 1`, conversion Job `succeeded` and linked, artifact published, manifest consistency, schema positions) | Yes |
| R2 | Baseline profile consistent | `dataset_profiles` row counts and columns equal Version/census | Yes |
| R3 | Source integrity | Conversion verified hash/size before and after `[C]`; `integrity_status ≠ mismatch` | Yes |
| R4 | No deletion barrier / not being deleted | Deletion tables | Yes |
| R5 | Lineage complete | Source → Job → artifacts → Version → profile → context | Yes |
| R6 | No blocking unverified assumptions | Every plan assumption of kind `sampled` that the producing plan cited is matched by `version.verify_against_discovery` (or no plan produced it) | Yes |
| R7 | Original availability | `[W]` content state | **Informational** (a Version stays valid after the original is purged; purge itself requires a published verified Version) |
| R8 | Quality review | Not implemented in `[C]` (`quality` node hard-coded unavailable) | Informational in v1; candidate Required in v2 `[O]` |
| R9 | Quarantine resolved | n/a while only `fail` exists | v2 when quarantine exists |

### 14.3 Enforcement point

- **E1:** `require_ready(version_id, contract)` is called at DS plan creation.
- **E2:** the same call at DS step dispatch (a Version that stopped being ready blocks).
- **E3:** DB trigger for future DS job kinds (pattern of `jobs_insert_requires_available_source_content` `[W]`).
- **E4:** the legacy proposal route `plan_dataset_analysis` stays proposal-only and unaffected.
- `require_ready` evaluates **live**, persists a new evaluation only when the input digest changed, and never trusts an old row blindly.

### 14.4 Versioning and compatibility

A DS consumer declares the contract id and minimum version it needs. A new contract version never rewrites old evaluations. When a contract changes, DS consumers choose when to adopt it. Evaluations are triggered at Version publication (reconciler in the maintenance hook) and on demand.

### 14.5 Blocker vocabulary

`R1_INVALID_VERSION`, `R2_PROFILE_MISMATCH`, `R3_INTEGRITY`, `R4_DELETION_IN_PROGRESS`, `R5_LINEAGE_INCOMPLETE`, `R6_UNVERIFIED_ASSUMPTION`, plus `READINESS_NOT_MET` at the API.

---

## 15. Technology and dependency decisions

| Concern | Decision | Alternatives considered | Reason |
|---|---|---|---|
| Plan/approval/dispatch state | SQLite tables in the existing DB | LangGraph checkpoints; external store | One store; no split-brain (G9) |
| Orchestration | Explicit code state machine; `PlanExecutor` in Worker maintenance hook | LangGraph; Celery/RQ; APScheduler | The workflow is a linear pipeline with one fan-out (DAG of ≤ N steps); existing Jobs already provide leases, fencing, recovery |
| LLM transport | LM Studio OpenAI-compatible `POST /v1/chat/completions` on loopback; model discovery `GET /v1/models` | Official OpenAI SDK; LM Studio native SDK | A thin HTTP client suffices; no SDK dependency. Use an HTTP client already in the project, else `urllib.request` `[U]` |
| Structured output | `response_format: {type:"json_schema", json_schema:{name, strict, schema}}` (documented by LM Studio) + local strict parse + Pydantic validation | Prompt-only JSON; tool/function calling | Schema enforcement is advisory in practice; local validation is mandatory. Docs show `"strict"` as a string in a sample; exact acceptance **UNVERIFIED** (experiment E-2) |
| Capability exposure | In-process registry | MCP server/client | MCP would expose callable tools to the model, contradicting "LLM proposes only". Not needed |
| Agent-to-agent | None | A2A | Single planner in scope |
| Retrieval/memory | None | RAG, embeddings | No corpus needed; embeddings would also have to stay local; no requirement |
| Discovery sniffing | Own deterministic window analysis in Python (stdlib) | DuckDB `sniff_csv` | Determinism and budget control; DuckDB sniffing semantics/determinism `[U]`; can be added behind the same interface |
| Parquet footer | Same reader the conversion validator uses `[U which]` | New dependency | No new dependency |
| Canonical JSON & digests | Existing `app.core.canonical_json`, `hashlib.sha256` | — | Already used by audit |
| Timers/clock | Existing `app.core.clock` | — | Testability |
| Frontend | Additive pages; generated client | New state libs | Keep generated contract |

**Experiments required before locking the LM Studio provider `[U]` (E-1…E-5; none executed):** E-1 endpoint/model listing and JIT-load behaviour when the model is not loaded; E-2 strict schema acceptance and adherence for the chosen local model(s), including `additionalProperties:false`, enums and arrays; E-3 behaviour on invalid schema, truncation by `max_tokens`, and timeouts; E-4 determinism with `temperature=0`/seed (not guaranteed); E-5 concurrency while another model request is in flight. Use only synthetic metadata projections.

---

## 16. Architecture decision records (summary form)

Each ADR: **Context · Decision · Alternatives · Consequences · Owner decision?**

**ADR-001 Discovery is a Worker Job producing an immutable report before any Version.** Context: G3, N7; the census is post-Version. Decision: `source_discovery` Job; Tier 0/1 only; never writes Versions. Alt: inline discovery in the request; run a conversion to learn facts. Consequences: needs jobs kind extension (ADR-015); intake stays unchanged. Owner: trigger default (reconciler auto-enqueue) `[O]`.

**ADR-002 Evidence basis taxonomy; sample never confirms universal claims.** Alt: single confidence score. Consequences: assumptions need verify steps (R6). Owner: no.

**ADR-003 No sampled cell values are persisted** (not in full report either). Alt: store samples locally. Consequence: smaller blast radius; user value previews need an on-demand read. Owner: confirm `[O]`.

**ADR-004 Opaque column refs in model context.** Alt: names with redaction; names opt-in per Project. Consequence: structural plans only. Owner: OD-07.

**ADR-005 Code-defined, versioned registry; destructive capabilities not planner-visible.** Alt: DB-backed registry; MCP tools. Consequence: new capabilities require code release. Owner: closes the Registry/Tool item as a recommendation.

**ADR-006 Local-only provider via LM Studio; no remote fallback; loopback enforcement.** Alt: allow remote with consent (superseded). Consequence: quality bounded by local models. Owner: remote provider would need a separate decision and ADR.

**ADR-007 Model proposes; deterministic code validates, classifies and authorizes.** Consequence: validator is the security boundary and needs the heaviest tests.

**ADR-008 Immutable plan revisions; derived status.** Alt: mutable `plans.status`. Consequence: more joins; no lost-update bugs; audit-friendly.

**ADR-009 Digest-bound approval; plan-level + gated acknowledgement; separate from quarantine review.** Alt: step-level only; just-in-time. Owner: OD-03/04/05/18.

**ADR-010 Handoff by `PlanExecutor` with single-transaction link+Job creation and insert-only execution rows.** Alt: store `plan_step_id` on `jobs` (needs rebuild and mutability); event-driven outbox. Consequence: derived status; no outbox needed because the Job row *is* the outbox.

**ADR-011 Step retry equals new Job; no automatic retries.** Consistent with `[C]`.

**ADR-012 Single SQLite store; no LangGraph, MCP, A2A, RAG, additional services.** Revisit only if: branching/looping plans with human-in-the-loop pauses exceed what the explicit state machine expresses (none today), or a requirement for non-local tooling appears.

**ADR-013 Planning run as a Job (vs synchronous request).** Pros: cancel, recovery, no request threads held. Cons: head-of-line blocking behind long conversions on the single-slot Worker. Alt: synchronous bounded request with idempotency key and nothing persisted until commit. Owner: OD-09; the synchronous alternative is viable and simpler if blocking is unacceptable.

**ADR-014 Readiness is a versioned contract evaluated live at enforcement.** Alt: stored boolean on Version (mutable; Versions are immutable). Consequence: evaluation cost on each DS entry (cheap, derived).

**ADR-015 Extend job kinds by one table-rebuild migration** adding `source_discovery` and `plan_proposal`. Alt: reuse the declared-but-unhandled `source_profile` kind for discovery and make planning synchronous (no migration to `jobs`). Consequence: rebuild must recreate triggers/indexes/FKs and is high risk; alternative is lower risk but muddies names. Owner: OD-10.

**ADR-016 Active-conversion DB guard.** Owner: OD-11.

---

## 17. Migration and backward-compatibility strategy

### 17.1 Baseline and ordering

1. **Baseline decision `[O]` OD-01:** adopt `d53e831` + the dirty tree as the design baseline, but treat Source Purge as `[W]` until committed. Recommended: commit 0012 (with its tests) before any migration of this design, because the migrator now requires a contiguous sequence `[W]`; otherwise numbers shift.
2. Proposed numbering after 0012: `0013` jobs rebuild (kinds); `0014` discovery tables; `0015` plan tables (+ triggers); `0016` readiness table; later: `0017` active-conversion guard (separate so it can be skipped).

### 17.2 Jobs rebuild (highest risk)

SQLite cannot alter a CHECK. The rebuild must: create the new table with the extended CHECK; copy rows; recreate every index and trigger that references `jobs` (`jobs_conversion_dataset_required`, `jobs_conversion_dataset_immutable`, `jobs_succeeded_conversion_requires_version_insert/update`, idempotency unique index, `[W]` 0012 triggers); preserve FKs from `job_events`, `dataset_versions`, artifacts and others; respect the migrator's transaction/foreign-key handling `[U: not read]`. Required tests: migrate from a database populated at 0012 with jobs in every state; trigger-existence checks; FK integrity check; checksum stability. If the owner prefers zero `jobs` migration, use the ADR-015 alternative.

### 17.3 API and frontend compatibility

- Additive routes only; the legacy `plan_dataset_analysis` route and `AnalysisPlan` schema are unchanged.
- Each addition regenerates `openapi.json`, `schema.d.ts` and the snapshot test (N9).
- Do not add values to `WorkflowReasonCode`/`WorkflowNodeStage` in the first phases; the exhaustive TS maps (N10) would break. New UI lives on new pages. When the workflow `plan` node becomes real, update `WorkflowStepper.tsx` and `workflowStatusPresentation.ts` in the same change.
- `JobKind`, `JobPhase`, event payload and result allow-lists change together with their validators and tests (G4).

### 17.4 Data compatibility

- Existing Sources have no report. The reconciler enqueues discovery lazily at a bounded rate (e.g., one at a time) so startup does not flood the single-slot Worker.
- Existing Versions get readiness evaluations lazily.
- All new tables are additive; no existing row is rewritten (except the jobs rebuild, which copies rows).
- Forward-only migrations `[U: downgrade support not evidenced]`. Rollback plan = restore workspace backup.

---

## 18. Dependency-aware implementation phases up to the Planner

(Design only. No implementation is started.)

| Phase | Scope | Depends on | Exit criteria |
|---|---|---|---|
| P0 | Owner decisions OD-01…OD-18 (priority: 01, 02, 03, 09, 10, 11); LM Studio experiments E-1…E-5 with synthetic metadata; commit decision for 0012 | — | Decisions recorded; experiment report |
| P1 | Pure modules: `capabilities` registry, canonical digests, `ContextPackage` + validator, plan schema and validator, deterministic provider; no DB, no routes | P0 | Unit/property tests incl. red-team corpus pass |
| P2 | Migrations 0013–0014; `source_discovery` handler; reconciler; discovery tables; evidence assessment | P1, OD-10 | Crash/recovery, fencing, determinism tests pass; no Version ever written |
| P3 | Discovery API + minimal UI (report, confidence, blockers, assertions); audit/event allow-lists | P2 | OpenAPI snapshot updated; TS builds |
| P4 | Migration 0015; plan persistence from the deterministic provider (synchronous), validation report, derived status, plan read APIs | P1, P3 | Immutability triggers and derivation tests pass |
| P5 | LM Studio provider; `model_invocations`; `plan_proposal` Job; fallback labelling | P4, E-1…E-5 | Fake-server and privacy canary tests pass |
| P6 | Approval service/API/UI with digest binding, TTL, gated acknowledgement | P4 | Stale/superseded/expired tests pass |
| P7 | Migration for guard (if approved); `PlanExecutor`; `plan_step_executions`; handoff, cancel, retry | P6, existing Jobs | Double-dispatch, crash, purge-race tests pass |
| P8 | Readiness contract, evaluations, `require_ready`, trigger scaffold | P2 (verify capability), existing Versions | Contract tests; no DS route exists yet to gate (integration only) |
| P9 | End-to-end failure-oriented suite; documentation; scope review | P5–P8 | All acceptance criteria in §19 met |

P8 can proceed in parallel with P5–P7. P4's deterministic path gives a working end-to-end flow without any LLM.

---

## 19. Acceptance criteria and failure-oriented test strategy

**Not executed.** These are required tests, not results.

### 19.1 Acceptance criteria

| ID | Criterion |
|---|---|
| AC-01 | Discovery on a stored Source writes a report and no row in `dataset_versions`, artifacts or Parquet. |
| AC-02 | Same Source and policy → identical `report_digest`; second request returns the existing report. |
| AC-03 | No sampled cell value appears in any table, log or audit row. |
| AC-04 | A request body sent to the provider contains only ContextPackage fields; canary strings planted in values, filenames, paths and column names never appear in it. |
| AC-05 | A non-loopback or redirecting endpoint is refused before any request carrying project data. |
| AC-06 | A plan naming an unregistered or non-visible capability is stored `invalid` and cannot be approved. |
| AC-07 | Approval fails with the specified code for stale, superseded, expired, incomplete cases. |
| AC-08 | Executing the same approved step concurrently yields exactly one Job. |
| AC-09 | A crash at any boundary in §13.3 leaves no plan/Job inconsistency. |
| AC-10 | A plan never creates a Version directly; Versions appear only via conversion publication. |
| AC-11 | `require_ready` refuses a Version failing any required check and accepts one passing all. |
| AC-12 | Legacy `plan_dataset_analysis` behaves exactly as before. |

### 19.2 Test matrix

| Area | Cases (negative/failure first) |
|---|---|
| Discovery | Budget exceeded → `partial` + `NOT_COMPUTED`; unsupported format; hash mismatch; file removed mid-run; lease expiry mid-run; cancel; duplicate request; sample contradicts universal claim (falsify only); header change; BOM/encoding edge; empty file; one-line file; huge line; NDJSON key variance; Parquet footer only |
| Evidence | A `SAMPLED` fact can never yield `exact`; assertion bound to wrong digest rejected |
| Context validator | Canary corpus: Windows/POSIX paths, UNC, URLs, e-mail-like, key-like tokens, high entropy, Source names of the Project, long strings; Unicode lookalikes; objective containing each |
| Provider | Unreachable; timeout; HTTP 4xx/5xx; truncated JSON; duplicate keys; extra fields; wrong types; enum violation; oversize output; non-JSON prose; redirect; non-loopback host; DNS name resolving to non-loopback; model missing |
| Validator/policy | Unknown capability; invisible capability; cycle; step cap; missing verify step for sampled assumption; planner-set class/digest; restricted strings in rationale; resource caps; `header_digest` absent |
| Persistence | Immutability triggers; one-successor constraint; subject CHECK; digest recomputation equality |
| Approval | Replay; stale; superseded; expired; missing gated acknowledgement; wrong digest; approval for invalid revision |
| Handoff | Duplicate tick; tick vs manual run; crash after Job insert before commit (rolled back); retry before prior Job terminal (trigger rejects); original purged between approval and dispatch `[W]`; deletion barrier; active-conversion guard; cancel with dependents |
| Recovery | Kill Worker during conversion → recovered claim → executor reflects state; no duplicate dispatch |
| Readiness | Each R-check fails in isolation; Version deleted; evaluation immutability; `incomplete` case |
| Contract | OpenAPI snapshot; generated TS compiles; exhaustive-map tests |
| Migration | Upgrade from populated 0012; trigger/index presence; FK check; checksum |
| Privacy | Fake LLM server records request bodies; assert zero canary hits; grep logs and audit for canaries |

### 19.3 Measurable thresholds to set during P0

Discovery wall time and memory on the largest allowed Source; proposal latency per model; acceptable fallback rate. Values are **UNKNOWN** until measured.

---

## 20. Risks, open questions and owner decisions

### 20.1 Risks

| ID | Risk | Likelihood/impact | Mitigation |
|---|---|---|---|
| RK-01 | Jobs-table rebuild corrupts triggers/FKs | Medium / High | Dedicated migration + tests; or ADR-015 alternative |
| RK-02 | Local model ignores strict schema | High / Medium | Local validation; baseline fallback; E-2 |
| RK-03 | Opaque refs give low-value plans | High / Medium | State honestly; structural plans first; opt-in names later |
| RK-04 | Head-of-line blocking of Discovery/Plan Jobs behind long conversions | Medium / Medium | Prioritize or run planning synchronously (OD-09) |
| RK-05 | Baseline drift: 0012 uncommitted; numbers shift | High / Medium | OD-01 |
| RK-06 | Validator bypass = privacy or safety failure | Low / High | Heaviest tests; fail closed; canary corpus |
| RK-07 | Frontend exhaustive maps break on enum additions | Medium / Low | Additive pages; update maps with enums |
| RK-08 | Approval fatigue or, conversely, missing control | Medium / Medium | Default `propose_only`; setting for auto-run of safe plans |
| RK-09 | `integrity_status` misread as verification | Medium / Medium | Do not use it as evidence (N1) |
| RK-10 | LM Studio behaviour differs from docs | Medium / Medium | E-1…E-5 before P5 |
| RK-11 | Discovery cost on 4 GiB Sources | Medium / Medium | Windows only; budgets; Tier 2 remains the conversion census |
| RK-12 | Active-conversion guard changes existing API behaviour | Medium / Low | Separate migration; OD-11 |

### 20.2 Open questions (all `[U]`)

1. Does the in-transaction Job creation API accept synthetic method/path for idempotency?
2. Which HTTP client is already a dependency? Which reader does `validate_parquet` use?
3. Exact shape of the API error envelope and the existing `actor_ref` semantics.
4. Migrator transaction and foreign-key handling during table rebuilds.
5. Are there frontend consumers of the plan route beyond `DatasetVersionPage`?
6. Windows-specific lock and path behaviour of the real checkout.
7. Whether publish-time enforcement of `row_count ≥ 1` exists independent of the workflow predicate.

### 20.3 Owner decision register (preferred default; none finalized)

| ID | Decision | Preferred default | Why |
|---|---|---|---|
| OD-01 | Baseline and commit of 0012; migration numbering | Commit 0012 first; design starts at 0013 | Contiguous migrator; no renumbering |
| OD-02 | Plan subject model (A) | A1 discriminated subject with `parent_plan_id` | One lifecycle; explicit lineage |
| OD-03 | Approval granularity/timing | Plan-level + gated-step acknowledgement at review | §11.3 |
| OD-04 | "Expensive" threshold | ≥ 1 GiB or ≥ 10 min or high memory class; tune after P0 measurements | Placeholder; no data yet |
| OD-05 | Approval TTL | 24 h | Bounds stale intent |
| OD-06 | Objective screening | Reject with rule class | Never echo offending text |
| OD-07 | Column names in model context | Opaque refs only; per-project opt-in later | Privacy first |
| OD-08 | Deterministic fallback | Automatic, always labelled with reason | No silent behaviour; user keeps control of re-run |
| OD-09 | Planner run as Job vs synchronous | Job (consistency with recovery/cancel) | If blocking is felt, switch to synchronous without schema change |
| OD-10 | Jobs kinds: rebuild vs reuse `source_profile` | Rebuild once (both kinds), after testing | Clear naming; one risky migration |
| OD-11 | Active-conversion DB guard | DB-level, separate migration | Prevents duplicate Versions at the lowest layer |
| OD-12 | Readiness v1 check set | R1–R6 required; R7/R8 informational | §14 |
| OD-13 | Discovery trigger and budgets | Reconciler auto-enqueue, bounded rate; budgets from §8.3 after measurement | Evidence available before planning |
| OD-14 | Conversational-layer authority | Same API; approvals require explicit UI confirmation fields | No bypass of approval boundary |
| OD-15 | Open quarantine review when a plan is superseded | Review belongs to the run, not the plan; stays open and visible | Separate concepts |
| OD-16 | Write `source_files.integrity_status` | No; derive from reports/jobs | Avoid a second source of truth (N1) |
| OD-17 | New Dataset name for Source plans | User-supplied plan target, screened, never sent to the model | Names are free text |
| OD-18 | Auto-run of safe plans | Off by default; Project-level setting | Satisfies "no prompts for harmless operations" on request |

**Existing open items (OPEN; recommendations only):** OA-01, OA-02 are not re-derived here `[U]` and remain untouched. Final agent count: this specification needs exactly one Planner. Registry/Tool: in-code registry (ADR-005). Memory/RAG: nothing here requires either. WorkflowRun timing: not required before DS; derived plan status suffices; revisit when multi-plan orchestration appears.

### 20.4 Scope statement

This specification ends at the validated, approved, digest-bound plan and its idempotent handoff to the existing Jobs/Worker. It does not design downstream DE agents, Data Science, quarantine implementation, or UI beyond the review/approval surfaces implied here. No code, migrations, API changes or commits were made.
