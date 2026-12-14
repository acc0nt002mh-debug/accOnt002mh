# ADR-0005: Persistent Jobs and Replayable Progress

- Status: Accepted for the Phase 2 implementation branch
- Date: 2026-12-10

## Context

Source conversion, profiling, and future intake operations outlive HTTP requests. Their state must survive application restarts, support cancellation, and reject writes from stale workers. SQLite stores job metadata and a compact event history; file bytes remain in the workspace filesystem.

## Decision

- Persist Jobs and append-only per-Job events in SQLite.
- Use a supervised worker process, starting with a single heavy-work slot; do not use request-scoped background tasks.
- Claim and mutate Jobs in short `BEGIN IMMEDIATE` transactions. Never hold a SQLite transaction while processing a file.
- Give every claim an incrementing fencing token and expiring lease. Every worker update checks owner and token.
- Treat cancellation as cooperative for running work and immediate for queued work.
- Coalesce progress events by stage, integer percentage, or elapsed time. Progress and event payloads contain only allowlisted counts and state codes.
- Replay events using per-Job monotonic IDs. If a client cursor is outside the retained sequence, send a current snapshot before continuing.
- Scope Job/source references to the same Project using a composite foreign key.
- Keep result payloads restricted to approved identifiers, counts, and schema fingerprints.

## Consequences

An interrupted worker can be reclaimed after lease expiry. Stale workers cannot publish completion because a later claim increments the fencing token. Progress is eventually visible rather than recorded for each byte or row. The application HTTP process and worker process need independent supervision. Current Job endpoints establish durable orchestration primitives; a registered conversion handler is required before accepted Jobs perform conversion.

## Rejected alternatives

- FastAPI `BackgroundTasks`: not durable across process restart.
- Storing file chunks in SQLite: unnecessary write amplification and database growth.
- Persisting a progress event for every byte/row: high write volume without useful user value.
