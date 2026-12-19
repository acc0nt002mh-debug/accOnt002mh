# X-AgenticDB — Independent Technical Review: Fast, Safe Parquet Ingestion
## Review of the proposed refinements against Architecture Closure v1.2 (A–F)

Design review only. No code, migration, database or existing document was modified or executed; DuckDB, PyArrow and pandas are not installed in my environment, so **nothing below is a measurement**. Existing files A–F are unchanged; corrections to them are listed in §9 as an errata proposal, not applied.

Tags: `[V]` verified by reading source, audit or documentation in this session · `[A]` arithmetic on figures you supplied · `[H]` hypothesis, needs an experiment · `[U]` unknown · `[R]` recalled, not re-verified this session · `[O]` owner decision.
Source of code facts: the **audit-time snapshot** of `conversion.py` (966 lines) and the performance audit; HEAD may differ `[U]`.

---

## 1. Verdict: agree with modifications

| Proposed step | Verdict | Why (short) |
|---|---|---|
| 1 Immutable original + SHA-256 | **Agree**, no change | Already implemented and in A–F `[V]`. |
| 2 Inspect encoding/delimiter/nulls/schema first | **Agree, extend** | Today the null token (`\N`), quoted-null behaviour, empty-line handling and BOM are implicit defaults; they must be *pinned in the reviewed IngestPlan* and handed identically to both parsers (§3, §6). |
| 3 Bounded-memory streaming into Raw Parquet | **Agree on the property, disagree on any change of tool** | `COPY (read_csv …) TO parquet` is already a streaming pipeline with bounded memory settings `[V code]`. No evidence supports replacing it. |
| 4 Verify Raw Parquet vs original incl. "content equivalence under explicit conversion rules" | **Agree with a major modification** | (a) The current check is **not independent**: it compares DuckDB's CSV parser with DuckDB's Parquet reader `[V code, §2 F1]`. (b) "Conversion rules" do not apply at the raw stage (all text); they apply at typed stage, where today **no content-equivalence check exists** `[V, F2]`. |
| 5 Census + reconciliation | **Agree** | Keep full-data census; restructure only after expression-level profiling. |
| 6 Typed Parquet | **Agree, with a typing-rules registry** | Current rules lose information silently for decimals and booleans (§2 F3, F5). |
| 7 Verify final artifact | **Agree, and make it a lockstep raw↔typed pass** | Replaces two independent decode passes and adds the missing equivalence proof. |
| 8 Publish only on mandatory checks | **Agree** | Already ADR-CL-04's rule; add a persisted `verification_report` and list the mandatory checks (§5, §9). |
| 9 Essential vs Extended profiling | **Agree** | Already ADR-CL-09. |
| 10 Explicit completeness states | **Agree** | Already ADR-CL-09. |

Three technical disagreements with the premise of the brief:

1. **The number of scans is not where the time goes.** In your 197-column run, census (267 s) + typed write (12 s) + profiling (1,177 s) = 1,456 s of 1,564 s: everything else — hashing, sniff, raw COPY, identity check (if it ran in that run `[U]`), full Parquet decodes, artifact hashing, publication — fits in **≤ 108 s (6.9%)** `[A]`. Combining or removing passes outside census/profile cannot move total time much. Whether the 138 MB inputs are served from the OS page cache on repeated scans is a hypothesis `[H]` (BX-18).
2. **Replacing the Python tuple comparison with Arrow is a correctness/independence decision, not a speed decision.** My A–F text presented it as a performance lever (E §1 row 5, E §8); that framing is wrong given the bound above (§9 E-3).
3. **The memory-pressure story in A–F for profiling is overstated.** Ungrouped aggregates keep per-thread state independent of row count (except exact-distinct/quantile style aggregates), so 1,380 or 981 counters is kilobytes–megabytes of state `[A: 1,380 × 8 B ≈ 11 KB per thread for count-type states]`; the size of an `approx_count_distinct` state is `[U]`. The 6.2× per-expression cost gap is therefore more likely CPU per cell than memory (§7).

---

## 2. Findings from the code that change the review (all `[V]` from the snapshot unless marked)

| ID | Finding | Consequence |
|---|---|---|
| **F1** | `_verify_raw_text_identity` runs `read_csv` (same options as the COPY) and `read_parquet` on the **same DuckDB connection** and compares `fetchmany(8192)` lists. Both sides pass through DuckDB's CSV parser or DuckDB's Parquet reader. | It proves "what DuckDB parsed equals what DuckDB wrote". It does **not** prove that DuckDB parsed the file correctly. A systematic parse error appears on both sides and passes. Detecting writer/reader corruption is valuable; parser independence is missing. |
| **F2** | Typed stage: `CAST(col AS type)` after census; afterwards `validate_parquet` checks field names, Arrow types and decoded row count only. No check compares typed values to raw values. | Step 7 of your proposal cannot be met today. Census guarantees castability under its predicates; nothing verifies what the cast produced. |
| **F3** | `DOUBLE` is chosen when `^-?(0\|[1-9][0-9]*)(\.[0-9]+)?$` and `TRY_CAST(... AS DOUBLE)` succeed. No limit on significant digits; no scale tracking. | A decimal with more than 15 significant digits can round when stored as double `[R: 15 digits is the usual guaranteed decimal→double→decimal round-trip limit]`; `0.10` and `0.1` become the same value. The raw text survives only in the raw artifact. |
| **F4** | `nullstr = \N` only; `allow_quoted_nulls` is left at its documented default **true** `[V docs]`. | A genuine text value `\N`, even quoted, becomes NULL. Empty fields stay `''` (good: lossless). Both parsers must be pinned to the same quoted-null policy or verification will either mask or falsely report this. |
| **F5** | Boolean candidate: `LOWER(x) IN ('true','false')`; typed cast follows. | `TRUE`, `True`, `true` all become one boolean; original casing is lost. Acceptable only as a recorded rule. |
| **F6** | Logical types are only `VARCHAR`, `BIGINT`, `DOUBLE`, `BOOLEAN`, `DATE`; date pattern `YYYY-MM-DD` only. | Timestamps, time zones, DECIMAL are **never** converted; the timestamp/timezone/precision risk is currently avoided by not typing them (good), at the cost of no timestamp typing. |
| **F7** | Leading zeros: integer pattern `^(0\|-?[1-9][0-9]*)$` rejects `007`, `-0`; any such value forces the whole column to `VARCHAR`. | Correct and conservative. A column whose values have *no* leading zeros but is semantically an identifier is typed `BIGINT` unless its name matches the identifier hint — value-lossless but semantically debatable (`[O]`, not an integrity problem). |
| **F8** | `preserve_insertion_order = true` is set. | It is a **correctness dependency** of any positional comparison. Not recorded as an invariant in A–F. |
| **F9** | Sniff uses `sample_size = 20480`; `strict_mode = true`, `ignore_errors = false`; `skip_rows` forced to 0; column count is enforced by strict mode. | Malformed records fail closed. A dialect that is wrong but self-consistent (every row has the same number of fields) is not detected by either parser. |
| **F10** | The profile query recomputes `COUNT(*) FILTER (WHERE col IS NULL)` per column on the typed file. For typed columns this equals the census null count (a cast of a conflict-free column cannot create NULLs). | One expression per column (C of the ≈ 981) is redundant with census **if** the typed null count is verified (a footer-statistics comparison, §5). |
| **F11** | `validate_parquet` decodes with `iter_batches(batch_size=8192)` and counts rows. No page-checksum verification. | Corruption that decodes is not detected; checksum verification exists in PyArrow but is off by default `[V docs]`; whether DuckDB-written files carry page checksums is `[U]`. |
| **F12** | Python tuple comparison is a **value** comparison of strings and `None`. | Arrow comparison can preserve identical semantics if it compares validity and bytes per cell; no normalization (NFC/NFD) is applied by either (§5). |

---

## 3. Conversion architecture (question A)

### A1. Is raw-text-first → typed Parquet still the best choice? **Yes.**
| Criterion | Raw-first (current) | Direct typed read from CSV | Typed Parquet only + keep CSV |
|---|---|---|---|
| Lossless text retained as an artifact | yes | no | only the original |
| Type decision after full-data evidence | yes (census) | needs a full pre-scan or silent coercion risk | same |
| Re-typing under a new policy without re-parsing CSV | yes (typed COPY from Parquet; your typed write took ≈ 12 s `[A: user figure]`) | no | no |
| Multi-file group typing (ADR-CL-14) | yes: raw parts independent, typed after merged census | needs a cross-file pre-scan | same |
| Cost | extra Parquet write + storage `[U: size ratio, BX-09]` | lower | lower |
Evidence for keeping it: your measured typed write (≈ 12 s) and the ≤ 108 s bound on all non-census/profile work show conversion mechanics are cheap relative to analysis. The recoverable cost is census and profile expressions (§7), not the raw-first design.

### A2. Can scans be reduced without weakening correctness? Only modestly; here is the accounting.
Logical full-data reads per CSV file, **current** vs **recommended** (logical, not measured physical reads `[V audit]`):

| Pass | Current | Recommended | Safe to combine/reuse? |
|---|---|---|---|
| Source hash (start) | 1 | 1 (keep; guards bit-rot since intake) | no change |
| Sniff | bounded sample | same | — |
| CSV→raw (DuckDB parse #1) | 1 CSV parse | 1 | — |
| Identity: CSV parse #2 (DuckDB) + raw Parquet read | 1 CSV parse + 1 Parquet read | 1 CSV parse by **independent parser** (PyArrow) + 1 raw Parquet read, Arrow-native | the Parquet read **doubles as** the raw readability decode; the CSV stream **doubles as** the end-of-job source hash (optional; see below) |
| Census (raw Parquet) | 1 | 1 (counters extended) | cannot fuse with typed write: type depends on census |
| Typed COPY (raw Parquet read) | 1 | 1 | inherent second pass |
| Profile (typed) | 1 — 1,177 s in your run | essential only from census + footers (+ optional light numeric pass); extended async | **largest saving** |
| Full PyArrow decode raw | 1 | folded into identity pass | yes |
| Full PyArrow decode typed | 1 | folded into the lockstep raw↔typed pass | yes |
| Source re-hash (end) | 1 | 1 (or hashed in the independent-parse stream, `[O]` micro-optimization) | optional |
| Artifact hashes | 2 | 2 (I/O lane) | no change |

Net: CSV parses stay at **two** (by design: parser independence), Parquet reads of raw stay at four (identity, census, typed COPY, lockstep), typed reads drop from two to one, and the 1,177 s profile expression pass leaves the publication path. I do not recommend dropping the second parse: it is what makes the check independent. Stream-hashing during the independent parse removes the final re-hash pass but is not material (hashing sits inside the ≤ 108 s bucket) and adds coupling; skip until measured.

### A3. DuckDB COPY vs PyArrow vs hybrid, on this workload
Workload: wide text (C≈100–200), 100–150 MB files now, single-file cap 4 GiB `[V config]`, all-VARCHAR, strict, explicit dialect, Windows, 2 threads default.

| Criterion | DuckDB `COPY (read_csv)` | PyArrow `open_csv` + `ParquetWriter` | Hybrid (**recommended**): DuckDB converts, PyArrow verifies |
|---|---|---|---|
| Parallel parse of one large file | `parallel = true` by default `[V docs]` | `open_csv` "is always single-threaded" `[V docs, older version; verify on 26.0.1]`; `read_csv` is multi-threaded but materializes a full Table (unbounded) | conversion parallel; verification single-threaded |
| Bounded memory | pipeline streaming under `memory_limit` `[V code/docs]` | yes with `open_csv` and bounded batches | both bounded |
| Strict malformed-record behaviour | `strict_mode = true`, `ignore_errors = false` `[V code]` | invalid rows error by default; handler optional; `ignore_empty_lines` default **True** (must be set False to match) `[V docs]` | both fail closed; differences surface as mismatches (safe) |
| Null handling | `nullstr`, `allow_quoted_nulls` (default true) `[V docs]` | `null_values`, `strings_can_be_null` (default False), `quoted_strings_can_be_null` (default True) `[V docs]` | pin identical policy in both |
| Quoted values and types | all VARCHAR via `columns` | quoted values are still type-inferred unless column types are set to string; set `default_column_type`/string types `[V docs]` | set explicit string types |
| UTF-8 validation | DuckDB validates; encoding option `utf-8` default `[V docs]` | `check_utf8=True` default `[V docs]` | both validate |
| New dependency | none | none (PyArrow already a runtime dependency `[V code: imports]`) | none |
| Independence from DuckDB parser | no | **yes** | **yes** |
Decision: **DuckDB converts; PyArrow's streaming reader is the independent verifier.** Moving conversion to PyArrow would lose the parallel parser with no evidence of gain; moving verification to DuckDB (current) loses independence. Risks of the hybrid, all fail-closed: parser disagreement on edge cases (empty lines, quoted nulls, escape mapping, row larger than the Arrow read block size `[R: default block_size ≈ 1 MiB; verify]`). Each is covered by a contract fixture suite (§8, BX-13).

### A4. Typing and semantic rules (to be recorded as a versioned `conversion_rules_version` in every Version)

| Topic | Current | Recommended rule | Status |
|---|---|---|---|
| Leading zeros | preserved: strict regexes force VARCHAR `[V F7]` | keep; lockstep check re-renders `BIGINT` to text and compares to raw (catches any regex/cast gap) | adopt |
| Integers | regex + `TRY_CAST` | keep; overflow → conflict → VARCHAR | adopt |
| Decimals | `DOUBLE` with no digit limit `[V F3]` | census adds mergeable counters: max integer digits, max scale, count of values with > 15 significant digits. `DOUBLE` only when that count is 0 **and** the owner accepts "value preserved, textual scale not"; otherwise `DECIMAL(p,s)` when p ≤ 38 (exact), else `VARCHAR` | `[O]` OA-CL-11 |
| Booleans | case-insensitive `true/false` | accept only if recorded as a rule; or require exact lowercase/uppercase canonical forms `[O]` | `[O]` OA-CL-12 |
| Dates | `YYYY-MM-DD` + valid cast | keep; lockstep re-render must equal raw | adopt |
| Timestamps, time zones, precision | never typed `[V F6]` | **keep untyped (VARCHAR) in this refinement.** Any future TIMESTAMP typing needs an explicit zone policy (no implicit zone), full-precision render-equality check, and a precision rule (DuckDB `TIMESTAMP` is microsecond; finer digits stay text) `[R]` | postpone |
| Nulls | `\N` token → NULL; `''` stays `''` | pin token(s) in IngestPlan; **default `allow_quoted_nulls=false` / `quoted_strings_can_be_null=False`** so a quoted token stays text (lossless direction); this changes current behaviour | `[O]` OA-CL-10 |
| Encoding | UTF-8 (BOM handled by header reader as `utf-8-sig`) | pin encoding and BOM presence in the plan; BOM handling by DuckDB on header-less files is `[U]`: fixture test | adopt |
| Malformed records | fail closed | keep; no `store_rejects`, no `ignore_errors`, no `null_padding` in the verified path | adopt |
| Schema overrides | none beyond identifier hint | user override is allowed **only** as an explicit type with the same census conflict check and lockstep equality; never bypasses verification | adopt |

---

## 4. Recommended end-to-end ingestion architecture

Per member file (text formats). All stages write into attempt-specific staging; nothing is visible until publication (ADR-CL-04).

| # | Stage | Engine | Output | Mandatory gate recorded in `verification_report` |
|---|---|---|---|---|
| S0 | Intake (exists) | streamed SHA-256 | original, hash | `SRC-1` hash recorded |
| S1 | Preflight | stat + SHA-256 | — | `SRC-2` original equals intake hash |
| S2 | Inspect → pinned **IngestPlan** | DuckDB sniff (bounded) + header via Python csv `[V]` | dialect, encoding/BOM, null token(s), quoted-null policy, empty-line policy, column count, `plan_digest` | user-reviewed when multi-file/anything non-exact (ADR-CL-02); `PLAN-1` plan digest stored |
| S3 | Convert | **DuckDB COPY** (P1) strict, all VARCHAR, ZSTD, `preserve_insertion_order=true` | raw Parquet (attempt dir) | — |
| S4 | Verify raw | **PyArrow open_csv (P2)** vs raw Parquet, Arrow-native, aligned batches (§5) | pass/fail + counters | `RAW-1` structure/schema (all `string`), `RAW-2` full decode (+checksum verify if present), `RAW-3` full content equality vs independent parser, `RAW-4` row counts P1=P2=footer, `SRC-3` source unchanged (stat + hash) |
| S5 | Census | DuckDB on raw | counters incl. decimal-safety counters | `CEN-1` census rows = `RAW-4` |
| S6 | Reconcile / type decision (group level) | Python | target schema, rules version | policy gates of ADR-CL-14 |
| S7 | Typed write | **DuckDB COPY**, plain `CAST` (never `TRY_CAST`) | typed Parquet | — |
| S8 | Verify typed | PyArrow lockstep raw↔typed per-column canonical render rules (§5) + footer statistics cross-check + full decode | pass/fail | `TYP-1` schema equals decision, `TYP-2` lockstep equivalence, `TYP-3` footer null counts = census, `TYP-4` row counts, `ART-1` artifact SHA-256 taken **before** verification equals at publication |
| S9 | Publish | one transaction (ADR-CL-04) | Version | all gates present and passing; `verification_report` stored with check ids, methods, tool versions, counters |
| S10 | Essential profile | census + Parquet footers (+ optional light numeric pass) | profile (`essential`) | labelled `source: census|footer|scan` |
| S11 | Extended profile | separate Job | tiers | does not affect S9 |

The independent parser serves **one** purpose (S4). It cannot detect a wrong-but-consistent dialect (F9); only the reviewed IngestPlan and strict column-count enforcement address that, and I state it as a residual risk rather than a verified property.

For NDJSON and existing-Parquet inputs: NDJSON keeps its own writer/identity path `[V code: _verify_ndjson_raw_identity]` and needs the same matrix (§5) with a JSON-aware independent reader; existing Parquet is validated (footer, schema, full decode, checksum verify if present) and referenced by hash, never rewritten. Both are outside the CSV detail above and should be treated as separate work items.

---

## 5. Verification protocol (question B)

### 5.1 Arrow-batch comparison vs Python tuples — preserving exact semantics
Exact semantics to preserve: for every row index *i* and column *j*, both sides have the same validity bit and, if valid, byte-identical UTF-8; both streams have the same number of rows; nothing is normalized, trimmed, case-folded or type-coerced.

| Aspect | Python tuples (now) | Arrow batches (proposed) |
|---|---|---|
| Value test | `list != list` of tuples of `str`/`None` | per-column validity + bytes `[R: RecordBatch.equals compares values and nulls; confirm in the fixture suite]` |
| Length mismatch | detected when one batch list is shorter/empty | detected by exhausting both iterators; row counts also compared explicitly |
| Batch boundaries | both cursors use `fetchmany(8192)` so boundaries coincide | P2 and the Parquet reader emit **different** batch sizes: the comparator must keep a carry-over buffer and compare equal-length slices — new logic that must itself be mutation-tested |
| String width | Python `str` | require **identical Arrow type** (`string`, not `large_string`) before comparing, else schema failure rather than implicit cast |
| Unicode | code points | bytes; both identical unless a parser re-encodes; no normalization on either side |
| Memory | Python objects per batch, proportional to cell data | Arrow buffers, proportional to batch bytes `[H]` |
| Speed | `[U]` | `[U]` (BX-13 reports it; not a gate) |
Adoption path: run both comparators in **shadow mode** on the fixture corpus and on benchmark data; retire the tuple comparator only after zero disagreement and after the mutation suite passes for the Arrow comparator.

### 5.2 Why row counts or hashes alone are insufficient
A row count cannot see value change, reorder or null↔empty. A file hash proves *this file is the one we wrote*, not that it *contains what we parsed*. A content digest computed from one parser's output compared to the same parser's re-read proves a round trip, not correctness. Hence: full positional equality against an **independent** parser, plus counts and hashes as supporting evidence only.
**The verifier must itself be tested.** A mutation suite injects each fault in §5.3 into a known-good Raw Parquet and into a known-good CSV and asserts detection. A comparator never shown to fail is not evidence.

### 5.3 Verification matrix
`Indep.` = detection does not rely on the same implementation that produced the artifact. Cost classes: L (footer/metadata), M (one scan), H (extra full pass).

| # | Scenario | Detected by | Check ID | Indep. | Cost | Residual / note |
|---|---|---|---|---|---|---|
| 1 | Missing rows | P2 row count vs footer vs census; positional equality at stream end | RAW-3/4, CEN-1 | yes | M | — |
| 2 | Extra rows | same | RAW-3/4 | yes | M | — |
| 3 | Reordered rows (incl. across row groups) | positional equality; requires `preserve_insertion_order=true` (F8) | RAW-3 | yes | M | verify the setting is applied before COPY |
| 4 | Changed cell | positional equality | RAW-3 | yes | M | mutation-tested |
| 5 | Truncated cell | positional equality | RAW-3 | yes | M | — |
| 6 | Columns swapped/dropped | header from Python csv vs Parquet field names/ordinals; positional equality | RAW-1/3 | yes | L+M | — |
| 7 | Ragged rows | P1 strict error and P2 error must both occur; disagreement = fail | RAW-3 | yes | — | fail closed |
| 8 | Schema/type changed at raw stage | exact Arrow type check (`string`) | RAW-1 | n/a | L | — |
| 9 | NULL ↔ empty string change | validity-aware equality with identically pinned policy | RAW-3 | yes if policy pinned | M | wrong *policy* (e.g., literal `\N`) is not a conversion fault: OA-CL-10 |
| 10 | Corrupt/incomplete Parquet | footer parse, full decode, page-checksum verification when present | RAW-2, TYP-4 | yes | M | DuckDB page checksums `[U]` |
| 11 | Hash/file swapped after verification | hash before verify = hash at publish | ART-1 | yes | L | current order is decode then hash `[V audit mapping]` |
| 12 | Source modified or bit-rotted | hash at start and end; stat | SRC-1/2/3 | yes | I/O | — |
| 13 | Typed value changed by cast | lockstep render equality: `BIGINT`/`DATE` re-rendered to text = raw; boolean mapped canonical form = raw under recorded rule | TYP-2 | partly (same engine casts, different engine renders) | M | — |
| 14 | Leading zeros lost | BIGINT re-render ≠ raw `007` ⇒ fail; regex already prevents typing | TYP-2 | yes | M | — |
| 15 | Decimal precision/scale lost | census digit counters gate `DOUBLE`; `DECIMAL(p,s)` render with trailing-zero canonicalization compared to raw | CEN-1, TYP-2 | yes | M | rule = OA-CL-11 |
| 16 | Typed null semantics changed | footer `null_count` sums = census nulls; lockstep validity equality | TYP-2/3 | yes | L+M | footer stats written by DuckDB `[R: verify]`; **trust only as a cross-check** |
| 17 | Timestamp/timezone/precision changed | not applicable: timestamps stay text; future typing needs full-precision render equality | — | — | — | postponed |
| 18 | Encoding misread (e.g., Latin-1 as UTF-8) | invalid UTF-8 fails both parsers; valid-but-wrong decoding is **not detectable** | RAW-3 | no | — | pinned encoding in reviewed plan; show non-ASCII preview and replacement-character counts |
| 19 | Dialect wrong but consistent | strict column-count; reviewed plan | PLAN-1 | no | — | **residual risk, human review** |
| 20 | Silent error swallowing | `ignore_errors=false`, no rejects, `null_padding=false` asserted in plan digest | PLAN-1 | n/a | L | — |
| 21 | Stale or foreign staged file adopted on resume | derivation key + hash + plan digest | ledger | yes | L | derivation key must include plan digest, rules version, engine versions (§9 E-5) |
| 22 | Cancel/crash leaves partial Parquet | missing footer; attempt-dir cleanup; recovery sweep | RAW-2 | yes | L | — |
| 23 | Existing-Parquet input altered | hash at intake, footer, schema, full decode | existing | yes | M | — |
| 24 | Verifier itself defective | mutation suite + shadow-mode comparison with the old comparator | tests | yes | — | — |

---

## 6. Threads, parallelism and the Resource Governor (question C)

### 6.1 Evidence-based comparison
| Option | What the evidence supports | Risk |
|---|---|---|
| DuckDB internal threads, one large file | CSV reader is parallel by default; Parquet output is parallel by row group `[V docs]`; `preserve_insertion_order=true` may limit parallelism/increase memory in some operators `[V docs: false helps memory]`, effect on this COPY `[U]` | oversubscription if layered with other pools |
| Python threads for hashing/IO | `hashlib` releases the GIL for large buffers `[R]`; useful only to overlap with other work | nothing to gain on a single 138 MB file |
| Several DuckDB instances (one per file) | each instance owns a thread pool `[V docs]`; clean isolation and accounting | Σ threads must be capped by the Governor |
| Process isolation | removes in-process OOM risk to the API; costs start-up and IPC | Windows `spawn`; only justified by RX-03 evidence |
**Not in A–F:** PyArrow has **its own** global CPU and I/O thread pools and memory pool, independent of DuckDB's `threads` and `memory_limit` `[V docs/R]`. `ParquetFile.iter_batches` and Arrow compute use them by default `[R]`. This is a nested-oversubscription path today (validation) and tomorrow (verification).

### 6.2 Safest initial configuration (no increase without evidence)
Machine facts you gave: Ryzen 7 7435HS, 16 GB, Windows. All values derive from a formula over detected hardware, not from this model (ADR-CL-05).
- **K = 1** file at a time; stages **sequential within a file**.
- **DuckDB**: `threads = 2`, `memory_limit = 2GB`, `max_temp_directory_size = 10 GiB`, `preserve_insertion_order = true` — exactly the verified current defaults `[V config]`; they are the starting point, not a recommendation to keep forever.
- **PyArrow**: `pa.set_cpu_count(1)`, `use_threads=False` on verification reads, small I/O pool; the CSV streaming reader is single-threaded by design `[V docs]`. Verification therefore uses **1 thread**.
- **Hash**: one I/O thread, sequential with other stages.
- Resulting peak busy threads at K=1: 2 (DuckDB stages) or 1–2 (verification). On an 8-core/16-thread part `[R: AMD spec]` this leaves most capacity unused **on purpose** until BX-16/BX-17 show a gain.
Order of permitted increases, each gated by a benchmark criterion (§8): (1) DuckDB threads at K=1; (2) overlap S4 (single thread) with S5 (DuckDB) of the same file; (3) K > 1 files with `threads_i = floor(thread_budget / K)`.

### 6.3 Governor allocation without nested oversubscription
Three independent budgets, each with a **permit** per task; a task may not start without all three.

| Budget | Formula (normative; constants provisional) | Accounts for |
|---|---|---|
| CPU threads | `thread_budget = max(1, physical_cores − reserve)`; `Σ_active (duckdb_threads + pyarrow_cpu_threads + io_threads) ≤ thread_budget` | DuckDB instance threads, PyArrow CPU pool (set per task), hashing/IO lane threads, DuckDB `async_threads` if enabled `[V docs 2.0]` |
| Memory | `Σ_active (duckdb_memory_limit + non_duckdb_allowance) ≤ memory_budget`, `memory_budget = min(user_ceiling, fraction × total_RAM, available_now − reserve)` | DuckDB buffer manager **plus** PyArrow pool + Python heap (the `non_duckdb_allowance` is measured by RX-03, **not assumed**) |
| Temp/disk | `Σ_active (duckdb_temp_limit + expected_output_bytes) ≤ free_disk − reserve` | spill, attempt-dir outputs, publication growth; single laptop SSD means all share one volume |
Rules: instance settings are fixed at creation; a task never changes DuckDB `threads` mid-query (U-01); PyArrow settings are process-global, so tasks that need different PyArrow thread counts are **serialized** or run in a subprocess (`TaskRunner`, ADR-CL-15) — this is a new constraint on the Governor `[H: pa.set_cpu_count is process-wide; verify]`. Telemetry `UNKNOWN` → the §6.2 baseline. No increase of K or threads is a default; each is enabled by evidence recorded for the machine profile (`resource_observations`).

---

## 7. Profiling and performance (question D)

### 7.1 Aggregate state and the cost anomaly
For global (ungrouped) aggregates each thread keeps one state per expression; the state does not grow with rows for counts, sums, min/max, string-length min/max/sum, HLL `[H: standard aggregate design; verify on 2.0.1 via RX-03]`. Census: 1,380 expressions; profile: 981. So memory is not the first suspect. Per row-expression evaluation: census 267 s / (1,380 × 350,605) ≈ **0.55 µs**; profile 1,177 s / (981 × 350,605) ≈ **3.4 µs** `[A]` (6.2×). Whatever dominates the profile pass (candidates: `approx_count_distinct` hashing, `LENGTH` over long strings, thread count of 2), it is **per-cell CPU** more than state size; the experiment that isolates it is BX-20 (one expression family per query, `EXPLAIN ANALYZE`). I do not claim a cause.

### 7.2 Can Essential Profiling merge into census?
Partially, and only for type-independent counters.

| Metric | Exactly mergeable across parts? | Where to compute | Tier |
|---|---|---|---|
| Row count, null count, empty count, non-empty count | yes (sum) | **census** (exists) | Essential |
| Per-candidate conflict counts, decimal digit counters (max int digits, max scale, count > 15 significant digits) | yes (sum/max) | census (new counters; same pass) | Essential |
| Typed null count | derived: = census nulls when verified (F10) | footer cross-check TYP-3 | Essential (removes C expressions) |
| Min/max of BIGINT/DOUBLE/DATE | yes (min of mins) | Parquet footer statistics `[R: DuckDB writes them; verify]` labelled `footer`, or a typed pass limited to N numeric columns | Essential |
| Sum, sum of squares → mean/std | exact up to floating-point rounding; merge via (n, mean, M2) not raw sum of squares (cancellation) | typed pass over N numeric columns only | Essential if BX-06 shows it cheap, else Extended |
| String length min/max/sum | yes | typed pass over V text columns | Extended by default `[H: costly on wide text]` |
| Distinct count | **no** (HLL sketches are mergeable only if the sketch is exported; SQL returns a number) | per group over the manifest | Extended |
| Quantiles/histograms | **no** (approximate) | per group | Extended |
| Top-k, exact distinct, duplicates, correlation | no / global | on demand | Optional (L3 handling for top-k) |
Merging typed statistics **into census** is impossible by construction: types are decided by census. Merging type-independent counters into census is free of memory concern (§7.1). Verdict: the build keeps one census pass (extended counters) and a tiny footer/numeric step; the 981-expression pass becomes asynchronous column batches (ADR-CL-09).

### 7.3 Candidate census optimizations (not claims; each needs result-equivalence proof first)
1. Skip candidate-conflict predicates for identifier-forced `VARCHAR` columns (audit proposal 3, `[V]`).
2. Evaluate each regex at most once per cell through a single classification expression per column.
3. Staged evaluation for columns that resolve early (adds a pass; may not pay).
Gate for any variant: byte-identical census counters on the whole fixture corpus **before** timing is considered (BX-15). Predicates and regexes are not weakened.

---

## 8. Benchmark plan with acceptance criteria (question 6)

Principles: synthetic data generated by script (wide text, numeric strings, identifiers with leading zeros, decimals with 10–20 digits, `\N`, quoted newlines, CRLF/LF, BOM, empty fields, long fields, Unicode); never the real dataset or its derivatives. Each performance case: ≥ 5 repetitions, report median and min/max, same machine profile, cold and warm variants where relevant. **Performance thresholds below are pre-registered parameters (`[O]`) fixed before running; I do not supply numbers because none can be defended yet.** Correctness criteria are absolute.

### 8.1 Correctness gates (absolute; must pass before any performance result counts)
| ID | Test | Acceptance |
|---|---|---|
| CG-1 | Mutation suite: every row of the §5.3 matrix with ≥ 1 deterministic and a seeded randomized set of injections | **100% detected**, 0 false negatives |
| CG-2 | Clean corpus incl. all edge cases above | **0 false positives** |
| CG-3 | P1↔P2 parser-contract fixtures (empty lines, quoted nulls, escape/double-quote mapping, BOM, quoted newlines, last line without newline, rows larger than the Arrow block) | agreement on the pinned subset; every divergence documented and fail-closed |
| CG-4 | Arrow comparator vs tuple comparator shadow run | 0 disagreement on corpus and on BX data |
| CG-5 | Census restructuring variants | counters **identical** to current census on corpus |
| CG-6 | Typed rules (digits, booleans, dates) | lockstep check detects injected cast faults; accepted values re-render equal to raw under the recorded rule |
| CG-7 | Crash/cancel injection at each stage | no Version, no orphan outside attempt dirs after recovery |

### 8.2 Performance and resource experiments (decision rule form)
| ID | Question | Measure | Adopt-if rule (thresholds `[O]`, set beforehand) |
|---|---|---|---|
| BX-13 | Cost of independent verification (P2 + Arrow) vs tuple identity on 0.1/1/4 GiB synthetic | wall, CPU, peak RSS, RSS vs input size | detection unchanged (CG-1/4); RSS does not grow with input size beyond a pre-set slope; wall time as a share of total ≤ owner cap. Faster is **not required** |
| BX-14 | Lockstep raw↔typed pass cost | wall, RSS | share of total ≤ owner cap |
| BX-15 | Census variants | wall per variant after CG-5 | adopt the fastest variant meeting CG-5 and RSS budget, if gain ≥ owner minimum |
| BX-16 | DuckDB threads at K=1: 2/4/6/8 | speedup, efficiency, RSS, temp, API p95 probe | raise threads only while marginal speedup per added thread ≥ owner fraction and API p95 ≤ baseline × (1+owner tolerance) |
| BX-17 | K = 1/2/4 at fixed total threads on N files | files/hour, RSS, temp, API p95 | adopt K > 1 only if throughput gain ≥ owner minimum **and** all safety limits hold |
| BX-18 | Cold vs warm repeated scans of a 138 MB file | scan time ratio | informs whether scan-count reduction is worth any complexity (tests `[H]`) |
| BX-19 | `preserve_insertion_order` true vs false | wall, RSS | informational; **stays true** (F8) |
| BX-20 | Profile expression families isolated | `EXPLAIN ANALYZE` per family | identifies dominant family; no adoption rule |
| BX-21 | Raw↔typed storage ratio on the quarter shape | bytes | informs budget decision OA-CL-5 |
| RX-03 | RSS vs `memory_limit` with PyArrow verification in-process | peak RSS vs budget | sets `non_duckdb_allowance`; decides `TaskRunner` default |
Recorded for every run: wall-clock, CPU time, peak RSS (process and children), disk read/write bytes, temp/spill bytes, rows/s, parts/s, API latency probe, versions of DuckDB/PyArrow/Python/OS, machine profile.

---

## 9. Corrections and missing requirements in A–F (errata proposal; files not modified)

| ID | Where | Problem | Correction |
|---|---|---|---|
| E-1 | ADR-CL-09 risk paragraph; E §8 H3 | Aggregate-state memory pressure overweighted | Reclassify H3 as low-probability for ungrouped aggregates; keep batching for **grouped/exact** aggregates; promote per-cell CPU hypotheses (BX-20) |
| E-2 | A §A7, ADR-CL-14, F §3 issue 4 | "Existing integrity checks are kept" without noting F1/F2; "single definition of Parquet validation" omits checksum verification and typed↔raw equivalence | Add F1/F2 as defects; define `RAW-*`, `TYP-*`, `ART-*`, `SRC-*` checks as the single definition |
| E-3 | E §1 row 5; E §8 "Known safe levers" | Arrow comparison framed as a performance lever | Reclassify as correctness/independence improvement; add the ≤ 108 s bound `[A]` as evidence |
| E-4 | ADR-CL-14 typing table | No rule for decimal/double loss, boolean case, quoted nulls | Add Type Rules Registry (§3 A4) with `conversion_rules_version` stored in each Version |
| E-5 | ADR-CL-04 `derivation_key` | Does not include ingest-plan digest, rules version, DuckDB/PyArrow versions | Extend the key; otherwise a rule or engine change could silently reuse stale parts |
| E-6 | ADR-CL-04 publication rule; F §8 | Lists counts and states but not content-verification outcomes | Add: a Version is publishable only with a persisted passing `verification_report` listing all mandatory check IDs |
| E-7 | E §4–5, ADR-CL-07 | Governor accounts for DuckDB threads/memory only | Add PyArrow CPU/IO pools and memory pool as accounted resources; PyArrow thread settings are process-global (§6.3) |
| E-8 | A §A7 | `preserve_insertion_order=true` not recorded as an invariant | Record it as a correctness dependency of positional verification |
| E-9 | ADR-CL-10 / ADR-CL-04 | Artifact hash is taken after decode (verify-then-hash) `[V audit mapping]` | Hash before verification and compare at publication, or verify through a hashing reader |
| E-10 | B §B1 rows F-16…F-19 | IngestPlan review lacks null token(s), quoted-null policy, empty-line policy, BOM/encoding | Add the fields and `plan_digest`; require them in the confirmation action |
| E-11 | C §C1 | No verification-hardening phase; R5 listed after R3 | Add phase **R0b** (below); the single-file profile split can precede multi-file work |
| E-12 | F §8 "Hard correctness" | Lacks verifier independence, mutation-tested verifier, pinned null policy, typed↔raw equivalence | Add them |
| E-13 | A–F in general | NDJSON identity path and existing-Parquet verification not covered | Add as separate work items with their own matrices |
| E-14 | E §2 | The 108 s residual was labelled "unattributed" but not used as evidence | Add the ≤ 6.9% bound and its `[U]` caveat (whether the identity phase ran in that run) |

---

## 10. Minimum safe implementation order (question E)

Classification: **C** required for correctness · **B** required for Big Data multi-file support · **P** performance optimization · **O** optional future isolation/infrastructure.

| Order | Phase | Class | Content | Depends |
|---|---|---|---|---|
| 1 | **R0** instrumentation | prerequisite (no behaviour change) | stage timers, RSS, temp, EXPLAIN ANALYZE JSON (column refs only) | — |
| 2 | **R0b Verification hardening** (new) | **C** | pinned IngestPlan fields; independent verifier (P2); Arrow comparator in shadow mode; typed↔raw lockstep; footer cross-checks; `verification_report`; artifact hash ordering; mutation suite; type rules registry (decimal/boolean/null policy decisions) | R0, owner decisions OA-CL-9…15 |
| 3 | **R5a** profile out of the publication path (single-file) | **C** (restores ADR-0004) + **P** | essential profile from census/footers; extended async; `profile_completeness` | R0b |
| 4 | **R2** SourceSet / manifest / grouping | **B** | no processing | — (can run beside 2–3) |
| 5 | **R3** BuildRun + ledger + parts + atomic publish | **B** and **C** (no partial Version) | single-file degenerate first | R0b, R2 |
| 6 | **R4** group census, reconciliation, partition guard | **B** and **C** | no silent coercion across files | R3 |
| 7 | **R1** Governor (observe-only → conservative admission) | safety for **B** | required before any concurrency | R0 |
| 8 | **P-series** census restructuring, threads at K=1, overlap S4/S5 | **P** | each gated by CG-5/BX-15/BX-16 | R1, R0b |
| 9 | **R6** K > 1 | **P** | only with BX-17 evidence | R1, R3 |
| 10 | **R7** API admission, truthful progress UI | **B** | — | R1, R3 |
| 11 | **R8** providers/credentials | independent | — | — |
| later | Subprocess `TaskRunner`, sketch merging, compaction | **O** | only on evidence (RX-03, BX) | — |

The Governor (R1) is not needed for K=1 correctness; it becomes mandatory the moment K > 1, threads > 2 or overlap is enabled.

---

## 11. Decisions that need to be finalized (owner)

| ID | Decision | My recommendation |
|---|---|---|
| OA-CL-9 | Adopt an independent second parser (PyArrow) for raw verification; retire the DuckDB-vs-DuckDB comparison after shadow mode | adopt |
| OA-CL-10 | Quoted null-token policy (default `allow_quoted_nulls=false`) and pinned null token(s) | quoted token stays text; changes current behaviour, so confirm |
| OA-CL-11 | Decimal typing: `DOUBLE` only with ≤ 15-digit proof, else `DECIMAL(p,s)` up to 38 digits, else text | adopt the three-way rule |
| OA-CL-12 | Boolean typing: keep case-insensitive with a recorded rule, or require canonical spelling | record the rule (keeps behaviour); note casing is lost in typed |
| OA-CL-13 | Timestamps stay `VARCHAR` in this refinement | agree |
| OA-CL-14 | Typed↔raw lockstep verification is mandatory for publication | mandatory |
| OA-CL-15 | Enable Parquet page checksums on written files if DuckDB supports it (verify first) | adopt if supported; verify on read |
| OA-CL-16 | Keep `preserve_insertion_order=true` as an invariant | keep |
Verification items before these are final: DuckDB 2.0.1 BOM/empty-line/quoted-null behaviour; whether DuckDB writes page checksums and footer null-count statistics; PyArrow `open_csv` behaviour on 26.0.1 (single-threaded, block size vs row length); `RecordBatch.equals` exact semantics on null slots; `pa.set_cpu_count` process-wide scope; hashlib GIL release.

---

## 12. Evidence and limits
Read this session: audit-time `conversion.py` (run, `_finish_raw_pipeline`, `_connect`, dialect/header, census, identity, schema proposal, typed expression, profile, `validate_parquet`), the performance audit, your supplied run figures. Documentation retrieved by search: DuckDB CSV options (`allow_quoted_nulls` default true, `nullstr`, `parallel` default true, `strict_mode` default true, encoding option), PyArrow CSV options (`open_csv` single-threaded, `ignore_empty_lines` default True, `strings_can_be_null` default False, `quoted_strings_can_be_null` default True, `check_utf8` default True, quoted values still type-inferred unless string types are set), PyArrow Parquet page-checksum options (write option; verification default off). Items marked `[R]` were not verified this session. No test, build, conversion or benchmark was run, and this review makes no processing-time guarantee.
