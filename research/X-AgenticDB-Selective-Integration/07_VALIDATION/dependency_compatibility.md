# Dependency compatibility status

Status date: 2026-11-30. This is a static comparison of V2 documents and inspected local manifests. No packages were installed and no app build was run.

| Check | Result | Evidence / remaining action |
|---|---|---|
| React version | Partial | V2 reference evidence describes React 19.3.1; Data Formulator frontend declares React 18.2. Adapted component uses React pointer events/hooks only, but must be built in the actual V2 scaffold. |
| Vite/TypeScript | Pending | V2 reference evidence describes Vite 8 and TS 7; no X-AgenticDB package.json/tsconfig exists in the workspace output. |
| FastAPI boundary | Pattern only | Data Science Agent has FastAPI routes but is not reusable code; V2 owns API contracts. Verify selected FastAPI/Pydantic pins in Phase 0. |
| LangGraph | Deferred | Data Science Agent pins LangGraph, but V2 defers adoption to Phase 21. No package added. |
| SQLite/DuckDB/PyArrow/Parquet | V2 selections, no implementation | Add through X-AgenticDB module adapters and actual app lock files; do not copy upstream manifests. |
| Flint chart | Candidate, deferred | Package advertises React peer >=18 and five renderers. Bundle size, selective import behavior, accessibility and chart DTO fit are untested. |
| Unlicensed Data Science Agent | Blocked for code reuse | No root LICENSE/COPYING/NOTICE was found. Obtain license evidence before any source-code reuse. |
| MetaGPT | Blocked by checkout contents | README references a DataInterpreter import, but the metagpt source package is absent from the working tree. No dependency analysis of that runtime is possible. |

No versions are resolved for the future X-AgenticDB build by this document.
