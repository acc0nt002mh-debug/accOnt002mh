# ADR-0004: Streaming conversion, verified Parquet, and profiling

- **Status:** Proposed; architecture only. No conversion or profiling runtime is implemented by this ADR.
- **Date:** 2026-12-05
- **Scope:** Future work after Phase 1B; preserve original source intake and the current API behavior.

## Context

Phase 1B records an immutable original source. The current request path in
`backend/app/api/v1/sources.py` calls `SourceService.receive_upload()` or
`SourceService.import_from_path()`. `backend/app/ingestion/service.py` creates a
`receiving` row, stages bytes, hashes them incrementally, detects a coarse source format,
writes a completion manifest, finalizes the original artifact, and commits a `stored`
source row plus audit/idempotency state. The persisted source statuses are
`receiving | stored | failed`; `integrity_status` starts as `unverified`.
`backend/app/config.py` caps both browser upload and synchronous local import at
50,000,000 bytes. There is no CSV/TSV/NDJSON parsing, conversion, Dataset Version, or
profiling step in Phase 1B. The UI must therefore say that the original is stored and
unverified; it must not show a conversion or profiling spinner or claim readiness.

The 1 MiB copy/hash loop bounds the application-side input buffer. It does not make the
current request path an asynchronous multi-GB ingestion system: upload parsing, request
lifetime, configured byte caps, staging/final storage, and synchronous SQLite work still
bound it. Increasing either 50 MB setting alone would not add resumability, job recovery,
or resource scheduling.

## Decision

Use **DuckDB as the local conversion and analytical query engine**, with its file readers,
vectorized execution, spill directory, and Parquet writer. Use PyArrow only at bounded
batch boundaries when an API needs Arrow data or Arrow must read/validate Parquet pages.
Do not make a whole-file Arrow Table the conversion intermediary.

Keep the original byte-for-byte and immutable. Create a separate derived artifact. Do not
create a Dataset Version until the completed Parquet has been read and validated. Run full
profiling only against that verified immutable version.

### Conversion order

1. **Receive:** retain the existing upload/secure local-import behavior. For files larger
   than the current synchronous request cap, introduce a separately approved resumable
   upload protocol (upload session, chunk number, chunk checksum, final checksum); do not
   increase the present cap by configuration alone.
2. **Hash and preserve:** stream the original to private staging while calculating SHA-256.
   Keep the manifest and source state needed to resume or fail safely.
3. **Preflight:** validate supported extension/format, encoding, delimiter/record framing,
   header/schema constraints, maximum columns, maximum logical record length, and
   decompression expansion if compressed inputs are later allowed. Keep sniffing bounded.
4. **Schema proposal:** inspect a bounded sample from the beginning, middle, and end where
   the reader permits random/range access. Treat the result as a suggestion, never proof
   that later values fit. Persist the sample strategy and inferred schema fingerprint.
5. **Conversion:** write to an attempt-specific temporary Parquet path on the same
   filesystem as the final artifact. Prefer a user-confirmed schema or a conservative
   string schema. If numeric/date casts are requested, validate every row using explicit
   casts; any cast or structural failure fails the conversion by default. Never silently
   drop rows. A future opt-in reject policy must record rejected row count, error classes,
   and bounded sanitized examples, and must require user confirmation before creating a
   partial-data version.
6. **Parquet verification:** close and flush the writer; hash the output incrementally;
   verify the footer, schema fingerprint, metadata, and row count. Read every row group and
   every column in bounded batches to catch data-page/decompression/corruption failures.
   A footer-only check is not an integrity check of all pages.
7. **Publish:** persist a publication intent, atomically publish without overwriting an
   existing immutable path, then commit the verified artifact, Dataset Version, and audit
   record together. If the process exits between the filesystem and SQLite steps, startup
   reconciliation must use the intent manifest and content hashes to complete or
   compensate the operation. Do not rely on a best-effort orphan unlink as the only
   recovery mechanism.
8. **Profile:** after version publication, enqueue profile work against its canonical
   Parquet artifact. Store results keyed by immutable version and profile algorithm
   version. Profile failure does not invalidate the verified version.
9. **Preview:** return bounded rows and aggregates only. Never return the complete dataset
   to React or place raw rows in an LLM prompt.

Already-Parquet inputs are preserved as originals and are not converted again. Inspect the
schema and footer, then decode all data pages in bounded batches according to the chosen
integrity policy. The original checksum and the profile/version metadata remain separate.

### Schema and rejected-record policy

The safe default is strict: a malformed record, late incompatible value, invalid cast, or
inconsistent row width fails the conversion, leaves the original stored, creates no
Dataset Version, and records a sanitized reason. A user may retry with a revised explicit
schema. The first implementation should not skip rows.

For a later explicit reject mode, stage rejected material separately with access controls
and a retention policy; persist rejected count and structured reasons. Do not persist
unbounded raw rows or copy full rejected records into logs/audit events. Cap diagnostic
samples by bytes and redact control characters/secrets. DuckDB's reject tables can skip
and record faulty CSV lines, so they must be enabled only under that explicit policy—not
treated as an implicit “best effort” default.

### Storage and data model

Keep the source original separate from derived artifacts. Proposed layout:

```text
workspace/
  projects/<pid>/
    originals/<source-id>/payload
    staging/<attempt-id>/{payload,manifest.json}
    versions/<version-id>/
      part-00000.parquet
      manifest.json
    spill/<job-id>/<attempt-id>/
```

Start with **one Parquet file per Dataset Version** and bounded row groups. Do not partition
by high-cardinality values. Add multiple files only when measured writer/query behavior
requires it; keep each non-final part large enough to avoid small-file overhead and store
an ordered manifest with per-file sizes, checksums, schema, and row counts. Keep DuckDB
spill on a configured workspace volume, separate from the immutable original directory,
and remove spill only after the job lease is no longer active and recovery has reconciled
the job.

Future persistence needs (migration required; not present in Phase 1B):

- `ingestion_jobs`: ULID, project/source, kind, idempotency fingerprint, state/phase,
  bounded progress counters, attempt, worker lease/heartbeat, timestamps, sanitized
  failure code, cancellation request.
- `artifacts`: immutable relative path, kind/format, size, SHA-256, schema fingerprint,
  state (`staging | publishing | ready | delete_pending`), owning job/version, timestamps.
- `dataset_versions`: immutable project/source/job references, canonical artifact,
  schema JSON and fingerprint, row count, conversion configuration/version, created time.
- `profile_runs`: version ID, profile algorithm version, status, resource limits, summary,
  failure code, timestamps; unique cache key over version + algorithm + configuration.

Foreign keys should use the repository's restricted-delete policy. Audit events should store
identifiers, hashes, counts, and approved metadata—not raw dataset rows or filesystem paths.

### Job lifecycle and recovery

Persisted job states should be `queued → validating → converting → verifying →
publishing → succeeded`, with terminal `failed` and `cancelled`. Profiling is a
separate job after version creation: `queued → profiling → succeeded | failed`.
Progress is a bounded row/byte counter with a heartbeat, not a permanent UI spinner.
Cancellation is cooperative between read/write batches; on cancellation, close readers,
leave the original untouched, mark the attempt terminal, and reconcile/delete only its
private temporary output.

A worker lease expires after a configured heartbeat timeout. On restart, a recovery runner
claims expired jobs transactionally, checks the publication intent and artifact hash, then
resumes only when the source and configuration are immutable and verified. Otherwise it
marks the attempt failed and retains the original. Recovery must be idempotent, batched,
and safe when it races an active worker. A persisted lock/lease is authoritative across
processes; a thread-only lock is insufficient.

### APIs and contracts (future phase; do not add in Phase 1B)

Retain the current source upload/import/list/detail contracts. Add a job-based conversion
command with an idempotency key and a validated conversion configuration; return
`202 Accepted` with job ID, status URL, and request ID. Add read-only job status/cancel
operations, immutable dataset/version list/detail operations, profile status/result
operations, and preview queries with selected columns, filters, a strict row limit, and an
opaque cursor bound to version/schema/order. Do not accept raw SQL from the browser.

Suggested contract families (names to settle in the owning phase):

- `POST /api/v1/projects/{pid}/sources/{sid}/conversions`
- `GET /api/v1/projects/{pid}/jobs/{jid}`
- `POST /api/v1/projects/{pid}/jobs/{jid}/cancel`
- `GET /api/v1/projects/{pid}/datasets`
- `GET /api/v1/projects/{pid}/datasets/{did}/versions`
- `GET /api/v1/projects/{pid}/versions/{vid}`
- `GET /api/v1/projects/{pid}/versions/{vid}/profile`
- `GET /api/v1/projects/{pid}/versions/{vid}/rows?limit=…&cursor=…`

The browser receives status, metadata, aggregates, and bounded pages only. Version identity
and source lineage are URL-derived in the frontend; the server remains authoritative.

### Profiling, query limits, and preview

Compute exact row count, null count, min/max for supported scalar types, and schema from the
complete verified file. Use approximate distinct counts/quantiles for high-cardinality or
expensive metrics and label them approximate; exact distinct/frequency histograms should
have explicit cardinality or time budgets. Bound top-K results. Cache by immutable version
and algorithm version.

For table paging, derive a stable physical position from the immutable Parquet artifact
(file index + file row number, or an equivalent stored row ordinal), not OFFSET over a
million rows. Bind the unsigned cursor to project/version/schema fingerprint/selected
ordering and limit. Return a maximum of 200 rows and 1 MiB serialized response by default;
allow only an explicitly bounded field/column selection. Enforce a query timeout and
cooperative cancellation. These response caps are initial proposals and must be exercised
in the target phase's API tests.

### Resource budgets

Current limits remain 50,000,000 bytes for upload and Local Import. Do not change them in
this ADR.

Proposed first local-worker policy for a 16 GiB-class workstation (must be approved and
validated before implementation):

- At most **one conversion worker per workspace**, two DuckDB threads initially.
- DuckDB buffer-manager limit **4 GiB per conversion**; keep total process/service use
  below a **6 GiB soft budget**. DuckDB's memory limit does not cover every native
  allocation, so monitor process RSS and terminate/cancel on a hard worker limit.
- DuckDB spill limit **min(50 GiB, 30% of free space at job start)**. Refuse a job unless
  disk reserve covers original + temporary output (initially budget at 2× input bytes) +
  spill cap while preserving at least 20% free volume.
- Proposed asynchronous single-source ceiling **5 GiB**, subject to benchmark/soak and
  resumable upload implementation. Local-import size must use the same explicit policy.
  Files above that ceiling are rejected before conversion; no “raise the config and hope.”
- One queued conversion per project initially, with a workspace-wide worker semaphore.
  Bound total queued jobs and queued bytes; expose a clear quota/space error.
- Run profile work in the same bounded queue initially, or a separately budgeted slot;
  never let profiling evade the memory/CPU/disk cap.

These are conservative starting values, not measured guarantees. The present benchmark is
below 125 MB; it does not validate 5 GiB operation. The owning implementation phase must
measure low-memory, low-disk, wide-string, and multiple-concurrent-user conditions and
revise the values before claiming multi-GB support.

## Alternatives considered

### DuckDB streaming/out-of-core (recommended)

DuckDB reads CSV/JSON/Parquet directly, writes Parquet with `COPY`, supports SQL
aggregation and projections, and can spill supported operators to a configured local
temporary directory. It is already pinned in the backend (`duckdb==2.0.1`) and can serve
both conversion and local analytical query needs. Configure memory, threads, insertion
order, temp path, and temp size explicitly. Its limit applies to the buffer manager only;
native allocations and unsuitable operators can still exceed it. Late values require an
explicit safe schema/cast policy.

### PyArrow RecordBatchReader + ParquetWriter

Arrow can read a streaming CSV reader as batches and `ParquetWriter.write_batch()`
writes one bounded RecordBatch at a time. This is a credible lower-level fallback where
precise batch transformation is needed. It has no SQL optimizer/query engine for full
profiling; CSV streaming is single-threaded and freezes type inference from the first
block. It would require more schema, rejection, aggregation, and spill machinery than the
project should own while DuckDB already supplies those facilities. Use Arrow's batch APIs,
never `read_all()`, for any streaming path.

### Polars lazy streaming (not selected)

Polars `scan_*` and `sink_parquet` provide lazy scans and streaming sinks, but Polars is
not currently a dependency. Adding another engine would duplicate DuckDB's role. Its docs
also warn that local partial output can remain after a failed sink and needs cleanup. Revisit
only if a measured DuckDB gap justifies the additional dependency and operational surface.

### Apache Spark (not selected for local-first scope)

Spark distributes jobs through a driver, cluster manager, and executor processes. This
requires service discovery/networking, deployment, resource scheduling, and cluster
operations. That complexity is not justified for a single-user local workspace. Reassess
only when a documented multi-host workload cannot meet targets with local out-of-core
processing.

### Data Formulator lessons

The reviewed Data Formulator repository identifies itself as version 0.8.0b1. Its
large-data release notes describe a DuckDB local database, subset samples sent to the UI,
and SQL-backed chart queries. The current loader code is more nuanced: file/object probes
call `run_probe_on_duckdb()`, but that helper first calls `fetch_data_as_arrow()` and
registers the resulting complete Arrow Table in DuckDB. The helper defaults to a 100,000-row
scan cap, then returns a maximum of 500 rows (100 by default); it marks capped results as
approximate. The external import abstraction caps a fetch at 2,000,000 rows and writes a
complete `pa.Table` to Parquet. These are row-bounded exploration/load paths, not a
bounded-batch, arbitrary-size conversion recipe. Borrow its separation of storage/query
from UI samples and aggregates, but use DuckDB's file scan and Parquet sink directly in
X-AgenticDB so there is no intermediate whole-file Arrow Table. Source code reviewed:
[`probe_utils.py`](https://github.com/microsoft/data-formulator/blob/main/py-src/data_formulator/data_loader/probe_utils.py)
(lines 1079–1098, 1599–1708) and
[`external_data_loader.py`](https://github.com/microsoft/data-formulator/blob/main/py-src/data_formulator/data_loader/external_data_loader.py)
(lines 2177, 2854–2896, 2937–3021 in the retrieved revision). Release context is in the
[0.5.1 release notes](https://github.com/microsoft/data-formulator/releases).

## Local synthetic measurements (Windows only)

Environment: Windows 11 Home, build 26200; AMD Ryzen 7 7435HS, 8 cores / 16 logical
processors; 16,588,932 KiB visible memory (~15.8 GiB); Python 3.11.9; SQLite 3.45.1;
DuckDB 2.0.1; PyArrow 26.0.1. Files were deterministic generated fixtures in a new
temporary directory. This was a local microbenchmark, a single pass over warm local disk,
not a production capacity study. Conversion prototype used DuckDB `read_csv(...,
all_varchar=true, strict_mode=true)` and Parquet ZSTD with 122,880-row groups. It
intentionally preserved fields as strings to test a late-type-safe baseline. It was not the
application's conversion feature.

| Workload | Input | Rows / columns | Operation | Wall time | Peak worker working set | Output |
|---|---:|---:|---|---:|---:|---:|
| Current Phase 1B stream copy + SHA-256 | 8,177,817 B | 100k / 4 | 1 MiB streaming copy | 0.087 s | 21.6 MiB | 8,177,817 B |
| DuckDB CSV → Parquet | 8,177,817 B | 100k / 4 | strict, all strings | 0.418 s | 76.3 MiB | 197,385 B |
| Current Phase 1B stream copy + SHA-256 | 37,188,967 B | 450k / 4 | 1 MiB streaming copy | 0.176 s | 21.7 MiB | 37,188,967 B |
| DuckDB CSV → Parquet | 37,188,967 B | 450k / 4 | strict, all strings | 0.619 s | 148.1 MiB | 814,225 B |
| DuckDB CSV → Parquet | 124,722,417 B | 1.5m / 4 | strict, all strings | 1.188 s | 203.6 MiB | 2,769,844 B |
| DuckDB CSV → Parquet | 20,616,913 B | 50k / 48 | wide CSV | 1.004 s | 110.1 MiB | 1,395,729 B |
| DuckDB CSV → Parquet | 20,611,167 B | 250k / 4 | unique integer ID | 0.544 s | 113.8 MiB | 446,567 B |
| DuckDB CSV → Parquet | 20,611,767 B | 250k / 4 | 75% null group values | 0.527 s | 113.7 MiB | 479,356 B |
| DuckDB CSV → Parquet | 20,611,767 B | 250k / 4 | last 100 amount values are text | 0.528 s | 113.7 MiB | 479,356 B |
| DuckDB NDJSON → Parquet | 31,111,740 B | 250k / 4 | explicit VARCHAR schema | 0.500 s | 110.4 MiB | 423,463 B |
| DuckDB TSV → Parquet | 8,177,817 B | 100k / 4 | strict, all strings | 0.420 s | 76.2 MiB | 197,385 B |
| DuckDB Parquet profiling | 2,769,844 B | 1.5m / 4 | full count, distinct, null, min/max | 0.357 s | 68.4 MiB | 100-row preview |
| PyArrow Parquet input scan | 2,769,844 B | 1.5m / 4 | all columns, 65,536-row batches | 0.245 s | not isolated | 1.5m rows decoded |
| Malformed CSV | 8,177,849 B | 100k / 4 + one bad row | strict parse | 0.342 s | 65.9 MiB | failed; no output |

The repeated fixed-width synthetic text is highly compressible; these Parquet sizes are not
representative of arbitrary data. The large fixture has IDs 0 through 1,499,999. Because
the prototype deliberately wrote every field as VARCHAR, the profile's lexical max was
"999999"; this is not the numeric maximum and demonstrates why profile semantics must
follow the declared schema. Row count was verified independently.
Two runs of the same 450k-row fixture produced Parquet files of 840,420 B and 814,225 B
with different SHA-256 values, while DuckDB `EXCEPT ALL` comparisons in both directions
reported zero differing rows. This is consistent with non-preserved parallel output order;
the benchmark did not prove the exact cause. A conversion idempotency key must therefore
identify the request/configuration, not assume a deterministic output-byte hash.
The “late type” case preserved the late values as strings because of explicit all-string
schema; it does not prove a user-selected numeric cast succeeds. The benchmark directory
record and script are outside the repository. The 50 MB application limit was not changed.
DuckDB's temp spill folder was empty after these conversions; peak spill bytes and actual
disk-full behavior were not measured. Interrupted conversion and filesystem power-loss
behavior are not covered by this microbenchmark.
A constrained query with a 16 MiB memory limit and 1 KiB temp-directory cap failed before
creating output with `OutOfMemoryException` and no spill bytes; this tested fail-closed
resource behavior, not a true disk-full condition. A second 64 MiB attempt failed the same
way. The output file and spill artifacts remained within the isolated benchmark folder.

Benchmark files: generated in an isolated directory outside the repository. The exact path
and result-file SHA are included in the task report.

## Risks and unresolved evidence

1. **No multi-GB capacity claim.** The largest converted synthetic input was about 125 MB
   and was highly compressible; the proposed 5 GiB ceiling is unvalidated.
2. **Disk-full and power loss.** A real full-volume fault and sudden power loss were not
   simulated. Existing app-level recovery tests are not an OS-crash durability proof.
3. **Reject policy.** V1 should fail rather than drop rows. A future reject mode needs
   explicit confirmation, retention, bounded diagnostics, and security review.
4. **Physical row order.** DuckDB with `preserve_insertion_order=false` does not promise
   original row order. Preview cursors must bind to immutable artifact positions and order
   explicitly; deterministic source-order semantics require a separate measured design.
5. **Per-project intake serialization.** The current audit fix uses a local advisory file
   lock per project. It solves cooperating local process races; it serializes same-project
   intake and is not a multi-host/distributed lock.
6. **Orphan cleanup.** Current cleanup is best effort. A failed final artifact unlink can
   leave an orphan until reconciliation; the present recovery design is not a durable
   publication journal for every unreferenced artifact.
7. **Platform coverage.** This run used Windows only. Linux/macOS file-lock and cleanup
   behavior needs CI and integration coverage.
8. **Current API drift check.** Contract export and TypeScript generation are deterministic
   from the current source, but `npm run check:api` compares generated files to Git HEAD.
   It therefore returns 1 while this uncommitted patch intentionally changes the OpenAPI
   contract and generated TypeScript. After the snapshot and generated file are committed
   together on the implementation branch, the check is expected to pass; this run does not
   claim that future integrated CI has passed.

## Implementation sequence (future authorization required)

1. Approve job, artifact, dataset-version, and profile data model; migration and audit
   semantics.
2. Implement idempotent durable job scheduling, worker leases, cancellation, and restart
   reconciliation; prove process crash and commit-boundary invariants.
3. Implement source preflight, bounded schema preview, explicit schema/cast validation,
   and error/reject policy.
4. Implement DuckDB conversion to attempt-local Parquet with enforced memory/thread/spill
   caps; preserve the original and validate full output pages.
5. Implement publication journal, atomic artifact naming, checksums, Dataset Version
   creation, and audit transaction; test failpoints at each fsync/SQLite boundary.
6. Implement full scans for profiling and versioned/cacheable metrics.
7. Add bounded preview and keyset cursor APIs with row/page/time limits.
8. Add frontend job/status/progress, conversion/schema choice, version, profiling, preview,
   failure/retry, and storage-quota screens.
9. Run repeatable benchmarks over high-entropy, wide, null-heavy, malformed, late-typed,
   and >50 MB sources; fault-inject disk-full and interruption; test Windows, Linux, and
   macOS before approving a larger upload ceiling.

## References reviewed

- [DuckDB CSV overview](https://duckdb.org/docs/2.0/data/csv/overview) and [CSV import tips](https://duckdb.org/docs/current/data/csv/tips): sample-driven auto-detection, explicit target schemas for `COPY`, and format options. DuckDB's default CSV sample is bounded; increasing it to the full file is not an appropriate default for large files.
- [DuckDB faulty CSV handling](https://duckdb.org/docs/2.0/data/csv/reading_faulty_csv_files): `store_rejects` records faults while skipping them, so it is opt-in only under a recorded reject policy.
- [DuckDB out-of-memory guidance](https://duckdb.org/docs/current/guides/performance/oom) and [limits](https://duckdb.org/docs/current/operations_manual/limits): the configured memory limit applies to the buffer manager; lower thread/memory settings and spill limits are required, and process RSS still needs measurement.
- [DuckDB Parquet overview](https://duckdb.org/docs/2.0/data/parquet/overview) and [Parquet tips](https://duckdb.org/docs/current/data/parquet/tips): projection/filter pushdown, row-group sizing, row-group parallelism, and per-row-group statistics inform bounded preview and profile queries.
- [PyArrow CSV streaming reader](https://arrow.apache.org/docs/python/generated/pyarrow.csv.CSVStreamingReader.html) and [PyArrow 26.0.1 ParquetWriter](https://arrow.apache.org/docs/26.0/python/generated/pyarrow.parquet.ParquetWriter.html): CSV batches can be consumed incrementally and ParquetWriter accepts RecordBatches; `read_all()` would materialize the complete source.
- [Polars lazy sources and sinks](https://docs.pola.rs/user-guide/lazy/sources_sinks/): lazy scans and sinks can process batches, but failed local sinks can leave partial files requiring explicit cleanup.
- [Apache Spark cluster overview](https://spark.apache.org/docs/latest/cluster-overview.html): driver, cluster-manager, and executor processes are operational complexity not justified for the current local-first workload.
- [Data Formulator external data loader](https://github.com/microsoft/data-formulator/blob/main/py-src/data_formulator/data_loader/external_data_loader.py): the reviewed abstraction returns a `pa.Table` and has a 2,000,000-row import cap. It is useful evidence for keeping UI exploration separate from stored files, but is not a bounded-memory conversion implementation.

## Consequences

The original remains the source of truth and is never rewritten. Derived Parquet is
versioned and traceable. UI state is honest because each stage is backed by persisted job
and artifact state. The added job/model/schema work is intentionally deferred; Phase 1B
remains immutable source intake, not a data-conversion runtime.
