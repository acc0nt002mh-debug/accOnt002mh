# UX implementation roadmap

The stages below preserve the existing Data Engineering architecture. Each milestone stops for review at its stated gate; work is not bundled into one refactor.

## Milestone 0 — Evidence review (completed with limits)

- Verified worktree branch, HEAD, and dirty state; read current routes, shell, Project models/API/OpenAPI, selected frontend tests, ADR-0001/0002/0004/0005/0006, and dev setup.
- Created the screenshot index matrix and privacy findings verification matrix.
- Limitation: screenshot ZIP and full Claude review report were not available; image-level audit and one-to-one F/R mapping are not claimed.

## Milestone 1 — Design system and shell (current implementation; stop for review)

Scope: global tokens, header/breadcrumbs/Project selector, Projects and Workflow Activity Bar, contextual sidebar, Project creation/selection/archive wording, Project overview, stale/loading/error states, responsive shell, and tests. No Source, Job, Dataset Version, API, or backend behavior changes.

Acceptance: six viewport screenshots from synthetic API mocks; Home with no Projects; Project overview with zero Sources and with synthetic Sources; Projects list/create; Workflow sidebar; collapsed/expanded shell; all routes and Project identity remain stable; keyboard focus and responsive overflow checked. If browser capture cannot be mocked safely, mark the visual gate blocked and do not declare Milestone 1 complete.

**Stop here for owner review. Do not begin Milestone 2 until approval.**

### Implementation and verification record — 2026-12-12

- Implemented Project-centered shell terminology, global Project selection and breadcrumbs, Project creation/archive wording, a responsive contextual sidebar, and Project overview counts/actions with explicit loading, error, stale, and empty states.
- Automated frontend verification: 132 tests passed; lint and typecheck passed; production build passed; `git diff --check` passed. Lint reported two existing warnings in `LargeSourceUploader.tsx` (`react(set-state-in-effect`); that file was not changed for Milestone 1.
- Visual acceptance remains **BLOCKED**. The available running frontend is associated with an existing data-bearing runtime, and there is no approved synthetic API interception path. No browser screenshots were captured, and no actual browser rendering or accessibility claim is made. Do not navigate to that runtime for this milestone.
- Therefore Milestone 1 is implemented and automated checks pass, but its screenshot acceptance gate is incomplete. Stop for owner review and safe synthetic browser capture before proceeding to Milestone 2.

## Milestone 2 — Sources and Upload UX (after approval)

One Add Sources entry, compact Source management/search/filter/sort/pagination, safe duplicate explanation, distinct storage/integrity labels, capability-driven upload method and limit copy, truthful chunk/finalization states, cancellation/recovery, and Source-stored/Version-not-created success. Keep backend contracts unless a demonstrated requirement needs a synchronized contract update.

## Milestone 3 — Jobs and Workflow UX (after approval)

Compact table summaries plus Job details; accessible bounded stage history; stale/blocked/not-available states tied to actual APIs; safe error codes and recovery actions; no raw diagnostics. Preserve project/job identity and SSE semantics.

## Milestone 4 — Dataset Version, Schema, Profile, Planner presentation (after approval)

Separate Version Overview/Schema/Profile; bounded schema search/filter; visual profile from existing persisted fields with exact/approximate labels; raw JSON behind disclosure; planning in a separate proposal-only workspace. Do not fake Explorer Preview or Lineage endpoints.

## Milestone 5 — Accessibility and final visual QA (after approval)

Keyboard and focus order, reduced motion, assistive labels, contrast, table semantics, zoom/reflow, all specified application states and viewport screenshots. Fix every issue before final acceptance; no conformance claim from screenshots alone.
