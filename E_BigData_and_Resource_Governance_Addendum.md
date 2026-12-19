# X-AgenticDB — Architecture Closure v1.2
## E — Big Data and Resource Governance Addendum

Tags: `[V]` verified (source/docs/arithmetic) · `[D]` documented decision · `[P]` proposed · `[H]` hypothesis · `[U]` unknown · `[O]` owner decision.
**Nothing in this document guarantees a processing time.** Numbers marked *provisional* are starting points for experiments, not measured results. No benchmark, test or build was executed for this package; DuckDB, PyArrow and pandas are not installed in the analysis environment.

---

## 1. Workload classification

The code and your measurements define the work. Cost classes are given per operation; "bound" is a hypothesis unless noted.

| # | Operation | Where today | Bound (hypothesis) | Parallelism available | GIL / nesting note | Class |
|---|---|---|---|---|---|---|
| 1 | Upload / copy into workspace | upload sessions, 16 MiB chunks `[V]` | I/O | sequential per file; one active upload session `[V]` | none | I/O |
| 2 | Source SHA-256 (before and after) | conversion `[V]` | I/O + CPU (hashlib releases the GIL for large buffers `[U: verify]`) | across files | counted in the I/O lane budget | mixed |
| 3 | Format/encoding/dialect sniff | bounded sample `[D]` | CPU, tiny | none | small | sequential |
| 4 | CSV→raw Parquet (`COPY`) | DuckDB `[V]` | CPU+I/O | DuckDB internal | one instance per task | mixed |
| 5 | Raw identity verification | CSV re-parse + Parquet scan, Python tuple compare in 8,192-row batches; ≈ 3m16s in the audit run `[V audit]` | **GIL-bound Python** | threads do not help `[V reasoning]` | replace with Arrow batch comparison (audit proposal #2) | CPU (Python) |
| 6 | Schema census (1+7C aggregates) | DuckDB `[V]` | CPU | DuckDB internal | one instance | CPU |
| 7 | Typed Parquet write | DuckDB `COPY` `[V]`; ≈ 12 s in your run | CPU+I/O (zstd) | DuckDB internal | one instance | mixed |
| 8 | Essential profile | `2C+4N+3V` aggregates `[V]` | CPU | DuckDB internal | one instance | CPU |
| 9 | Extended profile (4N+3V-style set incl. approx) | now inside conversion | CPU, memory (aggregate state outside buffer manager `[V docs]`) | per column-batch | one instance per batch | CPU+memory |
| 10 | Full PyArrow decode of both Parquets | validation `[V]` | CPU+I/O | per file; GIL released in C++ `[U]` | outside DuckDB budget; counts toward the thread budget | mixed |
| 11 | Artifact hashing | `[V]` | I/O | across files | I/O lane | I/O |
| 12 | Atomic publication | SQLite transaction `[V]` | none | exclusive | serialized by SQLite writer lock | sequential |
| 13 | Interactive preview/sort/filter | DuckDB read, keyset `[D]` | mixed, small | bounded concurrent reads | shared small instance | interactive |
| 14 | LLM call (Planner) | not yet | network/GPU, external | one at a time locally | gateway rate limiter | external |

Memory-bound risk points: operations 9 and 10 (aggregate state and decoded row groups); disk-bound: 4, 7 (temp/spill), 11.

## 2. Evidence from your 197-column run (arithmetic only)

Inputs you gave: 137,917,865 bytes; 350,605 rows; 197 columns; total 26m04s (1,564 s); census ≈ 4m27s (267 s); typed write ≈ 12 s; profiling ≈ 19m37s (1,177 s); ≈ 1,380 census aggregate expressions and ≈ 981 profile expressions.

| Quantity | Value | Basis |
|---|---|---|
| Census expressions at C=197 | 1 + 7×197 = 1,380 | formula in code `[V]`, matches your figure |
| Profile expressions beyond the 2C base | 981 − 394 = 587 = 4N + 3V | formula `2C+4N+3V` `[V]`; N and V split `[U]` |
| Time not in the three phases | 1,564 − (267+12+1,177) = 108 s | subtraction (hash, sniff, raw COPY, identity, PyArrow validation, publication are unattributed `[U]`) |
| Cost per expression: census | 267/1,380 ≈ 0.19 s | |
| Cost per expression: profile | 1,177/981 ≈ 1.20 s | **≈ 6.2× the census per expression** |
| Throughput | 350,605 rows / 1,564 s ≈ 224 rows/s; 137,917,865 B / 1,564 s ≈ 88 KB/s | |
| Linear extrapolation to 91 such files | ≈ 39.5 h total (profile ≈ 29.8 h, census ≈ 6.8 h) | **not a forecast**: assumes identical files, serial execution, no concurrency, no reuse. It shows that the current path cannot be applied serially to a quarter. |
| Volume | 91 × 350,605 = 31,905,055 rows; 91 × 137,917,865 B ≈ 11.7 GiB | brief says "≈ 11 GB" |
| Project storage budget | 20 GiB `[V]` | originals alone ≈ 11.7 GiB, plus raw and typed Parquet, may exceed it `[H]` — configuration, not code, must change |

The profile's per-expression cost being 6× the census's, despite both being full scans, points to specific *kinds* of expression rather than scan cost alone. That is a hypothesis list, not a finding (§8).

## 3. Hardware detection and telemetry

`HardwareProfile` (collected at startup and refreshed on demand; no hardcoded machine):
logical and physical core counts, total RAM, free disk on the workspace volume and on the temp volume, OS and version, whether the workspace is on a removable/network volume `[U on Windows detection]`, power source (battery/AC) when available. Your reference machine (Ryzen 7 7435HS, 16 GB, Windows) is a *test* configuration only; the design must also work with low RAM, low disk and no GPU.

**Signals** (library: `psutil`, new runtime dependency; I verified the listed function families in its documentation, availability notes below):

| Signal | Source | Windows | macOS | Linux | Fallback when missing |
|---|---|---|---|---|---|
| CPU utilization (system, per-core) | `cpu_percent` | yes `[V docs]` | yes | yes | `UNKNOWN` → conservative |
| Memory available, swap used / in-out | `virtual_memory`, `swap_memory` | yes | yes | yes | `UNKNOWN` |
| Process and children RSS | `Process.memory_info` + children | yes | yes | yes | track DuckDB's own `duckdb_memory()` view `[U]` |
| Disk free (workspace, temp) | `disk_usage` | yes | yes | yes | refuse heavy work (fail closed) |
| Disk I/O counters, busy time | `disk_io_counters` | partial | yes | yes (`busy_time`) | omit I/O-latency signal |
| Pressure stall (CPU/memory/IO) | `/proc/pressure/*` | **no** | **no** | yes (kernel ≥ 4.20 with PSI) `[V docs]` | omit |
| Temperatures | `sensors_temperatures` | **no** (Linux/FreeBSD only `[V docs]`) | no | yes if sensors present | omit; never block on absence |
| Battery / power | `sensors_battery` | yes `[U: not re-verified]` | yes | yes | assume AC; no throttle |
| DuckDB temp usage | size of the task's temp directory | yes | yes | yes | needed; if unreadable → `UNKNOWN` |
| Windows memory-pressure / commit-limit signals | — | `[U]`: not investigated | — | — | use available memory + swap |

Rules: (1) every signal carries a freshness timestamp; stale beyond a multiple of the sample interval ⇒ the signal is `UNKNOWN`. (2) A signal that is unsupported on this OS is recorded once as `unsupported` and never treated as "healthy". (3) If **memory** or **disk** signals are `UNKNOWN`, the whole Governor level is `UNKNOWN` ⇒ conservative profile. CPU, temperature, battery and I/O signals are refining signals and their absence only removes refinement.

## 4. Budgets

Budgets are computed from HardwareProfile and user ceilings; the formulas are normative, the constants provisional.

- **Thread budget** = `max(1, physical_cores − reserve_cores)`; `reserve_cores` ≥ 1 for API/UI/OS (provisional 1–2). Never `logical_cores`.
- **Memory budget** = `min(user_ceiling, fraction × total_RAM, available_now − reserve)`. DuckDB's guidance for a process hitting OOM is 50–60% of system memory `[V docs]`; the fraction is a provisional cap below that, because the API and the browser share the machine and approximate aggregates allocate outside `memory_limit` `[V docs]`. Each task's `memory_limit` is a fraction of the budget; the sum over concurrent tasks times a safety factor must stay below the budget.
- **Temp budget**: always set `temp_directory` and `max_temp_directory_size` per task `[V docs: otherwise defaults to 90% of remaining disk]`; Σ over tasks ≤ (free disk − reserve − pending publication growth).
- **Disk safety preflight** before any task: free disk ≥ `minimum_free_disk_bytes` `[V: 2 GiB default]` + estimated task output + estimated temp. Estimates start conservative (size of input for raw Parquet and temp; no compression assumption) and are refined from observed ratios `[P]`.
- **Storage budgets** `[V]`: project 20 GiB, workspace 100 GiB are *configuration*. The quarter case requires an explicit owner decision to raise or to measure usage first (originals + raw + typed + staging); I do not recommend a number.
- **API reserve**: the Governor must keep headroom so `GET /jobs/{id}` stays responsive: at least one core and a memory floor are excluded from the budgets.

## 5. Concurrency hierarchy (no nested uncoordinated parallelism)

```
Level 0  Process: API server (event loop + bounded threadpool for sync routes)
Level 1  Governor budgets: thread_budget, memory_budget, temp_budget, io_lane_budget
Level 2  BuildRun slice (1 heavy Job at a time `[V max_heavy_jobs=1]`)
Level 3  Task permits: K concurrent tasks, K chosen by Governor (K ≥ 1)
Level 4  Per-task DuckDB instance: threads_i, memory_i, temp_i      (Σ threads_i ≤ thread_budget)
Level 4' I/O lane tasks (hash/copy): ≤ io_lane_budget concurrent    (counted against the thread budget)
Level 5  Interactive reads: small fixed shared instance, bounded concurrency
```
Rules: a task may be DuckDB-parallel **or** a Python-thread I/O task, never both; no Python thread pool wraps DuckDB queries that already use multiple threads; PyArrow validation runs in the task's thread budget share. Allocation at K tasks: `threads_i = max(1, floor(thread_budget / K))`. Raising K is useful only when single-task scaling flattens (BX-05/RX-02 determine this); otherwise lowering K and raising `threads_i` is equivalent or better and simpler `[H]`.

**Method comparison (decision table).**

| Decision | A | B | C | D | Selected | Reason | Risks | Verification |
|---|---|---|---|---|---|---|---|---|
| File-level vs query-level parallelism | Sequential files, DuckDB uses all threads | **File-level concurrency K with few threads each** | Single instance over all files with glob | Hybrid, K adapted | **D, starting at K=1** | Per-file tasks give recovery granularity and let non-DuckDB steps (hash, validation) overlap with CPU work; K adapts | Over-subscription | RX-02, BX-04 |
| Thread vs process | Threads in API process | Process per task | Hybrid via `TaskRunner` | — | **A now, C-ready** (ADR-CL-15) | Native work releases the GIL (DuckDB/PyArrow) `[U for PyArrow]`; process isolation adds cost | In-process OOM kills the API | RX-03 |
| Async I/O vs threads | `asyncio` | Threads | — | — | **Threads for I/O lanes** | Hashing/copy are blocking native calls; asyncio adds nothing for file hashing | None notable | BX-01 |

## 6. Adaptive policy (operational definition)

State machine per Governor, evaluated at each sample: signals → smoothed values → level (`GREEN|YELLOW|RED|UNKNOWN`) → action.

| Level | Meaning | Admission of new heavy tasks | Running tasks | Optional/extended work | K change |
|---|---|---|---|---|---|
| GREEN | smoothed signals below enter-thresholds for ≥ N samples | allowed if estimate fits headroom | continue | allowed (lowest priority, aged) | +1 after stable window and cooldown |
| YELLOW | any smoothed signal above warn threshold | **none** | continue | deferred | hold |
| RED | any signal above critical (memory available low, swap thrash, disk free near floor) | none; BuildRun gets `blocked(resource_pressure)` | request stop at next task boundary; for critical memory interrupt lowest-priority restartable task | cancelled and requeued | ×½ (min 1) |
| UNKNOWN | memory or disk signal missing/stale | only the safe-start configuration | continue | deferred | hold; never increase |

Hysteresis: exit thresholds are lower than enter thresholds; minimum time in a level; minimum time between K increases (cooldown); recovery from RED to GREEN passes through YELLOW. Emergency path: memory available below a critical floor triggers immediate admission stop without waiting for N samples.
Priority classes (aged to prevent starvation): P0 interactive reads and job status; P1 essential build tasks; P2 extended profiling; P3 optional metrics.
**Provisional values** (all `[O]` to calibrate by RX-01…RX-06; I make no claim they are optimal): sample interval 1–2 s; smoothing window ≈ 10–30 s; N consecutive samples 3–5; cooldown 30–60 s; K_max = min(thread_budget, 4) initially. These are guesses that keep the system conservative until measured.

**Manual override:** user ceilings (max threads, max memory, max temp, max concurrent tasks) and "pause heavy work"; the Governor never exceeds them; every override is recorded in `resource_events`.

**Explanations:** the UI shows "Waiting: resource pressure (memory)" with the current level and which signal triggered it; the API returns reason codes, not internal paths.

## 7. Queueing, backpressure and recovery

- Admission and queue limits as in ADR-CL-08. Queue length cap and active-work uniqueness are enforced in SQLite (partial unique index `[V pattern]`) so they survive restarts.
- Backpressure chain: Governor RED ⇒ scheduler stops granting permits ⇒ tasks wait `blocked(resource_pressure)` ⇒ UI shows it ⇒ new heavy-create requests receive `503 OVERLOADED` only if the queue cap is also reached; otherwise queued.
- Recovery after a crash or restart: worker recovery re-queues stale-lease Jobs `[V]`; the slice reads the ledger, verifies completed outputs by stored hash/size, resets half-finished tasks, deletes orphan attempt directories; a BuildRun in `blocked` re-evaluates its reason at start.
- Disk-full: preflight prevents most; if disk runs out mid-task, the task fails `transient(disk_full)`, partial outputs are removed, BuildRun → `blocked(disk_low)` until free space is restored or the user frees space; completed parts remain.
- Cancellation: `interrupt()` on the task's DuckDB connection `[V code]`; cooperative checks between batches; cancelled tasks remove attempt directories; completed tasks remain in the ledger.

## 8. Performance investigation plan

The 17 investigation questions of the brief map to these hypotheses; none is a finding until measured.

| ID | Hypothesis | Experiment | Metric to compare |
|---|---|---|---|
| H1 | `approx_count_distinct` over high-cardinality/long-string columns dominates profile time | run profile set with and without it, per column batch | wall, CPU, RSS |
| H2 | String-length and regex-style expressions on wide text columns dominate | time per expression family using `EXPLAIN ANALYZE` per batch `[V docs]` | operator times |
| H3 | Aggregate state memory outside the buffer manager causes swapping/thrash at 981 expressions in one pass | vary batch size 1/8/32/all; observe RSS, spill, swap | RSS, swap activity |
| H4 | Single pass with many expressions has per-thread state overhead; `threads=2` cap limits scaling | threads 2/4/8 | rows/s, CPU util |
| H5 | zstd decode of typed Parquet is a significant part of scan cost | compare scans on raw (snappy?) vs typed `[U codec per file]` | scan time |
| H6 | Windows file I/O or antivirus scanning slows temp/Parquet writes | compare against a non-Windows run if available; Resource Monitor | disk latency |
| H7 | Census predicates on identifier-forced VARCHAR columns are wasted work `[V audit proposal #3]` | skip and compare | census time |
| H8 | DuckDB 2.0.1 specific behaviour (async threads, parallel CSV reader) | check `async_threads` default and effect | thread count, throughput |

**Required instrumentation before any optimization (R0):** per-stage wall time and CPU time; peak RSS of the process; DuckDB `EXPLAIN ANALYZE`/profiling output per statement (JSON) stored as an internal diagnostic (no cell values; planner output may include column names, so it is stored as column *refs* and never sent to an LLM); temp directory size; disk read/write bytes; progress counters. This is the audit's own conclusion (instrument first) and is consistent with the brief's order "no premature optimization".

**Known safe levers `[V audit]`:** Arrow-batch identity comparison instead of Python tuples (audit proposal; GIL-bound today); skip census predicates unused for identifier-forced columns; do not remove validation or profile *correctness* — move expensive extended metrics out of the publication path instead (ADR-CL-09).

## 9. Benchmark and experiment matrix

Datasets are **synthetic and generated at benchmark time** by a script (never the real dataset or its derivatives, never medical/insurance data). Each case is parameterized; the quarter is one parameter set, not a design constant.

| ID | Shape | Purpose |
|---|---|---|
| BX-01 | one wide file (C≈200, ~350k rows, ~130 MB) | baseline of the 26 min run; per-stage timing |
| BX-02 | narrow file (C≈10, many rows) | row-bound behaviour |
| BX-03 | many small files (thousands, KBs–MBs) | per-file overhead, ledger cost, manifest size |
| BX-04 | N medium files (e.g., 10–100) of one schema | file-level concurrency K = 1,2,4… |
| BX-05 | few very large files | single-file scaling vs threads; row-group parallelism |
| BX-06 | profile tiers on BX-01 | essential vs extended vs optional cost split |
| BX-07 | column batch size 1/8/32/all | state memory vs scans |
| BX-08 | exact vs approximate metrics | cost and error |
| BX-09 | existing Parquet inputs | validation vs reuse cost |
| BX-10 | mixed schemas (added/missing/renamed columns) | reconciliation paths |
| BX-11 | very long strings / large rows | memory outside buffer manager |
| BX-12 | corrupted/truncated file inside a group | failure isolation and publish blocking |
| RX-01 | Governor observe-only on BX-04 | signal quality, noise, sampler overhead |
| RX-02 | N DuckDB instances × T threads | actual OS thread count and oversubscription |
| RX-03 | `memory_limit` vs measured RSS with approx aggregates | whether budgets hold; decides TaskRunner default |
| RX-04 | `SET threads` mid-query (and `SET GLOBAL`) | **UNKNOWN today**; only informational unless it proves safe |
| RX-05 | induced memory pressure (allocator stressor) | RED transitions, stop at boundary, recovery |
| RX-06 | disk pressure (small temp volume) | disk-low blocking, cleanup |

Metrics for every run: wall-clock, CPU time, peak RSS (process and children), disk read/write bytes, temp/spill bytes, rows/s, files/s, parts completed, failure and recovery time, API latency probe (`GET /jobs/{id}` p50/p95 during the run), Governor level timeline. Each result records machine profile, DuckDB/PyArrow versions and parameters. Targets are set **after** BX-01 and BX-04 produce data; until then only correctness requirements and safety limits exist.

## 10. Tests

Separate classes (brief §23):

**Hard correctness (must pass; no performance dependence)**
- C1 row counts: Σ part rows = census rows = manifest expectation; C2 manifest digest determinism and revision immutability; C3 no cross-quarter mixing (partition guard); C4 Scenario D: multi-select stays independent; C5 gap/duplicate/missing-file detection; C6–C9 schema policy table rows (reordered, added, missing/renamed, type conflict; `strict` blocks, approved union records NULL fill); C10 no silent subset publication (subset only via new confirmed revision); C11 a Version is never labelled fully profiled at essential; C12 cardinality stays `unknown` until extended completes; C13 truthful progress: reported counts come from counters, none invented; C14 no partial publication (80-of-N, kill at every transition); C15 corrupt file blocks publish; C16 modified-after-intake detected; C17 purge/delete never removes a referenced Parquet; C18 idempotent resume (completed tasks not repeated, verified by ledger counters).

**Safety limits (must hold; thresholds are configuration)**
- S1 Σ threads ≤ thread budget; S2 memory budgets respected (RSS monitoring with a tolerance defined from RX-03); S3 temp directory limits set on every DuckDB instance; S4 no unbounded queue/background tasks; S5 admission refuses at queue cap; S6 UNKNOWN telemetry ⇒ safe start values and no increase; S7 no heavy work at disk floor.

**Resource-governance tests**
- Simulated-signal unit tests (flapping signal ⇒ no oscillation thanks to hysteresis; stale signal ⇒ UNKNOWN; missing signal ⇒ unsupported, not healthy); K increases only after the stable window; decrease is immediate on RED; starvation test (extended work eventually runs when GREEN); manual-override test.

**Reliability tests**
- Crash injection at every ledger transition; two slices racing (fencing); deadlock test with the single worker slot; power-loss simulation via kill -9 during publish; disk-full injection; cancel during each task kind; restart with `blocked` BuildRun.

**Security/privacy tests**
- Canary values never appear in LLM payloads, logs, error responses, the profile JSON sent to LLM, or `resource_events`; credential store tests (ADR-CL-12); non-loopback refused in `local_only`.

**Performance tests (provisional targets, set after BX results):** throughput and latency regressions compared to the recorded baseline on the same machine; API latency during build. No pass/fail threshold is defined in this package.

## 11. Open points that block implementation of specific parts

| ID | Question | Blocks |
|---|---|---|
| RX-04 | Is changing threads of a running DuckDB query supported/safe in 2.0.1 | only an optimization; design does not depend on it |
| RX-03 | RSS vs `memory_limit` under approximate aggregates | default of `TaskRunner`, memory safety factor |
| BX-01/04 | per-stage cost split; scaling vs K | defaults of K_max, batch sizes, targets |
| U-08 | Windows memory-pressure signal and credential size limit | Windows specifics of the Governor, CredentialStore |
| U-06 | PyArrow GIL release behaviour in 26.0.1 reads | whether validation overlaps with CPU tasks |
