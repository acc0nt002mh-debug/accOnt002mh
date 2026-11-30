# Integration architecture aligned to V2

This document maps selected work to the existing V2 modular monolith. It does not change its module boundaries.

## Source decisions by boundary

- Browser SPA: follow the V2 React/TypeScript, React Query and React Router direction. Data Formulator contributes one adapted resize handle and a table-interaction pattern; its app shell, Redux store, grid data model, chart stack, and backend are not imported.
- API: FastAPI remains the only application API and exposes V2 /api/v1 contracts, loopback guards, OpenAPI, and SSE. Data Science Agent API/service separation is a pattern only; none of its code or storage is reused.
- Agent: V2 owns one planner/executor and typed ToolRegistry. Data-Copilot and CGM-Agent contribute only the idea of selecting named deterministic operations; MetaGPT role orchestration and code generation are rejected. LangGraph stays deferred as required by V2 AR-10/D-008.
- Data Engineering and Data Science: implement domain services natively over DuckDB, PyArrow and Parquet. No Pandas-first source application is adopted.
- Persistence: SQLite/WAL is the state source; the workspace filesystem stores immutable originals and artifacts. Redis, S3, and upstream session persistence are not introduced.
- Knowledge: implement V2 KL0 with local document extraction, FTS5, citations, and trust boundaries; advanced retrieval remains evaluation-gated.
- Visualization: keep a single adapter boundary. Do not add both Data Formulator chart rendering and Flint. Flint remains a future candidate pending the chart DTO and dependency/bundle evaluation.

## Ownership and dependency flow

SPA -> FastAPI /api/v1 -> owning module service -> SQLite/filesystem/DuckDB worker. The agent planner produces typed tasks; policy checks ToolSpec and readiness; executor schedules jobs; domain tools call services; verifier reads persisted results; responder builds answers from Evidence. Only the LLM gateway may make provider calls. Jobs run operations and do not plan requests.

## What the curated code does not imply

The ResizeHandle is a frontend leaf component. It does not establish application routes, session state, sizing limits, accessible keyboard behavior, API contracts, or project screens. No V2 component should be marked implemented until its acceptance criteria pass in the application.
