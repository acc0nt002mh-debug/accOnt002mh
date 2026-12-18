# X-AgenticDB — Architecture Specification through AgenticAI-Planner
## Part 1 of 3 — Evidence Verification and G1–G11 Revalidation

Date: 2026-12-18 · Status: review and design only · Baseline: `d53e831` + dirty working tree, as captured in `phase2-architecture-baseline-d53e831-20261218.zip`

**Status tags used in all three parts**

| Tag | Meaning |
|---|---|
| `[C]` | Existing committed implementation (clean file at HEAD `d53e831`, byte content read in the package). |
| `[W]` | Working-tree-only implementation (modified or untracked; NOT in HEAD `d53e831`). |
| `[P]` | Proposed target architecture (my design; nothing implemented). |
| `[O]` | Unresolved owner decision. A preferred default is recommended but not finalized. |
| `[U]` | UNKNOWN: source evidence is missing or I did not verify it. |

No code, test, migration, build or application run was executed for this work. Nothing in the application repo was modified. Where I say "verified", I mean I read the packaged source text; I do not claim any test passed.

---

## 1. ZIP and manifest verification (executed)

| Check | Result |
|---|---|
| Regular files on disk | 108 (105 evidence + `baseline-report.md` + `README.md` + `source-manifest.json`) |
| Manifest entries | 107, all unique (105 `source`, 2 `package_document`); the manifest does not list itself, as expected |
| Listed but missing | none |
| On disk but not listed | only `source-manifest.json` (intentional) |
| SHA-256 vs manifest `package_sha256` | 0 mismatches |
| Size vs manifest | 0 mismatches |
| `package_sha256` vs `working_tree_sha256` | equal for every entry |
| Symlinks in the package | none |
| `unzip -l` entry count | 147 (108 files plus directory entries) |
| Manifest `git_status` counts | 79 clean, 19 `M`, 7 `??`, 2 generated |

Top-level hashes: `source-manifest.json` 78c4a3f4…2e75, `README.md` 3f76a7a5…e1c7, `baseline-report.md` 79f58a60…6e7e (full values in my verification script output).

**Manifest is evidence of captured contents, not proof of correct behaviour.** It proves the files I read are the files Codex captured. It does not prove those files work.

### 1.1 Findings about the package itself

1. **Subset only.** The package holds 19 of the 32 modified tracked files and 7 of the 55 untracked leaf files reported by Codex. Two synthetic tests with user-shaped path literals were intentionally omitted (`tests/integration/api/test_sources_api.py`, `tests/integration/ingestion/test_upload_abort_cleanup.py`). Anything outside the package is `[U]` unless I say otherwise.
2. **CRLF explanation.** 27 "clean" entries have `head_content_sha256` different from `package_sha256`. I cross-checked against the blobs of `5339149` in my read-only clone: those 27 files differ **only** by CRLF line endings (the head hash is the LF blob hash; `working_tree_sha256` equals the CRLF package hash). This is not corruption.
3. **Clean-file cross-check.** 51 clean files are byte-identical to `5339149`; 27 are CRLF-only; one (`backend/tests/integration/datasets/test_version_deletion.py`) differs by +92 lines, which matches the report's "only committed change after `5339149`".
4. **Head-hash agreement.** The manifest head hash equals my `5339149` blob hash for 97 of the files; the single exception is the +92-line test above.

### 1.2 Baseline-report claims I independently confirmed

- `d53e831` is a direct child of `5339149`; the only committed delta is the +92-line deletion test.
- Dirty tree: 32 modified, 55 untracked leaf, 0 staged, 0 deleted.
- The canonical `E:` checkout is a separate checkout (branch `feature/phase1b-immutable-source-intake` at `1edb584…`) and is not this baseline.
- `d53e831` is not fetchable from the remote (unpublished). My clone is at `5339149`; I used it only for blob comparison.

### 1.3 Corrections to Revision 2 and to the baseline report

| # | Item | Correction |
|---|---|---|
| C1 | Rev 2 §0.1 / §7.2: "relationship of `d53e831` unknown" | **Superseded.** `d53e831` is a direct child of `5339149`, +92 test lines only; the substantive difference is the dirty tree. |
| C2 | Rev 2 §5.3: "remote provider stays behind explicit user consent" | **Superseded by owner decision.** No remote LLM or embedding fallback exists in this scope. A future remote provider needs a separate owner decision and ADR. |
| C3 | Rev 2 G8 "unrevalidated" | Now revalidated: partial precursor only (see §3, G8). |
| C4 | Rev 2 G6 "no column references a plan" | Confirmed through migration 0012 `[W]`. |
| C5 | Baseline report is silent on `source_files.integrity_status` | New finding N1 below. |
| C6 | Baseline report lists G1–G11 only | Eleven additional findings N1–N11 below (they change design choices). |
| C7 | Rev 2 covered migrations 0001–0011 only | Next number is **0013** if 0012 `[W]` is committed as is `[O]`. The migrator now requires a contiguous sequence `[W]`. |

---

## 2. Baseline classification (four categories, kept separate)

### 2.1 Existing committed implementation `[C]` (HEAD `d53e831`, files clean in the package)

- Source Intake: direct upload, import, resumable upload (`ingestion/service.py`, `ingestion/resumable_service.py`) with content-lock finalize and `source_files` rows.
- Datasets and Versions: user-created Dataset containers, conversion publication transaction, immutable Versions, profile and intelligence-context rows (`datasets/service.py`, `datasets/repository.py`).
- Jobs: closed-kind `jobs` table, single-slot `JobWorker` with 30 s lease, heartbeat, fencing token, cooperative cancel, lease-expiry recovery (`jobs/*`).
- Version deletion (R5) and its tests.
- Derived workflow (`datasets/workflow.py`, `projects/workflow.py`).
- Stateless deterministic analysis proposal (`planner/service.py`, `planner/models.py`, route `plan_dataset_analysis`).
- Hash-chained audit (`audit/service.py`), config, migrations 0001–0011.

### 2.2 Working-tree-only implementation `[W]` (NOT in HEAD; do not call these committed)

- **Source Original Purge** with migration `0012_source_original_purge.sql`: tables `source_original_content_state`, `source_original_purge_operations`, `…_file_tasks`, `…_barriers`, `…_events`; partial unique index `ux_source_original_purge_active_source`; triggers `jobs_insert_requires_available_source_content`, `jobs_claim_requires_available_source_content`, `dataset_versions_require_available_source_content`.
- New modules `deletion/source_purge_{models,repository,service}.py`; routes `preview/confirm/get/events/retry` in `api/v1/deletion.py`; `deletion/service.py` calls `source_original_purge.process_pending()`.
- `datasets/service.py` `_load_stored_source` joins `source_original_content_state` and raises `SOURCE_ARTIFACT_UNAVAILABLE`; `jobs/service.py` `create_conversion` raises 409 `SOURCE_CONTENT_UNAVAILABLE`; `ingestion/models.py` adds `SourceOriginalContentState`.
- Hardening: `config.require_absolute_workspace()`; `storage/migrate.py` (contiguous sequence, read-only checksum verification, refusal on empty history); `storage/workspace.py` writer-lock directory checks.
- Frontend: purge types in `contracts.ts`; regenerated `schema.d.ts` and `openapi.json`.
- Tests: `test_source_original_purge.py`, `test_source_original_purge_gc.py`.
- Not read in detail `[U]`: bodies of purge-related changes in `ingestion/repository.py`, `deletion/gc.py`, `api/v1/deletion.py`, and the audit allow-list additions beyond the three `source.original_purge_*` keys visible in `audit/service.py`.

**Consequence for the specification.** Every statement "a Version requires an available original" is `[W]` only. The committed `workflow.py::_is_valid_version` does not consider `original_content_state`.

### 2.3 Proposed target architecture `[P]`

Everything in Parts 2 and 3 marked `[P]`: Discovery, Discovery Report, Capability Registry, Planner persistence, provider boundary, approval, handoff, readiness contract.

### 2.4 Unresolved owner decisions `[O]`

Collected with preferred defaults in Part 3 §20. Existing open items remain OPEN: OA-01, OA-02, final agent count, Registry/Tool, Memory/RAG, WorkflowRun timing. I only recommend on them.

---

## 3. G1–G11 revalidation from source

Each entry: **status** · evidence (path :: symbol) · actual behaviour · architectural consequence · correction.
Paths are repo-relative to `backend/app/` unless stated. "verified" = read in the package; none was executed.

### G1 — Planner cannot plan Source-level operations · **verified** `[C]`

- Evidence: `planner/service.py :: PlannerService.create_plan(project_id, dataset_id, version_id, request)`; route `api/v1/planner.py` `POST /projects/{pid}/datasets/{did}/versions/{vid}/plans` (`operation_id plan_dataset_analysis`).
- Behaviour: read-only unit of work; loads the Version's `DatasetIntelligenceContext`; `_propose` is keyword-based (`wants_temporal` over {trend, trends, time, temporal, over-time}); returns an `AnalysisPlan` with closed task ids `quality_review`, `intent_summary`, `temporal_summary` and closed tools `duckdb.read_only_profile|aggregate|temporal_summary` marked `proposal_only_not_executed`. `user_approval_required` is the constant `True`, `execution_status` is `"not_executed"`, `PlanPrivacy` fixes `provider="deterministic_local"` and `remote_provider_used=False`.
- Consequence: Planning requires an existing Version, so it cannot influence ingestion, schema handling or conversion. A Version-subject plan type cannot be reused for Source planning without a discriminated subject.
- Correction to Rev 2: none; wording stands. Add that `AnalysisPlanRequest.user_intent` (max 2000) is echoed back verbatim into the plan; that text is a free-form channel (see G11).

### G2 — No persisted plan · **verified** `[C]` `[W]`

- Evidence: migrations 0001–0012 contain no table, column or index named or referencing `plan`, `plan_step` or `approval`. `create_plan` opens a read-only unit of work and writes nothing.
- Consequence: no revision history, approval binding or supersession exists. The UI text in `DatasetVersionPage.tsx` already says the proposal is "separate from the persisted Plan workflow", so the frontend anticipates the split.

### G3 — No Discovery Report entity · **verified (absent)** `[C]`

- Evidence: no module or table for source-level metadata. Fragments only: `source_files` (size, sha256, detected format), `detect_source_format` (ingestion), and the conversion census inside `datasets/conversion.py` (row/column counts validated against `validate_parquet`).
- Consequence: the census is **exact full-scan evidence but available only after conversion**, i.e. after the Version-creating step. Discovery needs its own pre-Version evidence tier (Part 3 §8).

### G4 — Closed vocabularies · **verified** `[C]`

- `jobs/models.py :: JobKind = Literal["source_upload","source_conversion","source_profile"]`; `migrations/0002` `jobs.kind CHECK IN (...)`; `source_id NOT NULL` with FK.
- `JobPhase` and job event payload keys are closed lists validated in `jobs/repository.py :: _validate_event_payload`; `_safe_result` has an allow-list (`source_id, size_bytes, sha256, dataset_id, dataset_version_id, artifact_id, row_count, schema_fingerprint`).
- Planner ids and tool ids are `Literal`s in `planner/models.py`.
- Consequence: a new job kind needs a **table-rebuild migration** (SQLite cannot alter a CHECK). New payload keys, phases and result keys need deliberate allow-list edits. Plan task and tool ids cannot become registry-driven without a schema change.

### G5 — Monolithic conversion; no step results or pause points · **verified** `[C]`

- `datasets/service.py :: DatasetService._handle_conversion_locked` runs under `ProjectWriterLock`: dataset exists → idempotent re-publish check → cleanup of other pending attempts → load Source (status `stored`) → format in {csv, tsv, ndjson, parquet} → hash and size verified before and after (`SOURCE_INTEGRITY_MISMATCH`) → resource preflight → staging dir `attempt-{fencing_token}` → DuckDB `run`/`run_ndjson` → `validate_parquet` (full decode, raw all-string check, row and column counts equal to census) → hash artifacts → insert pending artifacts (`publishing`, fenced) → `StagedCommit.finalize` → one `unit_of_work` calling `DatasetRepository.publish_version`.
- `ConversionOptions` exposes only `schema_policy: raw_text_first` and `malformed_record_policy: fail`.
- Consequence: the Planner can parametrize only these two options today, and only `fail` is accepted. There is no intermediate state where a Version-less census could be reviewed. Quarantine (`awaiting_review`) would need conversion engine changes (out of scope here).

### G6 — Plan-to-job linkage · **verified (absent)** `[C]` `[W]`

- No column in 0001–0012 references plan, step or approval. `jobs.payload_json` is free JSON validated by the Pydantic models in `jobs/models.py`; `jobs.source_id NOT NULL`.
- Consequence: linkage must be a new insert-only table (`plan_step_executions` `[P]`) rather than columns on `jobs`, to avoid a table rebuild just for linkage and to keep `jobs` generic.

### G7 — No approval model; policy undecided · **verified (absent)** `[C]` `[W]` · policy `[O]`

- Precedent found `[W]`: Source Purge uses preview → `impact_digest` → confirm with `explicit_confirmation: true` → facts re-derived and digest compared (stale → `SOURCE_PURGE_STALE_PREVIEW`) → TTL (`expired`) → event log. The pattern is reusable for plan approval; it is not committed.

### G8 — No named, versioned readiness gate · **partially implemented (precursor only)** `[C]`

- `datasets/workflow.py :: _is_valid_version` is a long predicate: source stored and not `mismatch`, hashes, sizes, `row_count >= 1`, conversion job `succeeded` and linked, artifact published, manifest consistency, schema positions. `_version_workflow` hard-codes `plan` (`plan_unavailable`), `extended_profile`, `explore`, `quality`, `cleaning_proposal` as `unavailable`.
- No named contract, no version, no persisted evaluation, no enforcement point for downstream consumers. The only mention of "readiness" in `app/` is a docstring. There are no Data Science routes.
- `_is_valid_version` ignores `original_content_state` `[W]` and does not read `source_files.integrity_status` at runtime in a way that can yield `ok` (see N1).

### G9 — Two-store risk with LangGraph checkpoints · **conditional risk (not an observed defect)** `[P]`

- No LangGraph dependency exists in the repo evidence I read. The risk only materializes if checkpoints are introduced. My design keeps all plan and approval state in SQLite; no new framework.

### G10 — Concurrency under a Planner · **verified** `[C]`

- No partial unique index limits active conversions per Source or per (Source, Dataset). `dataset_versions` has `job_id UNIQUE` and `UNIQUE(dataset_id, version_number)`; numbering via `dataset_version_sequences` (0007). Idempotency is unique on (key, method, path), and `JobService.create_conversion` replays the same key+hash and returns 422 `IDEMPOTENCY_KEY_REUSED` for a different hash.
- Consequence: two overlapping plan executions with different idempotency keys can legitimately create two Versions of the same Source. That is acceptable only if the plan explicitly asked for it; otherwise it is a duplicate-work defect that needs a database-level guard (Part 3 §13).

### G11 — Model-context surface · **verified** `[C]`

- `DatasetIntelligenceContext` carries free-form dict fields: `quality_summary`, `lineage`, `resource_constraints`, `privacy`. `_intelligence_context` currently fills them with minimized values (opaque `column_ref = column_id` such as `column_000001`, `null_percentage`, `cardinality_class`, `classification "minimized_metadata"`, `lineage.source_id`, privacy flags). The model itself does not forbid richer content, and `user_intent` is echoed.
- Consequence: the current object is not a safe LLM-context contract. A typed, `extra=forbid` `ContextPackage` with a pre-send validator is required (Part 3 §9).

### Summary table

| Gap | Status | Tag | Main design consequence |
|---|---|---|---|
| G1 | verified | `[C]` | Plan subject must include Source |
| G2 | verified (absent) | `[C]` `[W]` | New plan tables, immutable revisions |
| G3 | verified (absent) | `[C]` | New Discovery Report, pre-Version |
| G4 | verified | `[C]` | Jobs-table rebuild or generic kind; allow-list edits |
| G5 | verified | `[C]` | Plan only parametrizes existing options; no pause points |
| G6 | verified (absent) | `[C]` `[W]` | Insert-only linkage table |
| G7 | verified (absent) | `[C]` `[W]` | Reuse digest-confirm pattern `[W]` |
| G8 | partially implemented | `[C]` | Promote precursor to versioned contract |
| G9 | conditional risk | `[P]` | Keep single SQLite store |
| G10 | verified | `[C]` | DB-level uniqueness guard `[O]` |
| G11 | verified | `[C]` | Typed context package + validator |

---

## 4. New findings beyond G1–G11

| # | Finding | Evidence | Why it matters |
|---|---|---|---|
| N1 | `source_files.integrity_status` (unverified/ok/mismatch) is only **read** by app code. It is inserted as `unverified` and never set to `ok` or `mismatch` anywhere in `app/` (tests set `mismatch` through SQL). | `ingestion/*`, `datasets/workflow.py` | A "source integrity verified" claim must come from re-hashing at job time (`SOURCE_INTEGRITY_MISMATCH`), not from this column. Discovery must either write it or ignore it `[O]`. |
| N2 | `source_profile` is a declared job kind with **no handler and no creator**. Worker handler map has only `source_conversion` and `source_upload`; unknown kinds fail with `JOB_HANDLER_UNAVAILABLE`. | `jobs/models.py`, `jobs/worker.py` | Reusing the name for Discovery is possible but misleading; a distinct `source_discovery` kind is clearer `[P]`. |
| N3 | `jobs.kind` CHECK plus `source_id NOT NULL` forces a table-rebuild migration for new kinds, and every new job must belong to a Source. | migration 0002 | Planner runs with no Source (Project-level) cannot be jobs without relaxing this. |
| N4 | No automatic retry. `failed` is terminal; retry is a **new Job** with a new idempotency key. A successful return wins over a racing cancel. | `jobs/worker.py`, `jobs/service.py` | Step retry semantics must map to "new Job", not "attempt+1". |
| N5 | Audit actions are allow-listed per action in `_AUDIT_DETAIL_KEYS`; `append` requires an open transaction. | `audit/service.py` | New `plan.*` and `discovery.*` audit actions need code changes and must carry only allow-listed IDs/codes/digests. |
| N6 | `column_id` is position-based (`column_000001`) for CSV; NDJSON key order cannot be inferred from windows. | `_intelligence_context` | Discovery refs must be bound to a `header_digest`; a header change must fail closed. |
| N7 | The Dataset must exist **before** conversion (trigger `jobs_conversion_dataset_required`, `jobs_conversion_dataset_immutable`). | migrations, `JobService.create_conversion` | A Source plan must include a `dataset.ensure` step or target an existing Dataset. |
| N8 | Source Purge changes original availability and takes a Project writer lock; it requires a published verified Version. | `[W]` purge service | Plans must treat original availability as evidence and re-check at dispatch. |
| N9 | OpenAPI snapshot test asserts `backend/openapi/openapi.json` equals `create_app().openapi()` and the exact path set; the frontend is generated from it. | `tests/unit/test_openapi_snapshot.py` | Any new route is a contract change that regenerates the schema and the TS client. |
| N10 | Frontend exhaustive `Record<WorkflowReasonCode,string>` (`WorkflowStepper.tsx`) and `Record<WorkflowNodeStage|…>` (`workflowStatusPresentation.ts`). | frontend | Adding backend enum values breaks TypeScript compilation until maps are updated. |
| N11 | Next migration number is 0013 if 0012 is committed unchanged; migrator now refuses gaps. | `storage/migrate.py` `[W]` | Migration ordering is a baseline decision `[O]`. |

## 5. What I could not verify `[U]`

- Runtime behaviour of any code path (nothing executed; DuckDB, PyArrow not available here).
- Bodies of purge-related diffs in `ingestion/repository.py`, `deletion/gc.py`, `api/v1/deletion.py`.
- Whether components other than `DatasetVersionPage.tsx` call the plan endpoint.
- Windows lock/path behaviour of the real checkout.
- LM Studio structured-output behaviour across models (docs checked by search; no experiment). Sources: lmstudio.ai/docs/developer/openai-compat/structured-output and lmstudio.ai/docs/app/api/endpoints/openai.
- CI RSS benchmark run `49221227457`, ADR-0004 staleness, macOS `ctypes.WinError` typing in `deletion/gc.py` (Task A concerns 3–6, paused).
