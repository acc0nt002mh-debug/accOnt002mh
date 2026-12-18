# X-AgenticDB — UI/UX Reverse Engineering & Frontend Implementation Blueprint

**Path:** `docs/ui-ux/implementation.md` · **Status:** accepted specification baseline **v1.1** (owner decisions applied — §0, Appendix F) — *no application code has been modified* · **Date:** 2026-12-15
**Scope:** the existing Data Engineering experience (Projects → Sources → Datasets → Dataset Versions → Workflow). Agent/Planner and Data Science UI are out of scope except where the current prototype already exists.
**Not overwritten:** an earlier audit (`implementation.md`, 2026-12-12, built from a different screenshot set and *no source code*) still exists separately. This document supersedes it where they conflict; §5.9 lists the corrections.

## Evidence labels (used on every finding)
| Label | Meaning |
|---|---|
| **OBSERVED** | Directly visible in a screenshot (cited as `S##`, or `P-HHMMSS` for the earlier 12-Dec capture set) |
| **CODE-VERIFIED** | Confirmed by reading the supplied frontend source (cited as `file:line` or `file`) |
| **INFERRED** | Reasonable conclusion from observed + code evidence, not directly demonstrated |
| **PROPOSED** | A recommendation; not current behaviour |
| **UNKNOWN** | Cannot be established from supplied evidence; the minimum evidence needed is stated |

---

## 0. Revision 1.1 — Accepted owner decisions (2026-12-15)

The blueprint is accepted as the implementation specification baseline subject to the decisions below. Where earlier text conflicts, **this section and Appendix F win.** Full register, contract details and the M0 closure are in `docs/ui-ux/m0-baseline-and-contract-closure.md`.

| ID | Decision (summary) | Milestone |
|---|---|---|
| D-01 | Add a third **Data** Activity (Sources, Datasets, Versions) | M6 |
| D-02 | **axe** dev-only approved; **Playwright deferred** | M8 |
| D-03 | Jobs newest-first as API contract; client sorts by `created_at` meanwhile | M3 |
| D-04 | Waiting-for-user ≠ Needs Attention; dedicated waiting/action status | M3 |
| D-05 | Never render `Problem.detail`; allow-list by code; copyable `request_id` Reference | M3 |
| D-06 | No cancellation after finalization begins; user may leave | M3 |
| D-07 | Transfer and finalization are separate phases; no invented percentages | M3/M4 |
| D-08 | Latest-job endpoint deferred | — |
| D-09 | Explicit backend integrity semantics; no ambiguous "Not checked" | M3 + backend |
| D-10 | Existing font stack kept; no webfont | — |
| D-11 | No SSE cap before measuring the deployment protocol | M7 |
| D-12 | Browser acceptance: current stable Edge and Chrome on Windows | all |
| D-13 | Single-file upload in the first release | M4 |
| D-14 | Source-purge UI deferred | — |
| D-15 | Active Project archive only if backend allows; return to Projects list afterwards | M3 |
| D-16 | Workflow disabled with a clear explanation when no Project is selected | M2 |
| D-17 | `ImportPathDialog` inspected before M3 | done (M0) |
| D-18 | Plan stays a labelled non-executing prototype; no agentic expansion | M5 |
| D-19 | M0 then M1; incremental milestones; never one large change | process |

---

## 1. Executive Summary

**What was analysed.** 60 new screenshots (`S01–S60`, one 1920×1080 viewport, one build, taskbar clock 02:55–03:03 on 2026-12-15) and the supplied frontend source (`XagenticDB/frontend/src`, 128 files, plus `backend/openapi/openapi.json`, 36 endpoints). 52 screenshots from an older build (12 Dec, `P-` series) are used *only* as supplementary evidence of narrow-viewport behaviour, because `S01–S60` contain no responsive variants. No runtime or browser was used; nothing here was executed.

**Overall condition.** The application is structurally sound and unusually honest: it has an allow-list presentation layer for job and workflow text, idempotent mutations, a native `<dialog>` wrapper with focus management, a resizable keyboard-accessible sidebar, and ~200 test cases. The newer build has already fixed several defects visible in the older set (raw enum labels, missing Datasets/Version history, no archive confirmation). What remains are **systemic CSS/layout defects with verified root causes**, a few **misleading-state conditions**, and **missing responsive logic**.

**Highest-impact findings (details in §5 and §10):**
1. **Hover state makes secondary buttons unreadable and hides the dialog "×"** — `index.css:765-781`: the hover rule sets a dark-blue background but never a text colour (S03, S06, S09, S27, S46, S51, S54–S56). The destructive confirm flips from red to blue on hover (S07).
2. **Responsive layout is viewport-based, not workspace-based.** There are exactly two media queries (`40rem`, `58rem`, `index.css:2124, 2241`). Above 928 px the sidebar *pushes* the workspace with no minimum, so a 450 px sidebar can leave ~440 px for a 7-column table that still uses its wide layout (P-025200). Overlay mode has no scrim, no Escape, no outside-click.
3. **Page content is vertically centred** (`.app-shell__workspace > * { margin-block: auto }`, `index.css:367`) and page widths differ (72 rem vs 82 rem), producing the dead space and left-edge jumps visible in nearly every screenshot.
4. **The upload control offers "Resume upload" during finalization** — `LargeSourceUploader.tsx` button label logic (`saved?.sessionId && !sourceReady`) does not exclude the finalizing phase (confirmed in code; observed in the older set P-024807).
5. **The "may be out of date" banner is driven by `query.isStale` with a 30 s `staleTime`** (`queryClient.ts`, `QueryBoundary.tsx`), so it appears after 30 s of normal idling, stacks on the Overview (S46), and shifts layout when it mounts.
6. **Breadcrumb is wrong on every Dataset route** — `TopBar.tsx` maps any `/datasets*` route to the label "Dataset Version" (S10, S11, S35–S39).
7. **Dataset Version is one long page**; the profile is `JSON.stringify(profile, null, 2)` inside a `<pre>` that is recomputed on every keystroke in the planner textarea (CODE-VERIFIED, `DatasetVersionPage.tsx`).
8. **Server-supplied `detail` text is rendered to users** through `getApiErrorMessage` (`api/errors.ts`) for all codes except four; the `request_id` the backend sends is never shown. Whether `detail` is privacy-safe is **UNKNOWN** (backend not supplied).

**Recommended strategy.** Fix foundations first (tokens, hover/focus/form CSS, page container) — low risk, large visible gain — then the shell (Activity Bar, breadcrumbs, sidebar modes, workspace-width floor), then status truthfulness, then tables and the Version page, then measured performance, then an accessibility pass. Nine milestones (M0 baselines + M1–M8), §23.

**Top-ten improvements, first milestone, and unobservable evidence** are repeated at the end of §27.

---

## 2. Product Understanding and UX Objectives

### 2.1 What the product is (CODE-VERIFIED where marked)
A local-first Data Engineering web app: Project → Sources (original files, preserved byte-for-byte) → Datasets (named collections) → immutable Dataset Versions (validated Parquet) with a version-scoped workflow (Canonical data ✔, Baseline Profile ✔, Extended Profile/Explore/Quality/Cleaning/Plan *not available yet*). The routes are `/`, `/p/:pid`, `/p/:pid/sources`, `/p/:pid/datasets`, `/p/:pid/datasets/:did`, `/p/:pid/datasets/:did/versions/:vid`, `/system` (`app/router.tsx`).
The rule "Data Science must not become executable before Data Engineering readiness" is respected today by omission: no DS UI exists. The only forward-looking surface is a **deterministic, non-LLM "Plan an analysis" prototype** on the Version page (`DatasetVersionPage.tsx`) whose own copy says it is separate from a persisted Plan workflow.

### 2.2 UX objective statement
> A user always knows **where they are** (Project › area › object, by name), **what they can do** (one primary action per region), **what is happening** (one truthful status vocabulary, never a raw enum), **what happened** (original Source preserved? Version created?), and **what to do next** (a Next Action that is never a dead end).

### 2.3 Measurable UX goals (PROPOSED)
| Goal | Measure |
|---|---|
| No unreadable control in any interaction state | contrast ≥ 4.5:1 for text, ≥ 3:1 for UI glyphs, in default/hover/active/focus/disabled-label states |
| No layout where the workspace is unusably narrow | workspace content width ≥ 640 px in any non-overlay layout; tables never wrap character-per-line |
| Stable layout | no cumulative layout shift > 0.05 from banners/status inserts on Overview, Sources, Version pages |
| Truthful state | one job always renders the same label in Sources row, Overview, stage dialog, Workflow |
| Keyboard parity | every pointer interaction in §13 has a documented keyboard equivalent |

---

## 3. Evidence and Screenshot Inventory

### 3.1 Batch facts (OBSERVED unless noted)
- 60 PNGs, all **1920×1080**; full-screen captures that include the browser tab strip, address bar and Windows taskbar. Per-image rows are in `screenshot_inventory_batch1.md`.
- **Zoom/scale:** measured from `S02` pixels — top bar 52 px, Activity Bar 40 px, sidebar ≈ 258 px — which equals the CSS values (`--topbar-h: 52px`, `--activity-bar-w: 40px`, user-resized sidebar within 240–450). **Browser zoom ≈ 100 %** (INFERRED from measurement). The page viewport is therefore ≈ **1912 × 948 CSS px** (window frame ≈ 4 px each side; INFERRED).
- **Capture order** (INFERRED from taskbar clock): higher S-number is earlier; `S60` first, `S01` last.
- One viewport, one build: **no responsive variants, no failed jobs, no resumable upload (>48 MB), no Activity Bar tooltips** in `S01–S60`.
- Privacy: `S60` shows other browser tabs with unrelated personal titles. Not reproduced. Recommend cropping future captures.

### 3.2 Inventory by state (IDs → what they show)
| IDs | Route(s) | Content |
|---|---|---|
| S60, S58, S59, S57, S52, S01, S02 | `/` | Home: create-Project form, native validation bubble (S59), header switcher hover (S57), sidebar closed (S01) / open (S02) |
| S53–S56, S05–S09 | `/` + dialog | Project switcher dialog; hover on "×" (S54), "+ New Project" (S55), "Archive" (S56, S09); inline archive confirm (S06–S08) |
| S03, S04 | `/` | Archived Projects card with Restore (hover S03); Workflow activity with no Project (S04) |
| S51, S50, S49, S48, S47, S46, S45 | `/p/:pid` | Project Overview: Next Action, Active Operations, Datasets, Summary; stacked stale banners (S46–S47); sidebar search + autofill popup (S49); full-row link hover (S48) |
| S43, S44 | `/p/:pid` + dialog | Workflow stage dialogs (Canonical data, Intake) in empty Project |
| S42, S41, S40, S34, S31, S32, S33, S30, S29 | `/p/:pid/sources` | Sources empty/Dataset target; select popup (S34); upload dialog (S31–S33); cursors (S29 link hit area, S30 not-allowed) |
| S27, S28, S26, S25, S24, S23, S22 | `/p/:pid/sources?datasetId=` | Source row lifecycle: no conversion (S27) → source details (S28) → running (S26, S23) → completed (S25, S24, S22) |
| S37, S38, S39, S10 | `/p/:pid/datasets` | Create Dataset form (focus rings S38/S39), Datasets list (S10) |
| S36, S35, S11 | `/p/:pid/datasets/:did` | Dataset detail: empty (S35, S36), Version history with 2 versions (S11) |
| S21, S20, S19, S18, S17, S13 | `/…/versions/:vid` | Version page top (S21), workflow (S20), schema/profile (S19), planner (S17, S18), deletion-in-progress (S13) |
| S16, S15, S14, S12 | Version + dialog | Permanent-delete dialog (S16 unchecked, S15 checked, S14 hover) and "Dataset Version removed" (S12) |

### 3.3 Supplementary evidence (earlier build, `P-` series)
Used for: narrow-viewport behaviour (`P-025122` 943 px, `P-025151` 937 px, `P-025200` 930 px, `P-025221` 919 px, `P-025242` 500 px, `P-025251`/`P-025258` 490/497 px, `P-025336` 932 px), the "Resume upload during finalization" observation (`P-024807`), and the older raw-enum labels (now fixed in code). Treated as **OBSERVED for that build only**.

### 3.4 Code coverage (honest scope)
| Read in full | Skimmed (structure only) | Not read |
|---|---|---|
| `app/**` shell, router, `WorkflowStepper`, `components/*`, `api/{errors,queryKeys,querySync}`, `app/queryClient`, `features/sources/{SourcesPage,SourceTable,SourceConversionPanel,SourceIntakeDialog,jobPresentation,DatasetVersionProgress}`, `LargeSourceUploader` (render half), `features/datasets/{DatasetPage,DatasetCatalogPage(half),DatasetVersionPage}`, `features/home/{HomePage,CreateSessionForm,ArchivedSessionRow}`, `features/projects/{SessionOverviewPage,NextStepCard,ActiveOperations}`, `workflowStatusPresentation`, `index.css` (shell, buttons, fields, responsive, selected blocks) | `DatasetVersionDeletion`, `DatasetVersionWorkflowPanel`, `ProjectDatasetsTable`, `projectOverviewPresentation`, `api/client.ts` (export list only), `SourceUploader`, rest of `index.css` | `uploadXhr.ts`, `ImportPathDialog`, `SystemStatusPage` internals, tests (counted only: ≈200 `it/test` cases), `generated/schema.d.ts` |
Findings in files marked "skimmed" or "not read" are limited to what is stated. Backend source was **not** supplied.

---

## 4. Existing UI Architecture (CODE-VERIFIED)

```mermaid
flowchart TB
  main[main.tsx: StrictMode > ErrorBoundary > AppProviders(QueryClient) > RouterProvider]
  main --> router[router.tsx createBrowserRouter]
  router --> shell[AppShell]
  shell --> slp[ShellLayoutProvider: localStorage xadb.ui.v1 {sidebarWidth, sidebarCollapsed, activityId}]
  slp --> top[TopBar: brand · Breadcrumb · SessionSwitcher]
  slp --> layout[div.app-shell__layout grid: 40px | sidebar | 1fr]
  layout --> ab[ActivityBar: Projects, Workflow]
  layout --> sb[Sidebar aside: SessionsView or WorkflowView + SidebarResizeHandle]
  layout --> ws[main#main-content tabIndex -1 > Outlet]
  ws --> pages[Home · Overview · Sources · Datasets · Dataset · Version · System]
  top --> modal[SessionManagementModal via ModalDialog native dialog]
```

| Region | Component (file) | State owner | Notes |
|---|---|---|---|
| Shell | `app/shell/AppShell.tsx` | router (`pid` via `useParams`) | `useProject(pid)` drives Activity Bar enablement |
| Layout state | `ShellLayoutProvider.tsx` | `useState` + `localStorage` key `xadb.ui.v1`; defaults width 280, min 240, max 450, `activityId: "sessions"` | try/catch around storage; clamps only to constants |
| Activity Bar | `ActivityBar.tsx`, `ActivityButton.tsx`, `activityRegistry.ts` | `useShellLayout` | 2 activities; `aria-pressed` **and** `aria-expanded`; `title` tooltip |
| Sidebar | `Sidebar.tsx` (+ `SessionsView`, `WorkflowView`, `SidebarResizeHandle`) | layout context + TanStack Query | returns `null` when collapsed; no overlay semantics |
| Top bar | `TopBar.tsx`, `SessionSwitcher.tsx` | route | breadcrumb label logic (defect, §5) |
| Dialogs | `components/ModalDialog.tsx`, `DisclosureDialog.tsx` | local | native `<dialog>`, focus trap, Esc, restore-focus |
| Async states | `components/QueryBoundary.tsx`, `ErrorPanel`, `EmptyState` | TanStack Query | stale/refetch banners |
| Server state | `api/queryKeys.ts`, `api/querySync.ts`, `features/*/hooks.ts` | TanStack Query v5 | `staleTime 30 s`, retry ≤ 2, `refetchOnWindowFocus` on |
| Live jobs | `DatasetVersionProgress.tsx` | `EventSource` per active job + 2.5 s polling in `useProjectJobs` | terminal sync via `syncTerminalJob` |
| Styling | `src/index.css` (2323 lines, one file) | CSS custom properties on `:root` | no CSS modules, no component library |
| Tooling | Vite 8, React 19, React Router 8, Vitest 5 + jsdom + Testing Library, oxlint | — | no Playwright/axe |

**State-ownership summary.** URL/router: `pid/did/vid`, `?datasetId=`, `?archived cursor`. TanStack Query: all server data. Component state: forms, dialogs, progress. Persistent UI preference: `xadb.ui.v1` only. Shell open/closed *is* persisted; dialog and uploader state is not.

---

## 5. Current UI/UX Problems (28 findings)

Severity: **P0** misleading state / privacy-sensitive / integrity · **P1** major usability · **P2** polish · **P3** optional. Every finding: evidence, root cause, impact.

### 5.1 Shell, navigation, layout
| ID | Sev | Finding | Evidence | Root cause |
|---|---|---|---|---|
| FND-01 | P2 | Activity Bar is 40 px wide with 10 px labels; "Workflow" wraps as "Workflo/w" on every screen. Disabled item is dimmed to 45 % opacity, so it reads as absent. | OBSERVED S01–S60; CODE-VERIFIED `index.css:40,206-262` (`--activity-bar-w:40px`, `.activity-button__label{font-size:.625rem; overflow-wrap:anywhere}`, `:disabled{opacity:.45}`) | width too small for label; `overflow-wrap:anywhere` breaks mid-word. WCAG exempts inactive controls from contrast, so this is a discoverability issue, not a contrast failure |
| FND-02 | P1 | Breadcrumb shows "Projects / Mm / **Dataset Version**" on the Datasets list, Dataset detail and Version pages; never shows dataset or version names. | OBSERVED S10, S11, S35–S39, S13; CODE-VERIFIED `TopBar.tsx` (`route[2]==="datasets" ? "Dataset Version"`) | single label for three different routes; no name lookup |
| FND-03 | P1 | Sidebar offers only *Projects* and *Workflow*. The Projects list is duplicated in the sidebar and the switcher modal; "Create Project" appears in sidebar, page and modal. On Home with the sidebar closed (persisted), **no Project list is visible at all**. | OBSERVED S01 vs S02, S05; CODE-VERIFIED `HomePage.tsx` renders only create form + archived panel | Home does not render active Projects; sidebar is the only list |
| FND-04 | P1 | Content is vertically centred, leaving 150–300 px empty above short pages; page width/left edge changes between routes. | OBSERVED S01, S10, S11, S22, S35, S40 (≈290 px gap in S01) and S45 vs S22 (different widths) | `.app-shell__workspace > * { margin-block:auto }` (`index.css:367`); page widths: Home/Overview/Version `72rem` (`376,1515`), Sources/Datasets/Dataset `82rem` (`1732,1838`) |
| FND-05 | P1 | Responsive shell: above 928 px the sidebar always pushes the workspace (user-resizable to 450 px); at 930 px with a 450 px sidebar the workspace is ≈ 440 px. The Sources table→card switch happens only below 928 px *viewport*, so the wide table is squeezed into 440 px (characters wrap one per line). Below 928 px the sidebar becomes an absolutely-positioned overlay with **no scrim, no Esc, no outside-click close, no focus trap**. | OBSERVED P-025151/P-025200/P-025207/P-025330 (broken), P-025336 (overlay hides content), P-025258 vs P-025251 (inconsistent captured widths, UNKNOWN cause); CODE-VERIFIED `index.css:2124,2241`; `Sidebar.tsx` has no key/outside handlers | only two media queries, both viewport-based; layout grid is `40px | var(--sidebar-width) | 1fr` with no `minmax` floor for the workspace |
| FND-06 | P1 | Dataset "Version history" and "Verified schema" tables reuse `.source-table`, whose card mode renders labels from `td[data-label]`. Those two tables have **no `data-label`**, so in card mode (≤928 px) values appear without field names. | CODE-VERIFIED `DatasetPage.tsx`, `DatasetVersionPage.tsx` (no `data-label`), `index.css:2241+` (`td::before{content:attr(data-label)}`); `data-label` exists only in `SourceTable.tsx` (7) and `ProjectDatasetsTable.tsx` (1). **Rendering UNVERIFIED** (no narrow capture of these pages) | CSS shared, markup not |
| FND-07 | P2 | Sidebar width is clamped only to 240–450, not to the viewport; resize handle is 8 px wide, has keyboard support (good) but no double-click reset and no overlay awareness. | CODE-VERIFIED `ShellLayoutProvider.tsx`, `SidebarResizeHandle.tsx`, `index.css` (~330-350) | constants only |

### 5.2 Interaction and pointer behaviour
| ID | Sev | Finding | Evidence | Root cause |
|---|---|---|---|---|
| FND-08 | **P1** | Hover on any secondary/outline button, the dialog "×", and "+ New Project" fills dark blue while the label stays dark navy (≈1.6:1 computed). The "×" glyph disappears. The red destructive confirm turns blue on hover. | OBSERVED S03, S06, S07, S09, S27, S46, S51, S54, S55, S56; primary buttons are fine (S33, S47, S58) | `.button:hover:not(:disabled), .icon-button:hover { background: accent-hover }` (`index.css:765-768`) outranks `.button--secondary`/`.icon-button` (`775-781`) and `.button--danger` (`795`) for `background`, but **no hover `color` is set** |
| FND-09 | P2 | Form controls are inconsistent: inputs get a 3 px blue focus ring; **textarea and select get the browser default (black) outline**; textarea text is **monospace**; select popup is OS-native. | OBSERVED S18, S39 (black ring), S37–S39 (mono "123"), S34 (native popup) | global rule lists only `button, a, input, [role=separator]` (`index.css:69-72`); no `textarea`/`select` rules exist; `button, input { font: inherit }` omits `textarea` |
| FND-10 | P2 | Project rows (sidebar and modal) are full-width links with **no hover or pressed background**; other links' hit areas exceed their text ("Manage Datasets" is clickable 200 px to its right). | OBSERVED S48, S53, S29 | no `:hover` rule for `.session-list-item__link` (grep of hover rules); block-level `<Link>` |
| FND-11 | P2 | Tooltips are native `title` attributes only (Activity buttons, sidebar close, clear search): unstyled, delayed by the browser, not shown on keyboard focus, never positioned by the app. | CODE-VERIFIED `ActivityButton.tsx`, `Sidebar.tsx`, `SessionsView.tsx`; none appear in any screenshot | no Tooltip component |
| FND-12 | P2 | Sidebar search filters only the **first 50** active Projects (no cursor in the sidebar), shows a browser autofill popup over the helper text, and renders both a native search "×" and a custom "Clear" button. | OBSERVED S49; CODE-VERIFIED `SessionsView.tsx` (`useProjects("active")` → `limit:50`; input has no `autoComplete="off"`) | missing attribute; first-page filter |
| FND-24 | P3 | Create-Project uses the browser validation bubble ("Please fill out this field.") instead of an inline message; field spans ≈ 870 px. | OBSERVED S59, S60; CODE-VERIFIED `CreateSessionForm.tsx` (`required`, no `noValidate`) | native validation |

### 5.3 Status, feedback and honesty
| ID | Sev | Finding | Evidence | Root cause |
|---|---|---|---|---|
| FND-13 | P1 | "Showing saved … may be out of date" appears during normal use; two banners stack on Overview (Project + Workflow); banners mount above content and shift it. | OBSERVED S13, S27, S28, S32–S34, S44–S47 | `QueryBoundary` shows the banner when `staleMessage && query.isStale && !isFetching`; global `staleTime: 30_000`; `SessionOverviewPage` nests two `QueryBoundary` with `staleMessage`; banner is inserted in normal flow |
| FND-14 | P1 | Project Workflow rail prints the backend's stage status verbatim. `getWorkflowStatusLabel(…, selectedForUserAction)` can produce "Waiting for you", but `WorkflowStepper` never passes the second argument, so that label is unreachable at project level. The older set showed Canonical data **"Needs Attention"** for a stored Source awaiting conversion; this batch only shows Done/Running/Not Started. Whether the backend still emits `needs_attention` there is **UNKNOWN**. | CODE-VERIFIED `WorkflowStepper.tsx:233,242,259`; OBSERVED P-024820/024828 (older build) | missing prop; backend semantics unverified |
| FND-15 | P1 | Naming conflict: project rail says **Profile — Not Started** while the Version page shows **Baseline Profile — Done** and a "Dataset profile" JSON. The code *does* explain it ("The baseline profile written during publication does not complete this independent stage"), but only inside a dialog the user may never open. | OBSERVED S13, S19, S21 vs S04/S45; CODE-VERIFIED `WorkflowStepper.tsx` `stageCopy.profile`, `workflowStatusPresentation.ts` (`extended_profile`) | same word "Profile" for two concepts |
| FND-16 | P2 | Technical identifiers and raw formats in the UI: `Source 01M9…`, `Job 01M9…` (Overview, stage dialogs), `column_000001` and `tool_id · availability` in plan output, full SHA-256 in KPI cards, `{n} bytes`, raw ISO timestamp `2026-12-15T00:59:23.324649Z`, raw lowercase `source.status`, `.replaceAll("_"," ")` on finalization state/phase, `error_code` in upload failure. | OBSERVED S13, S17, S28, S43; CODE-VERIFIED `SourceTable.tsx`, `DatasetVersionPage.tsx`, `LargeSourceUploader.tsx`, `ActiveOperations.tsx` | no presentation layer for these fields (`lib/format.ts` has `formatBytes` but Version page and two other files re-implement or skip it) |
| FND-17 | **P0** (Resume) / P1 (rest) | Upload dialog (a) offers **"Resume upload" and "Cancel saved session" while finalizing**; (b) **Close is disabled** until finalization ends; (c) transfer progress is bytes, not a percentage; finalization is a text line; (d) "Add sources" (plural) accepts one file; (e) accepted formats exist in code but are never shown; (f) native "Choose File". | (a) CODE-VERIFIED `LargeSourceUploader.tsx` button label `saved?.sessionId && !sourceReady ? "Resume upload"`; OBSERVED P-024807; (b) CODE-VERIFIED `SourceIntakeDialog.tsx` `closeDisabled={busy}` + `onActivityChange(busy \|\| busyJob)`; (d) OBSERVED S31–S33; (e) CODE-VERIFIED `accept=".csv,.tsv,.ndjson,.jsonl,.parquet"` | phase logic keyed on `saved.sessionId`, not on session state |
| FND-18 | P2 | "Source details" dialog: static title (no filename), no copy button for the hash, raw ISO timestamp. | OBSERVED S28; CODE-VERIFIED `SourceTable.tsx` (`DisclosureDialog title="Source details"`) | static title; `{source.created_at}` printed raw |
| FND-19 | P2 | Stage dialogs scroll internally in a ~330 px dialog on a 948 px viewport; Workflow stage dialogs show 12–13 mostly-zero counters. | OBSERVED S23, S24, S43; P-025043 (double scrollbars) | `DisclosureDialog`/`ModalDialog` body scroll + inner lists; `countLabels` rendered flat |
| FND-20 | P2 | Destructive "Delete Version N" sits above the KPI cards, at page top, in a persistent red button. The confirmation flow itself is **excellent** (impact preview, checkbox, expiry). | OBSERVED S21, S14–S16 | placement |
| FND-21 | P1 | Version page is a single long scroll: KPI cards → workflow → schema → **JSON profile in a `<pre>`** → planner. | OBSERVED S19–S21; CODE-VERIFIED `DatasetVersionPage.tsx` | no tabs; unstructured profile |
| FND-22 | P1 | Planner prototype appears on every Version regardless of workflow readiness; "Prepare plan" is disabled with no stated reason; result shows raw `duckdb.read_only_profile · proposal_only_not_executed` and internal column ids. | OBSERVED S17, S18; CODE-VERIFIED `DatasetVersionPage.tsx` | no readiness gate or presentation layer |

### 5.4 Privacy, errors, contract
| ID | Sev | Finding | Evidence | Root cause |
|---|---|---|---|---|
| FND-23 | **P0 (conditional)** | `getApiErrorMessage` returns `ApiProblemError.message = problem.detail \|\| problem.title` for every code except four overrides, and `ApiHttpError` includes `statusText`. That text is rendered in `ErrorPanel`, form errors and dialogs. The backend `Problem` also carries `request_id` and `context`; the UI shows neither. Whether `detail` is always safe is **UNKNOWN**. | CODE-VERIFIED `api/errors.ts`, `QueryBoundary.tsx`, `SessionManagementModal.tsx`, `SourceConversionPanel.tsx`; `openapi.json` `Problem` fields: `type,title,status,code,detail,instance,request_id,retryable,errors,context` | no code→copy allow-list for API problems (job failures already have one) |
| FND-27 | P1 | Conversion row selection uses `records.find(job ⇒ same source+dataset+kind)`; correctness depends on the Jobs list being newest-first. The OpenAPI description for `GET …/jobs` documents neither ordering nor a limit parameter, though `JobPage` carries a `limit`. | CODE-VERIFIED `SourceConversionPanel.tsx`, `openapi.json` | undocumented contract |
| FND-28 | P3 | Backend exposes original-Source purge endpoints (`original-purge-preview`, `source-purge-operations/*`) that have no frontend client or UI. | CODE-VERIFIED `openapi.json` vs `api/client.ts` exports | feature gap (requirement UNKNOWN) |

### 5.5 Performance and accessibility
| ID | Sev | Finding | Evidence |
|---|---|---|---|
| FND-25 | P1 | (a) `DatasetVersionPage` holds the planner textarea state; every keystroke re-renders the page, re-running `JSON.stringify(profile, null, 2)` and re-rendering the schema table. (b) One `EventSource` per active job *plus* 2.5 s polling of the whole job list; browsers allow ~6 HTTP/1.1 connections per origin (dev proxy is HTTP/1.1 — protocol in production UNKNOWN). (c) A 1 s timer state per `DatasetVersionProgress` re-renders each progress block. (d) `useProjectDatasets` does not forward the query `AbortSignal`. All **CODE-VERIFIED**; actual cost **UNMEASURED**. |
| FND-26 | P1 | No skip-to-content link; `<main id="main-content" tabIndex={-1}>` exists but nothing moves focus there on navigation (only dialog and Home-form focus calls exist); Activity labels are 10 px; Activity buttons carry both `aria-pressed` and `aria-expanded`; `prefers-reduced-motion` is honoured only for one spinner while buttons use a 120 ms colour transition and other motion is limited. CODE-VERIFIED (`AppShell.tsx`, grep of `.focus()`, `index.css:1501`). |

### 5.6 Strengths to preserve (CODE-VERIFIED unless noted)
- Allow-list text for jobs (`jobPresentation.ts` `SAFE_FAILURE_MESSAGES`) and workflow reasons (`REASON_MESSAGES`); unknown values render "Status unavailable".
- "The original Source is preserved." on failed/cancelled conversion (`SourceConversionPanel.tsx`; OBSERVED older build).
- Idempotency keys on create/convert (`crypto.randomUUID`), "Retry keeps the same request key".
- Native `<dialog>` with Esc, backdrop click, focus restore, Tab trap (`ModalDialog.tsx`).
- Sidebar resize separator with ARIA value attributes and keyboard steps (`SidebarResizeHandle.tsx`).
- Deletion confirmation with impact preview and typed acknowledgement (OBSERVED S14–S16).
- `localStorage` access wrapped in try/catch (`ShellLayoutProvider.tsx`).
- Query invalidation helpers centralise cache sync (`querySync.ts`).
- Disabled controls use `cursor: not-allowed` (OBSERVED S30; `index.css:770`).
- Scrollable schema region has `role="region"`, `aria-label`, `tabIndex=0` (`DatasetVersionPage.tsx`).

### 5.7 Pointer and cursor inventory (what S01–S60 prove)
| Cursor | Where | Verdict |
|---|---|---|
| hand | buttons, links, Project rows, Activity/Workflow rows (S45, S48) | correct |
| not-allowed | disabled "Previous page" (S30) | correct |
| I-beam | inputs, text (S18, S31, S50) | correct |
| arrow | blank areas, disabled-looking select (S41) | correct |
| col-resize | sidebar handle | **UNOBSERVED** (CSS `cursor: col-resize`, `index.css:~337`) — not captured |
| grab/drag | none | no drag UI exists; none should be added |

### 5.8 What the screenshots cannot show
Keyboard focus on buttons/links/rows; screen-reader output; tooltip timing; narrow-viewport rendering in the current build; failure states; sidebar drag behaviour; `prefers-reduced-motion`.

### 5.9 Corrections to the earlier (12-Dec) audit
| Earlier claim | Now |
|---|---|
| F-01 "queued + 6 of 14 stages + Infer schema" contradiction | **Likely fixed in this build.** `jobPresentation.ts` shows phase and progress only while `state === "running"`; `DatasetVersionProgress.tsx` derives current stage from `presentation.activePhase`. Observed running/completed states in S22–S26 are consistent. Verify with a unit test for `queued` + stale phase. |
| Raw enums ("succeeded · publication") | Fixed in code (`PHASE_LABELS`, `stateLabel`); S22–S26 show human text |
| F-04 profile contradiction | Intentional distinction, poorly surfaced (FND-15) |
| F-06 "2 valid versions" | Explained: "Create new version" is a supported action; S11 shows Versions 1 and 2 four seconds apart from one Source |
| "No Dataset/Version list", "no archive confirmation", "Datasets route is new" | Wrong: all exist (S10, S11, S06) |
| Disabled "Workflow" label "fails contrast" | WCAG exempts inactive controls; reframed as discoverability (FND-01) |
| "Upload source re-enabled after success" | Button is rendered but `disabled` when `sourceReady` (code); dimmed in older capture |

---

## 6. Navigation and Information Architecture

### 6.1 The core IA problem (CODE-VERIFIED + OBSERVED)
Today the only ways to reach **Sources** or **Datasets** are the two buttons in the Overview header (`SessionOverviewPage.tsx`) and in-page back links. The Activity Bar controls *what the sidebar shows* (Projects list or Workflow rail), not where the user goes, and neither sidebar view links to Sources, Datasets or a Version. From a Version page a user returns to Sources only via browser Back or Overview. The breadcrumb cannot help because it mislabels every Dataset route (FND-02) and carries no object names.

### 6.2 Concept map — where each concept is explained and reachable
| Concept (user's words) | Meaning | Reachable from | Plain-language explanation lives in |
|---|---|---|---|
| **Project** | Workspace container | Header switcher, Home, Projects activity | Home subtitle (exists) |
| **Original Source** | The file exactly as uploaded; never modified | Sources page, Version header link (PROPOSED) | Sources subtitle + Source drawer "Original file, preserved byte-for-byte" (PROPOSED) |
| **Dataset** | A named collection of Versions | Datasets page, Data navigator (PROPOSED) | Datasets subtitle (exists) |
| **Dataset Version** | Immutable, validated snapshot derived from one Source | Dataset detail, Source row "Open Dataset Version", Data navigator | Version header (exists: "Verified immutable Parquet derived from a preserved Source") |
| **Canonical Parquet artifact** | The stored Parquet file of a Version | Version Overview tab (size, hash) | Tooltip "The validated file used for all later steps" (PROPOSED) |
| **Conversion Job** | Background work that creates a Version | Source row, Overview › Active Operations | Job drawer title "Creating Dataset Version" (exists as row text) |
| **Profile** | Statistics about a Version. *Baseline* is written at publication; *Extended* is a separate stage (not available yet) | Version › Profile tab | Rename project-stage "Profile" → "Extended Profile" (PROPOSED, FND-15) |
| **Data Quality result** | Not implemented | — | Labelled "Not available yet" only |
| **Temporary file** | Intermediate artefacts during conversion | never shown | Failure/cancel copy: "temporary files are cleaned up" only if the API reports it (UNKNOWN) |
| **Deleted / purged content** | Version deletion removes exclusive derived records; Source/Dataset/other Versions remain | Delete dialog (exists, S14) | Delete dialog copy (exists) |
| **Historical metadata** | Job events, profiles, contexts removed with a Version | Delete dialog counts (exists) | Delete dialog (exists) |

### 6.3 Route tree and breadcrumb contract
```mermaid
flowchart LR
  H["/ Projects"] --> O["/p/:pid  Overview"]
  O --> S["/p/:pid/sources"]
  O --> D["/p/:pid/datasets"]
  D --> DD["/p/:pid/datasets/:did"]
  DD --> V["/p/:pid/datasets/:did/versions/:vid"]
  S -. "?datasetId=" .-> S
  V -. "#overview #schema #profile #plan" .-> V
  H --> Sys["/system"]
```
| Route | Breadcrumb (PROPOSED; names from already-cached queries) |
|---|---|
| `/` | `Projects` |
| `/p/:pid` | `Projects / {Project}` |
| `/p/:pid/sources` | `Projects / {Project} / Sources` |
| `/p/:pid/datasets` | `Projects / {Project} / Datasets` |
| `/p/:pid/datasets/:did` | `Projects / {Project} / Datasets / {Dataset}` |
| `…/versions/:vid` | `Projects / {Project} / Datasets / {Dataset} / Version {n}` |
Rules: every crumb except the last is a link; the last has `aria-current="page"`; names truncate with ellipsis and full text in `title`; while a name loads show a skeleton of fixed width (no layout shift); unknown name falls back to the neutral noun ("Dataset"), never "Dataset Version" for a non-version page. Names come from `useProject`, `useProjectDataset`, `useDatasetVersion` — all already keyed in `queryKeys.ts` and fetched by the page itself, so **no new request** when the page is open. The in-page "back" links (`Mm`, `Datasets`, `Dataset history`) become redundant and are removed.

### 6.4 Proposed Activity Bar / sidebar model
| Activity | Sidebar content | Why |
|---|---|---|
| **Projects** (exists) | Active Project list (search, Load more beyond 50), Create Project | switching context |
| **Data** (PROPOSED) | Project explorer: Overview · Sources (n) · Datasets (n) ▸ each Dataset ▸ Versions (lazy) | gives direct navigation to every object (§6.1); reuses `useProjectDatasets`, `useDatasetVersions` |
| **Workflow** (exists) | Stage rail with status chips; selecting a stage navigates to its detail (PROPOSED: today opens a modal) | evidence-based progress |
`Data` is a *navigation* sidebar; navigation is also available from breadcrumbs and Overview, so the sidebar is an accelerator, not the only path. Alternatives considered: (A) keep two activities and add links under the Workflow rail — rejected: mixes progress with navigation; (B) Activity items that navigate directly (no sidebar) — rejected: breaks the Data-Formulator-style "Activity selects the panel" model the product chose. Trade-off: one more Activity item and one more sidebar view to maintain.

### 6.5 Page hierarchy (every page)
`TopBar (brand · breadcrumb · switcher)` → `H1 (object name)` + one-sentence purpose + right-aligned primary action → *status region* (reserved height; banners/alerts) → sections with `H2`. Exactly one `H1` per route; section headings never skip levels; modals use their own `H2`.

### 6.6 Terminology rules (microcopy, PROPOSED)
- "Source" always means the original file; never use it for a Dataset Version or a Parquet file. Avoid "Source records" (S22) — use "Sources".
- One verb per action: **Create Dataset Version** (first), **Create another version** (subsequent). Replace "Create new version" (S22–S25) and "Create Version from a Source" (S35) with **Create Dataset Version**, which navigates to Sources with the Dataset pre-selected.
- Status names come from the existing presentation layer; no raw ids in primary text. IDs appear only in a "Reference" row with a copy button.
- Plan/planner copy always says "prototype" and "no LLM, no data queries executed" (already true).

---

## 7. Complete Screen and Page Inventory

| # | Screen | Route / trigger | Component (file) | Primary action | Evidence |
|---|---|---|---|---|---|
| 1 | Home / Projects | `/` | `features/home/HomePage.tsx`, `CreateSessionForm`, `ArchivedSessionsPanel` | Create Project | S01–S04, S52, S57–S60 |
| 2 | Project switcher dialog | header "Select Project" | `app/shell/SessionManagementModal.tsx` (`ModalDialog`) | Choose / Archive Project | S05–S09, S53–S56 |
| 3 | Archive confirm (inline) | switcher › Archive | same | Archive | S06–S08 |
| 4 | Project Overview | `/p/:pid` | `features/projects/SessionOverviewPage.tsx` (+ `NextStepCard`, `ActiveOperations`, `ProjectAttentionList`, `ProjectDatasetsTable`) | Open Sources / Datasets | S43–S51 |
| 5 | Workflow stage dialog | Workflow rail row | `app/WorkflowStepper.tsx` (`ModalDialog`) | read-only | S43, S44; P-024635/024648/024657 |
| 6 | Sources | `/p/:pid/sources` (`?datasetId=`) | `features/sources/SourcesPage.tsx`, `SourceTable`, `SourceConversionPanel` | Add sources / Create Dataset Version | S22–S34, S40–S42 |
| 7 | Add sources dialog | "Add sources" | `SourceIntakeDialog`, `SourceUploader`, `LargeSourceUploader`, `ImportPathDialog` | Upload source | S31–S33; P-024746…024820 |
| 8 | Source details dialog | "Source details" | `DisclosureDialog` in `SourceTable` | read-only | S28 |
| 9 | Job stages dialog | "View stage details (14)" | `DisclosureDialog` + `DatasetVersionProgress` | read-only | S23, S24 |
| 10 | Datasets | `/p/:pid/datasets` | `features/datasets/DatasetCatalogPage.tsx` | Create Dataset | S10, S37–S39 |
| 11 | Dataset detail | `/p/:pid/datasets/:did` | `DatasetPage.tsx` | Create Version from a Source | S11, S35, S36 |
| 12 | Dataset Version | `…/versions/:vid` | `DatasetVersionPage.tsx`, `DatasetVersionWorkflowPanel`, `DatasetVersionDeletion` | Delete Version / Prepare plan | S13, S17–S21 |
| 13 | Permanent-delete dialog | "Delete Version N" | `DatasetVersionDeletion` (`ModalDialog`) | Permanently delete | S14–S16 |
| 14 | Version removed | after deletion | `DatasetVersionPage` | auto-return to Dataset history | S12 |
| 15 | System status | `/system` | `features/system/SystemStatusPage` | — | not captured |
| 16 | Not found / error boundary | any | `EmptyState`, `ErrorBoundary` | Go to Projects | not captured |

---

## 8. Core User Journeys

Counts are **actions** (click/keystroke/native dialog) read from the screenshots/code. "Supported" is CODE-VERIFIED; PROPOSED items are labelled.

| # | Journey | Current steps (supported) | Friction | Proposed |
|---|---|---|---|---|
| 1 | First-time user enters | Open `/` → Home shows form only (no product sentence beyond "Projects keep your Sources…", S60) | If sidebar was closed earlier, no Project list (S01) | Home lists active Projects in the main area (table; reuse `useProjects("active")`, already fetched by `HomePage`) |
| 2 | Create/open Project | type name + click Create (2) → Overview (S45). Empty submit shows native bubble (S59) | native validation; 870 px field | inline error; field ≤ 28rem |
| 3 | Add Source | Overview › Open Sources (1) → Add sources (2) → Choose File + OS picker (3–4) → Upload source (5) → Close (6) (S31–S33) | 6 actions; dialog plural vs one file | land on Sources with uploader as empty state: choose/drop → Upload (3–4) |
| 4 | Verify integrity | automatic at intake; stage list shows "Verify Source integrity" (S23). Row shows "Not checked" (S22–S28) | label contradicts a completed stage | clarify (FND-14/F-05 below): "Hash matches" only when the API reports `verified`; else "Not re-verified"; **UNKNOWN** whether `integrity_status` is ever set to `verified` — needs backend answer |
| 5 | Associate Source with Dataset | Datasets › Create Dataset (S37) → Sources › "Create Versions in" select (S34) → Create Dataset Version (S27). If zero Datasets the select is empty and a link says "Create a Dataset before converting" (S40) | 2 pages, native select | keep rule; make the Dataset target a visible required step with inline "Create Dataset" (modal) |
| 6 | Create/view Dataset Version | click Create Dataset Version (1) → row shows running (S26) → "Open Dataset Version" (S22) | "Create new version" repeated creates v2, v3 (S11, S22–S25) — supported by design | label "Create another version"; show the Version number being created |
| 7 | Inspect conversion progress | "View stage details (14)" (S23, S24) | modal 330 px tall, nested scroll; 14-stage bar | Job drawer; sub-progress from `progress.{completed,total,unit}` (exists in contract) |
| 8 | Open data explorer | **Not implemented**; Workflow "Explore" is "Not available yet" (S20) | — | do not show as an action; keep label |
| 9 | Review Data Profiling | Version page JSON (S18, S19) | JSON dump | Profile tab (§22 of target design) |
| 10 | Navigate related datasets/versions/Sources | Overview buttons, Dataset detail, Version history table (S11), Source row link (S22); Version → Source only by Source ID text | no back-to-Source link on Version page | Version header "Source: {file name}" link to Sources `#source-{id}` (route exists in `getSafeWorkflowAction`) |
| 11 | Handle failed operation | failed conversion shows safe message + "original Source is preserved" (CODE-VERIFIED `SourceConversionPanel.tsx`; not captured in S) | Reference ID not shown | add Reference/request id (FND-23) |
| 12 | Retry/recover interrupted operation | conversion "Retry conversion" (no confirm); upload "Resume upload" (code) | Resume offered at wrong phase (FND-17) | phase table in §14 |

---

## 9. Application Shell Specification

### 9.1 Regions and dimensions
| Region | Current (CODE-VERIFIED) | Proposed |
|---|---|---|
| Top bar | 52 px (`--topbar-h`), 4.5 rem at ≤ 40 rem; grid `auto 1fr minmax(10rem,18rem)`; bottom border | keep 52 px; add skip link as first focusable element |
| Activity Bar | 40 px wide; 50 px-min buttons; 18 px icons; 10 px labels | **56 px**, 20 px icons, **11 px** labels, `white-space:nowrap`, `text-overflow:ellipsis` (no `overflow-wrap:anywhere`) |
| Sidebar | 280 default, 240–450 (persisted); `null` when collapsed | clamp `[240, min(450, 40vw)]`; additionally clamp so workspace ≥ 688 px in push mode (§15.2) |
| Workspace | `main#main-content` flex column, `align-items:center`, padding `1.5rem`, `overflow:auto`; children `margin-block:auto` | top-aligned; padding 24 px (≥1024) / 16 px (<640); single page container (§12) |
| Right panel | none | none in this scope; a **drawer** (480 px) is introduced for Job/Source detail (§23 M4) |
| Footer/status | none | none; sync status lives inside the workspace status region |

### 9.2 Scrolling model (CODE-VERIFIED: `body{overflow:hidden}`, `#root{height:100vh}`)
| Scroller | Owner | Rule |
|---|---|---|
| Workspace | `main` | the **only** page scroller |
| Sidebar | `.workspace-sidebar` | scrolls its own list; header fixed |
| Dialog body | `ModalDialog` | single scroll region; no inner scroll lists (FND-19) |
| Tables | `.source-table__scroll` | horizontal scroll only, never both axes |
`100vh` → `100dvh` for the root (mobile browser UI). Sticky: table header inside the workspace scroller (PROPOSED); Version tab bar.

### 9.3 Layers (PROPOSED tokens; today overlay sidebar uses `z-index:5`, dialogs use the browser top layer)
`--z-sticky: 10` · `--z-sidebar-overlay: 40` · `--z-scrim: 30` · dialog/popover = top layer (native `<dialog>`/Popover API; no z-index) · `--z-toast: 60` (when toasts exist).

### 9.4 Landmarks and global behaviour
`<header>` (top bar) · `<nav aria-label="Primary">` (Activity Bar) · `<aside aria-label="{Activity} panel">` (sidebar) · `<main id="main-content">`. Skip link "Skip to main content" visible on focus. On every route change (not hash/search-only changes) move focus to the page `H1` (`tabIndex=-1`) and announce via the existing live region. Reload restores: sidebar width, collapsed, active activity (existing); **not** restored: dialogs, scroll positions, form drafts.

---

## 10. Activity Bar Specification

### 10.1 Items
| Item | Icon + label | Enabled when | Opens |
|---|---|---|---|
| Projects | folder · "Projects" | always | Projects panel |
| Data (PROPOSED) | database · "Data" | a Project is open | Data navigator |
| Workflow | graph · "Workflow" | a Project is open | Workflow rail |
If no Project is open, **Workflow (and, from M6, Data) stay visible but are `aria-disabled`** with a reachable explanation (owner D-16, supersedes the earlier "hide" proposal): focusable, tooltip on hover *and* focus ("Select a Project to view its workflow"), `aria-describedby` text, activation does nothing. If a persisted `activityId` points at an unavailable activity, render the Projects panel (today S04 shows a Workflow panel with "Select a Project" while the button is truly `disabled` — CODE-VERIFIED `ActivityBar.tsx`; the panel comes from the persisted `activityId`, INFERRED).

### 10.2 State inventory
| State | Visual | Accessibility |
|---|---|---|
| default | muted icon+label, transparent bg, 3 px transparent inline-start border | `<button>`, accessible name = label |
| hover | accent colour, `--color-selected-background`, accent border (exists `index.css:238`) | — |
| focus-visible | 3 px accent outline, 2 px offset (exists) | visible |
| selected | same as hover but persistent; `aria-pressed="true"` | keep **one** of `aria-pressed`/`aria-expanded` — PROPOSED: `aria-pressed` only (it is a toggle that shows/hides a panel; `aria-expanded` should sit on the control that owns an expandable region with an `aria-controls`) |
| active/pressed | slightly darker background | — |
| disabled | removed (see above) | — |

### 10.3 Click behaviour matrix
| Initial | Action | Result | Feedback |
|---|---|---|---|
| panel collapsed, any item | click item | select item and expand | selected state, panel header shows item name |
| panel open, **other** item | click item | switch content; width unchanged | selected state moves; focus stays on the clicked button |
| panel open, **same** item | click item | collapse (exists) | selected state clears; `aria-pressed=false` |
| any | `Enter`/`Space` | same as click | — |
| overlay mode (<1024) | click item | open overlay with scrim; second click closes | scrim, focus moves into panel |
| any | `Esc` while focus inside overlay | close; focus returns to Activity button | — |

### 10.4 Tooltips (PROPOSED)
Replace native `title` with a single `Tooltip` component: delay 500 ms hover / 0 ms on keyboard focus; placement **right** of the bar; auto-flip when < 160 px from viewport edge; max width 16 rem; no shortcut text yet (no shortcuts exist); never shown while the panel is open *and* the label is already visible. Labels stay visible (the bar is not icon-only), so tooltips add the longer description only ("Workflow — Data Engineering stages for this Project").

### 10.5 Responsive behaviour
≥ 640 px: 56 px bar always visible. < 640 px: 48 px bar (labels hidden, tooltip/`aria-label` only). Never moves to the bottom or into a hamburger menu — only three items exist.

---

## 11. Contextual Sidebar Specification

### 11.1 Modes
```mermaid
stateDiagram-v2
  [*] --> Collapsed
  Collapsed --> Push: expand AND viewport>=1024 AND workspace>=688
  Collapsed --> Overlay: expand AND (viewport<1024 OR workspace<688)
  Push --> Collapsed: toggle / close button
  Push --> Overlay: viewport shrinks below floor (panel stays open, gains scrim)
  Overlay --> Collapsed: Esc / scrim click / navigation / toggle
  Overlay --> Push: viewport grows above floor (scrim removed)
```
| Property | Push | Overlay |
|---|---|---|
| Layout | grid column; workspace shrinks | `position:absolute` over workspace, `box-shadow`, **scrim** (`rgba(23,43,77,.4)`) |
| Focus | stays in workspace | moves to panel header; trapped; `inert` on `main` |
| Close | toggle, close button | + Esc, scrim click, route change |
| Persisted | width, collapsed | open state **not** persisted (always closed on load) |

### 11.2 Dimensions and resize
Default 280, min 240, max `min(450px, 40vw)`. Handle: 8 px hit target (exists), `col-resize`, keyboard ←/→ 16 px steps and Home/End (exists), **double-click resets to 280** (PROPOSED), visual 2 px accent line on hover/focus (exists). Resize disabled in overlay mode. If the persisted width would break the workspace floor, apply the clamped width for rendering but **do not overwrite** the stored preference.

### 11.3 Content rules
| Element | Spec |
|---|---|
| Header | 36 px: title + close button 36×36 (exists 2.25 rem) |
| Search | label visible; `autoComplete="off"`; one clear affordance (use native `type=search` clear, remove custom "Clear" button); caption only when more pages exist ("Searching the first 50 of N"); state preserved when the panel collapses (lift to layout context) |
| Row | 36 px tall, name + active dot (exists); **hover background** `--color-selected-background` at 60 %, `aria-current="page"` on active (exists); full-row hit area is intentional and visible via hover |
| Long names | single line, ellipsis, `title`/tooltip with full text; Arabic and mixed-direction names use `dir="auto"` |
| Long lists | virtual scrolling **not** needed (≤ 50 rows per page); "Load more" using the existing cursor |
| Empty | one sentence + Create Project (no card-in-card) |
| Scroll | sidebar scrolls its list; header and search stay fixed (sticky) |
| Keyboard | Tab order only (simple list of links); no roving tabindex needed |

---

## 12. Main Workspace Specification

### 12.1 Page container (fixes FND-04)
Remove `.app-shell__workspace > * { margin-block:auto }` (`index.css:367`). One container for all routes:
```css
.page { width: min(100%, var(--page-max)); margin-inline: auto; align-self: stretch; }   /* --page-max: 82rem */
.page--centered { margin-block: auto; }   /* only for not-found / first-run full-page states */
```
Reading content measures are capped *inside* the container (`.prose, form { max-width: 40rem }`), so the left edge is identical on Overview, Sources, Datasets and Version at any viewport. Page padding 24 px / 16 px (<640).

### 12.2 Status region (fixes FND-13)
Each page reserves a `.page__status` slot directly under the H1 with `min-height: 0` and **`overflow-anchor: none`**; banners render inside it with a CSS height transition ≤ 120 ms (disabled under `prefers-reduced-motion`). Multiple banners collapse into one "Some information may be out of date · Refresh" bar with a single Refresh that calls `refetch()` on every stale query of the page.

### 12.3 Tables
`DataTable` styles (`.data-table`) replace the shared `.source-table` overloading: header 40 px, rows 52–60 px, `tabular-nums`, first column sticky only when the container scrolls horizontally, card layout via **container query** (§15.3) with mandatory `data-label` on every `<td>` (lint test: no `<td>` without `data-label` inside `.data-table`).

### 12.4 Forms
Label above input; helper below; error replaces helper with `aria-describedby`; max width 28–40 rem (Create Project and Create Dataset are 40 rem, not 100 %); textarea/select styled to match inputs (§17); submit buttons disabled only for in-flight state, with inline validation instead of the native bubble.

### 12.5 Banners, alerts, empty/loading/error
See §22; at most one banner row per page; alerts use `role="alert"` only for failures, `role="status"` for progress.

### 12.6 Link style
Global `a { color: var(--color-accent); text-decoration: underline; text-underline-offset: .15em }`, `a:visited` unchanged (the purple visited links in S10, S22, S35 look like errors), `a:hover { color: var(--color-accent-hover) }`. Links that are visually buttons use `.button` and are real `<a>`; they must not also carry link underline (S45, S51 show underlined labels inside bordered buttons).

---

## 13. Detailed Interaction and Mouse Behavior Matrix

**Legend.** "Today" = CODE-VERIFIED/OBSERVED current behaviour; "Spec" = PROPOSED behaviour (marked where it differs). Keyboard equivalents are required for every row.

### 13.1 Cursor contract
| Element class | Cursor | Notes |
|---|---|---|
| Buttons, links, Project rows, Activity items, stage rows, table-row links | `pointer` | today correct (S45, S48, S53) |
| Disabled buttons | `not-allowed` | today correct (S30) |
| Text, inputs, textarea, `<pre>` | `text` (I-beam) | today correct |
| Sidebar resize handle | `col-resize` (and `ew-resize` while dragging) | CSS exists; **UNOBSERVED** |
| Busy buttons (mutation pending) | `progress` | PROPOSED (today `not-allowed`, which reads as "forbidden" rather than "working") |
| Non-interactive cards, KPI tiles, badges | `default` | never `pointer`; do not add hover styles to non-actionable cards |
| Drag cursors | none | no drag-and-drop exists or is planned; do not add |

### 13.2 Shell
| Element | Initial | User action | Transition | Visible feedback | Dismissal / reset | Keyboard |
|---|---|---|---|---|---|---|
| Activity item | any | click | §10.3 | selected style, panel header | click same item / Esc (overlay) | Tab, Enter/Space |
| Sidebar close "‹" | open | click | collapse; focus → Activity item | panel disappears; width preserved | re-click Activity item | Enter/Space |
| Resize handle | open, push mode | pointer-drag | width = clamp(pointerX − rail) live; stored on release | line highlights; cursor `col-resize`; no text selection | double-click → 280 (Spec) | ←/→ ±16 px, Home/End min/max (exists) |
| Scrim (overlay) | overlay open | click | close overlay, focus → Activity item | scrim fades ≤ 120 ms | — | Esc |
| Project row (sidebar/modal) | list | click | navigate `/p/:id`; overlay closes | row gets `aria-current`; hover bg (Spec; today none, S48) | — | Enter |
| Sidebar search | empty | type | filter first page client-side | list shrinks; "No matches" line | Esc clears (Spec) | — |
| Header switcher | closed | click | open modal; first focus = first row/close | backdrop dims | Esc, "×", backdrop click | Enter |
| Switcher › Archive | row | click | **inline confirm** replaces row actions (exists, S06) | red Archive + Cancel, copy states Sources/history remain and restorable | Cancel / Esc cancels *confirm* first, second Esc closes dialog (Spec) | focus moves to Cancel |
| Archived › Restore | row | click | mutation → row removed, Project returns to list | busy label "Restoring…" (Spec) | — | Enter |
| Breadcrumb link | — | click | navigate up | underline on hover | — | Tab/Enter |

### 13.3 Sources and upload
| Element | Initial | Action | Transition | Feedback | Reset | Keyboard |
|---|---|---|---|---|---|---|
| "Add sources" | page | click | open dialog; focus on file control | backdrop | Close/Esc (blocked while busy today — Spec: allowed any time after transfer completes) | Enter |
| Choose file | idle | select | validates against `accept` and max bytes; shows `name · size · Direct/Resumable` (exists, S33) | inline error text on reject | choose another | — |
| Upload source | file chosen | click | direct: XHR with progress (S32 "Upload progress: 0%"); resumable: session + chunks | `<progress>` + percent (Spec for resumable) | Cancel upload | Enter |
| Cancel upload | uploading | click | abort; discard partial | message "Upload cancelled" (exists) | — | — |
| Resume upload | **interrupted only** (Spec) | click | resume session | progress continues | Discard partial upload | — |
| Dataset target select | Sources | change | URL `?datasetId=` updates; conversion buttons enable | native popup (S34) | — | ↑↓ |
| Create Dataset Version | row, no job | click | POST conversion (idempotent); row → "Waiting for a worker"/running | status text, live updates | Cancel conversion | Enter |
| Cancel conversion | job queued/running | click | **no confirmation today**; PATCH cancel | row → "Cancelled", "original Source is preserved" | Retry conversion | Enter |
| Retry conversion | failed/cancelled | click | same request key | row returns to waiting | — | Enter |
| Source details | row | click link | open dialog (filename in title — Spec) | — | Close/Esc | Enter |
| View stage details | job | click | open dialog/drawer with stage list | focus into dialog | Esc | Enter |
Cancel/Retry confirmation (Spec): **keep Cancel unconfirmed** (cheap, reversible by Retry, copy states Source preserved); keep Retry unconfirmed. Do not add confirmations that cost a click without protecting data.

### 13.4 Datasets and Versions
| Element | Action | Result | Notes |
|---|---|---|---|
| Create Dataset | submit | POST dataset, list invalidates (S37→S10) | disabled-looking button while name empty (S10) |
| Dataset row link | click | `/p/:pid/datasets/:did` | whole name is the link; description is plain text |
| Create Dataset Version (Dataset page) | click | navigate `/sources?datasetId=` (status bar S35) | label change §6.6 |
| Version tabs (Spec) | click / ←→ | `#overview/#schema/#profile/#plan` hash | `role=tablist`, roving tabindex, `aria-selected` |
| Copy hash (Spec) | click | clipboard + polite "Copied" | icon button, tooltip "Copy SHA-256" |
| Delete Version N | click | dialog: loads impact preview; checkbox gates confirm; preview expiry shown (exists) | red confirm; Esc cancels; after confirm → progress → "removed" → auto-return (exists, S12/S13) |
| Prepare plan | submit | POST plan; result below | button disabled while intent empty — Spec: show reason text "Enter an analysis intent" |
| Refresh (banners) | click | `refetch()` | button shows busy; banner removes itself on success |

### 13.5 Tooltip requirements (Part 4.3)
| Needs a tooltip | Reason |
|---|---|
| sidebar close "‹", dialog/drawer "×", copy icon buttons, Activity items (long description), truncated names | icon-only or truncated |
| **No** tooltip | labelled buttons ("Create Project", "Upload source"), table headers, badges |
Specification in §10.4; tooltips never contain essential instructions and never open over an active dialog's content.

---

## 14. Component State Specifications

States: **D** default · **H** hover · **F** focus-visible · **A** active/pressed · **S** selected · **X** expanded · **Dis** disabled · **L** loading · **Ok** success · **E** error · **Em** empty · **R** read-only. Colour names are tokens (§17).

### 14.1 Buttons and links
| Variant | D | H | F | A | Dis | L |
|---|---|---|---|---|---|---|
| Primary | bg `accent`, text `on-accent` | bg `accent-hover`, text `on-accent` (works today) | 3 px `accent` outline, 2 px offset | bg `accent-hover` + inset shadow | 60 % opacity, `not-allowed` | spinner + label "Working…", `aria-busy`, `progress` cursor |
| **Secondary** | bg `surface`, border `border`, text `text` | **bg `selected-background`, border `accent`, text `accent-hover`** (today: bg `accent-hover` + text unchanged = unreadable) | same | bg `notice-background` | same | same |
| **Danger** | bg `danger`, text white | **bg `danger-hover` (#7f1d22), text white** (today flips to blue) | same | darker | same | same |
| Icon button | transparent, 36×36 min, glyph `muted` | bg `selected-background`, glyph `accent-hover` (today glyph disappears) | same | bg `notice-background` | — | — |
| Link | `accent`, underline | `accent-hover` | outline | — | — | — |
| Link-as-button | `.button` class on `<a>`; **no underline** | as variant | as variant | — | `aria-disabled` | — |

### 14.2 Fields
| State | Input | Textarea | Select |
|---|---|---|---|
| D | 1 px `border`, radius md, 36–40 px high, `font: inherit` | same, `min-height: 5rem`, **`font: inherit`** (today monospace, S37) | same height; custom chevron via `appearance:none` + background-image |
| H | border `accent` at 50 % | same | same |
| F | 3 px accent outline (exists for input only) | **same ring** (today black default, S39) | **same ring** |
| Dis | `--color-surface` at 60 %, `not-allowed` | same | same (S41 shows disabled select) |
| E | 2 px `danger` border + message with `aria-describedby`, `aria-invalid` | same | same |
| R | text without border | same | — |

### 14.3 Navigation rows
| Component | D | H | F | S | Notes |
|---|---|---|---|---|---|
| Activity item | muted | accent on selected-bg | outline | `aria-pressed` | §10.2 |
| Sidebar Project row | text | bg `selected-background` 60 % | outline inset | `aria-current="page"` + bold + dot (exists; keep non-colour cue) | full-row hit |
| Workflow stage row | name + chip | name accent (exists `index.css:540`) | outline | none | opens stage detail |
| Breadcrumb | muted link | underline | outline | last = `aria-current` | — |
| Tab (Spec) | muted | text accent | outline | 2 px accent bottom border + `aria-selected` | arrow keys move, Enter/Space not required (automatic activation) |

### 14.4 Table row (`DataTable`)
| State | Spec |
|---|---|
| D | 56 px, bottom hairline |
| H | background `selected-background` at 40 % (today only `.source-table tbody tr:hover`, `index.css:2011`) — keep, but only on rows that have a row-level action |
| F (within) | focus ring on the control, row not focusable |
| running job | row stays 56 px; job text in one line + "Details" button opens drawer |
| E | row shows safe failure copy + Reference; actions Retry |
| Em | `EmptyState` replaces table body (not card-in-card) |

### 14.5 Badges / status
`min-height 22 px`, `font 12 px/16 px`, `white-space:nowrap`, `justify-self:start`; always text; icon optional; tones: neutral, info, success, warning, danger (tokens below). Never stretch to container width (fixes P-025221 stretched pills).

### 14.6 Dialogs and drawers
| Property | Dialog | Drawer (PROPOSED) |
|---|---|---|
| Element | native `<dialog>` via `ModalDialog` (exists) | same wrapper with `variant="drawer"`: right edge, width `min(30rem, 100vw)` |
| Focus | first focusable (or title via `autoFocus`), trap, restore on close (exists) | same |
| Esc / backdrop | close (exists) unless `closeDisabled` | same |
| Scroll | **one** body region; footer sticky; `max-height: calc(100dvh - 2rem)` | full height; header sticky |
| Never | nested scroll lists | — |

### 14.7 Banners
Info (stale), warning, danger; `role="status"` for stale/progress, `role="alert"` for failure; one dismiss-less banner per page (see §12.2).

### 14.8 Progress
| Kind | Element | Spec |
|---|---|---|
| Direct upload | `<progress value max>` + "Upload progress: n%" (exists, S32) | keep |
| Resumable transfer | `<progress>` + `n% · x of y MB · chunk i of N` | PROPOSED (today bytes + "sending chunk 3") |
| Finalization | `<progress>` of validated bytes + "Verifying and storing…" | PROPOSED (today a text line with `_`→space) |
| Conversion | stage list + segmented bar (exists) + `progress.{completed,total,unit}` when present | unknown totals → indeterminate bar, never a made-up percentage |

### 14.9 Upload phase table (fixes FND-17; derived from `LargeSourceUploader.tsx` states)
```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Chosen: file selected
  Chosen --> Uploading: Upload source
  Uploading --> Interrupted: network/page loss, saved session
  Interrupted --> Uploading: Resume upload
  Interrupted --> Idle: Discard partial upload
  Uploading --> Idle: Cancel upload
  Uploading --> Finalizing: all chunks accepted
  Finalizing --> Stored: job succeeded
  Finalizing --> Failed: job failed
  Finalizing --> Cancelled: Cancel (only if API allows)
  Failed --> Chosen: Try again
  Stored --> [*]
```
| Phase | Primary | Secondary | Close dialog | Message |
|---|---|---|---|---|
| Chosen | Upload source | Change file | yes | "{name} · {size} · Direct/Resumable" |
| Uploading | — | Cancel upload | **yes after Continue-in-background (Spec)** | "Uploading {n}%" |
| Interrupted | **Resume upload** | Discard partial upload | yes | "Upload paused at {n}%." |
| **Finalizing** | **none** | none — **no cancellation once finalization begins (owner D-06); the user may leave the screen** | **yes** (non-blocking) | "Verifying and storing your file. You can leave this page." |
| Stored | **Create Dataset Version** (navigates) | Add another file | yes | "Source ready. Upload does not start conversion." (exists, keep) |
| Failed | Try again | — | yes | safe message from allow-list + Reference |
Test: render `LargeSourceUploader` with a saved session in `finalizing` and assert **no** button named "Resume upload".

---

## 15. Responsive Strategy

### 15.1 Strategies compared (Part 5.1)
| # | Strategy | Verdict |
|---|---|---|
| 1 | Always push the workspace | **Rejected below the floor** — today's behaviour; produces 440 px workspaces (P-025200) |
| 2 | Auto-collapse secondary navigation | Used *partially*: first-load default collapsed under 1280 px |
| 3 | Convert panel to overlay | **Chosen** below the floor, with scrim/Esc/focus trap |
| 4 | Compact rail | Chosen only < 640 px (48 px, no labels) |
| 5 | Responsive sheet | Chosen < 640 px (panel = sheet `min(20rem, 100vw − 3rem)`) |
| 6 | Different hierarchy for small screens | Not needed: only three activities; tables become cards by *container* width |

### 15.2 Width model
`workspaceWidth = viewportWidth − railWidth − (mode==='push' ? sidebarWidth : 0) − 2 px borders`
`contentWidth = workspaceWidth − 2 × pagePadding` (24 px ≥ 640, else 16 px)
**Minimum viable content widths** (PROPOSED, each tied to evidence):
| Page type | Min content | Justification |
|---|---|---|
| Reading/forms (Home, Overview, Dataset, Version Overview) | **640 px** | three KPI tiles ≥ 3 × 190 + 2 × 16; create forms 28–40 rem |
| Data table (Sources) in **table layout** | **800 px** | current 7-column layout already wraps "Stored" at ≈ 855 px content (P-025122); compact rows (§23 M4) need ≈ 800 |
| Dialog | 320 px | `body{min-width:320px}` exists |
**Push-mode floor** = 640 + 48 = **688 px workspace**. With rail 56 and default sidebar 280: **1024 px viewport**. This yields the breakpoint **1024 px** (replacing today's arbitrary 928 px, which is 58 rem, source of derivation **UNKNOWN**).
Max sidebar in push mode = `viewport − 56 − 688`; e.g. 1100 px → 356 px; 1280 px → 450 px (capped).

### 15.3 Container-based tables
Add `container-type: inline-size; container-name: workspace` on the page container and use
`@container workspace (max-width: 50rem)` (= 800 px content) to switch `.data-table` to card layout. This replaces the viewport media query at `index.css:2241` for tables, so the layout depends on the space actually available — fixing P-025151…P-025330 regardless of sidebar width. Browser targets (owner D-12): **current stable Edge and Chrome on Windows**. Container queries, `inert` and `dvh` are used **without fallback blocks**; other browsers are unsupported in the first release. Keep `#root { overflow-x: auto }` as the documented safety net (frontend `README.md`: "at narrow viewport widths, the workspace scrolls horizontally").

### 15.4 Worked examples (OBSERVED today vs PROPOSED)
| Viewport | Sidebar | Today workspace → table layout | Proposed workspace → table layout |
|---|---|---|---|
| 1912 | 258 push | 1612 → table | 1596 → table |
| 1280 | 280 push | 960 → table (tight, wraps badges) | 944 → table |
| 1024 | 280 push | 704 → **table squeezed** (needs ≈ 855) | 688 → **cards** (content 640 < 800) |
| 943 | 280 push | 623 → **table squeezed** (P-025151) | overlay → 887 → table (content 839) |
| 930 | 450 push | **440** (P-025200) | overlay → 874 → table |
| 768 | overlay | 728 → cards | 712 → cards |
| 390 | overlay | 350 → cards | 342 → cards |

### 15.5 Viewport classes and defaults (PROPOSED)
| Class | Width | Sidebar default on first visit | Notes |
|---|---|---|---|
| Wide | ≥ 1536 | open, push | page container 82 rem centred |
| Standard desktop | 1280–1535 | open, push | — |
| Narrow desktop / small laptop / tablet landscape | 1024–1279 | **collapsed**, push when opened (max `viewport−744`) | — |
| Split-screen browser (e.g. 960) / tablet portrait | 640–1023 | collapsed; overlay | — |
| Mobile landscape | 640–899 (height < 500) | overlay | dialogs `max-height: calc(100dvh − 1rem)` |
| Mobile portrait | < 640 | overlay sheet, rail 48 px | drawers full screen |
| Short height | height < 600 | — | top bar 48 px; dialog body scrolls, footer sticky; Activity items 44 px tall |

### 15.6 Resize and state continuity (Part 5.5)
| While… | When the viewport changes | Requirement |
|---|---|---|
| sidebar open | mode flips push↔overlay | panel **remains open**; only scrim/focus-trap change; search text and scroll retained (render hidden via `hidden`/`inert`, do not unmount `SessionsView`) |
| a dialog is open | any resize | stays open (native top layer); re-centres; unsaved fields untouched |
| table horizontally scrolled | switches to cards | scroll position is lost (different layout) — acceptable; but selection/focus on a row action is preserved by stable `key` |
| a form has unsaved input | open/close sidebar | no workspace remount (workspace `key` must not depend on sidebar state — add a test) |
| an operation runs | any | jobs/SSE are owned by row components, independent of shell state — add a test that toggling the sidebar does not recreate `EventSource` |

### 15.7 Popovers, menus, dialogs near edges
There are **no custom menus or popovers** today (only native `<select>`, S34); do not build any in this scope. Tooltips use a tiny positioner (flip to the opposite side when < 160 px remain; clamp to 8 px viewport margin). Native `<select>` is left to the browser. Dialogs: width `min(40rem, 100vw − 2rem)`, never wider than viewport (320 px minimum).

---

## 16. Breakpoint and Layout Transition Matrix

| Region | Wide ≥1536 | Standard 1280–1535 | Narrow 1024–1279 | Tablet/split 640–1023 | Mobile <640 |
|---|---|---|---|---|---|
| Top bar | 52 px, full breadcrumb | same | same, breadcrumb middle crumbs collapse to `…` when > 60 % width | same | 2-row layout exists (`≤40rem`): brand+switcher row, breadcrumb row; crumbs show last 2 |
| Activity Bar | 56 px rail | 56 px | 56 px | 56 px | **48 px**, labels hidden |
| Contextual sidebar | push, 240–450 | push, 240–450 | collapsed default; push ≤ `viewport−744` else overlay | overlay + scrim | overlay sheet `min(20rem, 100vw−3rem)` |
| Main workspace | container 82 rem, padding 24 | same | padding 24 | padding 16–24 | padding 16 |
| Right panel / drawer | drawer 30 rem (modal) | same | same | drawer `min(30rem,100vw)` | full screen |
| Tables | table layout | table | table (≥800 content) else cards | cards (container query) | cards |
| Dialogs | 40 rem centred | same | same | `100vw − 2rem` | `100vw − 1rem`, `100dvh − 1rem` |
| Forms | 40 rem max | same | same | full width | full width, 44 px targets |

**Transition behaviour.** (1) Crossing 1024 px with the sidebar open: panel stays open, becomes overlay; scrim fades in ≤ 120 ms; focus stays where it was unless it was inside the panel. (2) Crossing back: scrim removed, panel pushes, workspace reflows; no remount. (3) Container-query card switch happens without remount; row `key`s are stable. (4) Rail 56→48 at 640: icon size unchanged; labels visually hidden but remain the accessible name.
**Reduced motion.** All transitions ≤ 120 ms and disabled under `prefers-reduced-motion: reduce` (today only the spinner is covered, `index.css:1501`).

---

## 17. Design System and Tokens

### 17.1 Verified existing tokens (`index.css:1-45`) and proposed additions
| Group | Existing (CODE-VERIFIED) | Proposed addition / change |
|---|---|---|
| Font | `--font-sans: Inter, "Segoe UI", system-ui, sans-serif` (**unchanged — owner D-10: the existing stack is kept; no webfont is downloaded or added**) | define `--font-mono: ui-monospace, SFMono-Regular, Consolas, monospace` (system fonts only — nothing downloaded; already referenced as `var(--font-mono, monospace)` but **never defined**, `index.css:639,644`) |
| Colour | background `#f4f7fb`, surface `#fff`, text `#172b4d`, muted `#52627a`, border `#dbe2ec`, accent `#2459c4`, accent-hover `#1b469d`, on-accent `#fff`, danger `#a4262c`, notice `#edf4ff`, selected `#e8f0ff`, success `#1e6b45`, warning `#805b12` | `--color-danger-hover: #7f1d22`; `--color-focus-ring: var(--color-accent)`; status tints: `--tone-success-bg #e7f3ec`, `--tone-warning-bg #fbf3e0`, `--tone-danger-bg #fbeaea` (**each pair must be re-measured ≥ 4.5:1 at implementation**) |
| Spacing | `--space-1…8` = 0.25, 0.5, 0.75, 1, 1.25, 1.5, 2 rem (no 7) | add `--space-10: 2.5rem`, `--space-12: 3rem` only if used |
| Type scale | xs .75, sm .875, md 1, lg 1.25, xl 1.75 rem | add `--font-size-2xs: .6875rem` (11 px) for Activity labels; headings: H1 `xl/1.2 700`, H2 `lg/1.3 600`, body `md/1.5`, table `sm/1.4` |
| Radius | sm .25, md .5, lg .75 rem | — |
| Shadow | `--shadow-sm`, `--shadow-overlay` | — |
| Dimensions | `--topbar-h 52`, `--activity-bar-w 40`, sidebar 280/240/450 | **`--activity-bar-w: 56px`**; `--activity-bar-w-compact: 48px`; `--page-max: 82rem`; `--content-min: 40rem`; `--row-h: 3.5rem`; `--control-h: 2.25rem`; `--touch-target: 2.75rem` |
| Z-index | none (overlay sidebar `z-index:5`) | §9.3 |
| Motion | `transition: background-color 120ms ease, border-color 120ms ease` (buttons) | `--motion-fast: 120ms`; `--ease: ease`; zero under reduced-motion |
| Focus | 3 px accent outline, 2 px offset on `button, a, input, [role=separator]` | extend to `textarea, select, summary, [tabindex]:not([tabindex="-1"])` |

### 17.2 Computed contrast (from token values; verify in DevTools)
| Pair | Ratio | Pass |
|---|---|---|
| text `#172b4d` on background `#f4f7fb` | ≈ 13.6 | ✔ |
| muted `#52627a` on surface / background | ≈ 6.2 / 5.7 | ✔ |
| white on accent `#2459c4` | ≈ 6.4 | ✔ |
| white on accent-hover `#1b469d` | ≈ 8.7 | ✔ |
| accent on selected `#e8f0ff` | ≈ 5.5 | ✔ |
| accent-hover on selected | ≈ 7.6 | ✔ |
| danger `#a4262c` on white | ≈ 7.3 | ✔ |
| success `#1e6b45` / warning `#805b12` on white | ≈ 6.5 / 6.1 | ✔ |
| **navy `#172b4d` on accent-hover `#1b469d` (today's hover)** | **≈ 1.6** | ✘ (FND-08) |

### 17.3 Component specification summary
Buttons §14.1 · Fields §14.2 · Navigation §14.3 · Tables §14.4 · Badges §14.5 · Dialogs/drawers §14.6 · Banners §14.7 · Progress §14.8. Components that duplicate function and must be unified: three "stale" banner implementations (`QueryBoundary`, Workflow rail, Overview) → one `SyncNotice`; two byte formatters (`SourceTable.formatSize`, `SourceIntakeDialog.formatBytes`) + `lib/format.ts` → one; three table styles using `.source-table` → one `DataTable` class with `data-label` enforced.

---

## 18. Accessibility Requirements (WCAG 2.2 AA target)

| # | Requirement | Current | Action |
|---|---|---|---|
| 1 | 2.4.1 Bypass blocks | no skip link (CODE-VERIFIED grep) | add "Skip to main content" |
| 2 | 2.4.3/3.2.x Focus on navigation | no focus move on route change; `main` is `tabIndex=-1` but unused | focus H1 after route change |
| 3 | 1.4.3 / 1.4.11 contrast | hover state ≈ 1.6:1; disabled inactive controls exempt | §14.1, §17.2 |
| 4 | 2.4.7 / 2.4.11 focus visible/not obscured | strong ring on button/a/input; textarea/select default | extend rule; ensure sticky headers don't obscure focused rows (`scroll-padding-top`) |
| 5 | 4.1.2 name/role/value | icon buttons have `aria-label` (Activity, close); Activity uses both pressed+expanded | single `aria-pressed` |
| 6 | 1.3.1 info & relationships | schema region labelled (`role=region`, `aria-label`) ✔; card-mode cells lose header association (`display:block` + `::before`) | keep `data-label` mirrored in `aria-label` only if a screen reader loses the header (test with NVDA/VoiceOver — **UNKNOWN**) |
| 7 | 2.5.8 target size (min 24×24) | buttons ≥ 36 px; Activity items ≥ 50×40; resize handle 8 px wide (pointer alternative exists via keyboard) | handle meets exception (keyboard equivalent) |
| 8 | 1.4.4 / 1.4.10 reflow/zoom | `body{min-width:320px}`; horizontal scroll possible at 400 % | verify at 320 CSS px with table cards |
| 9 | 3.3.1/3.3.3 errors | `role="alert"` on form errors ✔ (CODE-VERIFIED `CreateSessionForm`) ; native bubble elsewhere | inline messages |
| 10 | 4.1.3 status messages | `LiveRegion` used for some updates; stale/progress changes not all announced | one polite region; throttle |
| 11 | 2.3.3 reduced motion | only spinner | tokenised motion |
| 12 | Dialogs | native `<dialog>`, labelled, Esc, focus restore ✔ | keep; add `aria-describedby` where body is descriptive |
| 13 | Tables | real `<table>`, `<th scope>`; schema scroller focusable ✔; `<pre>` profile not labelled | profile table replaces `<pre>` |
| 14 | Tooltips (1.4.13) | native `title` | custom tooltip must be dismissable (Esc), hoverable, persistent |
| 15 | Language/direction | Arabic names render (S02 sidebar) but `dir="auto"` not set | add on user-entered names |
**Testing:** keyboard-only script for each flow in §8; NVDA + Chromium and VoiceOver + Safari spot-checks (manual); automated checks via the existing Testing Library `getByRole` queries (no new dependency); adding `axe-core`/`vitest-axe` is a **decision for the owner** (new devDependency, §26 R-06).

---

## 19. Frontend Component Architecture

### 19.1 Principles
Keep the existing structure (`app/` shell, `features/*`, `components/*`, `api/*`). Add new components only where §5 proves duplication or a missing primitive. No UI library, no CSS framework, no new runtime dependency.

### 19.2 Target hierarchy
```mermaid
flowchart TB
  AppShell --> SkipLink
  AppShell --> ShellLayoutProvider
  ShellLayoutProvider --> TopBar
  TopBar --> Breadcrumbs
  TopBar --> SessionSwitcher
  ShellLayoutProvider --> ActivityBar
  ActivityBar --> ActivityButton --> Tooltip
  ShellLayoutProvider --> Sidebar
  Sidebar --> SidebarScrim
  Sidebar --> SessionsView --> ProjectList
  Sidebar --> DataView
  Sidebar --> WorkflowView --> WorkflowStepper
  ShellLayoutProvider --> Workspace["main#main-content > Page"]
  Workspace --> HomePage --> ProjectList
  Workspace --> SourcesPage --> DataTable
  Workspace --> VersionPage --> Tabs --> VersionOverview
  Tabs --> SchemaTable
  Tabs --> ProfileView
  Tabs --> VersionPlanner
  SourcesPage --> JobDrawer
  SourcesPage --> SourceDrawer
  Workspace --> SyncNotice
```

### 19.3 Responsibilities
| Component | New? | Responsibility | Props / events | Shell or feature |
|---|---|---|---|---|
| `SkipLink` | new | first tab stop; jumps to `#main-content` | none | shell |
| `Breadcrumbs` | extract from `TopBar.tsx` | build crumbs from route + names | `crumbs: {label, to?}[]` | shell |
| `useViewportClass` | new hook | `"wide" \| "standard" \| "narrow" \| "overlay"` via `matchMedia`/`useSyncExternalStore` | returns class | shell |
| `ShellLayoutProvider` | modify | + `sidebarMode`, clamp, `searchTerm` memory | context value | shell |
| `Sidebar` | modify | push/overlay rendering; keeps views mounted (`hidden`) | `mode`, `onClose` | shell |
| `SidebarScrim` | new (inside `Sidebar.tsx`) | click/Esc closes | `onClose` | shell |
| `Tooltip` | new `components/Tooltip.tsx` | §10.4 | `content`, `placement`, `children` | shared |
| `ProjectList` | extract | shared by Sidebar, Home, modal | `projects`, `activeId`, `onSelect?`, `renderActions?` | shared |
| `DataView` | new `app/shell/views/DataView.tsx` | project explorer §6.4 | none (reads route + queries) | shell view |
| `SyncNotice` | new (replaces stale text in `QueryBoundary`) | one banner for several queries | `queries`, `message` | shared |
| `Page` | new thin wrapper | `.page`, status slot, H1 focus on mount | `title`, `description`, `actions`, `children` | shared |
| `DataTable` | new CSS class + tiny helper | enforces `data-label`, container card mode | `columns`, `rows`, `getRowKey` — **or** keep JSX tables and share CSS | shared |
| `ModalDialog` | modify | `variant: "dialog" \| "drawer"` | existing props + `variant` | shared |
| `JobDrawer` | extract from `DatasetVersionProgress.tsx` | stage timeline, reference id, actions | `jobId` | sources feature |
| `SourceDrawer` | replace `DisclosureDialog` use in `SourceTable` | identity, integrity, related jobs/versions | `source` | sources feature |
| `Tabs` | new | accessible tablist bound to hash | `tabs`, `value`, `onChange` | shared |
| `CopyButton` | new | copy + polite announce | `text`, `label` | shared |
| `VersionPlanner` | extract from `DatasetVersionPage.tsx` | owns `intent` state and mutation → stops page re-render | `datasetId`, `versionId`, `workflow` | datasets feature |
| `ProfileView` / `SchemaTable` | extract | memoised, paged | `profile`, `columns` | datasets feature |

### 19.4 Reuse rules
- Server data is read through the existing feature hooks only; no component calls `fetch`.
- Presentation functions (`jobPresentation`, `workflowStatusPresentation`, `projectOverviewPresentation`) remain the single source of status text; any new field (upload phase, plan tool) gets a presentation function with an allow-list and an "unavailable" fallback.
- Components receive **ids and presentation objects**, not raw API payloads, where the payload contains free text.

---

## 20. State Management Architecture

| State kind | Owner | Examples | Survives navigation? | Survives refresh? | Notes / change |
|---|---|---|---|---|---|
| URL / router | React Router | `pid`, `did`, `vid`, `?datasetId=`, **tab hash** (PROPOSED), **drawer `?job=`/`?source=`** (PROPOSED) | n/a | yes | only plain `#name` hashes; no secrets |
| Server state | TanStack Query | projects, sources, datasets, versions, jobs, workflow | cached (30 s `staleTime`, 5 min default `gcTime`) | no | keys in `api/queryKeys.ts`; **do not copy into `useState`** |
| Shell preferences | `ShellLayoutProvider` + `localStorage["xadb.ui.v1"]` | sidebar width, collapsed, activity | yes | yes | add nothing else to storage; overlay-open state is memory-only |
| Shell transient | `ShellLayoutProvider` memory | sidebar search term, overlay open | yes (within session) | no | lift search term so collapse doesn't clear it |
| Derived | hooks | viewport class (`matchMedia`), workspace floor, effective sidebar width | — | — | never stored |
| Component state | React | dialog open, drawer open (URL-backed where shareable), uploader phase, `now` ticker | no | no | |
| Form state | local | create Project/Dataset, intent, upload file | no | no | no autosave; unsaved input survives sidebar/viewport changes (no remount) |
| Long-running operations | server jobs + `EventSource` + polling | conversion, finalization, deletion | yes (server truth) | yes (re-fetched) | UI never keeps its own success flag; terminal state comes from `syncTerminalJob` |

**Staleness policy (fixes FND-13).** `isStale` is *not* a user-facing condition. User-facing "may be out of date" appears only when (a) the last refetch **failed** (`query.isRefetchError`), or (b) `dataUpdatedAt` is older than `3 × refetch cadence` for a *live* query (jobs: 7.5 s; workflow while a job is active: 10 s), or (c) the browser is offline. For passive pages (Overview with no active job) no banner is shown; `refetchOnWindowFocus` already refreshes. Banner text: "Some information may be out of date. Refresh."
**SSE policy (owner D-11).** **No connection cap is introduced before measuring** the supported deployment protocol. Keep one `EventSource` per active job plus the 2.5 s poll as today; M7 first records the protocol (`h2` vs `http/1.1`, DevTools Network › Protocol) and the behaviour with 1/3/6/7 concurrent jobs (`m0-baseline-and-contract-closure.md` §5.3) and only then decides whether any mitigation is justified.
**Cancellation.** Pass the query `signal` into `listProjectDatasets`/`listDatasetVersions` (currently ignored).

---

## 21. Frontend / Backend Contract Matrix

Verified from `backend/openapi/openapi.json` (36 endpoints) and `frontend/src/api/client.ts`. "Invalidation" is the TanStack Query effect (hooks/`querySync.ts`); rows marked ◇ were **skimmed**, so the invalidation list is INFERRED and must be confirmed in M0.

| User action | Component | API | Request → Response | Invalidation | Visible result |
|---|---|---|---|---|---|
| Create Project | `CreateSessionForm` | `POST /projects` | `{name}` (+ idempotency key) → `ProjectOut`; `409` name taken | project lists | navigate `/p/:id`; inline "name already used" |
| Archive / Restore | `SessionManagementModal`, `ArchivedSessionRow` | `PATCH /projects/{pid}` | `{status}` → `ProjectOut` | active + archived lists | row moves lists (S03↔S06) |
| Load Overview | `SessionOverviewPage` | `GET /projects/{pid}`, `GET /projects/{pid}/workflow`, `GET /projects/{pid}/jobs`, `GET …/datasets` | — | — | Next Action, Active Operations, Datasets |
| Add Source (direct) | `SourceUploader` | `POST /projects/{pid}/sources` (via `uploadXhr.ts` — **not read**) | multipart → `SourceOut` | sources, workflow | row appears "Stored" |
| Add Source (resumable) | `LargeSourceUploader` | `POST …/upload-sessions` → `PUT …/chunks/{i}` ×N → `POST …/finalize` → poll `GET …/upload-sessions/{uid}` & job | session/chunk/finalize responses | sources, jobs, workflow | §14.9 |
| Cancel upload session | `LargeSourceUploader` | `POST …/upload-sessions/{uid}/cancel` | — | session query | idle |
| Import by path | `ImportPathDialog` (not read) | `POST …/sources/import-path` | `{path}` → `SourceOut` | sources | **privacy: ensure UI never echoes path back — UNKNOWN** |
| Create Dataset | `DatasetCatalogPage` | `POST …/datasets` | `{name, description?}` | datasets, workflow | list row (S10) |
| Create Dataset Version | `SourceConversionPanel` | `POST …/datasets/{did}/sources/{sid}/conversions` | idempotency key → `JobOut` (202) | jobs, workflow, sources (via `syncTerminalJob` on finish) | row "Waiting for a worker" → running |
| Watch job | `DatasetVersionProgress` | `GET …/jobs/{jid}/events` (SSE) + `GET …/jobs` poll 2.5 s | events → state | `syncTerminalJob` | stage list, "Live updates connected." |
| Cancel job | `SourceConversionPanel` | `POST …/jobs/{jid}/cancel` | — → `JobOut` | jobs | "Cancelled… Source preserved" |
| Retry | same | same create endpoint, same key | — | jobs | row waiting |
| Open Version | `DatasetVersionPage` | `GET …/versions/{vid}`, `GET …/versions/{vid}/workflow` | — → `VersionOut` (+ profile) | — | KPIs, schema, workflow |
| Preview / confirm deletion | `DatasetVersionDeletion` ◇ | `POST …/versions/{vid}/deletion-preview` → `POST …/deletion-operations/{id}/confirm` → `GET …/deletion-operations/{id}` (+ `/events`, `/retry`) | counts, expiry, state | versions, datasets, workflow | S14→S12 |
| Prepare plan (prototype) | `DatasetVersionPage` | `POST …/versions/{vid}/plans` | `{intent}` → plan with `tools[]`, `required_columns` | none | plan list (S17) |
| Source original purge | **no UI** | `POST …/sources/{sid}/original-purge-preview`, `…/source-purge-operations/*` | — | — | not implemented (FND-28) |
| System info / health | `useSystemInfo`, `useBackendStatus` | `GET /system/info`, `GET /health` | — | — | upload limit (48 MB display) and backend status |

**Backend / contract requirements (owner-resolved; details and tests in `m0-baseline-and-contract-closure.md` §3):**
| Id | Decision | Requirement | Frontend until delivered |
|---|---|---|---|
| B-1 | D-03 | Jobs list **newest-first** (`created_at` desc, `id` desc), documented, with limit/truncation rule (BC-1) | defensive `max(created_at, id)` selection |
| B-2 | D-04 | Stage status **`waiting_for_user`** for a stored Source awaiting a Dataset Version; `needs_attention` only for real errors (BC-2) | derive "Waiting for you" from `workflow.next_action` |
| B-3 | D-05 | Published error-code catalogue; sanitised `detail`; `request_id` always present (BC-3, BC-3b) | allow-list by code; Reference with copy; never render `detail` |
| B-4 | D-06 | `409` for cancel while `finalizing` (BC-4) | no Cancel/Resume in `finalizing`; leaving is safe |
| B-5 | D-07 | Existing `received_bytes/expected_size_bytes` and `JobProgress` suffice; confirm `total` and `job_id` guarantees (BC-5) | percentage only when `total > 0 && completed ≤ total`, else indeterminate |
| B-6 | D-08 | **Deferred** (latest-job endpoint) | explicit ordering + client selection |
| B-7 | D-09 | **Integrity state machine** (`unverified/ok/mismatch`, `verified_at`) documented and implemented (BC-6) | label "Not verified yet / Verified / Mismatch"; never "Not checked" |

**Rule:** the frontend never marks success locally; every success message is derived from a response or a refetched resource.

---

## 22. Error, Loading, Empty and Success States

### 22.1 Standard failure panel (every API/operation failure) — PROPOSED
1. **What happened** (operation + stage, from an allow-list keyed by `problem.code` / job `error_code`).
2. **Original Source preserved:** yes / no / unknown (from data; never assumed).
3. **Dataset Version created:** yes / no.
4. **You can retry:** from `problem.retryable`.
5. **Next step** sentence.
6. **Reference:** `request_id` (copyable). Never `detail`, `context`, paths, SQL or stack text. Unknown code → "Something went wrong" + Reference.
A 5 s timeout never replaces a spinner by a blank: every `QueryBoundary` ends in data, empty, or the failure panel (retry ≤ 2 already configured, `queryClient.ts`).

### 22.2 Per-surface matrix
| Surface | Initial load | Background refresh | Empty | Validation | API error | Partial failure | Retry | Blockers / disabled | Success |
|---|---|---|---|---|---|---|---|---|---|
| Home | skeleton list | silent | "Create your first Project" | inline name error | failure panel | archived list fails → panel only for that block | Retry button | — | navigate to Overview |
| Switcher | rows spinner | silent | "No active Projects" | — | inline per-row | — | per row | Archive disabled while pending | row moves |
| Overview | per-card skeleton | `SyncNotice` only on failure | Next Action: "Add the first Source" (S45) | — | card-level failure, others still render (exists) | one card failed ≠ page failed | per card | — | cards update |
| Sources | 5 skeleton rows | silent; job rows live | uploader as empty state | file type/size inline | failure panel in row/panel | upload ok, conversion fail → row shows Source stored + conversion failed | Retry conversion | Dataset target required (S40) with inline Create Dataset | "Source ready" (S27 older) |
| Upload | — | progress | — | type/size error before upload | safe message + Reference | transfer ok, finalize fail → "Transfer complete; verification failed" + Try again | Resume/Try again | §14.9 | Stored |
| Datasets | skeleton | silent | "No Datasets yet" (exists S37) | name required/duplicate inline | panel | — | Retry | — | row appears |
| Dataset | skeleton | silent | "No Versions yet" (exists S35) | — | panel | version list fail only | Retry | — | — |
| Version | tab skeleton | `SyncNotice` | n/a | intent required | per-tab panel | profile fails but schema ok → tab-level | Retry per tab | planner gated by readiness | plan shown |
| Delete flow | preview spinner | polling | — | checkbox gate | safe message | "Deletion in progress — waiting for writer to stop" (exists S13) | retry cleanup (exists API) | confirm disabled until preview valid and checkbox ticked; preview expiry shown (exists) | "Dataset Version removed" (S12) |
| Workflow rail/stage | skeleton chips | `SyncNotice` | "Select a Project" (S04) | — | panel | — | Refresh | stage "Not available yet" | chips update |

**Live-update fallback.** If SSE errors, rows show "Updating every few seconds" and keep polling; the UI must never leave "Live updates connected." after a disconnect (**UNKNOWN** whether current code clears it; add test).

---

## 23. Implementation Roadmap

Order chosen to minimise rework: tokens → shell → truthfulness → tables/drawers → Version page → navigator → performance → accessibility. Each milestone is independently shippable, keeps existing tests green, and adds the tests listed.

### M0 — Baselines and decisions (no code)
- **Objective:** replace remaining UNKNOWNs.
- **Tasks:** (1) capture baseline screenshots per §25.2; (2) record performance baselines §25.5; (3) answer B-1…B-6, supported-browser policy (container queries), Inter availability; (4) owner decisions R-06 (axe devDependency), R-07 (Playwright devDependency vs manual visual QA); (5) read the "skimmed/not read" files in §3.4 and update §21.
- **Acceptance:** §26 open questions each have an answer or an explicit "accepted risk". **Out of scope:** any source change.
- **Status (2026-12-15):** code-side closure complete — see `docs/ui-ux/m0-baseline-and-contract-closure.md` (decisions D-01…D-19, contract items BC-1…BC-6, `ImportPathDialog` inspection, owner capture protocol C-01…C-14). Pending: owner baseline captures and backend confirmations.

### M1 — Foundations (CSS + trivial TSX)
- **Objective / result:** every control readable in every state; consistent left edge, top-aligned pages; consistent form controls.
- **Files:** `src/index.css`; page root class names only if needed.
- **Tasks (order):** (1) define missing tokens (§17); (2) fix `.button`/`.icon-button`/`.button--danger` hover and active (FND-08); (3) extend focus rule to `textarea, select, summary` and style `textarea, select` (`font: inherit`, borders, height) (FND-09); (4) remove `margin-block:auto`, add `.page` container, unify `--page-max` (FND-04); (5) global link styling (§12.6); (6) cursor `progress` for busy buttons; (7) `100dvh`; (8) reduced-motion block for all transitions.
- **Tests:** unit tests unchanged; add a stylesheet-lint test (read `index.css`, assert no `.button:hover` without a colour rule, no `margin-block: auto` on `.app-shell__workspace > *`) — cheap guard against regression; manual visual QA §25.2.
- **Acceptance:** FND-04/08/09 acceptance in §25.1. **Out of scope:** layout changes to shell, tables.

### M2 — Shell and navigation
- **Objective / result:** wrong breadcrumb fixed; readable Activity Bar with tooltips; sidebar never crushes the workspace; Project list always reachable.
- **Files:** `app/shell/{AppShell,TopBar,ActivityBar,ActivityButton,Sidebar,SidebarResizeHandle,ShellLayoutProvider,SessionsView,SessionManagementModal}.tsx`, new `useViewportClass.ts`, `components/Tooltip.tsx`, `features/home/HomePage.tsx`, `index.css`.
- **Tasks:** Breadcrumbs with names (no new requests); Activity Bar 56 px/no-wrap labels; single `aria-pressed`; Tooltip; push/overlay modes with scrim, Esc, `inert`, focus return; viewport-aware clamp; keep views mounted; double-click reset; search fixes (autocomplete off, one clear, hover row, "Load more"); Home Active Projects list; skip link; route-change focus.
- **Backend:** none. **Tests:** TopBar route→label table; overlay Esc/scrim/focus; sidebar toggle doesn't remount workspace or recreate `EventSource`; Home lists Projects; skip link first tab stop.
- **Acceptance:** FND-01/02/03/05(shell)/07/10/11/12/26. **Out of scope:** Data navigator.

### M3 — Status truthfulness and safe errors
- **Objective / result:** banners only when something is actually wrong; uploader shows only valid actions; every failure shows Reference, not server text.
- **Files:** `components/{QueryBoundary,ErrorPanel}.tsx`, new `SyncNotice`, `features/projects/SessionOverviewPage.tsx`, `app/WorkflowStepper.tsx`, `features/sources/{LargeSourceUploader,SourceIntakeDialog,SourceConversionPanel}.tsx`, `api/errors.ts`.
- **Tasks:** SyncNotice + staleness policy (§20); merge Overview banners; project rail label "Profile" → "Extended Profile"; derive "Waiting for you" from `workflow.next_action` (BC-2); integrity labels per BC-6; uploader phase gating (§14.9); finalization progress text via presentation (no `replaceAll`); problem-code allow-list + `request_id`; select the latest job by `(created_at, id)` regardless of array order (BC-1); no Cancel/Resume in `finalizing` (BC-4); `getApiErrorMessage` becomes the single allow-list choke point (BC-3) and `ImportPathDialog` shows labels only + client path guard (IP-5/IP-6).
- **Tests:** finalizing session ⇒ no "Resume upload"; stale banner absent at `isStale` but present at refetch error; privacy test injecting `detail: "C:\\Users\\x\\a.csv SELECT 1 Traceback"` ⇒ not in DOM/title/aria/clipboard.
- **Acceptance:** FND-13/14/15/17(a,b)/23/27. **Out of scope:** upload redesign, new copy for every page.

### M4 — Tables, drawers and upload UX
- **Objective / result:** tables never break; job and source details open in a drawer; upload communicates progress and next step.
- **Files:** `index.css`, `components/ModalDialog.tsx` (variant), `features/sources/{SourcesPage,SourceTable,SourceIntakeDialog,SourceUploader,LargeSourceUploader,DatasetVersionProgress}.tsx`, new `JobDrawer`, `SourceDrawer`, `features/datasets/{DatasetPage,DatasetCatalogPage}.tsx`, `ProjectDatasetsTable`, `lib/format.ts`.
- **Tasks:** `DataTable` CSS + container query + enforced `data-label` on all tables; compact 56 px Sources row; Job drawer (reuse stage list; one scroll region); Source drawer (filename title, local time, copy hash); show accepted formats and limit; percentage and MB for resumable; Close allowed after transfer; "Create Dataset Version" button in Stored state; unify byte/date formatters; label "Create another version".
- **Tests:** every `<td>` in `.data-table` has `data-label` (DOM test); drawer focus return; 50/500-row fixtures; SSE not recreated when row re-renders.
- **Acceptance:** FND-05(table)/06/16/18/19/17(c–f). **Out of scope:** drag-and-drop upload (optional later), multi-file upload (backend support **UNKNOWN**).

### M5 — Dataset Version page
- **Objective / result:** tabbed page; readable profile; planner cannot slow the page or imply readiness.
- **Files:** `features/datasets/DatasetVersionPage.tsx` (split), new `VersionPlanner`, `ProfileView`, `SchemaTable`, `Tabs`, `CopyButton`, `DatasetVersionDeletion.tsx` (placement).
- **Tasks:** hash tabs Overview/Schema/Profile/Plan; formatted sizes; collapsible Integrity details with copy; Profile table (column, type, null %, distinct with "≈" + Approximate chip, min/max/mean) with raw JSON demoted to a lazy `<details>`; internal column ids hidden; planner shows readiness reason, presents tool names via an allow-list; delete action moved to Overview tab "Danger zone" (keep dialog unchanged).
- **Tests:** accuracy labels preserved; planner typing doesn't re-render `SchemaTable` (render-count spy); tab keyboard behaviour; `getByRole('tab')`.
- **Acceptance:** FND-20/21/22/25(a). **Out of scope:** charts, Preview/Quality/Lineage.

### M6 — Data navigator (optional, after M2)
- **Objective / result:** direct navigation to Sources, Datasets and Versions from the sidebar.
- **Files:** `activityRegistry.ts`, new `DataView.tsx`, `ActivityBar`, CSS. **Backend:** none (existing list endpoints). **Tests:** lazy Versions fetch on expand; keyboard disclosure. **Acceptance:** §6.1 journey 10 in ≤ 2 actions from any page.

### M7 — Measured performance
- **Objective / result:** only changes justified by M0 baselines.
- **Tasks:** SSE: measure the supported deployment protocol first and act only if stalls are measured (D-11); memoised rows/`useMemo` for derived presentation; abort signals; per-query `staleTime`; bundle split (`React.lazy` for Version page, Dataset pages) **only if** the production build shows a main chunk worth splitting.
- **Acceptance:** ≥ 20 % improvement beyond noise on the targeted metric, else revert (§25.5).

### M8 — Accessibility pass
- **Tasks:** §18 items not closed earlier; screen-reader walkthroughs; contrast audit script; add **axe as a dev-only dependency (approved, D-02)**. **Acceptance:** §25.4 checklist passes.

**Global out-of-scope (all milestones):** Agent/Planner configuration UI, LLM calls, Data Science screens, workflow canvas, dark theme, multi-file upload, source-purge UI, backend changes beyond B-1…B-6.

---

## 24. Exact File-Level Change Plan

All paths relative to `frontend/src/`; every existing path below was **verified to exist** in the supplied archive. New files are listed only where §19 justifies them. Type: **P** presentational · **B** behavioural · **A** architectural · **C** contract-related.

| File | Change | FND | Type | Milestone |
|---|---|---|---|---|
| `index.css` | tokens; hover/active/focus for `.button`, `.icon-button`, `.button--danger`; `textarea`/`select` rules + focus; remove `.app-shell__workspace > * {margin-block:auto}`; `.page` container; link styles; `.data-table` + container query; Activity Bar 56 px; overlay scrim; `100dvh`; reduced-motion; define `--font-mono` | 01, 04, 05, 08, 09, 10, 26 | P | M1, M2, M4 |
| `app/shell/AppShell.tsx` | add `SkipLink`; focus H1 on route change | 26 | B | M2 |
| `app/shell/TopBar.tsx` | extract `Breadcrumbs`; dataset/version names via existing hooks; remove generic "Dataset Version" | 02 | B | M2 |
| `app/shell/ActivityBar.tsx`, `ActivityButton.tsx` | 56 px, no-wrap labels, single `aria-pressed`, `Tooltip`; `aria-disabled` + explanation tooltip for unavailable items (D-16); fallback when persisted `activityId` is hidden | 01, 11 | B/P | M2 |
| `app/shell/activityRegistry.ts` | add `data` activity (M6) | 03 | B | M6 |
| `app/shell/ShellLayoutProvider.tsx` | `sidebarMode`, viewport-aware clamp (do not overwrite stored width), memory-only `searchTerm`/`overlayOpen` | 05, 07, 12 | A | M2 |
| `app/shell/Sidebar.tsx` | push/overlay rendering, scrim, Esc, `inert` on `main`, keep views mounted (`hidden`) | 05 | B | M2 |
| `app/shell/SidebarResizeHandle.tsx` | double-click reset; disable in overlay | 07 | B | M2 |
| `app/shell/views/SessionsView.tsx` | `autoComplete="off"`; single clear; row hover; "Load more" with existing cursor; shared `ProjectList` | 10, 12 | B | M2 |
| `app/shell/SessionManagementModal.tsx` | shared `ProjectList`; Esc cancels confirm first | 10 | B | M2 |
| `app/shell/views/DataView.tsx` (**new**) | explorer view | 03 | B | M6 |
| `app/shell/useViewportClass.ts` (**new**) | `matchMedia` store | 05 | A | M2 |
| `components/Tooltip.tsx` (**new**) | §10.4 | 11 | B | M2 |
| `components/QueryBoundary.tsx` | replace `isStale` banner with `SyncNotice` policy (§20) | 13 | B | M3 |
| `components/SyncNotice.tsx` (**new**) | one banner for many queries | 13 | B | M3 |
| `components/ErrorPanel.tsx` | add Reference row; never print `detail` | 23 | B | M3 |
| `components/ModalDialog.tsx` | `variant="drawer"`; single scroll region | 19 | A | M4 |
| `components/DisclosureDialog.tsx` | `title` can include object name; or retire for drawers | 18 | B | M4 |
| `components/Tabs.tsx`, `CopyButton.tsx`, `Page.tsx` (**new**) | §19.3 | 21, 18 | B | M4–M5 |
| `api/errors.ts` | code→copy allow-list; expose `requestId`; no `statusText` in messages | 23 | C | M3 |
| `app/queryClient.ts` | unchanged `staleTime`; document policy; optional per-query overrides | 13, 25 | B | M3/M7 |
| `features/home/HomePage.tsx` | Active Projects table; keep archived panel | 03 | B | M2 |
| `features/home/CreateSessionForm.tsx` | inline validation (`noValidate`), `max-width` | 24 | B | M2 |
| `features/projects/SessionOverviewPage.tsx` | single `SyncNotice`; Next Action never dead-ends; Active Operations job label (no raw id) | 13, 16, 18 | B | M3 |
| `features/projects/ActiveOperations.tsx` | replace `Job {id}` with source/dataset name + Reference | 16 | P | M3 |
| `app/WorkflowStepper.tsx` | stage detail navigation (or drawer) instead of modal; rename "Profile" label to "Extended Profile"; derive "Waiting for you" from `next_action` (BC-2, D-04); counters non-zero-first | 14, 15, 19 | B | M3/M4 |
| `features/workflowStatusPresentation.ts` | optional `waiting_for_user` mapping at project level | 14 | B | M3 |
| `features/sources/LargeSourceUploader.tsx` | phase-gated controls (§14.9); percent/MB; finalization via presentation; no `replaceAll("_"," ")`; no raw `error_code` in UI | 16, 17 | B | M3/M4 |
| `features/sources/SourceIntakeDialog.tsx` | non-blocking close after transfer; list accepted formats from `accept` constant; one byte formatter | 17 | B | M4 |
| `features/sources/SourceUploader.tsx` | share progress/format code | 17 | B | M4 |
| `features/sources/SourceTable.tsx` | 56 px row; Source drawer; local-time `formatDateTime`; verb unification | 12, 16, 18 | B | M4 |
| `features/sources/SourceConversionPanel.tsx` | newest-first selection (B-1) or sort by `created_at`; "Create another version" | 27 | C/B | M3 |
| `features/sources/DatasetVersionProgress.tsx` | extract `JobDrawer`; `useJobEvents` with concurrency cap; clear "Live" text on disconnect | 19, 25 | A | M4/M7 |
| `features/datasets/DatasetPage.tsx`, `DatasetCatalogPage.tsx`, `projects/ProjectDatasetsTable.tsx` | `data-label` on every `<td>`; `.data-table` | 06 | P | M4 |
| `features/datasets/DatasetVersionPage.tsx` | split into tabs and components; stop recomputing profile JSON per keystroke; format size; hide internal ids | 20, 21, 22, 25 | A | M5 |
| `features/datasets/DatasetVersionDeletion.tsx` | relocate trigger to "Danger zone"; no change to the dialog flow | 20 | P | M5 |
| `lib/format.ts` | add `formatDateTime`, `formatCount`, reuse `formatBytes` everywhere | 16 | B | M4 |
| `api/client.ts` | `signal` forwarding for datasets/versions lists (already supported by `apiRequest`; verify) | 25 | B | M7 |
**Tests** live beside sources (`*.test.tsx`, 36 files today): extend `app/shell/{TopBar,ActivityBar,ShellLayoutProvider,SidebarResizeHandle}.test.tsx`, `app/WorkflowStepper.test.tsx`, `components/QueryBoundary.test.tsx`; add tests next to each new component.

---

## 25. Testing and Acceptance Criteria

### 25.1 Acceptance criteria per finding (observable)
| FND | Acceptance |
|---|---|
| 01 | At 100 % zoom the label "Workflow" renders on one line inside the Activity Bar; label font ≥ 11 px |
| 02 | Route→crumb table in §6.3 passes; Datasets list never shows "Dataset Version" |
| 03 | With the sidebar collapsed, Home still lists active Projects; "Create Project" appears once per page |
| 04 | H1 `getBoundingClientRect().top` is within ±2 px on Overview, Sources, Datasets, Dataset, Version at 1280 px; left edge identical across routes |
| 05 | At each viewport in §25.2 with sidebar open, content width ≥ 640 px *or* sidebar is overlay with scrim; Esc/scrim/route change close overlay; focus returns to Activity item |
| 06 | Every `<td>` inside `.data-table` has a non-empty `data-label` (DOM test) |
| 08 | In states D/H/F/A, text/glyph contrast ≥ 4.5:1 (text) or 3:1 (icon) for primary, secondary, danger, icon buttons; "×" visible on hover |
| 09 | Input, textarea and select share ring colour, width and offset; textarea font family equals input font family |
| 10 | Project rows show hover background; `aria-current` on active |
| 12 | Autofill popup does not appear; exactly one clear control; caption appears only when more than one page exists |
| 13 | After 60 s idle with healthy responses no stale banner is shown; a failed refetch shows exactly one banner; mounting the banner changes layout shift < 0.02 |
| 14 | Project rail never shows "Needs attention" unless the backend status is `failed`/`needs_attention` **and** a reason is present; "Waiting for you" reachable when flagged |
| 15 | Project rail and Version page use the same terms: "Baseline Profile" vs "Extended Profile" |
| 16 | No ULID, `column_*`, `tool_id`, raw ISO timestamp or `bytes` in primary text (grep + DOM test); IDs only under "Reference" with copy |
| 17 | `finalizing` ⇒ no "Resume upload"; Close enabled after transfer completes; percentage visible for resumable transfer; accepted formats listed |
| 23 | Privacy test (M3) passes; every failure panel shows Reference and no `detail` |
| 21/22 | Tabs by hash; keyboard arrow navigation; profile column table shows exact/approximate labels; planner shows readiness reason; typing in intent does not re-render schema table (render-count spy) |
| 25 | measured improvement per §25.5 or revert |
| 26 | skip link first tab stop; route change moves focus to H1 |

### 25.2 Visual and responsive testing
**Viewport matrix (CSS px):** 1912×948 (owner's observed), 1536×864, 1280×800, 1100×768, **1024×768**, 960×1080 (split-screen), **943×988, 930×985** (reproduce `P-025122`/`P-025200`), 768×1024, 667×375 (landscape phone, short), 390×844, 320×568.
**State matrix per viewport:** sidebar {collapsed, open default 280, open 450, overlay open}; Activity item {Projects, Workflow, Data}; page {Home, Overview, Sources (empty, 1 row, 50 rows, running, failed, cancelled), Datasets, Dataset (0/2 versions), Version (7/95/500 columns)}; dialogs {switcher, archive confirm, upload (chosen/uploading/finalizing/stored), stage/Job drawer, delete}; banners {none, stale}.
**Synthetic data only.** Create Projects/Datasets with fake names including a 120-character name and Arabic/mixed-direction names; use generated CSVs (Faker-style columns, 1 KB – 60 MB); **never** use the protected telemetry CSV or real user datasets.
**Process:** capture `before` (M0) and `after` per milestone, file names `<page>__<state>__<viewport>__before|after.png`, side-by-side review against §25.1; any horizontal page scroll, overlapped text, character-per-line wrapping, nested scrollbar or clipped control blocks the milestone.
**Tooling decision (R-07):** repo has Vitest + jsdom only (no browser test runner). jsdom cannot evaluate `:hover`, container queries or layout. Options: (a) manual QA with the matrix above (no dependency; recommended default), (b) add Playwright as a devDependency for screenshot diffs (needs owner approval). Until decided, CSS behaviours are guarded by stylesheet-lint tests (§23 M1) and manual QA.

### 25.3 Interaction testing (Vitest + Testing Library unless noted)
Hover/active (manual or Playwright) · focus order and `focus-visible` (manual) · click, toggle, Escape, outside click for overlay sidebar and dialogs (RTL `userEvent`) · keyboard navigation of Activity Bar, tabs, resize handle (extend `SidebarResizeHandle.test.tsx`) · tooltip appears on focus and Esc dismisses (RTL with fake timers) · dialogs: focus trap and restore (already covered by `ModalDialog` — keep) · **unsaved forms** survive sidebar toggle and viewport class change (render form, toggle context, assert value) · navigation: route change moves focus to H1, breadcrumb labels per route.

### 25.4 Accessibility testing
Keyboard-only run of each journey in §8 · NVDA+Chromium and VoiceOver+Safari smoke checks: Activity Bar names/states, dialog announcement, table in card mode, live-region announcements · contrast script over token pairs (§17.2) · zoom 200 %/400 % and 320 px reflow · reduced motion · optional automated `axe` (R-06). Checklist = §18 table rows 1–15.

### 25.5 Performance validation (measure before changing — §23 M7)
| Metric | Method | Synthetic size | Limit |
|---|---|---|---|
| Initial route load | production build + `vite preview`, DevTools Performance (cold, cache off), LCP | empty / 1 Project / 50 Sources | single machine; report median of ≥ 3 |
| Re-render cost on typing | React Profiler on Version page while typing 30 characters | 14, 95, 500 columns | Profiler overhead; compare relative |
| Sources row updates | Profiler during one running job for 60 s | 1 vs 20 visible rows | — |
| Network requests | Network panel, requests/min on Sources & Overview with 0, 1, 7 running jobs; count open `EventSource` | 7 concurrent jobs | proxy protocol (HTTP/1.1 vs HTTP/2) affects connection limits (UNKNOWN in prod) |
| Memory | heap snapshot before/after 10 min of events | 200 events/job | Chromium-only |
| Bundle | `vite build` chunk report (gzip) | — | no new tooling |
A change ships only if it beats noise; otherwise reverted.

### 25.6 Functional (no simulated success)
Existing mocking style is retained. Add tests asserting: success copy ("Source ready", "Dataset Version created") appears **only after** the mocked response; failures render the allow-list copy; cancel/retry reflect the next fetched job state; no local optimistic "completed" flags exist (grep for `useState` holding job status).

---

## 26. Risk Register and Unresolved Questions

### 26.1 Risks
| ID | Risk | Likelihood / impact | Mitigation |
|---|---|---|---|
| R-01 | Overlay sidebar (`inert`, focus trap) introduces focus bugs | M / M | small component, tests in §25.3, keep existing `ModalDialog` patterns |
| R-02 | Container queries unsupported in a required browser | L / M | `@supports` fallback to existing media rule; confirm browser policy (Q-05) |
| R-03 | Single 2323-line stylesheet causes cascade side-effects | M / M | milestone-sized CSS diffs, stylesheet-lint tests, screenshot QA; optional later split into files by region |
| R-04 | Backend answers B-1…B-6 change scope | M / M | client-side fallbacks noted per milestone |
| R-05 | Server `detail` leaks sensitive text before B-3 | unknown / **high** | M3 allow-list renders no `detail`; privacy test |
| R-06 | Adding `axe` is a new devDependency | — | **approved (D-02), dev-only, introduced in M8** |
| R-07 | Visual regression tooling (Playwright) | — | **deferred (D-02)**; manual viewport/interaction matrix + existing tests |
| R-08 | Keeping sidebar views mounted triggers hidden queries | M / L | pass `enabled: !hidden`; test request counts |
| R-09 | Custom tooltip regresses accessibility | M / M | WCAG 1.4.13 tests; keep `aria-label` names |
| R-10 | Renaming "Profile" stage label confuses with docs/backend | L / L | copy-only change; stage keys unchanged |
| R-11 | Single-machine, 100 %-zoom screenshot set | M / L | re-capture under the §25.2 matrix in M0 |
| R-12 | Removing in-page back links before breadcrumb names ship strands keyboard users | L / M | same milestone, same PR |
| R-13 | Splitting Version page raises file count and test churn | M / L | keep presentation functions untouched; move code, don't rewrite |

### 26.2 Unresolved questions (minimum evidence to resolve)
| ID | Question | Evidence needed |
|---|---|---|
| Q-01 | What does "Integrity: Not checked" mean after a completed "Verify Source integrity" stage, and can the API return `verified`? | backend `SourceOut.integrity_status` semantics |
| Q-02 | Which font actually renders (Inter vs Segoe UI)? | computed style in DevTools |
| Q-03 | Is the production proxy HTTP/2 (SSE connection limit)? | deployment config |
| Q-04 | Can an upload session be cancelled while finalizing? (B-4) | backend |
| Q-05 | Supported browsers (container queries, `inert`, `dvh`) | owner policy |
| Q-06 | Does the resize handle show `col-resize` and behave under drag? | one capture/video |
| Q-07 | Why did sidebar width differ between `P-025251` and `P-025258`? | re-capture / drag log |
| Q-08 | Will multi-file upload be supported? | owner/backend roadmap |
| Q-09 | Is a Source-purge UI required (endpoints exist)? | owner |
| Q-10 | May the *active* Project be archived (switcher offers it)? | backend rule |
| Q-11 | Is the Workflow Activity button `disabled` or `aria-disabled` when no Project is open (S01/S04)? | one DOM inspection |
| Q-12 | Does `ImportPathDialog` or any message echo local paths? (**not read**) | read file |
| Q-13 | Owner decision: add the **Data** activity (M6) or keep two activities? | owner |
| Q-14 | Is the Plan prototype intended to stay on every Version page? | owner |

---

## 27. Evidence and Decision Traceability

### 27.1 Critical technical decisions (Part 10)
| # | Decision | Current | Issue | Recommended | Reasoning | Alternatives / trade-offs | Acceptance |
|---|---|---|---|---|---|---|---|
| 1 | Main sidebar architecture | push-only >928 px; overlay ≤928 px without scrim | crushes workspace; overlay unsafe | push/overlay by **workspace floor** (§15.2) | derived from content minima, not an arbitrary width | always-overlay (loses side-by-side on wide screens) | §25.1 FND-05 |
| 2 | Activity Bar architecture | 40 px, 2 items, toggles panel | label wrap; no direct nav | 56 px, 3 items, same toggle semantics | keeps the product's Activity model | icon-only 40 px (loses labels, worse for new users) | FND-01 |
| 3 | Contextual panel behaviour | per-activity view; collapsed unmounts | state loss; no Data nav | keep views mounted hidden; add Data view | continuity (Part 5.5) | unmount + persist state (more code) | §15.6 |
| 4 | Resizing and persistence | width/collapse/activity in `localStorage` | not viewport-aware | clamp at render, never overwrite stored preference | preserves user choice across monitors | clamp-and-save (loses preference) | M2 tests |
| 5 | Workspace minimum width | none | 440 px possible | 688 px (640 content + 48 padding) | three KPI tiles + forms | 560 (tighter) | FND-05 |
| 6 | Breakpoint selection | 640 px, 928 px | arbitrary | 1024 px shell; 800 px content for tables (container) | §15.2 arithmetic | 1280 shell (wastes space on laptops) | §25.2 matrix |
| 7 | Overlays/drawers | none (dialogs only) | dialogs hold long lists | drawer variant of native dialog | reuses tested focus handling | custom drawer (more a11y risk) | M4 |
| 8 | Navigation & routes | 6 routes; labels wrong | dead ends | add names to crumbs, Data view; keep routes | no route changes needed | new `/datasets/:did/versions` list route (unnecessary) | FND-02/03 |
| 9 | Page hierarchy & breadcrumbs | in-page back links + wrong crumbs | duplicate, wrong | breadcrumbs only | one navigation system | keep both (redundant) | §6.3 |
| 10 | Table responsiveness | viewport media query | breaks at 930–943 px | container query + `data-label` | depends on available width | JS ResizeObserver (more code) | FND-06 |
| 11 | Modal/popover positioning | native `<dialog>`; native `<select>` | none custom | keep native; tooltip positioner only | fewer moving parts | popover library (new dependency) | §15.7 |
| 12 | Long-running feedback | stage list, status text, SSE + poll | long stages opaque; SSE per job | keep, add sub-progress when present; cap SSE at 3 | contract already has `progress` | single multiplexed SSE (needs backend) | FND-25 |
| 13 | Empty states | card-in-card | heavy | one heading + sentence + action | clarity | illustrations (no) | §22 |
| 14 | Accessibility & keyboard | good dialogs; gaps | skip link, focus, tooltips | §18 | WCAG 2.2 AA | rely on automated tools only (insufficient) | §25.4 |
| 15 | Shared vs feature components | page-specific CSS classes reused ad hoc | `.source-table` overloaded | `DataTable`, `SyncNotice`, `Tooltip`, `Page` shared; Version/Job components in features | removes duplication proven in §17.3 | create full design-system package (over-engineering) | §19 |

### 27.2 Finding → evidence → code → milestone
| FND | Screenshots | Code | Milestone |
|---|---|---|---|
| 01 | S01–S60 | `index.css:40,206-262` | M2 |
| 02 | S10, S11, S35–S39 | `TopBar.tsx` | M2 |
| 03 | S01, S02, S05 | `HomePage.tsx`, `SessionsView.tsx` | M2, M6 |
| 04 | S01, S10, S22, S45 | `index.css:367,376,1515,1732,1838` | M1 |
| 05 | P-025151/200/207/330/336 | `index.css:2124,2241`, `Sidebar.tsx`, `ShellLayoutProvider.tsx` | M2, M4 |
| 06 | — (code only) | `DatasetPage.tsx`, `DatasetVersionPage.tsx`, `index.css` | M4 |
| 07 | — | `ShellLayoutProvider.tsx`, `SidebarResizeHandle.tsx` | M2 |
| 08 | S03, S06, S07, S09, S27, S46, S51, S54–S56 | `index.css:765-795` | M1 |
| 09 | S18, S34, S37–S39 | `index.css` (absent rules) | M1 |
| 10 | S29, S48, S53 | `SessionListItem.tsx`, `index.css` | M2 |
| 11 | none | `ActivityButton.tsx` | M2 |
| 12 | S49 | `SessionsView.tsx` | M2 |
| 13 | S13, S27, S44–S47 | `QueryBoundary.tsx`, `queryClient.ts`, `SessionOverviewPage.tsx` | M3 |
| 14 | P-024820/024828 | `WorkflowStepper.tsx`, `workflowStatusPresentation.ts` | M3 |
| 15 | S13, S19, S21 | `WorkflowStepper.tsx` `stageCopy` | M3 |
| 16 | S13, S17, S28, S43 | `SourceTable.tsx`, `DatasetVersionPage.tsx`, `ActiveOperations.tsx`, `LargeSourceUploader.tsx` | M3–M5 |
| 17 | S31–S33, P-024746…024820 | `LargeSourceUploader.tsx`, `SourceIntakeDialog.tsx` | M3, M4 |
| 18 | S28 | `SourceTable.tsx` | M4 |
| 19 | S23, S24, S43, P-025043 | `DisclosureDialog.tsx`, `WorkflowStepper.tsx` | M4 |
| 20 | S21, S14 | `DatasetVersionDeletion.tsx` | M5 |
| 21 | S18–S21 | `DatasetVersionPage.tsx` | M5 |
| 22 | S17, S18 | `DatasetVersionPage.tsx` | M5 |
| 23 | — | `api/errors.ts`, `QueryBoundary.tsx` | M3 |
| 24 | S59, S60 | `CreateSessionForm.tsx` | M2 |
| 25 | — | `DatasetVersionPage.tsx`, `DatasetVersionProgress.tsx`, `useProjectJobs` | M5, M7 |
| 26 | — | `AppShell.tsx` | M2, M8 |
| 27 | — | `SourceConversionPanel.tsx`, `openapi.json` | M3 |
| 28 | — | `openapi.json` vs `client.ts` | out of scope |

---

## Closing summary

### Ten most important improvements
1. Fix hover/active states so no control becomes unreadable (FND-08).
2. Replace viewport-only responsiveness with a workspace-width floor: push ≥ 1024 px, overlay with scrim below; tables by container width (FND-05, 06).
3. Remove vertical centring and unify the page container (FND-04).
4. Correct breadcrumbs and add object names (FND-02).
5. Gate upload controls by phase and let users leave during finalization (FND-17).
6. Make "may be out of date" mean "refresh failed", not "30 s passed" (FND-13).
7. Render API failures only from an allow-list and show a Reference id (FND-23).
8. Rebuild the Dataset Version page as tabs with a real profile view and an isolated planner (FND-21/22/25).
9. Give the shell direct navigation: Home Project list, Data navigator, 56 px Activity Bar with tooltips (FND-01/03/11).
10. Unify forms/focus/links and close the accessibility gaps (skip link, route focus, textarea/select) (FND-09/26).

### First implementation milestone
**M1 — Foundations.** It is CSS-first, touches one stylesheet, fixes the highest-frequency visible defects (hover legibility, focus, centring, form controls), carries the least regression risk, and every later milestone builds on its tokens. M0 (baselines and backend answers) precedes it but changes no code.

### Evidence that could not be inspected
Browser behaviour at narrow widths in the **current** build; keyboard focus, screen-reader output, tooltip timing, drag-resize; any failed/cancelled job or resumable upload in the **current** build; hover on the resize handle; `DatasetVersionDeletion`, `DatasetVersionWorkflowPanel`, `ImportPathDialog`, `uploadXhr.ts` and the test files (not read in detail); the backend implementation and the diagnostics/privacy report; the real fonts in use; production deployment protocol.

---

## Appendix F — v1.1 amendments (authoritative over earlier text)

### F.1 Superseded or changed statements
| Earlier text | Now |
|---|---|
| §10.1 "Data and Workflow are hidden, not dimmed" | **Visible, `aria-disabled`, with explanation** (D-16); current code uses the real `disabled` attribute |
| §14.9 Finalizing: Cancel "only if backend supports it" | **No cancel once finalization begins** (D-06); backend should answer `409` (BC-4) |
| §15.3 `@supports` fallback for container queries | **Dropped**; Edge/Chrome stable only (D-12); keep `#root` overflow-x safety net |
| §17.1 "do not add a webfont" with Inter UNKNOWN | Font stack **unchanged** (D-10); `--font-mono` may be defined with system fonts only |
| §20 "SSE capped at 3" | **No cap**; measure first (D-11) |
| §21 B-1…B-6 open | Resolved per decisions; **B-7 (integrity)** added; B-6 deferred |
| §23 M8 "decide R-06" | `axe` approved as dev-only (D-02); Playwright (R-07) deferred |
| §6.6 / §14.8 progress wording | Percentage only for real measurable values (BC-5) |
| M4 dialog copy "Add sources" | Singular "Add Source" (D-13) |
| FND-22 (Planner) scope | Label + disabled-reason + tool-name presentation only; **no readiness engine, no agentic expansion** (D-18) |
| FND-28 Source purge | Deferred (D-14) |
| Earlier statement that the Version-page planner should be gated by workflow readiness | Not required in this phase; keep prototype label only |

### F.2 New findings from M0
| ID | Sev | Finding | Evidence | Resolution |
|---|---|---|---|---|
| FND-29 | P1 | Integrity label "Not checked" persists after a completed "Verify Source integrity" stage; contract has `ok`/`verified_at` but the backend never reports `ok` (observed) | OBSERVED S22–S28; CODE-VERIFIED `SourceTable.tsx` label map, `openapi.json` `SourceOut` | BC-6 (backend) + copy "Not verified yet / Verified / Mismatch" (M3) |
| FND-30 | P1 (conditional privacy) | `ImportPathDialog` renders server `detail` on error and shows `label (root-id)`; no client guard on `relative_path` | CODE-VERIFIED `ImportPathDialog.tsx` | BC-3 + BC-3b + IP-5/IP-6 (M3 gate) |

### F.3 Status of earlier open questions and risks
| Item | Status |
|---|---|
| Q-02, Q-05, Q-08, Q-09, Q-13, Q-14 | **Closed** by owner decisions |
| Q-04 | Closed (D-06) |
| Q-10 | Partly closed: UI returns to `/` after archiving the active Project; backend refusal rule **UNKNOWN** → allow-list error |
| Q-11 | Closed: real `disabled` attribute (CODE-VERIFIED) → D-16 |
| Q-12 | Closed: no direct leak; conditional channels listed in M0 §4 |
| Q-01 | Contract side closed (`SourceOut.integrity_status`, `verified_at`); backend semantics → BC-6 |
| Q-03, Q-06, Q-07 | **Open** — owner measurement/capture (M0 §5.3, C-14) |
| R-06 | Approved (dev-only axe, M8) · R-07 Deferred |

### F.4 Milestone adjustments
M0: code-side closure done; owner captures C-01…C-14 and backend confirmations pending. **M1** unchanged in scope (CSS foundations: FND-04, FND-08, FND-09, links, tokens, cursor, `dvh`, reduced motion), plus the tooltip-free parts only. **M2** gains the Workflow/Data `aria-disabled` explanation behaviour (D-16). **M3** gains BC-1…BC-4/BC-6 frontend behaviour, the `getApiErrorMessage` choke-point change, the import-dialog changes and the archive error path (D-15). **M4** gains singular upload copy and phase/percentage rules (D-07, D-13). **M6** approved. **M7** measure-first SSE. **M8** adds axe. Each milestone is delivered and accepted separately; none is combined.

---

## Appendix G — Stable Active Operations and automatic Workflow synchronization (v1.2 addendum)

**Status:** Analysis and specification only. No application code was changed for this addendum. Findings below were traced against the current Phase 2 worktree; the original M0 observations remain historical evidence from their stated baseline.

### G.1 Active Operations: retain the last good snapshot

**Code-verified current path**

- `features/projects/ProjectOverviewPage.tsx` and `features/projects/SessionOverviewPage.tsx` pass the Project Jobs query to `features/projects/ActiveOperations.tsx`.
- `features/sources/hooks.ts::useProjectJobs` reads `GET /projects/{pid}/jobs`, keyed by `queryKeys.projectJobs(pid)`. It polls every **2.5 seconds while any returned Job is queued, running, or cancel-requested** and sets `refetchIntervalInBackground: false`. It stops polling when the returned page has no active Job.
- React Query retains cached query data during a refetch. `ActiveOperations` already renders the rows from `query.data` while fetching, but conditionally inserts `Updating operations…` whenever `query.isFetching && query.data`. That added paragraph changes section height on each poll and is the direct source of the reported flicker. The keyed Job rows remain mounted; the flicker comes from the transient status paragraph.
- A background error retains the cached Job page and renders `query-sync-error` with a retry button. Initial no-data loading and initial no-data errors have separate states.
- The backend exposes replayable per-Job SSE at `GET /projects/{pid}/jobs/{jid}/events`. `DatasetVersionProgress.tsx` and `LargeSourceUploader.tsx` use this stream. `ActiveOperations` does not subscribe to it; it uses the 2.5-second Jobs query. Current cache synchronization helpers invalidate `projectJobs(pid)` and sometimes `projectWorkflow(pid)` after explicit mutations or a terminal SSE event in a component that is mounted.

**Required behavior and proposed implementation**

1. Keep the cached list and its layout stable throughout background fetches. Show an initial skeleton only when no successful `JobPage` exists. Remove the routine `Updating operations…` paragraph.
2. Use React Query's cache and structural sharing for unchanged response fields. If Job SSE updates are adopted, patch only the Job whose scoped `job_id` and monotonically newer event ID match; retain stable list keys. Do not animate row movement or claim a numerical percentage unless the API supplies a valid measurement.
3. On a background refresh failure, keep the last successful rows and show one compact, non-blocking stale/connection indicator. Reserve the full error state for the case where no successful response exists. A retry control may be available without adding a large banner.
4. Prefer the existing per-Job SSE for active Jobs if measurement supports the connection count. Since the endpoint is per Job, keep a bounded, visible-page subscription policy or retain polling as fallback; the current project-wide SSE/connection limit is intentionally undecided by D-11. If polling remains the fallback, use a **5-second visible-page interval** while active Jobs exist, pause it while hidden (already true), and stop on terminal state. Avoid also polling when a healthy stream supplies the same updates.

**Frontend changes required:** `ActiveOperations.tsx` should not render a refetch message that alters layout; its retry/error presentation should be compact. `useProjectJobs` should select one update transport and expose a non-blocking stale state. Event/query cache updates must remain scoped to `projectId` and Job ID, accept only newer event IDs, and preserve the last successful page. The current 2.5-second poll is faster than the proposed fallback and causes the visible transient message on every fetch.

**Backend changes required:** none for stable rendering or use of existing per-Job SSE. A project-level multiplexed event route is a possible later API addition only if measured workloads show that per-Job streams are unsuitable; do not add it speculatively.

**Acceptance criteria and regression tests**

- During repeated background refetches, rows and section height remain stable; no `Updating operations…` text appears.
- Initial loading with no cached page has a stable skeleton; after a successful response, loading does not replace or remount the rows.
- A failed background refresh leaves the last known rows visible and adds only a compact status indication; a subsequent success silently clears it.
- Polling pauses while `document.visibilityState` is hidden and stops when all returned Jobs are terminal. If SSE is enabled, test reconnect/snapshot ordering, duplicate and older event rejection, per-Project cache scope, terminal invalidation, and fallback without duplicate polling.
- Do not invent a percentage, ETA, stage, or next action when the Job contract has no current evidence.

Relevant existing tests are `features/projects/ActiveOperations.test.tsx`, `app/router.test.tsx`, `features/sources/DatasetVersionProgress.test.tsx`, `features/sources/LargeSourceUploader.test.tsx`, `api/querySync.test.ts`, and `app/queryClient.test.ts`. The current Active Operations tests cover initial loading, no-data error, job-state wording and links, but do not assert stable layout/content through background polling or a failed refetch followed by recovery.

### G.2 Workflow: synchronize the computed read model automatically

**Code-verified root cause of the warning**

- The Workflow is not a separately persisted workflow-state row. `GET /projects/{pid}/workflow` calls `ProjectService.workflow()`, then `WorkflowAggregator.build()`, which derives the response from persisted Project, Source, Dataset Version, Artifact/Profile and Job evidence through the stage providers. The API is marked read-only. `WorkflowOut` contains stages, datasets, `next_stage`, and `next_action`; it has no cache revision, computed timestamp, or conflict token.
- `features/projects/hooks.ts::useProjectWorkflow` uses a Project-scoped query key and is enabled after the Project query succeeds. This already fetches Workflow automatically when opening Project Overview or the Workflow view. `queryKeys.projectWorkflow(pid)` prevents a response for one Project from being reused as another Project's query.
- The global React Query defaults use a 30-second `staleTime`, `refetchOnWindowFocus: true`, `refetchOnReconnect: true`, and no background polling. The stale-time expiry itself does not issue a request. `QueryBoundary.tsx` displays its `staleMessage` and manual Refresh button whenever cached data exists and `query.isStale` is true, even when no request has failed. It also inserts `Updating…` while a background request is active. Therefore the banner reports **client-cache age**, not a backend Workflow state or a detected domain conflict.
- `useProjectJobs` polls the Jobs list while an active Job exists, but those successful poll results do not invalidate `projectWorkflow(pid)`. Workflow invalidation is currently done by selected source/job mutation helpers and by `syncTerminalJob` when a component receives a terminal Job event. The Project Overview Active Operations component itself does not open the existing per-Job SSE stream. Thus a Job state transition observed by its polling query may update Active Operations while the cached Workflow remains unchanged. Workflow then becomes stale by cache policy; there is no automatic refetch solely because it crossed the 30-second stale-time boundary.
- This explains the ordinary “last saved Workflow may be out of date” notice without implying that the backend has a persistent stale Workflow record. A specific prior HTTP failure could also leave a cached query in `isRefetchError`; no live request trace was captured here to attribute an individual occurrence to that separate condition.

**Backend consistency limitation (not proven to have caused a particular banner)**

`CanonicalDataWorkflowProvider.stage_status()` and `project_view()` each open their own read-only unit of work. `WorkflowAggregator.build()` calls both in sequence, and `ProjectService.workflow()` also checks the Project before building the aggregate. A concurrent write between those reads can make one response combine adjacent database snapshots. The current `WorkflowOut` has no revision field with which a client could detect such a mixed snapshot. This is a consistency risk, distinct from the verified frontend cache-age banner.

**Required behavior and proposed implementation**

1. Treat the backend response as the authoritative, computed read model. Keep and render the last successful Workflow while a background request is in flight. Remove the banner and manual Refresh action for ordinary `isStale`; cache age alone is not a conflict.
2. Fetch on Project open (already implemented), on return to a visible application tab (global focus refetch already enabled), and after meaningful Project data transitions. In particular, when a Job changes to a terminal state, invalidate that Project's Workflow once. Use the existing per-Job SSE terminal event when subscribed; otherwise detect a terminal-state transition from the Jobs query without invalidating on every progress poll. Source intake/finalization and Project mutations must continue their existing scoped invalidations.
3. Retain stale Workflow content on synchronization failure and show one compact, non-blocking “Could not refresh” indicator. Clear it silently after a successful refresh. Do not turn a normal refetch into a visible loading banner or trigger duplicate manual and automatic requests; rely on React Query's per-key request deduplication and a single chosen event/poll source.
4. No Workflow edits are currently made in place, so replacing a successful read snapshot cannot overwrite an unsaved Workflow draft. Keep editable Project fields in their own mutation/form state. If future work makes Workflow editable, introduce an explicit base revision and conflict response before applying remote state over a dirty draft; do not silently merge.
5. For backend consistency, construct the stage summary and Dataset summary from one read transaction/snapshot, passing the same read connection through the aggregator/provider boundary. Do not add a persisted Workflow table just to suppress the UI notice. Add a `computed_at` or monotonic revision only if a consumer needs explicit freshness/conflict semantics; it is not currently required to refresh this read-only view.

**Frontend changes required:** `QueryBoundary.tsx` needs a stable-content policy: initial loading/error only before any success; silent normal refresh; compact error only after a failed background request. `useProjectWorkflow` remains keyed by Project ID. Job event/poll synchronization should invalidate Workflow only on meaningful source/job transitions and never cross Project scope. On tab visibility, rely on the existing focus refetch rather than issuing a second explicit request.

**Backend/API changes required:** no new Workflow endpoint or persisted state is needed for automatic refresh. Make one response internally snapshot-consistent as described above. If a revision is later added, update `WorkflowOut`, OpenAPI/generated types and contract tests together. Existing `GET /projects/{pid}/jobs/{jid}/events` is Job-scoped; there is no project-wide Workflow event contract.

**Acceptance criteria and regression tests**

- Opening or switching to a Project fetches its Workflow; cached data remains visible while fetching. Switching Project IDs never displays the previous Project's Workflow.
- Crossing `staleTime` does not display a stale banner or require manual Refresh. Returning to the visible tab refreshes stale data once.
- A terminal Job transition refreshes that Project's Workflow once; routine progress events do not cause duplicate Workflow fetches. Source mutations continue to refresh the relevant Project queries.
- Background failure keeps the last good Workflow visible with one compact status; success removes the status without replacing content.
- Read-only Workflow refresh does not alter Project form drafts. If an editable Workflow is introduced later, stale base revisions produce an explicit conflict and preserve the draft.
- Backend tests exercise concurrent Source/Job/Version changes during Workflow construction and verify a response is drawn from one database snapshot. API contract tests confirm any optional revision field only if adopted.

Relevant existing tests include `components/QueryBoundary.test.tsx`, `features/projects/ActiveOperations.test.tsx`, `app/router.test.tsx`, `api/querySync.test.ts`, `backend/tests/integration/api/test_project_workflow_api.py`, and `backend/tests/integration/api/test_canonical_workflow_api.py`. Current QueryBoundary tests explicitly expect an `isStale` banner and manual Refresh; they must be changed with this policy. Backend Workflow tests cover read-only projection and domain derivation, but no single-snapshot concurrency test was identified in the inspected API suites.

### G.3 Application-wide synchronization rule

For every query-backed panel, initial loading is distinct from background synchronization. Once data has loaded, background work must not remove content, remount local state, move scroll position, or add a temporary row/banner that changes layout. Show a persistent error only when the last refresh failed; treat routine fetches as silent. Events may trigger targeted cache updates, but event IDs and Project/Job query keys remain authoritative. Progress remains indeterminate unless the backend reports a meaningful numerator and denominator.
