# X-AgenticDB — Architecture Closure v1.2
## B — Updated Frontend ↔ Backend Contract Matrix (amendments to v0.3.1 F-01…F-58)

Tags: `[V]` verified · `[C]` existing/unchanged · `[P]` proposed · `[O]` owner decision · `[U]` unknown.
Existing rows F-01…F-58 stay as they are except where listed under "Modified". New rows use the prefix **N-** so existing identifiers are not renumbered. Route names are proposals following the existing REST style; request/response bodies are summarized as field lists. Every response keeps the existing error envelope and never contains paths, file names or cell values `[D]`.

## B1. Modified existing rows

| Row | Change |
|---|---|
| F-10 verify-source job (`verify_source_integrity`) | Planning doc only; not implemented in code `[V]`. Replaced by task `verify_member` inside a BuildRun (A4). Endpoint kept for single-source on-demand verification; see F issue 1 on `integrity_status`. |
| F-16…F-19 ingest review/attempts | Keep; `inspect_member` task is the implementation. Add `schema_fingerprint`, `partition_values` to the review payload. |
| F-26…F-29 profiling (`profile_version`) | Split into essential (inside build) and extended/optional (N-16…N-19). Response adds `profile_completeness`. |
| F-34 cleaning proposal | Resolution in F issue 3: documented behaviour must be one of sync/async `[O]`; this package assumes **async Job with 202** if proposal generation can exceed a request budget, otherwise sync 201. Not decided here. |
| F-57 Model Setup | Folded into N-27…N-33 (phase R8). |

## B2. New rows

Chain per row: user action → route → page/component → endpoint → request/response → backend service → repository/entity → job/event → tests.

### Multi-file intake and grouping

| ID | User action | Page / component | Endpoint | Request | Response | Service | Entity | Job / event | Tests |
|---|---|---|---|---|---|---|---|---|---|
| N-01 | Select several files to upload | Intake page / UploadQueue | existing upload-session endpoints per file `[C]` | per file | per file | upload service | sources, upload_chunks | `upload.progress` | T-I1 independence (no merge) |
| N-02 | View grouping proposals | Group Review / ProposalList | `GET /projects/{p}/grouping-proposals` | query: source ids (optional) | proposals: `rule_kind`, `members[{source_ref, ordinal, schema_fingerprint, partition_values}]`, `sequence_findings`, `duplicate_findings`, `schema_classes`, `confidence` (`exact|partial`), `requires_confirmation` | grouping | sources (read) | — | grouping rule unit tests |
| N-03 | Create/edit a draft group | Group Review / GroupEditor | `POST /projects/{p}/source-sets`, `PATCH /source-sets/{id}` | name, member source ids, ordering, rule | draft id, evidence | grouping | source_sets, members draft | — | T-I2 |
| N-04 | Inspect manifest evidence | Group Review / ManifestTable | `GET /source-sets/{id}` | — | members, digests (short), gaps, duplicates, constraint checks | manifest | source_set_* | — | |
| N-05 | Set constraints and completeness (e.g., expected partition) | Group Review / ConstraintsForm | `PUT /source-sets/{id}/constraints` | `constraints`, `completeness` (typed) | validation result | grouping | draft | — | T-C3 |
| N-06 | Confirm group | Group Review / ConfirmDialog | `POST /source-sets/{id}/confirm` (Idempotency-Key) | `explicit_confirmation: true` (literal), `waivers[]` | revision id, `manifest_digest` | manifest | revisions, members | — | `GROUP_*` error tests; confirmation required test |
| N-07 | List revisions | Dataset / History | `GET /source-sets/{id}/revisions` | — | revisions | manifest | revisions | — | |

### Build, per-file status, cancellation, recovery

| ID | User action | Page / component | Endpoint | Request | Response | Service | Entity | Job / event | Tests |
|---|---|---|---|---|---|---|---|---|---|
| N-08 | Start build | Dataset / BuildPanel | `POST /datasets/{d}/build-runs` (Idempotency-Key) | `source_set_revision_id`, `schema_policy`, options | 202 `{build_run_id, job_id, state}`; `409` with existing run id when active; `503 OVERLOADED` when queue cap | coordinator | build_runs, jobs | `build.state_changed` | T-B1, flood test |
| N-09 | Watch overall progress | BuildPanel / ProgressView | `GET /build-runs/{id}` + SSE `/build-runs/{id}/events` | — | `state`, `blocked_reason?`, `counts{pending,running,completed,failed,blocked}`, `stage`, `elapsed_s`, determinate `{done,total}` only when counters exist | coordinator | build_runs, build_tasks (counts) | `build.progress` (coalesced `[V pattern]`) | T-P1 truthful progress |
| N-10 | See per-file status | BuildPanel / FileTaskTable | `GET /build-runs/{id}/tasks?cursor=` | cursor, state filter | page of `{member_ordinal, display_ref, kind, state, attempt_no, error_class?, blocked_reason?}` | coordinator | build_tasks | — | pagination for ≥ 1,000 members |
| N-11 | Approve schema reconciliation | BuildPanel / ReconcileDialog | `GET /build-runs/{id}/reconciliation`, `POST …/reconciliation/decision` | `policy` choice, column mappings, `explicit_confirmation: true` | updated state | coordinator | build_runs.policy_json | `build.state_changed` | T-C6…T-C9 |
| N-12 | Cancel | BuildPanel / CancelButton | `POST /build-runs/{id}/cancel` | — | state `cancelling` → `cancelled` | coordinator | jobs, build_runs | cancel flow `[C]` | cancel during every task kind |
| N-13 | Retry failed / resume | BuildPanel / ResumeButton | `POST /build-runs/{id}/resume` (Idempotency-Key) | `retry: failed|blocked` | 202 new slice job | coordinator | jobs, build_tasks | | resume test: no repeated completed tasks |
| N-14 | Exclude failed members (new revision) | BuildPanel / ExcludeDialog | `POST /source-sets/{id}/revisions/derive` | `exclude_members[]`, `explicit_confirmation: true`, reason | new revision (marked as subset) | manifest | revisions | | T-C10 no silent subset |
| N-15 | Discard partial build | BuildPanel / DiscardButton | `POST /build-runs/{id}/discard` | `explicit_confirmation: true` | state | coordinator, cleanup | build_runs, artifacts | | deletion matrix tests |

### Profiling

| ID | User action | Page / component | Endpoint | Request | Response | Service | Entity | Job / event | Tests |
|---|---|---|---|---|---|---|---|---|---|
| N-16 | View essential profile and completeness | Version / ProfileSummary | `GET /datasets/{d}/versions/{v}/profile` | — | essential metrics with `method`, `profile_completeness`, `cardinality: unknown` until extended | profiling | profile tables | — | T-C11, T-C12 |
| N-17 | Start extended profiling | Version / ProfileTierButton | `POST …/profile-tiers/extended` (Idempotency-Key) | `columns?`, `batch_size?` (bounded) | 202 `{job_id}` | profiling | profile_tier_runs, jobs | `profile.progress` | |
| N-18 | Watch extended progress | Version / TierProgress | `GET …/profile-tiers` + SSE | — | `{tier, state, columns_done, columns_total}` real counters | profiling | profile_tier_runs | | |
| N-19 | Request optional metric (e.g., exact distinct on selected columns) | Version / OptionalMetrics | `POST …/profile-tiers/optional` | metric kind, columns | 202 | profiling | | | L3 handling tests |

### Resource telemetry and scheduling

| ID | User action | Page / component | Endpoint | Request | Response | Service | Entity | Job / event | Tests |
|---|---|---|---|---|---|---|---|---|---|
| N-20 | See machine/resource state | Settings / ResourcePanel | `GET /system/resources` | — | `level`, `signals[{name, status: ok|unsupported|stale, value_bucket}]`, `budgets`, `active_permits`, `queue_depth`, `recent_decisions[{ts, reason_code}]` | resources | resource_events | SSE `resources.level_changed` | signal-missing tests |
| N-21 | Edit ceilings / pause heavy work | Settings / ResourceCeilings | `PUT /system/resources/ceilings`, `POST /system/resources/pause` | max threads, memory, temp, concurrent tasks (all bounded by validators) | effective values | resources | settings | `resources.ceilings_changed` | cannot exceed hardware; recorded |
| N-22 | Understand why work waits | BuildPanel / BlockedBanner | included in N-09 | — | `blocked_reason`, `explanation_code`, `retry_after_s?` | coordinator | | | |
| N-23 | Admission response when overloaded | any heavy-create call | `429/503` + `Retry-After` | — | `{code: RATE_LIMITED|OVERLOADED, reason_code}` | admission middleware | | | flood test |

### Provider setup and credentials (phase R8; subject to owner confirmation of ADR-CL-13)

| ID | User action | Page / component | Endpoint | Request | Response | Service | Entity | Tests |
|---|---|---|---|---|---|---|---|---|
| N-27 | List providers/config | Settings / Models | `GET /providers` | — | `{id, kind, base_url_host, model, active, has_credential, capabilities, last_test}`; **never the key** | gateway | provider_configs | secret-absence tests |
| N-28 | Create/update provider | Models / ProviderForm | `POST/PATCH /providers` | `kind`, `base_url`, `model`, `api_key?` (write-only), `api_key_env?` | config without key | credentials | provider_configs, credential_refs | secret never in logs/DB |
| N-29 | Test connection | Models / TestButton | `POST /providers/{id}/test` | — | `ok`, `capabilities`, typed error | gateway | | fixed L0 test text; error shapes |
| N-30 | Activate | Models / ActivateSwitch | `POST /providers/{id}/activate` | — | active | gateway | | only after successful test on current config version |
| N-31 | Set privacy mode | Project / PrivacyMode | `PUT /projects/{p}/privacy-mode` | `local_only|api_enabled` | mode | privacy | project settings | local_only refuses non-loopback |
| N-32 | Grant/revoke consent | Project / ConsentDialog | `POST/DELETE /projects/{p}/provider-consents` | provider id, data classes, `explicit_confirmation: true` | consent | privacy | provider_consents | consent invalidated on endpoint change |
| N-33 | Preview outbound ContextPackage | Planner / OutboundPreview | `POST /llm/context-preview` | task kind | redacted package + digest + size | context builder | | canary test |

## B3. Frontend state rules (modifies §F frontend rules)
- No secret is ever placed in localStorage, sessionStorage, IndexedDB, URLs or global store beyond the submit handler lifetime.
- Progress components accept only `{done,total}` from the API; if absent they render indeterminate with elapsed time. No client-side ETA is computed in this phase.
- After a 429/503 the client retries with exponential backoff and jitter, reusing the Idempotency-Key for creates.
- Any "multi-select" action creates independent Sources; grouping is a separate confirmed step.

## B4. Test hooks required by the matrix
Every N-row has: a contract test (schema), an authorization/loopback test where applicable, an error-code test, and the correctness test named. Rows N-08, N-12, N-13 also require crash-injection tests from E §10.
