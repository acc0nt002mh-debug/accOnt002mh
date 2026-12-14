# X-AgenticDB repository rules

## Before changing code

- Read the applicable architecture decision records, implementation notes, OpenAPI contract, and frontend/backend types for the affected flow.
- Inspect `git status`, branch, and HEAD before work. Preserve every existing tracked and untracked change.
- Work in the designated X-AgenticDB development worktree on `codex/x-agenticdb-development` unless the owner explicitly changes the target.
- Confirm whether each behavior is implemented, planned, or unavailable before adding UI or API affordances.

## Data and privacy

- Tests and screenshots use synthetic data only. Never access protected user datasets, Sources, runtime databases, or artifacts unless explicitly authorized for that exact task.
- Keep raw dataset rows, cell values, parser excerpts, source paths, exception messages, and unrestricted diagnostics out of logs, UI errors, Planner context, conversation memory, and retrieval by default.
- Dataset processing remains local. Do not add remote calls, LLM calls, or embeddings to ingestion and conversion.
- Any future model context must use an explicit versioned allowlist and privacy tests. No silent remote-provider fallback.

## Product behavior

- Preserve the Data Engineering → readiness gate → Agent Planner → separately approved execution → Data Science order.
- Do not present placeholders or unavailable backend capabilities as working features.
- Projects are the durable data boundary. Do not describe a Project as a separate Session/Conversation unless the backend has a distinct entity and contract.
- Keep Source storage, integrity verification, conversion, and Dataset Version publication states distinct.
- Every user-facing behavior change needs tests and acceptance evidence. Run visual checks for UI changes when a safe mocked browser path is available; state blockers honestly.
- Keep OpenAPI, generated TypeScript, and handwritten frontend contracts synchronized when a contract change is justified.
- Do not add dependencies without a demonstrated need.

## Git and runtime safety

- The owner authorizes normal scoped commits and pushes to `origin/codex/x-agenticdb-development`. This is the long-lived development branch; never push directly to `main`.
- Publish each completed, tested, coherent milestone promptly. Code, tests, migrations, scripts, configuration, architecture decisions, and documentation are all first-class project changes. Do not accumulate large uncommitted batches or require a ZIP handoff for ordinary review.
- Before each commit, inspect the complete diff and staged file list. Stage only files and hunks for that milestone; never include unrelated dirty worktree changes.
- Never publish credentials, private data, runtime databases or artifacts, caches, virtual environments, generated dependency directories, or local-only operational evidence. Review every documentation and configuration file for personal paths, local identifiers, and secrets.
- Never force-push, rewrite history, or push to `main`. Use normal pushes to the development branch and report the commit SHA, included files, checks, and known limitations.
- The standing publication authorization does not authorize destructive Git operations or changes to unrelated branches. Never reset, clean, stash, discard, or overwrite user work.
- Do not modify runtime databases, Sources, Jobs, artifacts, or services as part of UI work.
- Fixed development ports are Backend `127.0.0.1:18441` and Frontend `127.0.0.1:5262`; never choose fallback ports. Follow the owner’s listener identity rules before any authorized launch.
- Do not inspect or process the protected hard-drive telemetry CSV or medical/insurance data.
