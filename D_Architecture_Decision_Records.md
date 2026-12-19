# X-AgenticDB — Architecture Closure v1.2
## D — Architecture Decision Records (ADR-CL-01 … ADR-CL-15)

Tags: `[V]` verified in source/docs read · `[D]` documented decision · `[P]` proposed here · `[H]` hypothesis · `[U]` unknown · `[O]` owner decision · `[W]` working-tree-only.
Every ADR states Context, Problem, Options, Decision, Rationale, Consequences, Risks, Validation plan. Status of all ADRs: **PROPOSED** (nothing here is accepted until the owner confirms). No threshold below is a measured value; "provisional" means a starting point to be calibrated by the experiments in document E.

Index: 01 entity model · 02 grouping · 03 manifest · 04 BuildRun/Jobs/Versions · 05 Resource Governor · 06 adaptive concurrency · 07 DuckDB thread/memory policy · 08 admission/backpressure · 09 tiered profiling · 10 artifact ownership · 11 provider abstraction · 12 credentials · 13 privacy modes and consent · 14 reconciliation and publication · 15 execution isolation.

---

## ADR-CL-01 — Variable multi-file input: entity model

**Context.** `[V]` One Source file maps to one conversion Job and one Version: `jobs.source_id NOT NULL`, `dataset_versions` has one `source_id`/`job_id UNIQUE`, conversion requires one `dataset_id`. `[V]` Existing-Parquet Sources are published by reference (`owns_file=0`).
**Problem.** Represent Scenarios A–E (single file, multi-file logical dataset, partitions, independent datasets, unknown layouts) without hardcoding 91 files, 132–136 MB or quarters.

| Decision | Option A | Option B | Option C | Option D | Selected | Reason | Risks | Verification |
|---|---|---|---|---|---|---|---|---|
| Multi-file dataset representation | Keep 1 Source = 1 Version; merge outside | Physically consolidate all inputs into one Parquet file | **Manifest of independent Parquet Parts per Version** | Logical view over a directory glob | **C** | Preserves per-part recovery/reuse, bounded lost work, deterministic input, no giant rewrite; glob is non-deterministic and hides schema drift | More tables; read path needs part-aware pagination | Experiments BX-04, BX-05, correctness tests T-C1…T-C12 |

**Decision.** Introduce these entities (names chosen after comparing alternatives; existing names kept):

| Concept (brief §4) | Entity | Status |
|---|---|---|
| Physical Source File | `sources` / `source_files` | `[V]` existing; immutable original |
| Group of files for one logical dataset | **`source_sets`** (mutable draft proposal) → **`source_set_revisions`** (immutable, confirmed) + `source_set_members` | `[P]` |
| Manifest describing logical dataset and its physical parts | *Input manifest* = a `source_set_revision`; *Output manifest* = `manifest.json` + `dataset_version_parts` of a Version | `[P]` |
| Logical Dataset | `datasets` | `[V]` existing container (unique `name_key`) |
| Processing Job | `jobs` (execution slices) + **`build_runs`** (durable workflow) + **`build_tasks`** (ledger) | `[V]` jobs; `[P]` rest |
| Dataset Version | `dataset_versions` (+ `source_set_revision_id`, `build_run_id`, `profile_completeness`) | `[V]` existing; `[P]` columns |
| Physical Parquet Artifact / Part | `artifacts` + **`dataset_version_parts`** | `[V]` artifacts; `[P]` parts |

A legacy single-source Version is interpreted as a manifest with one part (a view, no data rewrite).
**Read path.** `read_parquet([explicit ordered list from the output manifest])`. Never a directory glob. All parts of a Version have an identical physical schema (normalized at write time, ADR-CL-14), so `union_by_name` is not needed at read time. DuckDB documents that by default only the first file's schema is used and that `union_by_name` raises memory use `[V docs]`; both are avoided.
**Pagination.** v0.3.1 §H.4's keyset `(file_ordinal, file_row_number)` maps to `(part_ordinal, file_row_number)`; `file_row_number` is a documented `read_parquet` parameter `[V docs]`; stability on DuckDB 2.0.1 still to verify (v0.3.1 §Y.1 item) `[U]`.
**Consolidation.** Not performed by default. Allowed later as an explicit "compaction" operation that creates a new Version, justified only by a measured reason (e.g., very many tiny parts causing metadata overhead; DuckDB parallelizes per row group and prefers ~100K–1M-row row groups `[V docs]`). Your 350,605-row files are ≈ 3 default row groups of 122,880 rows `[V docs]`, so per-part scans still have a few parallel units; verify with BX-05.
**Consequences.** Migration adds tables and nullable columns; legacy Versions unchanged. **Risks.** Complexity of part-aware lineage; mitigated by one `VersionPart` abstraction. **Validation.** Property tests: manifest → parts → row counts add up; Scenario D test: selecting N files never merges them without confirmation.

---

## ADR-CL-02 — Logical dataset grouping and when the user must confirm

**Context.** Files arriving together are not necessarily one dataset (Scenario D). Quarter mixing is a stated business hazard (brief §5.7).
**Options.** A auto-group by filename/folder; B always ask; **C propose by deterministic rules, require explicit confirmation whenever confidence is not exact** (selected).
**Decision.**
1. Intake always creates independent Sources. Multi-select **never** merges.
2. A `GroupingProposal` is computed by deterministic rules (never an LLM): (a) explicit user selection; (b) schema-fingerprint equivalence classes; (c) filename pattern with one varying token (date, integer sequence); (d) folder partitions (`key=value`), (e) same detected format.
3. **Confirmation is required** when any of: more than one file; schemas not identical; a sequence gap or duplicate; members from more than one declared partition value; a declared constraint cannot be checked; the proposal is not a single exact-match rule. Exact single-file intake needs no group confirmation (an implicit one-member manifest).
4. **Partition guard** (the quarter rule): a confirmed revision may carry `constraints`, e.g. `partition_value ∈ {"2026-Q2"}` evaluated from path/filename tokens and/or from **exact** min/max of a user-designated column (mergeable census statistic). A violation sets `GROUP_CONSTRAINT_VIOLATION` and blocks publication; there is no "continue anyway" short of a new confirmed revision.
5. Independent datasets (Scenario D): the UI offers "one dataset per file" as the default for multi-select when schemas differ; each becomes its own manifest.
**Rationale.** Determinism is auditable and testable; an LLM may later *suggest* a grouping but only the deterministic validator and the user decide. **Consequences.** More UI (Group review). **Risks.** Over-prompting; mitigated by exact-rule auto-proposals the user confirms in one click. **Validation.** Tests T-C3 (no cross-quarter mixing), T-C4 (multi-select independence), T-C5 (gap/duplicate detection); numbering as in E §10.

---

## ADR-CL-03 — Manifest design (versioning, determinism, validation)

**Problem.** Make input selection reproducible and tamper-evident; detect duplicates, missing and updated files.
**Decision.**
- `source_set_revisions`: `id`, `source_set_id`, `revision_no`, `rule_json` (rule kind + parameters), `constraints_json`, `schema_policy_json` (ADR-CL-14), `completeness_json` (expected-member rule), `manifest_digest`, `confirmed_by`, `confirmed_at`. **Immutable** (no UPDATE/DELETE triggers, like `dataset_versions` `[V]`).
- `source_set_members`: `revision_id`, `ordinal`, `source_id`, `sha256`, `size_bytes`, `format`, `schema_fingerprint`, `partition_values_json`, `role` (`data`).
- **Deterministic order:** ordinal is stored explicitly. The proposal's default sort is `(partition tuple, natural-sort of display name, sha256)`; once confirmed the order is data, not a computation. Ordering is semantically meaningful only if the rule says so (`ordered: true`); otherwise order is only for determinism.
- `manifest_digest = SHA-256(canonical_json{rule, constraints, schema_policy, members[(ordinal, sha256, size, schema_fingerprint, partition_values)]})` using the existing canonical-JSON helper `[V]`. Names and paths are **not** part of the digest (privacy and renaming stability).
- **Schema fingerprint** (per file): `ordered_digest` over (position, canonical name, physical type) and `name_set_digest` over the unordered names. For text formats the type is `VARCHAR` at raw level; the sniffed dialect and header are included.
- **Duplicates:** byte-identical = equal `sha256` (existing `duplicate_of` `[V]`); a revision cannot contain the same sha twice unless `allow_duplicate_content` is explicitly set. "Updated file" = same partition token, different sha: flagged for decision.
- **Missing files:** `completeness` rule kinds: `none`, `explicit_count(n)`, `contiguous_integers(token)`, `contiguous_dates(token, step)`. `required` ⇒ blocks confirmation until satisfied or explicitly waived (waiver recorded in the revision); `advisory` ⇒ warning only. Nothing assumes 91.
- **Change of members** (add, remove, replace) always creates a **new revision**; an existing Version keeps pointing at its revision.
**Rationale.** Immutable revisions make "which files made this Version" a fact. **Risks.** Rule language growth; mitigated by a closed rule-kind list with typed parameters (no free-form code). **Validation.** Digest determinism property test (T-C2); revision immutability trigger tests; golden tests for sequence/gap rules.

---

## ADR-CL-04 — Multi-source Jobs and Versions: parent coordinator with a persistent task ledger

**Context.** `[V]` Single-slot worker, lease 30 s, heartbeat, fencing token, no automatic retry, `failed` terminal, a retry is a new Job. `[V]` `jobs.kind` closed CHECK; `source_id NOT NULL`. Brief §10 warns about the parent-waits-for-child deadlock.

| Decision | A: Parent coordinator + persistent per-part ledger, tasks are not Jobs | B: Child Jobs per file | C: Multi-slot worker + DAG scheduler | Selected | Reason | Risks | Verification |
|---|---|---|---|---|---|---|---|
| Multi-file execution | one Job slice advances a BuildRun | parent enqueues N Jobs and waits | generalize the worker | **A** | No Worker-slot dependency: the parent never waits on the queue, so the single-slot deadlock cannot occur; reuses lease/fencing; lost work bounded to one task | Long-running slice; ledger consistency | Deadlock test D-1, crash tests R-1…R-6 |

**Why not B.** With one Worker slot, a parent Job holding the slot while its children wait in the same queue never finishes. Avoiding it needs either a parent that exits (A in disguise) or more slots plus dependency scheduling (C). **Why not C now.** It changes the worker's single-slot invariant that the existing fencing and publication logic rely on, for a benefit A gets inside the process under a governor.
**Decision.**
- `build_runs` (durable workflow, user-visible): `id`, `project_id`, `dataset_id`, `source_set_revision_id`, `policy_json`, `state`, `created_at`, optional `plan_step_execution_id`.
- `build_tasks` (ledger): `build_run_id`, `task_key`, `kind` ∈ {`verify_member`, `inspect_member`, `convert_raw_part`, `validate_existing_parquet`, `census_part`, `typed_part`, `validate_part`}, `member_ordinal`, `state`, `attempt_no`, `last_fencing_token`, `input_digest`, `derivation_key`, `output_artifact_id`, `result_json`, `error_class`, `blocked_reason`, timestamps. Group-level steps (`reconcile_schema`, `publish`) are ledger rows without a member.
- A new Job kind `dataset_build` is an **execution slice**: "advance this BuildRun until a stable stopping state". Slice results are allow-listed (`build_run_id`, `build_state`, counts).
- **Resume:** a recovered or re-queued slice reads the ledger. Tasks `completed` with a verified output and matching `derivation_key` are skipped; `running`/`validating` tasks whose `last_fencing_token` is older are reset to `pending` and their attempt directories discarded or adopted only if output hash and size verify.
- **Idempotency:** `derivation_key = SHA-256(source sha256 | converter/engine version | target schema digest (for typed) | options digest)`. Same key ⇒ reuse (also across BuildRuns, enabling incremental rebuilds).
- **Retry classes:** `transient` (I/O, resource deferral): up to a small configurable limit within the same slice, with backoff; `deterministic` (corrupt input, schema conflict): never auto-retried; `decision_required`: blocks the BuildRun.
- **Jobs table:** one rebuild migration extends `jobs.kind` and makes `source_id` nullable with `CHECK (source_id IS NOT NULL OR source_set_revision_id IS NOT NULL)`. Alternative (rejected): anchor `source_id` to the first member, which falsifies lineage. Same migration serves discovery/planner kinds in the earlier Planner specification (shared rebuild) `[O]`.

**State definitions (brief §10).**

| State | Entity | Meaning |
|---|---|---|
| Pending | task, BuildRun | Not started; eligible when dependencies and governor permit |
| Running | task, Job | Executing under a fenced lease |
| Validating | task | Output written, verification in progress (not yet reusable) |
| Completed | task | Output verified, reusable via `derivation_key` |
| Failed | task | Terminal for this attempt; has `error_class`; `deterministic` failures never retried |
| Recoverable | task | `failed` with `transient` class and retry budget left; scheduler may re-queue |
| Blocked | task, BuildRun | Durable hold with a `blocked_reason` ∈ {`resource_pressure`, `disk_low`, `awaiting_decision`, `dependency_failed`, `source_unavailable`, `telemetry_unsafe`}; exits to Pending when the reason clears or the user decides; never occupies a Worker slot |
| Cancelled | task, Job, BuildRun | Stopped by user; completed parts are retained until discard |
| Partially completed | BuildRun | Slice ended with some tasks `completed` and others not; **never publishable** |
| Awaiting decision | BuildRun | Needs user action (e.g., reconciliation approval) |
| Ready to publish | BuildRun | All required tasks completed and group validations pass |
| Published | BuildRun, Version | The Version row exists; immutable |

A Job `blocked` state is **not** added: user-decision and resource holds live on the BuildRun/task, and the slice Job simply ends (`succeeded` with `build_state` in the result, meaning "reached a stable stopping state"). The existing rule "succeeded conversion ⇒ Version" `[V]` stays for `source_conversion`; for `dataset_build` the DB trigger requires a Version only when `build_state='published'`.

**Publication rule (exact).** A Version may be published **iff, inside one write transaction**: (1) the BuildRun's manifest revision is confirmed and unchanged; (2) every required member has a `completed` raw/typed part task whose output is verified; (3) group validations pass (sum of part row counts equals sum of census counts; target schema identical across parts; constraints satisfied; completeness rule satisfied or waived); (4) every member's Source integrity was re-verified in this BuildRun and no member is purged or under a deletion barrier; (5) the slice's job is `running` with matching `fencing_token` and `lease_owner`, lease unexpired, not `cancel_requested` (as `publish_version` does `[V]`); (6) all part artifacts flip `publishing → published` and the Version, `dataset_version_parts`, essential profile and context rows are inserted together. Anything else leaves **no Version**. A subset of members can be published only through a **new, explicitly confirmed manifest revision** (a different Version, marked with its revision), never by omission.
**Consequences.** Ledger tables, trigger changes, UI for per-file status. **Risks.** Ledger/FS divergence; mitigated by the existing recovery sweep extended to parts, fencing on every ledger write, and crash injection after each step (as v0.3.1 §G.3 prescribes `[D]`). **Validation.** Tests: 80-of-91 completion leaves no Version; kill after each ledger transition; two slices racing (fencing rejects the stale one); deadlock test with `max_heavy_jobs=1`.

---

## ADR-CL-05 — Resource Governor

**Context.** `[V]` No telemetry, no admission logic; static knobs (`conversion_threads` ≤ 4, `conversion_memory_limit` 2GB, `minimum_free_disk_bytes` 2 GiB). Brief §7 requires monitoring that **drives decisions**.
**Options.** A static configuration only; B dashboard without control; **C in-process Resource Governor that issues permits** (selected); D OS-level cgroup/Job Object limits only.
**Decision.** An in-process component (module `resources`) with four parts: `HardwareProfile` (detected once and on demand), `TelemetrySampler` (background thread, bounded cost), `PolicyEngine` (pure function: signals + budgets + history → capacity and a pressure level), `PermitBroker` (the only way to start heavy work). Responsibilities map to the brief's list 1–10: collect telemetry; estimate safe capacity; apply budgets; decide admission; allocate bounded concurrency; reduce under pressure; increase cautiously; prevent runaway use; expose decisions and explanations (`GET /system/resources`, decision log with reason codes); record events (`resource_events`). It is **advisory for cooperative tasks and authoritative for admission** (nothing heavy starts without a permit).
**Why not D alone.** OS limits are platform-specific and a hard memory cap kills work instead of avoiding it; they may be added later as a backstop `[O]`.
**Consequences.** New runtime dependency `psutil` (BSD-style license; adoption justified in E §3) `[U license text not read here]`. **Risks.** Telemetry is noisy or wrong; mitigated by smoothing, staleness detection and fail-conservative (ADR-CL-06). **Validation.** Tests in document E §10 (fault injection of telemetry).

---

## ADR-CL-06 — Adaptive concurrency policy

**Decision (structure; numbers are provisional).**
- Sampling interval and smoothing: fixed interval (provisional 1–2 s), exponentially weighted moving average per signal; decisions use the smoothed value **and** a floor/ceiling from the latest raw sample for emergencies.
- Pressure levels with hysteresis: `GREEN`, `YELLOW`, `RED`, `UNKNOWN`. Enter-thresholds differ from exit-thresholds; a level change requires N consecutive samples; each transition starts a cooldown.
- **AIMD control:** additive increase of one task slot only after a sustained `GREEN` window; multiplicative decrease (halve, never below 1) on `YELLOW`→`RED`; hard minimum 1, configurable maximum.
- **Safe start:** one task, threads and memory equal to today's verified defaults (2 threads, 2GB) `[V]`.
- **Admission:** `GREEN` admits a new heavy task if its estimated memory/temp fits the headroom; `YELLOW` admits nothing new and defers optional/extended work; `RED` stops admission, requests cooperative stop at the next task boundary and, only for critical memory, interrupts the lowest-priority restartable task (cost = one task re-run, bounded by ADR-CL-04 granularity).
- **`UNKNOWN`** (telemetry missing, stale or inconsistent): conservative profile = safe start values, no increase, no optional work, event `telemetry_unavailable`. It never assumes unlimited capacity.
- **Estimation:** no model initially. Each completed task records observed peak RSS/temp/elapsed per workload class (`resource_observations`); estimates start at the per-task budget and are replaced by a conservative percentile of observations (the method is specified; the percentile is `[O]`).
- **Manual override:** user-set ceilings and a "pause heavy work" switch; the governor never exceeds ceilings.
- **Fairness and starvation:** permits granted by priority class (interactive preview > essential build > extended profile > optional) with aging so extended work eventually runs when `GREEN`.
**Rationale.** Avoids reacting to blips, avoids oscillation, and mirrors well-understood congestion control. **Risks.** Mis-tuned thresholds; mitigated by observe-only first (phase R1) and calibration experiments RX-01…RX-06. **Validation.** Simulated-signal unit tests plus real stress tests (E §10).

---

## ADR-CL-07 — DuckDB thread and memory policy

**Context.** `[V]` Conversion creates a fresh `duckdb.connect(":memory:")` per attempt and applies memory/thread/temp settings (conversion.py `_connect`). DuckDB docs: `memory_limit` applies to the buffer manager only; aggregate functions with complex state (including approximate functions) allocate outside it; actual consumption can exceed the limit; lowering the limit (50–60% of RAM) is advised after OOM `[V docs]`. `SET`/`PRAGMA` configure options; per-query thread allocation inside one instance is not offered `[V docs: threads is an instance-level setting]`. DuckDB 2.0 adds an asynchronous I/O thread pool (default 4× cores, max 256, `async_threads`) `[V docs 2.0]`; whether the project's pinned `duckdb==2.0.1` shares those defaults is `[U]`. A connection used from two threads raises `ResourceInUseException` in 2.0 `[V docs]`.

| Decision | A: one shared DuckDB instance, K concurrent queries | B: **one in-memory instance per task with explicit `threads`/`memory_limit`/`temp_directory`/`max_temp_directory_size`** | C: one instance per process | Selected | Reason | Risks | Verification |
|---|---|---|---|---|---|---|---|
| DuckDB allocation | shared pool, global limits | per-task isolation | max isolation | **B for build/profile tasks; A (small fixed budget) for interactive read queries** | Matches current code; budget arithmetic is explicit: Σ task threads ≤ thread budget, Σ task memory ≤ memory budget; clean temp dirs per attempt; independent interrupt | Each instance has its own thread pool, so uncoordinated instances oversubscribe; async I/O threads add to the total | RX-02 (thread count with N instances), RX-03 (RSS vs `memory_limit`) |

**Decision.** The Governor assigns each task `(threads, memory_limit, temp_limit, async_threads?)` at **instance creation**; values are never changed on a running query. **Changing `threads` during an active query is not assumed safe or supported**; the documentation read does not state it, so it is `[U]`, tested by RX-04 before any reliance. Between tasks the Governor may change allocations freely because the next task creates a new instance. Hard rule: `Σ threads over active DuckDB instances + I/O lane threads ≤ thread_budget`, where `thread_budget` ≤ detected cores minus a reserve for the API/UI/other apps; `Σ memory_limit × safety_factor ≤ memory_budget` because outside-buffer-manager state is not capped `[V docs]`. File-level tasks therefore use few DuckDB threads each; with K tasks the per-task thread count is `floor(budget / K)` (≥ 1).
**Memory limit default.** Start from the verified 2GB `[V]`; the ceiling follows DuckDB's own guidance of 50–60% of system RAM as an upper bound for a dedicated process `[V docs]`, further reduced by the Governor's reserve (below). `max_temp_directory_size` is always set explicitly because the default is 90% of free space on the temp drive `[V docs]`, which could starve the OS.
**Nested parallelism rule.** A task is either DuckDB-parallel (CPU/IO mixed) or a single-threaded Python/PyArrow step; Python-level thread pools are only for I/O-bound lanes (hashing, copying) and are counted in the same budget.
**Validation.** RX-01…RX-06 (E §9).

---

## ADR-CL-08 — API admission, queues and backpressure

**Context.** `[V]` API and Worker share a process; Uvicorn is a pinned dependency. Uvicorn's `--limit-concurrency` returns an immediate 503 for connections/tasks beyond the limit and does not queue, and `--backlog` is an OS accept queue `[V docs]`. SSE streams are long-lived connections and would consume that limit.
**Decision.** Do not use Uvicorn limits as the primary control. Apply **admission by request class** in the application:

| Class | Examples | Control |
|---|---|---|
| Light read | status, lists, workflow, telemetry | Small per-route token bucket against runaway client loops; no governor involvement |
| Stream | SSE | Cap concurrent streams per project; event coalescing `[V coalesces progress]` |
| Heavy-create | start build, profile, discovery, plan proposal | Idempotency-Key `[V]`; unique active-work guard (partial unique index on active BuildRun per `(dataset_id, source_set_revision_id)`); queue length cap; Governor `can_enqueue` check |
| Interactive query | preview/sort/filter | Bounded concurrent DuckDB reads (small fixed budget); statement timeout |
| LLM | Planner calls | One at a time locally; per-provider rate limiter |

Responses: `429 RATE_LIMITED` (+`Retry-After`) for token-bucket denial; `409` for duplicate-active work with a link to the existing run; `503 OVERLOADED` (+`Retry-After`, reason code, no internal detail) when heavy-create is refused because the Governor is `RED`/`UNKNOWN`-degraded or the queue is full; heavy work is **queued, not rejected**, when the queue has room. Client retry guidance: exponential backoff with jitter; creation requests are retried with the same Idempotency-Key. The "2–3 requests per second" example is not a design constant; every limit is a configuration value with a documented default `[O]`.
**Is a sophisticated queue needed?** No. A bounded persistent job table plus in-process scheduling is sufficient for a single-user local app `[P]`; Redis/Celery/Kafka are not justified by any requirement.
**Cancellation.** Existing cooperative cancel `[V]`; build cancel marks the BuildRun and cancels the slice Job; completed parts are retained.
**Validation.** Flood test (N create requests ⇒ ≤ configured active/queued heavy runs), SSE connection cap test, overload response contract tests, UI stays responsive during a build (latency of `GET /jobs/{id}` measured, threshold set after baseline).

---

## ADR-CL-09 — Tiered profiling and honest completeness

**Context.** `[V]` Profiling executes inside conversion; Version requires a profile row. `[D]` ADR-0004 says profile after publication. Evidence: your run had profiling ≈ 75% of elapsed time (1,177 of 1,564 s); per-expression cost 6.2× the census's `[arithmetic]`.
**Options.** A keep one monolithic profile in the build; B skip expensive metrics; **C three tiers with explicit completeness** (selected).
**Decision.**

| Tier | When | Metrics | Exactness | Mergeable per part? |
|---|---|---|---|---|
| **Essential** (inside the build; required for publication) | Per part, merged at group | row count; per-column non-null/null/empty counts; type-conformance counters (census); numeric min, max, sum, sum of squares ⇒ mean/std (exact, merged); date min/max; column byte sizes and row-group stats from Parquet footers; partition-constraint evidence | exact | yes |
| **Extended** (separate asynchronous Job after publication; resumable) | After `published`, governor permitting | `approx_count_distinct`, string length statistics, approximate quantiles/histograms, duplicate-row detection, correlation on a disclosed sample | approximate/sampled, always labelled | no (group-level over the output manifest, column-batched) |
| **Optional** (user-selected) | On demand | top-k values (row-level, class L3), exact distinct for chosen columns, regex/pattern profiles, time gaps | exact or labelled | no |

- **Every metric** stores `method ∈ {exact, approximate, sampled, unavailable}`, algorithm, tool version, coverage `[D]` (extends §H.5).
- **`profile_completeness`** on the Version: `none | essential | extended_partial(k of n columns) | extended_complete`. A Version is "fully profiled" only at `extended_complete`; the UI, API and the readiness contract refer to the enum, never to a boolean.
- **Cardinality in the intelligence context** is `unknown` until extended completes. This replaces the current behaviour where the context carries a cardinality class derived at publication `[V]`; a migration/compat rule is required for existing Versions `[O]`.
- Extended profiling runs as column batches; each batch is a ledger row, so progress is real ("columns completed / total") and resumable. Batch size is a benchmark parameter (BX-07): fewer scans vs smaller aggregate state.
- Aggregate-state risk: DuckDB documents that approximate aggregates use memory outside the buffer manager `[V docs]`; batching bounds it.
- **Distinct sketches across parts** are not mergeable through SQL results alone; mergeable sketches need an extension (e.g., the community `datasketches` extension `[V search result]`; adoption `[U]`) and are deferred. Group-level queries over the manifest list are the baseline.
**Rationale.** Keeps useful metrics, removes the ≈ 75% from the publication path, and makes completeness truthful. **Risks.** Extended results arrive later; consumers must handle absence; mitigated by explicit states. **Validation.** BX-06/BX-07/BX-08 and tests that no code path labels a Version fully profiled at essential.

---

## ADR-CL-10 — Parquet artifact ownership and references

**Context.** `[V]` Artifacts have `owns_file`; Version deletion (R5) counts `version_refs`, `artifact_path_refs`, `source_path_refs`, `chunk_path_refs` before deleting any file; `[W]` Source Purge's `_path_has_other_references` checks other Sources, all artifacts' paths and upload chunks and moves a shared path to state `shared` instead of unlinking.
**Decision.** Ownership is **derived, not counted**. A file may be unlinked only when no row references it from: `dataset_version_parts`, legacy Version artifact columns, active `build_tasks.output_artifact_id`, the derivation cache (completed tasks within retention), other Sources, upload chunks. Existing-Parquet parts are references with `owns_file=0`; the requirement "purging an original never deletes a Parquet artifact still referenced by a published Version" holds because the referenced path is shared (already modelled by `[W]` `shared`) and R5 preserves `owns_file=0` paths `[V]`.
**Residual weakness `[V]`.** The checks compare path strings (`canonical_path_key`). They are correct but implicit. Hardening `[P]`: add `artifacts.content_ref_kind` (`owned_derived | source_reference`) and make the reference query a single shared function used by R5, purge, GC and recovery, with a test that every deletion path calls it.
**Content-addressed storage.** Not adopted for derived Parquet: DuckDB output bytes are not guaranteed deterministic across runs/thread counts `[H]`, so content hash is a poor identity for derived files. Identity for reuse is the `derivation_key` (ADR-CL-04). Hash-based dedup remains for originals (`duplicate_of`) `[V]`.
**Modified-after-intake.** Originals are copied into the workspace as read-only files with a recorded hash `[V]`; identity is re-verified by re-hashing at job start/end and at BuildRun publication. `source_files.integrity_status` is not written by app code `[V]`; the closure resolution is in F §3 (issue 1). A future "reference in place" source mode (no copy, to save disk) is **not** adopted: it would make identity depend on a mutable external file; revisit only with measured disk pressure `[O]`.
**Cleanup.** Staging directories are per-attempt, swept by recovery `[V]`; completed-but-unpublished parts of a `partially_completed` BuildRun are kept for a retention period `[O]` (default proposed: until the user discards or a configurable TTL) and counted against the project storage budget.
**Validation.** Deletion matrix tests (R5 × purge × GC × recovery) with shared and unshared paths; crash injection during part publication.

---

## ADR-CL-11 — Local and external provider abstraction (LiteLLM vs narrow adapter)

**Context.** Target providers: LM Studio, Ollama, vLLM (OpenAI-compatible) and, optionally, OpenAI, Azure OpenAI, Anthropic, Gemini. `[V]` v0.3.1 §U.4 already scopes Model Setup (providers, write-only key, real connection test, activation only after a successful test).
**Comparison.**

| Criterion | LiteLLM SDK | Narrow adapter over an OpenAI-compatible HTTP client |
|---|---|---|
| Provider coverage | 100+ via one interface `[V search]` | OpenAI-compatible endpoints (LM Studio, Ollama, vLLM, OpenAI, Azure with deployment URL); native adapters added per provider when needed |
| License | MIT for SDK/proxy; an `enterprise/` folder needs a paid license `[V search; LICENSE not opened]` | Own code + client library license |
| Dependency size/maintenance | Large dependency surface (the repository is reported at ≈ 2 GB `[V search]`; wheel size `[U]`) | Small |
| Structured output / tools | Provider-translated | LM Studio documents `response_format: json_schema` on `/v1/chat/completions` `[V search]`; adapter passes it through and **validates locally** |
| Egress control | Library can call many hosts; egress policy must wrap it | Gateway is the sole egress by construction; loopback rule enforced in one place |
| Timeouts/retries/rate limits | Provided, provider-specific | Implemented once in the gateway, uniform and testable |
**Decision.** **Narrow `LLMGateway` with provider adapters; no LiteLLM.** Phase A adapters: `openai_compatible` (covers local servers and OpenAI/Azure-style endpoints). Native Anthropic/Gemini adapters only if the owner confirms the need (OQ-CL-1). Revisit LiteLLM if three or more non-OpenAI-compatible providers become requirements. The gateway is the single egress point (import-linter contract `[D]`); it owns timeouts, bounded retries (idempotent calls only), per-provider rate limiting, capability flags (`structured_output`, `tools`, `streaming`) discovered by test and recorded, and typed errors (`PROVIDER_UNREACHABLE`, `PROVIDER_TIMEOUT`, `PROVIDER_AUTH_FAILED`, `MODEL_NOT_FOUND`, `INVALID_PROVIDER_RESPONSE` … `[D]`).
**Runtime dependency.** An HTTP client is needed at runtime; `httpx` is dev-only at the audit snapshot `[V snapshot]`. Either promote `httpx` (already pinned for tests) or use the standard library; decision in phase R8 `[O]`.
**Data Formulator.** Its model setup is a UX inspiration the owner named; I could not read its source here, so no behaviour is copied or claimed. The adopted ideas are only those listed in §U.4 of the current plan.
**Validation.** Contract tests against a local fake server; LM Studio experiments (strict schema acceptance, JIT model loading, error shapes) `[U until run]`.

---

## ADR-CL-12 — Credential security

**Decision.** `CredentialStore` interface: `put(ref, secret)`, `get(ref)`, `delete(ref)`, `exists(ref)`; secrets are write-only through the API and **never** returned, logged or stored in SQLite or browser storage. Backends in preference order: (1) `keyring` backend for the OS store (Windows Credential Locker, macOS Keychain, Freedesktop Secret Service/KWallet) `[V docs]`; (2) an **environment-variable reference** (`api_key_env`) that stores only the variable name; (3) otherwise **refuse** with `CREDENTIAL_STORE_UNAVAILABLE`. **No plaintext file fallback.**
**Known platform limits.** On macOS, any Python script run from the same Python executable can read secrets stored by keyring without an OS prompt `[V keyring docs]`: mitigate by a dedicated service name and, if packaged, a signed executable; do not claim stronger isolation. On Linux headless systems Secret Service may be unavailable `[V keyring docs]`; keyring may fall back to a null/degenerate backend on Windows/macOS in odd cases `[V keyring docs]`, so the store checks the active backend class at startup and refuses to treat a null backend as storage. Windows Credential Manager size limits for a secret `[U]`.
**Lifecycle.** create (write-only) → test (fixed L0 text, no project data) → activate (only after a successful test on the current config version) → replace (new secret, config version bump, deactivates if active) → delete (removes secret and reference). Logs and audit store only `credential_ref` and `has_credential`.
**Dependency.** `keyring` (MIT/PSF dual license `[V search]`) is a new runtime dependency; justified because the requirement is OS-protected storage and writing our own per-OS bindings is riskier.
**Validation.** Tests: secret absent from DB, logs, API responses, OpenAPI examples, error messages; canary secret scan across all log outputs; backend-unavailable path; redaction filter unit test.

---

## ADR-CL-13 — Privacy modes and external-API consent (reconciliation) — **PROPOSED, owner confirmation required**

**Conflict to resolve.** v0.3.1 §L.2 `[D]` already allows an `external` mode with consent and schema aliasing. The 18 Dec decision `[stated]` forbids any remote fallback that sends project data off the machine. The new brief asks for an API-enabled mode with explicit consent. These are compatible only if "no fallback" is separated from "explicit opt-in".
**Decision.**
- Two modes per project: **`local_only` (default)** and **`api_enabled`**. In `local_only` the gateway refuses every non-loopback destination, regardless of configuration.
- `api_enabled` requires, per project, a recorded **consent**: provider id + endpoint host, data classes allowed (default: L0 and aliased L1; L2 separately; L3 never), timestamp, revocable, bound to the current provider config version (changing endpoint invalidates consent). The user sees a **ContextPackage preview** (what will leave the device, size, digest) before the first send and can re-inspect any past send's redacted copy and hash `[D llm_requests]`.
- **No fallback, in either direction:** a failed local call never triggers a remote call; a failed remote call never triggers another remote provider or a silent local substitution; the only fallback is the deterministic planner, always labelled.
- Only the minimized, validated `ContextPackage` (opaque column refs, bins, confidence classes; no rows, secrets, paths, file/source/dataset names, or free-text from data) can be sent; the same validator applies to local and remote.
- **Supersession.** This ADR supersedes the sentence in the earlier specification (Part 3A ADR-006) that excluded all remote use; it keeps "no remote **fallback**". If you do not confirm `api_enabled`, the gateway ships with loopback-only adapters and the consent table is not created.
**Validation.** Canary tests (planted values/paths/names never in outbound bodies), mode-switch tests, "remote disabled when mode is local_only" test using a fake non-loopback host, consent-invalidation tests.

---

## ADR-CL-14 — Schema differences, reconciliation policy and silent-coercion ban

**Context.** Brief §5 questions 8–10. `[V]` Raw-text-first typing with a census; `ConversionOptions` offers only `raw_text_first` and `malformed_record_policy: fail`.
**Decision.** Reconcile at write time so every Part of a Version has the identical target schema; the policy is part of the confirmed revision:

| Situation | Default | Needs explicit user approval? |
|---|---|---|
| Identical ordered schema | proceed | no |
| Same names, different order | align by name; record mapping | no (recorded), shown in review |
| Added column in some files | policy `strict`: block | yes: choose `union_fill_null` or `exclude_column` |
| Missing column in some files | policy `strict`: block | yes: `union_fill_null` (NULL is a real value; recorded per part) |
| Renamed column | block | yes: explicit mapping table |
| Changed raw type (text formats) | raw level is all `VARCHAR`: lossless | typing decided at group level |
| Type conflict at group typing (census) | column stays `VARCHAR` | user may override type; conversion fails closed on casts |
| Incompatible (different column sets, no overlap) | block, suggest "independent datasets" | yes |
Union is acceptable only when approved and recorded; **there is no silent coercion** anywhere. Group typing uses merged census counters (exact sums), so the decision is made once for all parts; typed parts are then written per part with that target schema. Raw parts depend only on their source and are reusable when the target schema changes `[P]`.
**Existing Parquet inputs.** Validated per part (footer, schema, decode in bounded batches `[D ADR-0004]`); reused by reference when their schema equals the target schema after the approved policy; otherwise they are converted via the typed projection like text inputs, never mutated.
**Validation.** Tests T-C6…T-C9 (each row above; "strict" blocks; approved union records NULL-fill; no part has a different schema; row counts preserved).

---

## ADR-CL-15 — Execution isolation (`TaskRunner`)

**Context.** `[V]` Heavy work runs in threads inside the API process (a daemon monitor thread plus `interrupt()` for cancel `[V conversion.py 937–966]`). v0.3.1 §J.2 `[D]` describes a spawned process per job; the code does not. A DuckDB or PyArrow memory blow-up in-process can terminate the API and all in-flight Jobs.
**Options.** A keep in-process threads; B spawn a process per concurrent task (`multiprocessing` `spawn`, Windows-safe); C hybrid behind an interface.
**Decision.** Introduce a `TaskRunner` interface now (`run(task) → result`, with cancel and resource report), default implementation `InProcess` (today's behaviour), and specify `Subprocess` as a drop-in. Switch the default only if experiment RX-03 shows RSS overshoot beyond `memory_limit` large enough to threaten the API, or crashes are observed `[H]`. The `Subprocess` runner costs: process start, IPC of small results (tasks are coarse, so the overhead is small relative to minutes-long tasks `[H]`), and a separate DuckDB instance anyway. Benefit: crash isolation, a real kill for non-cooperative tasks, accurate per-task RSS.
**Python concurrency note.** Threads help only I/O-bound or GIL-releasing work (large-buffer hashing, PyArrow/DuckDB native code); the Python tuple comparison in identity verification is GIL-bound and gains nothing from threads `[V code reading + CPython behaviour]`, which is another reason to replace it with Arrow batch comparison.
**Validation.** Kill-the-task and OOM-injection tests; API latency during a build; process count and RSS accounting.
