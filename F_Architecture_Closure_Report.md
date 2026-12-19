# X-AgenticDB — Architecture Closure v1.2
## F — Architecture Closure Report

Tags: `[V]` verified (read in source/docs or computed) · `[D]` documented decision · `[P]` proposed here · `[H]` hypothesis · `[U]` unknown · `[O]` owner decision · `[W]` working tree only.
Nothing was executed against the repository: no tests, builds, migrations, conversions or benchmarks. No timing is guaranteed by this architecture.

## 1. What was and was not readable

| Item | Status |
|---|---|
| `implementation_v0.3.1.md`, `frontend_backend_contract_matrix_v0.3.1.md`, `phase_0_to_6_implementation_spec_v0.3.1.md` | read (targeted sections; the 222 KB implementation doc was searched and read where relevant, not line-by-line) |
| Repository (clone at HEAD `5339149`) and Phase 2 baseline ZIP | read for conversion, config, jobs, deletion, purge `[W]` |
| Performance audit and its audit-time source snapshot | read |
| `architecture_consistency_report_v0.2.md` | **not found** among the files I could read; every statement that would have come from it is labelled otherwise |
| Microsoft Data Formulator 0.7.0 files (`ModelSelectionDialog.tsx`, `model_registry.py`, `client_utils.py`, `dfSlice.tsx`, `store.ts`) | **could not be retrieved** (the fetch tool refused the GitHub URLs; search did not surface them). I make **no claim** about their internals. Attach the five files if you want a source-level comparison. |
| HEAD `pyproject.toml` | not in the package; dependency versions come from the audit-time snapshot `[U for HEAD]` |

## 2. Decisions closed (proposed, awaiting your confirmation)

| Decision | Where | Status |
|---|---|---|
| Multi-file input = manifest of independent Parquet Parts; no glob, no default consolidation | ADR-CL-01 | proposed |
| Grouping by deterministic proposals; explicit confirmation rules; partition guard | ADR-CL-02 | proposed |
| Immutable manifest revisions with digest | ADR-CL-03 | proposed |
| Parent coordinator + persistent ledger, slice Jobs, no child Jobs; exact publication rule; state definitions | ADR-CL-04 | proposed |
| In-process Resource Governor issuing permits | ADR-CL-05 | proposed |
| AIMD concurrency, hysteresis, fail-conservative on UNKNOWN | ADR-CL-06 | proposed |
| Per-task DuckDB instance with explicit threads/memory/temp; no mid-query change assumed | ADR-CL-07 | proposed |
| App-level admission by request class; no Redis/Celery/Kafka | ADR-CL-08 | proposed |
| Three profiling tiers; `profile_completeness` enum | ADR-CL-09 | proposed |
| Derived artifact ownership; `derivation_key`; shared reference function | ADR-CL-10 | proposed |
| Narrow LLM gateway; no LiteLLM | ADR-CL-11 | proposed |
| `CredentialStore` over OS keyring; no plaintext fallback | ADR-CL-12 | proposed |
| `local_only` / `api_enabled` with consent, no fallback | ADR-CL-13 | **needs owner confirmation** |
| Write-time schema reconciliation, no silent coercion | ADR-CL-14 | proposed |
| `TaskRunner` interface; in-process default | ADR-CL-15 | proposed |

## 3. The twelve contradictions

For each: location, inconsistency, resolution, affected components, migration needed. Locations are as I verified them; where a line number is not given, I did not record it.

| # | Location | Inconsistency | Resolution | Affected | Migration |
|---|---|---|---|---|---|
| 1 | `source_files.integrity_status` column; workflow `_is_valid_version` checks `!= mismatch`; Ready gate depends on it `[V]` | App code never writes `ok`/`mismatch` (only test SQL) `[V]`, so the gate cannot ever see a mismatch | The authoritative integrity evidence is the re-hash performed by `verify_member` at job start and again at publication (ADR-CL-04 rule 4). Either (a) the build coordinator writes the column from that result, or (b) the gate reads the ledger result and the column is deprecated `[O]`; this package recommends (a) because the column already exists | sources, workflow gate, publish, Explorer readiness, tests | no schema change for (a); behaviour change only |
| 2 | `plan_approvals.approval_kind (user\|policy_auto)` in my earlier Planner spec vs `explicit_confirmation: Literal[True]` in the `[W]` purge code and deletion API `[V]` | `policy_auto` appears in no v0.3.1 document and in no code, only in my earlier spec `[V]`; confirmation semantics differ between flows | `approval_kind='user'` requires `explicit_confirmation: true`; `policy_auto` has no confirmation field, can only be created by the system under a project setting for all-safe plans, and is not used by any flow in this package | Planner spec, approval API, tests | none now |
| 3 | v0.3.1 matrix F-34 "CLN-1 201 (sync)" vs implementation tool table line 580 (`propose_cleaning_plan` "async: mostly") vs Phase 6 file list (no cleaning `jobs.py`) `[V]` | Described as both sync and async | The documents lean sync (matrix + file list); the tool table says "mostly" for the whole compute row, which includes quality (a Job). Pick **sync 201** if proposal generation stays pure and fast on the profile summary, with the planner purity test; otherwise async 202 with a Job. Decision is yours `[O]`; the matrix row must state one behaviour | matrix, Phase 6, frontend hook, tests | none |
| 4 | ADR-0004 vs conversion code vs Existing-Parquet intake `[V]` | Parquet validation/reuse described in several places with different depth | One definition: footer + schema + decode in bounded batches, reuse by reference with `owns_file=0`, never rewritten (ADR-CL-14 last paragraph) | conversion, intake, tests | none |
| 5 | `blocked` state: named in the brief as a durable state; the Job state CHECK has no such state `[V]`; I did not locate a v0.3.1 definition of its lifecycle `[U]` | No durable lifecycle defined | `blocked` lives on tasks and BuildRuns with reasons and exits (ADR-CL-04); Job state set unchanged | build_*, UI, tests | new tables only |
| 6 | Source Purge `[W]` vs artifact ownership | Purge protects shared paths via path-key comparison but ownership is implicit; R5 does it separately `[V]` | Shared reference function + `content_ref_kind` + part references (ADR-CL-10) | purge, R5, GC, recovery | one column on `artifacts` |
| 7 | `jobs.source_id NOT NULL`, `dataset_versions` one source/one job `[V]` vs quarter groups | Single-source assumption | SourceSet/Revision/BuildRun/Parts (ADR-CL-01/03/04) | jobs, versions, lineage, Explorer, tests | jobs rebuild + new tables |
| 8 | v0.3.1 §L.2 external mode with consent vs 18 Dec "no remote fallback" decision vs the brief | Conflicting statements of what is allowed | ADR-CL-13: opt-in `api_enabled`, never fallback | privacy, gateway, UI | consent tables (R8) |
| 9 | Profiling progress | Brief states profiling progress does not represent the real stage; the single conversion Job runs profiling inside `run()` `[V]`, and I did not verify the exact event payloads `[U]` | Real counters: parts completed, columns completed; indeterminate + elapsed otherwise (B3, N-09, N-18) | jobs events, UI | none |
| 10 | Single-slot worker vs parent/child | A parent waiting for children would deadlock `[V reasoning]` | Ledger with slice Jobs (ADR-CL-04) | worker, coordinator | none |
| 11 | No resource monitoring; static knobs `[V]` | Concurrency and limits uncoordinated across layers | One Governor, hierarchy (E §5) | conversion, API, profiling | none |
| 12 | ADR-0004 says profile after publication and failure must not invalidate Version; implementation requires a profile row before a Version exists (trigger + publish) `[V]` | Documented vs implemented contradiction; readiness conflates validation and profiling | Split: Version publishes with an **essential** profile; extended after publication; readiness distinguishes `validated`, `profile_completeness`, and later DE readiness (`de-ready@v1` of the earlier spec requires essential only) `[O]` | publish, trigger, intelligence context, readiness | trigger change; backfill rule for old Versions |

## 4. Uncertainties still open

| ID | Uncertainty | Impact |
|---|---|---|
| U-01 | Effect of changing DuckDB `threads` while a query runs (docs do not say) | optimization only; design avoids it |
| U-02 | RSS vs `memory_limit` with approximate aggregates | memory safety factor; TaskRunner default |
| U-03 | Which profile expressions dominate the 1.20 s/expression cost | optimization targets |
| U-04 | Whether `duckdb==2.0.1` shares DuckDB 2.0 docs' `async_threads` default | thread accounting |
| U-05 | `file_row_number` stability for keyset pagination on 2.0.1 | preview design |
| U-06 | PyArrow 26.0.1 GIL behaviour in reads | overlap of validation with CPU tasks |
| U-07 | HEAD dependencies (`psutil`, `keyring`, HTTP client at runtime) | dependency ADRs |
| U-08 | Windows memory-pressure signal; Windows credential size limit | Windows specifics |
| U-09 | Whether files in the quarter are daily files (91 equals the days of a calendar Q2; a coincidence until shown otherwise) | completeness rule choice only; the design does not depend on it |
| U-10 | Determinism of DuckDB Parquet output bytes across runs | confirms why identity uses `derivation_key` not content hash |
| U-11 | LiteLLM exact licence terms and wheel size (not opened) | irrelevant to the decision unless revisited |
| U-12 | Data Formulator 0.7.0 internals | none for the decisions; UX comparison deferred |

## 5. Risks

| ID | Risk | Mitigation |
|---|---|---|
| RK-C1 | Jobs-table rebuild migration corrupts triggers/FKs | rebuild on a copy in tests; foreign-key check; legacy flow regression suite |
| RK-C2 | Ledger and filesystem diverge after crash | fencing on every write, verified hashes before reuse, recovery sweep, crash tests |
| RK-C3 | Governor throttles incorrectly (flapping, false RED) | observe-only first; hysteresis; manual override; RX-01/05 |
| RK-C4 | In-process OOM kills the API | explicit memory limits, safety factor, TaskRunner ready for subprocess |
| RK-C5 | Extended metrics arrive late and consumers assume presence | explicit `profile_completeness`, per-consumer contract tests |
| RK-C6 | Storage budget (20 GiB) blocks the quarter | owner decision or measurement; not hidden by raising limits blindly |
| RK-C7 | Over-prompting in grouping UX | exact-rule one-click proposals |
| RK-C8 | Dependency growth (`psutil`, `keyring`, HTTP client) | ADR entries; pinned versions; import-linter boundaries |
| RK-C9 | Provider/consent mistakes leak data | gateway-only egress; canary tests; consent bound to endpoint version |

## 6. Assumptions

1. Single-user, single-machine, loopback-only app `[D]`. 2. Originals are copied into the workspace and stay immutable `[V]`. 3. The reference machine is representative only for tests. 4. One heavy Job at a time (`max_heavy_jobs=1`) stays; parallelism is inside the slice. 5. The files of one quarter share a schema or differ only by approved reconciliation. 6. Synthetic data is used for all benchmarks; the real dataset is never touched.

## 7. Required experiments (before the dependent decision, not before design acceptance)

BX-01…BX-12, RX-01…RX-06 as defined in E §9. Minimum set before enabling concurrency: BX-01, BX-04, RX-02, RX-03. Minimum set before moving metrics out of the publication path: BX-01, BX-06.

## 8. Requirement classes (brief §23)

| Class | Items |
|---|---|
| **Hard correctness** | row-count equality; no partial Version; no quarter mixing; no silent coercion; no secrets in browser/logs; no deletion of referenced artifacts; truthful progress; no "fully profiled" at essential |
| **Safety limits** | Σ threads ≤ budget; Σ memory ≤ budget; temp limits on every instance; queue caps; disk floor; UNKNOWN ⇒ conservative |
| **Performance targets** | none defined (to be set after BX-01/BX-04) |
| **Provisional targets** | sample interval, smoothing window, N samples, cooldown, K_max, safety factors, reserve cores/memory (E §6) |

## 9. Dependencies and interactions with the earlier Planner specification

- New capability `dataset.build@1` (creates a BuildRun and its slice Job); `source.convert@1` stays for the legacy single-source path. The active-conversion guard (OD-11) generalizes to one active BuildRun per `(dataset, revision)`.
- The shared jobs-table rebuild covers discovery/plan Job kinds and `dataset_build`/`profile_extended` in one migration `[O]`.
- Readiness `de-ready@v1` adds the condition `profile_completeness ≥ essential`; extended is informational.
- ADR-CL-13 supersedes only the "no remote at all" sentence of the earlier spec's provider ADR; no-fallback stays.
- New runtime dependencies: `psutil`, `keyring`, an HTTP client — each needs your approval.

## 10. Owner decisions requested (all remain OPEN until you answer)

1. **OA-CL-1:** confirm or reject `api_enabled` mode (ADR-CL-13).
2. **OA-CL-2:** approve the jobs-table rebuild migration (vs a weaker alternative) (ADR-CL-04).
3. **OA-CL-3:** integrity evidence route for contradiction 1: (a) write `integrity_status` from verification, or (b) deprecate it.
4. **OA-CL-4:** cleaning proposal sync vs async (contradiction 3).
5. **OA-CL-5:** storage budget for a quarter-size project (measure first or set explicitly).
6. **OA-CL-6:** retention of unpublished completed parts (TTL or until discard).
7. **OA-CL-7:** whether extended profiling is required for any later stage (this package says informational).
8. **OA-CL-8:** backfill rule for existing Versions' `profile_completeness` and cardinality.
9. **OQ-CL-1:** native Anthropic/Gemini adapters now or later.
Existing owner items stay open and untouched: OA-01, OA-02, final agent count, Registry/Tool, Memory/RAG, WorkflowRun timing.

## 11. Postponed
See C4. Task A (12-part independent review), Data Science, UI/UX implementation and the eight-area technical review remain paused.

## 12. Evidence-level statement
Every figure on your run is your own or arithmetic on it (E §2). Every "DuckDB documents…" or "psutil documents…" statement comes from documentation I retrieved by search this session; none was confirmed by running the software. The architecture does not guarantee a processing time; it makes time observable, bounded in concurrency, resumable, and decomposed so that optimization can be done on evidence.
