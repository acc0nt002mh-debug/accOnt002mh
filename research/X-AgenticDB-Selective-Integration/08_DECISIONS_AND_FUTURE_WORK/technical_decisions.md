# Integration decisions

## INT-01 - V2 remains authoritative

The supplied task summary calls LangGraph the selected primary runtime. Architecture Package V2 says the executor is a plain state machine and LangGraph is deferred to Phase 21 if parity/benefit criteria pass. The local package wins; no LangGraph runtime is introduced now.

## INT-02 - One planner, one executor, one tool registry

V2 owns planning and multi-step orchestration. Data-Copilot and MetaGPT are not added as alternate dispatchers or role runtimes. Tool selection is represented through the X-AgenticDB ToolSpec registry and policy.

## INT-03 - Curate only the isolated resize handle

Data Formulator ResizeHandle is adapted to plain React/CSS. Its upstream app, Redux state, data grid, and backend are excluded. The component is not integrated and keyboard/screen-reader behavior remains an integration task.

## INT-04 - Do not copy Data Science Agent code

The local repository has no root license file. Its FastAPI, LangGraph, Gemini, Redis, S3, Streamlit, and pandas code is therefore excluded from code reuse. API/service separation is recorded as pattern only.

## INT-05 - No chart runtime selected

Flint 1.1.1 is a promising MIT chart library with React peer >=18 but pulls a broad set of rendering backends. V2 does not select it. Keep one chart adapter boundary and decide only after defining profile/EDA/explanation chart needs and bundle constraints.

## INT-06 - Keep analytical code native

CGM and Data-Copilot tools are domain-specific and use incompatible tool/runtime assumptions. Build telemetry analysis as typed deterministic X-AgenticDB services over DuckDB/PyArrow/Parquet.

## INT-07 - Preserve V2 owner-decision status

V2 records no owner approval for its new amendments. KN1, KN2 and RA1 remain conditional recommendations. Their rows are mapped, but backlog execution must honor the approval/fallback gates.

## INT-08 - No implementation claim from curation

Curated files are a source foundation. The destination app does not exist here. Matrix coverage remains not implemented until the component is integrated and meets its V2 acceptance criteria.
