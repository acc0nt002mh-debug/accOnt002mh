# Claude diagnostics review — current-worktree verification

Date: 2026-12-12. Scope: read-only verification of current Phase 2 source and frontend/API handling.

## Evidence limitation

The full Claude report (“Safe with limitations”, F-01–F-13, R1–R10) is not present in the checked attachment files or the retained performance evidence package. The latest task brief summarizes selected recommendations but not the actual finding text. Therefore F-01–F-13 cannot be individually mapped or closed from this evidence. The statuses below verify only the recommendations and code paths named in the brief.

## Current findings

| Finding/recommendation from brief | Current evidence | Status | UX patch action |
|---|---|---|---|
| R1 — make `capture_failure` total/exception-safe | `backend/app/jobs/diagnostics.py::capture_failure` reads exception class `__module__`/`__qualname__`, walks `__traceback__`, and constructs frames without a defensive outer boundary. `safe_phase` assumes a hashable string. | **Not fully satisfied.** Ordinary exceptions are sanitized, but invalid/malicious exception metadata could make capture itself raise. | No backend change in Milestone 1; retain as security follow-up with raised-exception tests. |
| R2/R3 — close ingestion logging bypass consistently | Five `_LOGGER.exception` sites remain in `backend/app/ingestion/service.py` (intake failure, mark-failed, staging cleanup, unreferenced final cleanup, terminal cleanup verification). Python exception logging formats traceback and exception message. | **Confirmed current bypass.** Could disclose exception text, SQL/path information depending on exception source. | No broad logger change in this UX patch. Central safe logging + sentinel tests needed first. |
| R4 — validate JobFailure codes before logging | `JobFailure.__init__` accepts any `code`; `JobWorker.run_once` calls `_log_failure` before `JobService.fail` checks `_JOB_ERROR`. | **Confirmed ordering gap.** A malformed code could be logged before repository/service validation if a handler raises it. | No change in Milestone 1. Add constructor/worker boundary tests before fix. |
| R5 — strict `safe_phase` input | `value in _ALLOWED_PHASES` raises `TypeError` for an unhashable value. Type hint is not runtime validation. | **Confirmed.** | No change in Milestone 1. |
| R6 — validate event values at repository boundary | `JobService._append` validates allowed field names only. `JobRepository.append_event` serializes the supplied mapping and event name without its own allowlist/type validation. Runtime type annotations do not validate values. | **Boundary gap confirmed.** Current internal service callers construct small fields, but repository itself does not enforce that invariant. | No change in Milestone 1. |
| R7 — process/thread failure strategy | Worker heartbeat runs in a daemon thread without an enclosing safe exception handler. `run_forever` catches maintenance errors, but not `run_once`; service failures can escape. `threading.excepthook` may print ordinary traceback/exception text. | **Confirmed exposure path; runtime impact depends on failure.** No evidence here that it occurred in production. | No change in Milestone 1. Add injected heartbeat/service failure tests first. |
| Raised-exception/frame sanitization tests | `backend/tests/unit/test_job_diagnostics.py` constructs `csv.Error` but does not raise it, so `__traceback__` is `None`; it checks type/category and absence of message but not the frame sanitizer. Job integration checks `safe_stack_frames` presence. | **Coverage gap confirmed.** | No diagnostics code change in Milestone 1. |
| R9 — preserve diagnostics modules/tests in snapshot | `backend/app/jobs/diagnostics.py` and `backend/tests/unit/test_job_diagnostics.py` exist in the current worktree but are untracked. Tracked worker/service modules import them. | **Preserved in current worktree; snapshot/commit packaging risk remains.** | Preserve files; do not stage or commit. |
| R10 — clarify ADR-0006 disclosure boundary | ADR-0006 documents data/context privacy but does not define the permitted disclosure of diagnostic exception identities/frame locations. | **Documentation gap confirmed.** | Defer ADR edit to a diagnostics-focused follow-up. |
| F-01–F-13 / R8 exact meaning | Full review text not available; R8 is not described in the task summary. | **Unverifiable.** | Obtain/reconcile the review before claiming closure. |

## API, SSE, and frontend exposure

- `JobOut` in `backend/app/jobs/models.py` excludes `exception_type` and `stack_frames`; API routes in `backend/app/api/v1/jobs.py` return `JobOut` and replay `JobEvent` records.
- Current `JobService.fail` persists stable `error_code`, `failure_stage`, and `error_category` after validating code/phase/category. `JobService._append` restricts event keys, but does not validate all values at the repository boundary.
- `SourceConversionPanel` presents stable code/stage/category; `DatasetVersionProgress` reads known event fields and tests assert arbitrary payload extras are not displayed. No frontend path found that renders safe stack frames or exception messages.
- These facts support that the current Job response contract does not expose the captured stack. They do not establish a system-wide privacy guarantee because direct ingestion `logger.exception` bypasses the safe path and the full Claude findings are unavailable.
- Planner remains proposal-only and ADR-0006 excludes raw rows, values, paths, and parser excerpts from default model context. This UX milestone does not change Planner context or add model calls.

## Tests required before security fixes

Use synthetic sentinel values and capture logs/API/SSE output. Assert source paths, SQL text, exception messages, raw cell values, traceback locals, and arbitrary event values never cross approved diagnostics boundaries. Execute raised exceptions through `capture_failure`; test malformed `JobFailure` codes before any logger; inject unhashable `safe_phase` values; exercise direct repository event writes; inject exceptions in heartbeat/worker failure handling; verify user API/SSE output remains allowlisted. Do not modify logging until the tests demonstrate the disclosure boundary.
