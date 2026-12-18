# M0 — Baseline and Contract Closure

**Status:** M0 code-side work complete; owner-side baseline captures and backend confirmations pending (§6). **No application code was modified.** M1 has **not** been started.
**Date:** 2026-12-15 · **Applies to:** `docs/ui-ux/implementation.md` v1.1 · **Evidence:** supplied frontend source, `backend/openapi/openapi.json`, screenshots `S01–S60` (backend implementation not supplied).
Labels: **CODE-VERIFIED**, **OBSERVED**, **INFERRED**, **PROPOSED**, **UNKNOWN** (as in the blueprint).

---

## 1. Owner decision register (adopted)

| ID | Decision | Effect on the blueprint | Milestone |
|---|---|---|---|
| D-01 | Add a third **Data** Activity (Sources, Datasets, Dataset Versions) | §6.4/§10.1 stand; stays in M6 after shell/navigation | M6 |
| D-02 | **axe** approved as a development-only dependency; **Playwright deferred** | R-06 approved; R-07 deferred; visual QA = existing tests + manual viewport/interaction matrix (§25.2 option (a)) | M8 (axe) |
| D-03 | **B-1:** require newest-first Jobs ordering as an explicit API contract; frontend defensively sorts by `created_at` meanwhile | §21 B-1 resolved (see BC-1) | M3 |
| D-04 | **B-2:** a stored Source waiting for the user to create a Dataset Version must **not** be "Needs Attention"; use a waiting/action-required status; reserve Needs Attention for an actual error or intervention | §21 B-2 resolved (see BC-2) | M3 |
| D-05 | **B-3:** never render arbitrary `Problem.detail` or exception text; frontend allow-list keyed by error code; `request_id` shown as a copyable **Reference**; backend sanitisation stays required (defence in depth) | §22.1 adopted as mandatory (see BC-3) | M3 |
| D-06 | **B-4:** no cancellation once finalization has begun (first release); the user may leave the screen while it continues | §14.9 Finalizing row: **no cancel** | M3 |
| D-07 | **B-5:** transfer and finalization are separate phases; never invent a percentage | §14.8 refined (see BC-5) | M3/M4 |
| D-08 | **B-6:** latest-job endpoint deferred; explicit ordering + client fallback | §21 B-6 closed/deferred | — |
| D-09 | Integrity status needs explicit backend semantics; a verified Source must not remain "Not checked" | new BC-6 | M3 (copy) + backend |
| D-10 | Keep the existing font stack; **no webfont** downloaded or added | §17.1 Font row: unchanged; Q-02 closed | — |
| D-11 | **No SSE connection cap** before measuring the supported deployment protocol | §20 SSE policy replaced by measure-first (see §5.3) | M7 |
| D-12 | Browser acceptance: **current stable Edge and Chrome on Windows** | container queries, `inert`, `dvh` allowed without fallbacks; Q-05 closed | all |
| D-13 | Single-file upload for the first release | Q-08 closed; dialog copy becomes singular ("Add Source") | M4 |
| D-14 | Source-purge UI deferred | FND-28 stays out of scope; Q-09 closed | — |
| D-15 | Active Project may be archived **only if the backend allows it**; after archive return to the Projects list | already implemented in UI (`SessionManagementModal.tsx`: `navigate("/")`); error path must use the allow-list | M3 |
| D-16 | Workflow is **disabled with a clear explanation** when no Project is selected | **reverses** the "hide" proposal in §10.1 (see §3.3) | M2 |
| D-17 | Inspect `ImportPathDialog` for local-path leakage before M3 | done in M0 (§4) | M0 |
| D-18 | Plan stays a clearly labelled **non-executing prototype**; no agentic expansion | FND-22 scope reduced: label, disabled-reason text and tool-name presentation only | M5 |
| D-19 | Next work = M0 closure then M1; milestones implemented incrementally with their acceptance criteria; never M1–M8 as one change; no code in the decision reply | roadmap order unchanged | — |

---

## 2. Closure of open questions (code-side)

| Q | Question | Answer | Evidence |
|---|---|---|---|
| Q-02 | Which font renders? | Closed by D-10: stack `Inter, "Segoe UI", system-ui, sans-serif` is kept; no webfont is loaded anywhere (`index.html` has none). Actual rendered face remains whatever the OS provides — irrelevant to the spec | CODE-VERIFIED `index.css:1-45` |
| Q-05 | Supported browsers | Closed by D-12 (Edge/Chrome stable, Windows) | owner |
| Q-08 | Multi-file upload? | Closed by D-13 (single file) | owner |
| Q-09 | Source-purge UI? | Closed by D-14 (deferred) | owner |
| Q-10 | May the active Project be archived? | **Partly closed.** UI offers it and, on success, navigates to `/` (CODE-VERIFIED `SessionManagementModal.tsx`: `if (pid === activeProject?.id) { …; void navigate("/") }`). The OpenAPI `ProjectPatch.status` is a free string with no documented refusal; **whether the backend refuses is UNKNOWN** → handled by D-15 + error allow-list | `openapi.json` |
| Q-11 | Is the Workflow button `disabled`? | **Yes — the real `disabled` attribute** (`ActivityBar.tsx`: `disabled={activity.requiresProject && !hasActiveProject}`). Consequences: not focusable, no keyboard path to any explanation, native `title` unreliable on disabled buttons. S04 (Workflow panel visible with no Project) arises from the persisted `activityId` (INFERRED) | CODE-VERIFIED |
| Q-12 | Does `ImportPathDialog` leak local paths? | See §4: no direct leak; two conditional channels | CODE-VERIFIED |
| Q-13 | Add Data activity? | Closed by D-01 | owner |
| Q-14 | Keep Plan prototype on every Version page? | Closed by D-18 (kept, labelled, non-executing) | owner |
| Q-03 | Deployment protocol for SSE | **Open** — measure per §5.3. Dev topology is HTTP/1.1: Vite dev server proxies `/api` to `http://127.0.0.1:18441` (`vite.config.ts`) and `vite preview` is HTTP/1.1 unless HTTPS is configured | CODE-VERIFIED config; deployment UNKNOWN |
| Q-01 | Integrity semantics | **Closed on the contract side, open on the backend side**: API has `integrity_status ∈ {unverified, ok, mismatch}` and `verified_at`; UI maps `ok → "Hash matches"`, `unverified → "Not checked"`. Observed: stage "Verify Source integrity — Completed" while the row stays "Not checked" ⇒ backend never moves the field to `ok` (or the stage verifies something else) → **BC-6** | `openapi.json` `SourceOut`, `SourceTable.tsx`, OBSERVED S22–S28 |
| Q-04 | Cancel during finalizing? | Closed by D-06 (UI will not offer it) + BC-4 (backend should reject) | owner |
| Q-06, Q-07 | Resize-handle cursor/drag; width variance in the older set | **Open** — need a short owner capture (§6.2, item C-14) | — |

**Note on build environment (affects M0/M1 execution).** `vite.config.ts` aborts unless `XADB_VITE_CACHE_DIR` and `XADB_FRONTEND_BUILD_DIR` equal the canonical AppData paths from `scripts/appdata-paths.mjs` ("Use an X-AgenticDB launcher or AppData-scoped command environment"). Builds, dev server and Vitest therefore run only through the project launcher or an equivalent environment. This audit did not run any of them. `README.md` also states that at narrow widths "the workspace scrolls horizontally" — the shell relies on `#root { overflow-x: auto }`; the blueprint's reflow work (container-query cards) must keep that as a safety net, not remove it.

---

## 3. Contract closure — requirements and frontend behaviour

Each item: **current contract (CODE-VERIFIED from `openapi.json`)** → **requirement** → **frontend interim behaviour** → **contract test**.

### BC-1 Jobs ordering (D-03)
- **Current:** `GET /api/v1/projects/{pid}/jobs` documents only `pid`; no ordering, no `limit`/`cursor` parameter, though the response (`JobPage`) carries a `limit`. `SourceConversionPanel.tsx` picks `records.find(...)` (first match). `JobOut` has `created_at`, `updated_at`, `id` (ULID).
- **Requirement:** document and enforce **`created_at` descending, tie-break `id` descending**; state the page limit and truncation behaviour (if more jobs than `limit`, say how the newest are guaranteed to be present).
- **Frontend (M3):** do not rely on array order: `latestJob = max by (created_at, id)` among matching jobs; helper `latestJobFor(records, sourceId, datasetId)` with unit tests (shuffled input, equal timestamps, missing dataset).
- **Contract test:** two jobs for one Source created in sequence ⇒ response index 0 is the newer; with `limit` smaller than count the newest is still present.

### BC-2 Waiting vs. attention (D-04)
- **Current:** `WorkflowStageOut.status ∈ {not_started, running, needs_attention, done, stale}` — **no waiting/action-required value**. `WorkflowReasonCount.code ∈ {intake_in_progress, intake_failed, intake_cancelled, integrity_mismatch, awaiting_upload, canonical_not_started, source_not_stored, conversion_in_progress, conversion_failed, conversion_cancelled, conversion_result_missing, publication_metadata_invalid}`. `WorkflowOut.next_action.kind ∈ {attention_required, wait_for_job, add_source, create_dataset, choose_dataset_for_conversion, capability_unavailable, open_dataset_version}` with `stage` and `reason_code`. The current build showed "Not Started" for Canonical data while a stored Source awaited conversion (S27–S31); the older build showed "Needs Attention" (P-024820…024828). **Neither** says "Waiting for you."
- **Requirement (backend):** add a stage status **`waiting_for_user`** (display "Waiting for you"; neutral/info tone) and define the mapping below. Adding an enum value is additive; clients must tolerate unknown values (the current frontend renders "Status unavailable" for unknown values — CODE-VERIFIED `getWorkflowStatusLabel`).
- **Proposed reason classification (owner to confirm; **UNKNOWN** backend rules):**
| Reason code | Stage status | Tone |
|---|---|---|
| `canonical_not_started` | `waiting_for_user` | info |
| `awaiting_upload` | `running` (transfer in progress) or `waiting_for_user` — backend to define | info |
| `intake_in_progress`, `conversion_in_progress` | `running` | info |
| `intake_cancelled`, `conversion_cancelled` | `waiting_for_user` (user-initiated; no fault) | info |
| `intake_failed`, `conversion_failed`, `integrity_mismatch`, `publication_metadata_invalid`, `conversion_result_missing` | `needs_attention` | danger |
| `source_not_stored` | backend to define (receiving ⇒ running; failed ⇒ attention) | — |
- **Frontend interim (M3, no backend dependency):** derive "Waiting for you" for the stage equal to `workflow.next_action.stage` when `next_action.kind ∈ {add_source, create_dataset, choose_dataset_for_conversion}` and the stage's own status is `not_started`; never downgrade `needs_attention` or `running`. When the backend adds `waiting_for_user`, the derivation becomes a no-op. **Not** a heuristic on counts.
- **Contract test:** fixture "one stored Source, no Version" ⇒ Canonical data is `waiting_for_user` (or derived equivalent) and **not** `needs_attention`; fixture "latest conversion failed" ⇒ `needs_attention`.

### BC-3 Error privacy (D-05)
- **Current:** every `ApiProblemError` message is `problem.detail || problem.title` (`api/errors.ts:11`); `getApiErrorMessage` overrides only `HOST_NOT_ALLOWED`, `ORIGIN_NOT_ALLOWED`, `CSRF_HEADER_MISSING`, `INTERNAL_ERROR`. `isProblemDetails` **requires** `request_id` (string), so every accepted Problem has a Reference. **35 render sites in 20 files** all call `getApiErrorMessage` (CODE-VERIFIED grep): `QueryBoundary`, `WorkflowView`, `SessionManagementModal`, `ArchivedBanner`, `DatasetPage`, `DatasetVersionDeletion` (×4), `DatasetCatalogPage`, `DatasetVersionPage` (×2), `ArchivedSessionRow`, `ArchivedSessionsPanel`, `CreateSessionForm`, `SourceConversionPanel` (×4), `SourcesPage` (×3), `SourceUploader`, `ImportPathDialog`, `LargeSourceUploader` (×4), `SystemStatusPage`.
- **Requirement (backend):** (a) publish the closed list of `Problem.code` values (OpenAPI `enum` or a catalogue document); (b) keep `detail` sanitised (no paths, SQL, stack frames, exception class names) as defence in depth; (c) keep `request_id` on every Problem; (d) never put paths in `context`.
- **Frontend (M3) — one choke point:** change `getApiErrorMessage` so it **never returns `problem.detail`/`error.message`** for Problem or HTTP errors:
  1. `code` found in the allow-list → fixed client copy (seed codes known today: `PROJECT_NOT_FOUND`, `PROJECT_NAME_TAKEN`, `DATASET_NAME_EXISTS`, `CURSOR_INVALID`, `HOST_NOT_ALLOWED`, `ORIGIN_NOT_ALLOWED`, `CSRF_HEADER_MISSING`, `INTERNAL_ERROR`; job failure codes already have an allow-list in `jobPresentation.ts`);
  2. unknown code → generic copy by HTTP status class (4xx "The request could not be completed.", 5xx "The backend could not complete the request.", network "The backend could not be reached.");
  3. add `getApiErrorReference(error): string | undefined` returning `request_id`; `ErrorPanel` and inline error sites render **Reference: {id}** with a copy button.
  Because all 35 sites already go through the function, this is one behavioural change plus a presentational addition; per-site edits are limited to showing the Reference.
- **Frontend tests:** inject `detail: "C:\\Users\\x\\a.csv SELECT 1 Traceback (most recent call last)"` ⇒ absent from DOM text, `title`, `aria-label`, clipboard output, `console` output; unknown code ⇒ generic copy + Reference; every allow-list entry has a unit test.
- **Out of scope:** changing what the backend logs.

### BC-3b Import-root labels (new; from §4)
`ImportRootOut` exposes only `{id, label}` (no path field — good). Requirement: **labels must be operator-defined display names, never filesystem paths** (validate at configuration load); and for `imported_via: local_path`, confirm that `SourceOut.original_name` is the **file name only**, not the relative folder path. **UNKNOWN** today.

### BC-4 Cancellation boundary (D-06)
- **Current:** `UploadSessionOut.state ∈ {active, finalizing, completed, cancelled, failed, expired}`. `LargeSourceUploader.tsx` shows "Cancel saved session" whenever a saved session exists, including `finalizing`.
- **Requirement:** `POST …/upload-sessions/{uid}/cancel` while `state = finalizing` returns **409** with a stable code (e.g. `UPLOAD_SESSION_FINALIZING`) — enforcement independent of the UI.
- **Frontend (M3):** do not render Cancel/Resume when `session.state === "finalizing"`; show "Verifying and storing your file. You can leave this page." and keep Close enabled; leaving must not cancel anything.
- **Test:** `finalizing` ⇒ no button named "Resume upload" or "Cancel saved session"; `active` ⇒ Cancel visible; `completed` ⇒ neither.

### BC-5 Progress phases (D-07)
- **Current (already sufficient):**
  - **Transfer:** `UploadSessionOut.received_bytes`, `expected_size_bytes`, `chunk_count`, `received_chunks[]` — a real, measurable percentage = `received_bytes / expected_size_bytes`.
  - **Finalization:** `JobOut.progress {stage, completed, total, unit ∈ {items, bytes, rows}}` (observed "validating · 16,777,216 of 1,257,878,049 bytes", P-024807).
  - **Conversion:** same `JobProgress`.
  - **Direct upload:** XHR `lengthComputable` (`uploadXhr.ts`) — real or `null` (indeterminate).
- **Rule (frontend, M3/M4):** show a percentage **only** when the denominator is a positive integer and `completed ≤ total`; otherwise render an **indeterminate** bar with text and elapsed time. Phase indicator: *Uploading → Verifying and storing → Stored*; never a single blended bar.
- **Backend request:** none new; confirm that the finalization job's `progress.total` is set whenever `unit = bytes` and that `UploadSessionOut.job_id` is non-null once finalization begins (it is nullable).
- **Test:** `total = 0` ⇒ indeterminate; `completed > total` ⇒ indeterminate (never > 100 %); valid ⇒ exact floor percentage.

### BC-6 Integrity semantics (D-09)
- **Current:** `SourceOut.integrity_status ∈ {unverified, ok, mismatch}`, `verified_at: string|null`, `sha256: string|null`; UI label map `ok → "Hash matches"`, `unverified → "Not checked"`. OBSERVED: every Source stays `unverified` even after the conversion stage "Verify Source integrity — Completed" (S22–S28; P-024509).
- **Requirement (backend):** define and document the state machine, e.g. *intake completes and the computed SHA-256 equals the recorded/expected hash ⇒ `ok` + `verified_at`*; *conversion's integrity stage re-verifies ⇒ update `verified_at`*; *difference ⇒ `mismatch`*; `unverified` only when no comparison has ever succeeded. Optionally add `integrity_method` (`upload_hash`, `reverify`). A Source with `verified_at != null` must never be `unverified`.
- **Frontend (M3, copy-only until backend lands):** `unverified → "Not verified yet"` with help "No integrity check has been recorded for this file."; `ok → "Verified"` + `verified_at` (local time) in the Source drawer; `mismatch → "Mismatch — needs attention"` (danger). Remove the label "Not checked" (ambiguous when the Source detail says a stage verified it).
- **Test:** fixtures for the three states; `verified_at` present with `unverified` ⇒ log a dev warning (contract violation) and display "Verified at {time}" is **not** inferred.

### BC-7 Deferred / closed
B-6 latest-job endpoint — deferred (D-08). Source purge endpoints exist in the API without UI — deferred (D-14).

---

## 4. `ImportPathDialog` inspection (D-17)

File: `features/sources/ImportPathDialog.tsx` (full read). Verdict: **no direct local-path leakage; two conditional channels.**

| # | Observation | Verdict |
|---|---|---|
| IP-1 | Request body is `{root_id, relative_path}` with an idempotency key; the client never builds or sends an absolute path | OK |
| IP-2 | Dialog text states "Server file paths are not shown." | OK |
| IP-3 | Success clears the input; the typed relative path is not echoed in any message | OK |
| IP-4 | Error text uses `getApiErrorMessage(importPath.error)` ⇒ renders server `detail`; a "file not found/outside root" message could embed a resolved or relative path | **Conditional leak** → closed by BC-3 allow-list (M3 gate) |
| IP-5 | `<option>` text is `{root.label} ({root.id})`; the contract exposes only `id` and `label`, but the label's content is operator-defined | **Conditional** → BC-3b; UI should show **label only** (the internal root id adds noise and no value) |
| IP-6 | No client-side validation of `relative_path` (absolute `C:\…`, UNC, leading `/`, `..` segments are sent as typed) | UX/defence-in-depth: add a client check that rejects these with fixed copy ("Enter a path relative to the selected folder, without drive letters or '..'") — **not** a security control; the backend must enforce |
| IP-7 | `original_name` of an imported Source appears in the Sources table; whether it is a base name or a relative path is unknown | **UNKNOWN** → BC-3b |
| IP-8 | Button disabled when no roots are configured | OK |
**M3 gate:** BC-3 implemented and the privacy test (§3 BC-3) green, plus IP-5/IP-6 changes, before M3 closes.

---

## 5. Frontend spec changes implied by the decisions

### 5.1 Workflow Activity "disabled with explanation" (D-16) — replaces §10.1 "hidden"
- Keep **Workflow visible** when no Project is open; use **`aria-disabled="true"`** (not the `disabled` attribute) so the control stays keyboard-focusable and its explanation reachable.
- Explanation, three ways: visible tooltip on hover **and** focus ("Select a Project to view its workflow"); `aria-describedby` pointing at a visually-hidden sentence; the Workflow panel is **not** opened (click/Enter does nothing except showing the tooltip). The same rule applies to **Data** when it ships (M6).
- Visual: reduced emphasis (not 45 % opacity on the label — keep readable muted text) so the explanation is discoverable.
- Persisted `activityId` pointing at an unavailable activity ⇒ render the Projects panel (fixes the S04 state).
- Test: `aria-disabled` present, focusable, click does not change `activityId`, tooltip text present, `getByRole("button", {name: "Workflow"})` has accessible description.

### 5.2 Browser baseline (D-12)
Container queries, `inert`, `dvh`, `:has()` and `@container` are used **without fallback blocks**; the `@supports` fallback in §15.3 is dropped. Visual QA uses current stable Edge and Chrome on Windows only; other browsers are untested and unsupported in the first release.

### 5.3 SSE (D-11) — measure first
Today: one `EventSource` per *active* job (`DatasetVersionProgress.tsx`) plus 2.5 s polling of the jobs list. **No cap is introduced.** M7 begins with measurement:
1. In the supported deployment (not the Vite dev server), open DevTools › Network, add the **Protocol** column, start one conversion and read the protocol of `…/jobs/{jid}/events`: `h2`/`h3` ⇒ the 6-connection HTTP/1.1 limit does not apply; `http/1.1` ⇒ it does.
2. Run 1, 3, 6 and 7 simultaneous conversions of small synthetic files; record open `EventSource` count, pending/stalled requests, time-to-first-event, and whether unrelated requests (Projects list) queue.
3. Only if stalls are measured under `http/1.1`, design a mitigation (e.g. SSE only for rows in the viewport + polling fallback); otherwise do nothing.

### 5.4 Single-file upload (D-13), Plan prototype (D-18)
Upload dialog title and helper become singular ("Add Source", "Choose one file…"). Version-page Plan section: title "Plan an analysis (prototype)", fixed banner "Prototype — no model is called and no data is read or changed", reason text next to a disabled "Prepare plan", tool names through an allow-list; **no** readiness gating logic, saved profiles, tool registry or approval UI in this phase.

---

## 6. Baseline and verification protocol (owner-executed)

I have no browser in this environment and the build requires the project launcher, so these items need your machine. **None block the backend-independent parts of M1**, but the "before" captures must exist before M1 changes the same screens.

### 6.1 Environment
Edge and Chrome, current stable, Windows, **100 % zoom**, one window, **no other tabs visible** (crop or use a clean window: the S-series captures showed unrelated tabs), `127.0.0.1:5262` via the X-AgenticDB launcher. Record browser versions. Synthetic data only; never the protected telemetry CSV.

### 6.2 Minimum baseline captures for M1 ("before")
| # | Capture | Why |
|---|---|---|
| C-01 | Home, no Project, sidebar open and closed | vertical centring, Activity Bar label (FND-01/04) |
| C-02 | Hover **each** button variant: primary, secondary, danger, icon "×", "+ New Project", "Open Sources", "Refresh" (one capture each, pointer visible) | FND-08 baseline |
| C-03 | Focus ring on: input, **textarea**, **select**, button, link, Activity item, sidebar row (Tab key; one capture each) | FND-09 |
| C-04 | Overview, Sources, Datasets, Dataset, Version at **1280×800** and **1912×948** with the same Project | page top/left edge consistency (FND-04) |
| C-05 | Create Dataset form with Description filled | textarea font |
| C-06 | Sources with running job, completed job | row height reference |
| C-07 | Sidebar open at width 240, 280 (default), 450 at 1024, 1100, 1280 px | FND-05 baseline |
| C-08 | **943×988 and 930×985**, sidebar open, Sources with ≥ 2 rows | reproduce `P-025151`/`P-025200` on the *current* build |
| C-09 | 768×1024 and 390×844 with sidebar closed/open | current overlay behaviour |
| C-10 | Version page with a 95-column synthetic dataset (top, schema, profile, planner) | wide-schema baseline |
| C-11 | A **failed** conversion and a **cancelled** conversion (synthetic bad file / cancel) | failure copy baseline (not captured so far) |
| C-12 | A resumable upload (> 48 MB synthetic) in transfer and in finalization | FND-17 on the current build |
| C-13 | Import-from-folder dialog with a non-existent relative path (shows the *current* error text) | BC-3 / IP-4 evidence — **use a synthetic folder** |
| C-14 | Sidebar resize drag (short screen recording or two frames showing `col-resize` cursor) | Q-06 |
Naming: `<page>__<state>__<WxH>__<browser>__before.png`.

### 6.3 Performance baselines (run on `vite preview` of a production build)
Per blueprint §25.5: initial route load (cold) on Home/Sources/Version; React Profiler while typing 30 characters in the planner textarea on a 14-/95-/500-column synthetic Version; Profiler on Sources for 60 s with one running job; Network requests per minute with 0/1/7 running jobs; `vite build` chunk report (gzip); heap snapshot after 10 min of events. Record machine, browser, build hash.

### 6.4 Backend confirmations needed (owner → backend)
BC-1 ordering guarantee · BC-2 `waiting_for_user` status (or confirm derivation rule) and reason classification · BC-3 error-code catalogue + `detail` sanitisation · BC-3b import-root labels and `original_name` basename · BC-4 `409` on cancel while finalizing · BC-5 finalization `progress.total` guarantee and `job_id` population · BC-6 integrity state machine · archive-active-Project rule (D-15).

---

## 7. M0 exit status and gate to M1

| Item | Status |
|---|---|
| Decisions recorded and mapped (§1) | ✔ done |
| Remaining UNKNOWNs closed or converted into backend/contract items (§2–§3) | ✔ done (items needing backend answers listed in §6.4) |
| `ImportPathDialog` inspected (§4) | ✔ done |
| Blueprint updated to v1.1 (§0 and Appendix F of `implementation.md`) | ✔ done |
| Baseline captures C-01…C-14 | ⏳ owner |
| Performance baselines | ⏳ owner (needed before M7, not M1) |
| Backend confirmations §6.4 | ⏳ owner/backend (needed before **M3**, not M1/M2) |
| Skimmed files read in full (`DatasetVersionDeletion`, `DatasetVersionWorkflowPanel`, `ProjectDatasetsTable`, `SourceUploader`) | ⏳ partially: error render sites in `DatasetVersionDeletion` inventoried; remaining internals to be read at the start of the milestone that edits them (M4/M5) |

**M1 may start when:** C-01…C-06 exist (M1 changes CSS affecting those screens) — C-07…C-14 are required before M2/M3/M4. M1 is CSS-first and does not depend on any backend answer.
**How M1 will be delivered (proposal):** as a reviewable patch against the supplied snapshot (CSS + minimal TSX), with the stylesheet-lint tests and the acceptance checks in `implementation.md` §25.1 for FND-04/08/09; I will run lint/type-check/tests only if the launcher environment can be reproduced here (**UNKNOWN**), otherwise I will state which checks you must run.

---

## 8. Additional synchronization contract requirements (BC-8 and BC-9)

These requirements extend the frontend/backend contract matrix after a code trace of the Phase 2 worktree. They are specification items only; no application code or API contract was changed.

### BC-8 Active Operations freshness and stable rendering

- **Current contract (CODE-VERIFIED):** `GET /api/v1/projects/{pid}/jobs` returns a Project-scoped `JobPage`. The frontend query key is `queryKeys.projectJobs(pid)`. `useProjectJobs` polls every 2.5 seconds while the returned page contains an active Job and pauses interval polling in the background. `GET /api/v1/projects/{pid}/jobs/{jid}/events` provides replayable per-Job SSE. Sources progress components use SSE; `ActiveOperations` does not.
- **Root cause (CODE-VERIFIED):** `ActiveOperations.tsx` inserts `Updating operations…` on every background fetch (`query.isFetching && query.data`). The list data is already retained; the extra conditional paragraph causes the visual flicker and height change. Background failure retains data but adds a retry/status row.
- **Requirement:** retain cached rows, use an initial skeleton only before first success, never render routine refresh text, and show one compact non-blocking indicator only after refresh failure. Update only changed Job fields and preserve row identity.
- **Transport:** prefer existing per-Job SSE where measured connection use is acceptable. If polling is retained as fallback, specify one visible-page interval (proposed 5 seconds) while an active Job exists; stop when terminal and pause while hidden. Do not run SSE and polling for the same state without a measured fallback need. No new backend route is required for the current per-Job contract; a project-level stream is deferred until evidence justifies it.
- **Tests:** ActiveOperations background refetch with cached data has stable DOM/height and no updating message; error retains rows; success clears the compact indicator; hidden-page polling pauses; terminal state stops polling; SSE snapshot/reconnect/monotonic event-ID handling and query keys remain Project/Job scoped. No unsupported percentage/ETA is shown.

### BC-9 Workflow read-model freshness and snapshot consistency

- **Current contract (CODE-VERIFIED):** `GET /api/v1/projects/{pid}/workflow` is read-only. `ProjectService.workflow()` builds a `WorkflowOut` projection from persisted Project/Source/Dataset/Version/Job evidence; there is no separate Workflow-state migration/table. `WorkflowOut` has no `computed_at` or revision. The frontend uses `queryKeys.projectWorkflow(pid)`, `staleTime: 30_000`, and global focus/reconnect refetch. There is no interval for Workflow. Jobs are polled independently, and that poll does not itself invalidate Workflow. Existing mutation/event helpers invalidate selected Project queries.
- **Root cause of the normal stale notice (CODE-VERIFIED):** `QueryBoundary` renders the stale message and manual Refresh whenever cached data exists and `query.isStale` is true. This flag is client-cache age, not a backend conflict. Expiry of `staleTime` does not itself fetch; an open Project can therefore keep an older Workflow until a focus/reconnect, mount, explicit invalidation, or manual refetch. The UI message is not evidence that the backend stores a stale Workflow row.
- **Additional consistency risk (CODE-VERIFIED, not tied to a specific occurrence):** `WorkflowAggregator.build()` calls `CanonicalDataWorkflowProvider.stage_status()` and `project_view()` separately; each opens a read-only unit of work. A concurrent commit between them can yield a mixed response. There is no response revision to detect it.
- **Requirement:** auto-fetch on Project open and visible-tab return; invalidate once on meaningful source/job terminal transitions; retain the last success during refresh; suppress ordinary stale/updating banners; show a compact indication only after a failed refresh. Keep caches scoped by Project ID. Do not overwrite a dirty form; the current Workflow itself is read-only. Construct one backend Workflow response from one consistent read snapshot. Do not add a persisted Workflow table solely to address cache staleness.
- **API implications:** no new endpoint is required. Existing Job SSE is per Job, not a Workflow stream. If a response revision is later required, add it to `WorkflowOut`, OpenAPI, generated TypeScript and contract tests together. If the UI later allows Workflow edits, add base-revision/conflict semantics before overwriting a dirty draft.
- **Tests:** cached Workflow remains visible through background refetch; cache-age alone emits no banner; focus return refreshes once; Project switch cannot leak another Project's response; Job terminal transition refreshes Workflow once without progress-poll invalidation loops; failed refresh keeps last good content and success clears the status; concurrent backend changes cannot mix Workflow response snapshots.
