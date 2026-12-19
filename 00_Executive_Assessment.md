# X-AgenticDB — Architecture Closure v1.2
## 00 — Executive Assessment (read this first)

Date: 2026-12-18 · Architecture and research only. No code, migration, database, config or application file was changed. Nothing was benchmarked or executed (this environment has no DuckDB/PyArrow/network for packages), so **every performance statement below is either arithmetic on the evidence you supplied or a labelled hypothesis**.

**Evidence tags:** `[V]` verified by reading source/tests/docs in the supplied packages · `[D]` documented decision in `implementation_v0.3.1.md`/ADRs · `[P]` proposed here · `[H]` hypothesis needing an experiment · `[U]` unknown/unverified · `[O]` owner decision.

**What I could and could not read.** I read `implementation_v0.3.1.md`, `frontend_backend_contract_matrix_v0.3.1.md`, `phase_0_to_6_implementation_spec_v0.3.1.md` (headings and key sections), ADR-0004/0005/0006, the Phase 2 performance-attribution audit, and the d53e831 evidence package (19 of 32 modified files, 7 of 55 untracked). I did **not** find `architecture_consistency_report_v0.2.md` in the uploads. I could **not** fetch the Data Formulator 0.7.0 files (the fetch tool refuses URLs not found by search), so nothing here claims how Data Formulator is implemented (v0.3.1 §U.5 already records that its internals were never verified).

---

### 1. What is already architecturally sound

- **Immutable originals with streamed SHA-256, atomic publication, fenced leases.** `[V]` Conversion publishes a Version in one transaction guarded by job state, fencing token, lease owner and lease expiry; DB triggers forbid a succeeded conversion without a complete Version.
- **Raw-text-first, then typed Parquet, with full-decode validation.** `[V]` It never loads datasets into Pandas and fails closed on count mismatch.
- **Persistent jobs with recovery, idempotency and cooperative cancel.** `[V]` Single-slot worker, 30 s lease, `attempt`/`fencing_token` increments on recovery.
- **Defensive storage deletion (R5) and, in the working tree, Source Original Purge** with path-reference checks `[V][W]`.
- **Privacy boundary:** typed minimized context, no values/paths/names to a model `[V][D]`.

### 2. What is insufficient for Big Data workloads

1. **One Source → one Job → one Version** `[V]`. `jobs.source_id` is `NOT NULL`, conversion needs one `dataset_id`, `dataset_versions` has one `source_id`. A 91-file quarter cannot be expressed.
2. **Each conversion makes about ten full-data reads inside one monolithic Job** `[V]` (source hash ×2, raw COPY, CSV re-parse + Parquet scan for identity, census, typed COPY, profile, full PyArrow decode ×2, artifact hashing; logical passes counted from the audit, physical reads unmeasured). Applied per file this does not scale (below).
3. **Profiling is inside the publication path.** `[V]` The profile query runs inside `run()` before publication and a Version cannot exist without a profile row. ADR-0004 `[D]` says the opposite (profile after publication; profile failure must not invalidate the version). **This is a documented-vs-implemented contradiction.**
4. **No resource governance at all.** `[V]` Static `conversion_threads ≤ 4` (hard `le=4`), `memory_limit 2GB`, `temp 10 GiB`, `minimum_free_disk 2 GiB`; no telemetry; no `psutil`/`keyring` dependency and `httpx` is dev-only (read from the audit-time `pyproject.toml` snapshot, `duckdb==2.0.1`, `pyarrow==26.0.1`; HEAD's file was not in the package `[U]`). The plan documents (v0.3.1 §J.2 process-per-job, `max_heavy_jobs`) and the implementation (threaded single-slot worker) have diverged.
5. **No truthful stage progress inside the long queries** `[V]` (single blocking aggregate; no query progress used).
6. **Storage budgets:** default `project_storage_budget_bytes` = 20 GiB `[V]`. 91 originals alone are ≈ 12.55 GB ≈ 11.7 GiB (arithmetic on your figures) before raw Parquet, typed Parquet and temp. **Likely to block the quarter** `[H]`; measure.

**Arithmetic on your run (not a forecast).** Your 197-column file ran 1,564 s end to end: census 267 s, typed write 12 s, profiling 1,177 s (108 s elsewhere). The census had 1+7×197 = 1,380 aggregate expressions `[V formula]`; profiling had 981. Per expression, profiling cost 1.20 s versus 0.19 s for census (**6.2×**), so *the number of expressions is not what makes profiling slow; the kind of expression is* `[H]`. If 91 such files were processed one after another with today's design: 91 × 1,564 s ≈ **39.5 h** (census ≈ 6.75 h, profiling ≈ 29.75 h). This is linear extrapolation of one observation, not a prediction; it shows the per-file pipeline is the wrong unit of work for a quarter. End-to-end throughput was ≈ 224 rows/s (≈ 88 KB/s of source).

### 3. Highest-risk design gaps

| # | Gap | Why it is high risk |
|---|---|---|
| R1 | No manifest / logical-dataset entity | Cannot prevent mixing quarters or partial publication |
| R2 | Profile coupled to publication; ~30 of ~39.5 h is profiling in the extrapolation | Dominant cost sits on the critical path |
| R3 | Adding concurrency without a governor | Nested parallelism: each DuckDB instance owns its own thread pool |
| R4 | Parent/child Job deadlock hazard with a single-slot worker | Naive "one child Job per file" blocks forever |
| R5 | Work runs in the API process | A DuckDB OOM kills the API and every in-flight Job |
| R6 | Local-only privacy rule vs external providers | Needs an explicit consent mode, not a fallback |
| R7 | Plans (v0.3.1) vs code diverge | Review/contract documents describe `ingest_attempts`, `profile_version`, process-per-job that do not exist as such |

### 4. Decisions that must be closed (all have an ADR in `D_ADRs.md`)

1. Entity model for multi-file input (SourceSet manifest, BuildRun ledger, VersionPart). 2. Parent coordinator + persistent task ledger, **no child Jobs**. 3. One DuckDB instance per task with explicit thread/memory budgets owned by a Resource Governor. 4. Tiered profiling with an explicit `profile_completeness` state. 5. Atomic multi-part publication rule. 6. Privacy modes `local_only` / `api_enabled` with per-project consent and **no fallback**. 7. Narrow provider adapter, not LiteLLM. 8. Keyring-backed CredentialStore that refuses to store plaintext.

### 5. Performance levers with the greatest potential (all `[H]` until measured)

1. **Stop doing per-file census/profile as full passes.** Counts, min/max, sum/sum-of-squares and conformance counters are **mergeable**, so each part computes them once and the group merges them exactly. Non-mergeable metrics (approximate distinct, quantiles, top-k) move to an extended, resumable, column-batched job.
2. **Decouple profiling from publication** (essential in-build; extended asynchronous).
3. **Remove unused census predicates** for identifier-forced VARCHAR columns (audit proposal 3) and test query-level reuse with `EXPLAIN ANALYZE`.
4. **Replace Python tuple comparison in identity verification** with bounded Arrow batch comparison (audit proposal 2), keeping exact value equality.
5. **Governed file-level parallelism** across parts (CPU/IO mix), never exceeding one global thread budget.
6. **Incremental rebuild**: raw parts depend only on the source file, so a changed or added file reprocesses one part.

### 6. What to implement first

**R0 instrumentation (no behaviour change) → R1 Governor in observe-only mode → R2 manifest/grouping (no processing) → R3 BuildRun + ledger (single-file degenerate case first) → R4 mergeable census + reconciliation → R5 tiered profiling → R6 adaptive concurrency → R7 admission/backpressure + truthful progress → provider/credential work later.** Rationale: measure before optimizing (audit proposal 1), establish the data model before concurrency, enable concurrency last.

**I do not claim any processing time.** What can be optimized, what must be measured and what depends on hardware are separated in `E_BigData_and_Resource_Governance_Addendum.md`.

### 7. Two things you should decide first

1. **External providers.** Your earlier decision (18 Dec) was no remote fallback. This brief asks for an `api_enabled` mode. I reconcile them as: remote use only by explicit selection plus recorded consent, never as a fallback, default `local_only`. That supersedes only the part of my earlier spec that said a remote provider needs a separate ADR; ADR-CL-13 is that ADR and is **PROPOSED, awaiting your confirmation**.
2. **Whether the jobs-table rebuild migration is acceptable** (new kinds, nullable `source_id`, link to a BuildRun). It is the riskiest migration; the alternative is listed in ADR-CL-04.
