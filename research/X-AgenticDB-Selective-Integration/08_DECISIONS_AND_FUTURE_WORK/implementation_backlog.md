# Implementation backlog

Order follows V2 roadmap 0-22 and its KN1/KN2/RA1 amendments. No phase here changes V2. Recommended amendments remain pending owner approval; use the V2 fallback order if declined.

| Priority / phase | Work item | Dependencies | Completion evidence |
|---|---|---|---|
| P0 / 0 | Secure local foundation: confirm scaffold choice; FastAPI app, loopback/Host/Origin guards, health/OpenAPI; SQLite migration runner and schema_version. | Existing V2 scaffold decision AR-01 and chosen package pins. | Browser receives live health data; guards reject invalid origin/host; migration starts clean. |
| P0 / 1A | Projects and shell: project/session lifecycle, audit chain, idempotency; React top bar/activity/sidebar/home; ToolSpec skeleton with domain/mode/precondition. | Phase 0; React Query/Router and API contract. | Create/switch/archive/restore without data loss; audit verification; tool contract completeness. |
| P0 / 1B | Source intake: safe upload/import roots, SHA-256, immutable source record. | Projects/storage. | Original bytes match upload; traversal and duplicate/hash cases handled. |
| P0 / 2 | Jobs and SSE: spawned worker, event persistence, heartbeat, cancel, bounded transient retry, recovery sweep. | Phase 1B and storage. | Crash/restart and cancellation acceptance; Last-Event-ID replay; job success does not imply version validity. |
| P1 / 3 | Canonical ingestion: Parquet validation without reconversion; CSV/TSV/NDJSON conversion; reject report; register only after validation. | Job runtime; DuckDB/PyArrow. | Validation failure creates no DatasetVersion; valid Parquet is readable and hash-bound. |
| P1 / 4 | Data explorer and lineage: schema, keyset row preview, version lineage and compare. | Ingestion. | Stable pagination; source/version and lineage are visible. |
| P1 / 5 | Full-data profiling: exact/approx statistics, time-gap metrics, cached by version hash and profiler version. | Data explorer; DuckDB/PyArrow. | Oracle fixture comparisons; UI labels approximate values. |
| P1 / 6 (M1) | Quality and cleaning proposals: typed rules, fixed query templates, rule editor, quality report, readiness read model and panel. | Profile; storage and audit. | Rule fixtures; readiness transitions; no free-text SQL; proposal changes no persistent data. |
| P1.5 / KN1 conditional | Knowledge KL0: preserve document, extract page sections, link to project/dataset, FTS5 search with citations and trust boundaries. | Phase 3 and project storage; owner approval AR-19; PDF license/parser gate AR-21. | Representative PDF/text/Markdown fixtures pass extraction/citation criteria; prompt-injection canary yields no tool call. |
| P1.5 / RA1 conditional | Read-only Explain/Inspect path, gateway, model test-then-activate, consent and evidence-backed answer. | Phase 6; optionally KN1; owner approval AR-23/25 and OQ-22/26. | No write tools registered in the read-only path; L3 payload tests; LLM-off fallback; connection test before activation. |
| P2 / 7 | Cleaning apply: plan compiler, hash-bound approval, new immutable version, diff and recovery. | Phase 6. | Apply without approval denied; parent unchanged; output validates before registration. |
| P2 / 8 (M2) | EDA and saved analysis specs. | DE Ready and Phase 7. | Reproducible results; sample sizes shown; bounded browser payload. |
| P2 / KN2 conditional | Metadata dictionary and retrieval evaluation; user acceptance of descriptions. | KN1 and Phase 6; owner approval AR-19/20. | Review changes accepted rows only; reproducible retrieval metrics and recorded KL0/KL2 decision. |
| P2 / 9 | Targets, labels and leakage reports. | EDA; owner decisions OQ-1..6 and OQ-13. | Hand-calculated labels reproduce; planted leakage findings caught. |
| P2 / 10 | Feature version generation with backward-only windows and hashes. | Phase 9 and leakage review. | Feature spec hash and lineage; no future information. |
| P2 / 11 | Chronological splits, purge window, sealed test access, TrainingReady. | Phase 10; owner split-policy decision OQ-14. | Property checks for chronology/purge; test access log; invalid split denied. |
| P2 / 12 | Baselines and XGBoost candidate; run tracking and comparison. | Phase 11; local resource preflight. | Deterministic inputs/versions captured; train-only fitting; comparison metrics saved. |
| P2 / 13 (M3) | Calibration, threshold selection and one-shot final evaluation/model registry. | Phase 12; owner comparison margin for AR-38. | Second final evaluation rejected; only candidate beating baselines may register. |
| P2 / 14 | Batch prediction and lineage. | Registered model and valid dataset. | Each prediction traces to model, split and input version. |
| P2 / 15 | SHAP global/local explanation. | Registered model; heavy job policy. | Additivity and artifact provenance; resource caps enforced. |
| P2 / 16 (M4) | Evidence-bound reports and history. | Phase 15. | Regeneration is deterministic; every number points to persisted evidence. |
| P3 / 17 | Agent contract completion: typed tools, policy, approvals, state tables; decide WorkflowRun entity. | Phases 0-16; owner choice AR-36. | ToolSpec completeness and policy corpus; no tool missing a contract. |
| P3 / 18 (M5) | Deterministic multi-intent router/context/planner/executor/verifier; Propose/Apply, hash-bound approval, task cancellation. | Phase 17. | Worked examples and compound request pass with LLM disabled; independent branches continue correctly. |
| P3 / 19 | Consent UI hardening and any remaining provider support. | Phase 18; RA1 if approved. | External calls require consent; canary leak checks pass. |
| P3 / 20 | Bounded LLM intent/planning improvements and evaluation. | Phase 19. | Scripted request eval stored; structured-output retries bounded. |
| P3 / 21 (M6) | Grounded verification, resume/parity tests, LangGraph decision. | Phase 20. | Plain executor parity and recovery checked; adopt LangGraph only if D-008 criteria pass. |
| P4 / 22 (M7) | Hardening, backup/restore, packaging, real-hardware benchmark. | Phase 21; real telemetry data and target 16 GB machine. | Clean-checkout run; reproducible benchmark report; no unmeasured throughput promises. |
| P3 / UI resizer | Integrate the curated ResizeHandle only if the chosen shell needs a resizable panel. Add parent bounds, idempotent lost-pointer-capture cleanup, keyboard resizing, focus/splitter semantics, and screen-reader orientation/value feedback. | Phase 1A shell; React frontend build. | Type/build plus pointer-up/cancel/lost-capture, bounds, keyboard and assistive-technology verification in the real app; otherwise leave curated as reference. |
| P2 / chart decision | Define chart DTO and compare one V2 renderer; Flint is a candidate, not an adopted dependency. | Before profiling/EDA/explanation views; actual frontend package. | Build/bundle/accessibility review; no second renderer introduced. |
