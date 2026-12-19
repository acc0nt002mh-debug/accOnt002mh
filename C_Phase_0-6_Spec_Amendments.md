# X-AgenticDB — Architecture Closure v1.2
## C — Updated Phase 0–6 Implementation Specification (amendments to `phase_0_to_6_implementation_spec_v0.3.1`)

Tags: `[V]` verified · `[D]` documented · `[P]` proposed · `[O]` owner decision · `[U]` unknown.
**Scope.** Architecture amendments only. No implementation is started; no Data Science, no full agent architecture. The v0.3.1 phase spec defines M1 as Phases 0–6 (Foundation → Sessions/intake → Job runtime → Canonical ingestion → Explorer → Profiling → Quality/Cleaning proposal) `[V]`. The repository's actual state differs from that plan (threaded single-slot worker, one conversion Job doing everything; no `ingest_attempts`/`profile_version`/`verify_source_integrity` as such) `[V]`, so this document defines **closure phases R0–R8** that sit *on top of* what already exists, then maps them to the original phases.

## C1. Closure phases (new sequence)

| Phase | Name | Behaviour change? | Depends on |
|---|---|---|---|
| **R0** | Baseline instrumentation | none | — |
| **R1** | Telemetry + Resource Governor (observe-only, then conservative admission) | admission only | R0 |
| **R2** | SourceSet, revisions, manifest, grouping UI (no processing) | additive | — (parallel with R0/R1) |
| **R3** | BuildRun + ledger + per-part artifacts + atomic multi-part publication (single-file degenerate first) | yes | R1, R2, jobs-table rebuild |
| **R4** | Group census, schema reconciliation, partition guard | yes | R3 |
| **R5** | Tiered profiling; move extended metrics out of publication; completeness enum | yes | R3 (R4 for group typing) |
| **R6** | Adaptive concurrency K>1 | yes | R1, R3, benchmark data |
| **R7** | API admission, backpressure, truthful progress UI | yes | R1, R3 |
| **R8** | Provider/credential setup, privacy modes (only if owner confirms ADR-CL-13) | additive | independent |

First implementation scope requested by the brief — Dataset Intake → Verified Parquet → Data Profiling — equals R0, R2, R3, R4, R5 with R1 before any concurrency. Quality, Cleaning, Transformation and DS stay as in v0.3.1.

## C2. Per-phase specification

### R0 — Baseline instrumentation
- **New:** per-stage wall and CPU time recorded in job events and an internal diagnostics table; peak RSS (process); temp-directory size; disk I/O bytes; DuckDB `EXPLAIN ANALYZE` JSON per statement behind a diagnostics flag, stored with column refs only; synthetic benchmark generator and runner under a tools/ or tests/ path (not shipped runtime) `[P]`.
- **Unchanged:** all behaviour.
- **Dependencies:** none. **Acceptance:** a run emits stage timings summing to total within tolerance; no cell values or names in diagnostics (canary test); BX-01 reproducible.
- **Regression risk:** instrumentation overhead; verify on BX-01.

### R1 — Telemetry + Governor
- **New:** `resources.*` (A1), `GET /system/resources`, `resource_events`, ceilings API, SSE event; `psutil` dependency (justified in ADR-CL-05).
- **Modified:** conversion `_connect` reads settings from a permit instead of static config; `conversion_threads` upper validator `le=4` replaced by the Governor budget `[V current]`; old values remain defaults for the safe start.
- **Step 1 (observe-only):** sample, log, expose; no admission effect. **Step 2:** admission for heavy-create and for permit grants at K=1.
- **Acceptance:** E §10 governance tests; with telemetry disabled, behaviour equals today's defaults; RX-01 recorded.
- **Regression risk:** sampler overhead; false RED blocking work (mitigated by observe-only first and manual override).

### R2 — SourceSet / manifest / grouping
- **New:** migration for `source_sets`, `source_set_revisions`, `source_set_members`; grouping service; routes N-02…N-07; Group Review UI; schema fingerprint and partition-token extraction in `inspect`.
- **Unchanged:** upload, single-file intake, existing conversion.
- **Acceptance:** T-I1…T-I2, T-C2…T-C5 (digest determinism, immutability triggers).
- **Regression risk:** none to existing flows (additive).

### R3 — BuildRun + ledger + parts + atomic publication
- **New:** `build_runs`, `build_tasks`, `dataset_version_parts`; `dataset_build` Job kind; coordinator; routes N-08…N-15; `VersionParts` accessor; recovery sweep extension.
- **Modified (rebuild migration):** `jobs` (kind CHECK, nullable `source_id`, `source_set_revision_id`), triggers recreated; `dataset_versions` new nullable columns.
- **Step 1:** single-file one-member manifest through the new path in parallel with legacy `source_conversion`; results compared on fixtures (same row counts, same schema, same hash of canonical content where deterministic `[U]`). **Step 2:** multi-member sequential (K=1). Legacy path retired only by a later ADR `[O]`.
- **Acceptance:** T-C14, T-C15, T-C16, T-C18, deadlock test, kill-after-each-transition tests, 80-of-N leaves no Version, resume skips completed tasks.
- **Regression risks:** the jobs-table rebuild (highest-risk migration; needs a data-preserving test on a copy of a representative schema, not on real data), publication transaction size, fencing on every ledger write.

### R4 — Group census, reconciliation, partition guard
- **New:** mergeable census (exact counters summed across parts), `reconcile_schema` task, N-11, constraint evaluation from exact min/max, `GROUP_*`/`SCHEMA_*` errors.
- **Acceptance:** T-C6…T-C9, partition guard blocks a cross-quarter fixture, strict policy blocks, approved union records NULL fill.
- **Regression risk:** typing decisions change when computed at group level; keep per-file typing path for single-member revisions identical to today's.

### R5 — Tiered profiling
- **New:** essential per-part stats and merge; extended/optional Jobs; `profile_tier_runs`; `profile_completeness`; N-16…N-19; UI completeness badges.
- **Modified:** `publish_version` no longer requires extended metrics; the "profile row required" trigger is re-based on the essential profile; intelligence context sets `cardinality: unknown` until extended completes `[V current behaviour differs; backfill rule O]`.
- **Resolves** ADR-0004 vs implementation contradiction (F §3, issue 12).
- **Acceptance:** T-C11, T-C12; publication time on BX-01 reported against baseline (target set after measurement); extended job resumable per column batch.
- **Regression risk:** consumers (Quality, Explorer, intelligence) must handle missing extended metrics; contract tests per consumer.

### R6 — Adaptive concurrency
- **New:** K>1 permits, AIMD, priority/aging; observation-driven estimates.
- **Gate:** BX-04, RX-02, RX-03 results recorded; K_max default decided from data `[O]`.
- **Acceptance:** E §10 governance, reliability and stress tests; no Σ threads or Σ memory budget violation; API latency probe within the threshold chosen after baseline.
- **Regression risk:** oversubscription, throttling oscillation.

### R7 — API admission, backpressure, truthful progress
- **New:** admission middleware (ADR-CL-08), queue cap, `Retry-After`, SSE per-project cap; UI banners; per-file table.
- **Acceptance:** flood and SSE tests; no invented percentages (T-P1).

### R8 — Providers, credentials, privacy modes
- **New:** gateway, adapters, `CredentialStore`, consent, N-27…N-33. Subject to owner confirmation of ADR-CL-13 and OQ-CL-1 (native Anthropic/Gemini adapters).
- **Acceptance:** secret-absence and canary tests; `local_only` refuses non-loopback.

## C3. Mapping to original Phases 0–6

| Original phase | Status vs this package |
|---|---|
| 0 Foundation | unchanged |
| 1A/1B Sessions, immutable intake | unchanged; R2 adds grouping on top of intake |
| 2 Job runtime, SSE, recovery, integrity job | **modified** by R1 (permits), R3 (`dataset_build` slice, ledger); process-per-job **deferred** (ADR-CL-15) |
| 3 Canonical ingestion → Version v1 | **modified** by R3/R4 (per-part Parquet, multi-source, reconciliation) |
| 4 Explorer, keyset preview, lineage | **modified**: keyset key `(part_ordinal, file_row_number)`; lineage shows manifest revision and parts |
| 5 Full-data profiling | **modified** by R5 (tiers) |
| 6 Quality and cleaning proposal | **unchanged** except: Quality must accept `profile_completeness=essential`; rules needing extended metrics are marked `unavailable` instead of failing; Cleaning Proposal sync/async to be fixed per F issue 3 |

## C4. Postponed (explicit)
Subprocess `TaskRunner` default; mergeable distinct sketches (datasketches extension) `[U]`; physical compaction of parts; reference-in-place sources; native Anthropic/Gemini adapters; content-addressed storage for derived Parquet; Data Science and 12-agent architecture; UI/UX redesign beyond the screens listed.

## C5. Cross-cutting acceptance criteria
1. No Version exists unless the publication rule of ADR-CL-04 held at commit time.
2. No Σ budget violation recorded in `resource_events`.
3. Every new endpoint has the contract, error-code and secret/path-absence tests.
4. No new dependency without an ADR entry (`psutil`, `keyring`, an HTTP client).
5. OpenAPI snapshot and generated frontend types updated in the same change `[D rule]`.
