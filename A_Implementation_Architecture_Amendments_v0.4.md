# X-AgenticDB — Architecture Closure v1.2
## A — Updated Implementation Architecture (amendment set against v0.3.1)

**Disclosure on form.** `implementation_v0.3.1.md` is 222,623 bytes. Re-issuing it in full would reproduce about 220 KB of unchanged text and hide the changes. This document is therefore an **amendment set keyed to v0.3.1 section identifiers**: each entry says *unchanged / modified / new / superseded* and gives the replacement text or table. Applying it yields "v0.4". `architecture_consistency_report_v0.2.md` was not among the files I could read; where it would have been the source I say so.

Tags: `[V]` verified · `[D]` documented decision · `[P]` proposed here · `[U]` unknown · `[O]` owner decision · `[W]` working tree only.
Scope: Project → Source Intake → Verified Parquet → Data Profiling first. Later stages (Quality, Cleaning, Transformation, DS Readiness) are unchanged except where noted; no Data Science and no 12-agent architecture are specified.

---

## A1. System and component architecture

Unchanged: modular monolith, FastAPI backend, React/TS/Vite frontend, SQLite metadata, DuckDB/Parquet data plane, loopback binding on the fixed ports `[D]`.

**New components (all inside the existing backend process)**

| Component | Responsibility | Depends on | Must not |
|---|---|---|---|
| `resources.hardware` | detect `HardwareProfile` | psutil | read user data |
| `resources.telemetry` | sampler thread; signal freshness | psutil, filesystem stats | block the event loop |
| `resources.policy` | pure function: signals, budgets, history → level, capacity | none (pure) | do I/O |
| `resources.broker` | permit grant/release; priority + aging; decision log | policy, db | start work itself |
| `ingest.grouping` | deterministic grouping proposals, completeness and partition rules | sniff results | use an LLM |
| `ingest.manifest` | immutable revisions, digest, member records | db | read file content |
| `build.coordinator` | advance a BuildRun; ledger transitions; publish | broker, converters, db | create child Jobs; wait on the queue |
| `build.tasks.*` | per-part task bodies (hash, inspect, convert, census, typed write, validate) | DuckDB, PyArrow | decide concurrency |
| `profiling.essential` / `profiling.extended` | mergeable essential stats; column-batched extended stats | DuckDB | publish a Version |
| `taskrunner` | `InProcess` (default) / `Subprocess` (specified) | — | — |
| `llm.gateway`, `llm.providers.*`, `credentials.store` | single egress, adapters, secret handling | httpx or stdlib, keyring | return secrets; fall back remotely |

Import-linter contracts extended `[D pattern]`: only `llm.gateway` imports an HTTP client for model calls; only `resources.broker` grants permits; `build.coordinator` may not import the worker; routes may not import task bodies.

## A2. Data model (modifies v0.3.1 §C/§D; migration numbers to follow the repository's next free number `[U]`)

New tables (columns abbreviated; every table has `created_at`, and ids follow the existing id convention `[V]`):

- `source_sets(id, project_id, name_key, state[draft|confirmed|archived], created_at)`
- `source_set_revisions(id, source_set_id, revision_no, rule_json, constraints_json, schema_policy_json, completeness_json, manifest_digest, confirmed_by, confirmed_at)` — immutable.
- `source_set_members(revision_id, ordinal, source_id, sha256, size_bytes, format, schema_fingerprint, partition_values_json)` — immutable; PK `(revision_id, ordinal)`; UNIQUE `(revision_id, source_id)`.
- `build_runs(id, project_id, dataset_id, source_set_revision_id, policy_json, state, blocked_reason, plan_step_execution_id NULL, created_at, updated_at)` — UNIQUE partial index on active states per `(dataset_id, source_set_revision_id)`.
- `build_tasks(build_run_id, task_key, kind, member_ordinal NULL, state, attempt_no, last_fencing_token, input_digest, derivation_key, output_artifact_id NULL, result_json, error_class NULL, blocked_reason NULL, started_at, finished_at)` — PK `(build_run_id, task_key)`.
- `dataset_version_parts(version_id, ordinal, artifact_id, origin_source_id, row_count, sha256, schema_digest)` — immutable.
- `resource_events(id, ts, level, signal_json, decision, reason_code, build_run_id NULL)` — bounded retention.
- `resource_observations(id, task_kind, workload_class, input_bytes, columns, peak_rss, temp_bytes, elapsed_s, threads, memory_limit, machine_profile_digest)` — feeds estimates; bounded retention.
- `profile_tier_runs(id, version_id, tier, state, columns_total, columns_done, method_json)` — extended/optional profiling progress.
- Later (phase R8): `provider_configs`, `provider_consents`, `credential_refs`.

Modified tables:
- `jobs`: `kind` CHECK adds `dataset_build`, `profile_extended` (and the discovery/planner kinds from the earlier specification); `source_id` nullable with `source_set_revision_id` and a CHECK that one is present. SQLite cannot alter CHECK constraints in place, so this is a **table rebuild migration** (rename → create → copy → recreate triggers, indexes and FKs); the existing partial unique index and the trigger "succeeded conversion requires version" must be recreated; the new trigger requires a Version only when the slice result says `build_state='published'`. Alternative considered and rejected: keep `source_id NOT NULL` pointing at the first member, which falsifies lineage (ADR-CL-04) `[O]`.
- `dataset_versions`: add `source_set_revision_id NULL`, `build_run_id NULL`, `profile_completeness` (`none|essential|extended_partial|extended_complete`, default `essential` for new rows); legacy rows backfilled as `essential` where a profile exists `[O: confirm backfill]`.
- `artifacts`: add `content_ref_kind` (`owned_derived|source_reference`) (ADR-CL-10).
- `datasets`: unchanged. `source_files.integrity_status`: see F issue 1.

Compatibility: legacy single-source Versions have zero `dataset_version_parts` rows; every reader goes through one `VersionParts` accessor which returns one implicit part for legacy Versions. No data is moved.

## A3. Storage layout (modifies v0.3.1 §G.1)

```
workspace/
  projects/<project_id>/
    sources/<source_id>/original.<ext>            immutable, read-only, hashed `[V]`
    builds/<build_run_id>/attempts/<task_key>/<attempt_no>/   staging, per attempt, removable
    builds/<build_run_id>/manifest.json            output manifest draft (not authoritative)
    artifacts/<artifact_id>/…                      published, immutable `[V]`
    quarantine/…                                   `[D]` as before
```
The database is authoritative; `manifest.json` is a convenience copy with its digest recorded in the DB. Staging directories never contain the only copy of anything referenced by a Version. Disk preflight and budgets follow E §4.

## A4. Job and workflow model (modifies v0.3.1 §J)

Unchanged: Job states `queued|running|cancelling|succeeded|failed|cancelled`, lease/heartbeat/fencing, idempotency, SSE with real `{stage, done, total}`.
Modified: heavy work is expressed as **BuildRun + ledger + slice Job** (ADR-CL-04). The process-per-job design of §J.2 remains **deferred**: the code uses threads `[V]`, and ADR-CL-15 introduces `TaskRunner` so that isolation can be added without changing the model. `max_heavy_jobs=1` stays; parallelism lives inside the slice under Governor permits.
The BuildRun/task state tables and the exact publication rule are in ADR-CL-04. Task kinds map to the pipeline:

| Stage | Task kind | Scope | Reusable via `derivation_key` |
|---|---|---|---|
| verify | `verify_member` | per member | recheck every run |
| inspect | `inspect_member` | per member | yes (hash + sniff version) |
| raw part | `convert_raw_part` / `validate_existing_parquet` | per member | yes (source hash + converter version) |
| census | `census_part` | per member | yes |
| reconcile | `reconcile_schema` | group | by merged census digest + policy |
| typed part | `typed_part` | per member | yes (adds target schema digest) |
| validate | `validate_part` | per member | yes |
| publish | `publish` | group | no (one transaction) |

## A5. Multi-source ingestion flow (new; replaces single-source assumption in §H.1/§H.2)

1. **Intake** creates Sources independently (hash, sniff on a bounded sample, schema fingerprint, partition tokens). No grouping yet. Upload path unchanged (chunked, resumable `[V]`).
2. **Grouping proposal** (ADR-CL-02): deterministic; shown with evidence (rule kind, member list, sequence, gaps, duplicates, schema equivalence classes). Multi-select defaults to "one dataset per file" when schemas differ.
3. **Confirmation** creates an immutable revision (ADR-CL-03). Constraints (partition guard) and completeness policy are part of it.
4. **Build** starts a BuildRun. Ledger tasks run under permits. Schema reconciliation needs approval when the policy table in ADR-CL-14 says so (`awaiting_decision`).
5. **Publication** under the single-transaction rule. 
6. **Extended profiling** runs afterwards as its own Job and does not affect Version existence.
Single-file intake follows the same path with a one-member implicit manifest; the existing `source_conversion` Job stays available until the build path reaches parity, then is retired by an ADR `[O]`.

## A6. Resource governance (new; details in E)

Permits: `broker.acquire(WorkUnit{kind, est_memory, est_threads, est_temp, io_class, priority})` → `Permit` or `Deferred(reason)`. Tasks must hold a permit to create a DuckDB instance; instance settings come from the permit. Telemetry failure ⇒ conservative profile. All decisions are logged with reason codes, exposed read-only at `GET /system/resources` and by SSE event `resources.level_changed`.

## A7. Processing pipeline changes (modifies §H.1–§H.5)

- §H.1: raw Parquet written per member; typed Parquet written per member **after** group reconciliation; Parquet inputs validated then referenced `[D]`.
- §H.3 validation: per part, the existing integrity checks are kept (footer, schema, bounded-batch full decode, hash, source re-hash); group validation adds Σ rows, schema identity, constraints, completeness.
- Raw identity verification: replace Python tuple comparison by Arrow-batch comparison (audit proposal; correctness semantic must be preserved and proven by tests) `[P]`; no weakening of identity checks.
- §H.5 profiling: tiers (ADR-CL-09). Essential runs per part inside the build; extended after publication.
- §H.4 preview: keyset `(part_ordinal, file_row_number)`.

## A8. API and event contracts (summary; matrix in B)

New resource families: `/source-sets`, `/source-sets/{id}/revisions`, `/build-runs`, `/build-runs/{id}/tasks`, `/system/resources`, `/datasets/{id}/versions/{v}/profile-tiers`, later `/providers`. Error codes added: `GROUP_CONSTRAINT_VIOLATION`, `GROUP_INCOMPLETE`, `GROUP_DUPLICATE_MEMBER`, `SCHEMA_RECONCILIATION_REQUIRED`, `SCHEMA_INCOMPATIBLE`, `BUILD_BLOCKED`, `BUILD_NOT_PUBLISHABLE`, `OVERLOADED`, `RATE_LIMITED`, `CREDENTIAL_STORE_UNAVAILABLE`, `CONSENT_REQUIRED` (names follow the existing code-style `[V]`). All error bodies keep the existing envelope; none returns paths, names or cell values.

## A9. Frontend and backend responsibilities

| Concern | Backend (authoritative) | Frontend |
|---|---|---|
| State and workflow | BuildRun/Job/ledger, publication, integrity | display, polling/SSE reconnect, no derived state |
| Grouping | proposals, rule evaluation, constraints | review UI, explicit confirm action with evidence view |
| Progress | counters only | determinate bar only when `total>0` and counters present; otherwise indeterminate + elapsed |
| Resources | Governor decisions | read-only display of level, reasons, ceilings editor (writes via API) |
| Credentials/provider | store, test, consent, egress | forms (write-only secret field), never stores secrets in localStorage/IndexedDB/memory beyond the submit |
| Errors | typed codes | message mapping |
React/Vite and Python stay; no stack change is recommended and none is justified by evidence.

## A10. Security and privacy (modifies §K/§L)

Unchanged: L0–L3 classes, redaction, local-only default `[D]`. New: privacy modes and consent (ADR-CL-13), gateway-only egress, credential store, canary tests. Resource telemetry contains no user data. `EXPLAIN ANALYZE` output is internal and sanitized to column refs. Paths and names are not logged at INFO.

## A11. Error handling and recovery

Error classes in the ledger: `transient` (retry within budget), `deterministic` (corrupt input, constraint, schema), `decision_required`, `resource` (→ `blocked`), `internal`. Recovery sweep extended: orphan attempt directories, `publishing` artifacts without a Version, ledger rows whose lease token is stale. A BuildRun is never auto-published by recovery; recovery only returns it to a stable state.

## A12. Testing strategy

See E §10 for the test classes. Add contract tests for every new endpoint and a migration test for the jobs-table rebuild (data preserved, triggers and indexes recreated, FK integrity check, legacy conversion still runs).

## A13. Implementation sequence (details in C)

R0 baseline instrumentation → R1 telemetry + Governor (observe-only, then conservative admission) → R2 SourceSet/manifest/grouping (no processing) → R3 BuildRun + ledger + per-part artifacts + atomic multi-part publish → R4 group census and schema reconciliation → R5 tiered profiling → R6 adaptive concurrency K>1 → R7 API admission and truthful progress UI → R8 provider/credential setup. Dependencies are strictly forward; R0 and R1 change no behaviour.
