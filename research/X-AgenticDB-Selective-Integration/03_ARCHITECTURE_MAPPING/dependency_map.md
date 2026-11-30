# Dependency and compatibility map

## V2 target

| Area | V2 direction | Integration note |
|---|---|---|
| Frontend | React/TypeScript SPA with Vite; React Query and React Router per AR-27 | The reference package records a candidate scaffold, not an application in this workspace. Confirm scaffold versions in Phase 0. |
| Backend | Python/FastAPI modular monolith; /api/v1; loopback only | One API and module service boundary; no Flask, Gradio or Streamlit application. |
| Analytical storage | SQLite WAL for state; Parquet canonical artifacts; DuckDB per job; PyArrow for Parquet metadata and streaming | Keep row processing server-side and preserve immutable versions. |
| Agent runtime | Plain deterministic planner/executor first; LangGraph only after Phase 21 parity/benefit criteria | V2 AR-10/D-008 defers runtime adoption. |
| Jobs | Spawned worker process per job; persisted event stream and SSE | No Redis, Celery or broker required by V2. |
| Documents | SQLite FTS5 first; embeddings and advanced retrieval only if evaluation shows KL0 failure | PDF library decision remains unresolved and license/quality gated. |

## Candidate source dependencies

| Project/component | Observed dependency evidence | Decision and effect on X-AgenticDB |
|---|---|---|
| Data Formulator frontend | React 18.2, Vite 7.3, TypeScript 4.9, MUI 7, Redux, Vega/ECharts/Chart.js plus many app packages | The adapted resize handle removes MUI and upstream state. It requires only React and CSS. Do not copy its manifest. React 19 integration still needs the actual V2 frontend build. |
| Flint chart 1.1.1 | Optional React peer >=18; dependencies include Vega/Vega-Lite, ECharts 6, Chart.js 4, Plotly and D3 modules | React peer floor appears compatible on paper, but the multi-renderer dependency surface and bundle cost are unmeasured. No dependency added; evaluate one backend-specific path later. |
| Data-Copilot | pandas 1.4.3, Gradio 3.34, FastAPI 0.99.1 and old Pydantic 1 constraints, Tushare and provider-specific packages | Incompatible with the selected V2 API/frontend boundaries and unrelated finance domain. No dependencies copied. |
| CGM-Agent | DSPy ReAct runtime and pandas/numpy analytics with health-specific modules | Keep only the local deterministic-tool separation idea; do not add DSPy. |
| MetaGPT | MIT top-level license; implementation package absent in this checkout, so exact runtime dependencies were not audited | No package imported; source-level dependency compatibility cannot be claimed. |
| Data Science Agent | FastAPI 0.135.2, LangGraph 1.0.4, LangChain, Google Gemini, Streamlit, Redis, Redis checkpointer, S3/boto3, pandas and PyArrow in pinned requirements | No code or dependencies copied. License file absent; Redis/S3/Gemini/Streamlit conflict with V2. LangGraph timing conflicts with V2 if added now. |

## New dependency decisions

- Curated ResizeHandle: React is already part of the V2 frontend target; the adaptation adds no npm package.
- No Python package or upstream package manifest is added by this foundation.
- Flint, LangGraph, Redis, S3, DSPy, Gradio, Streamlit, Pandas-based processing and external provider clients remain unadopted.
- XGBoost is a V2 model candidate, not an integration dependency for early phases; register only under V2 comparison rules.
- PDF parser remains unresolved: the V2 register leaves pdfplumber/pypdfium2 as candidates and requires license review plus representative-document extraction evaluation.

Exact lock pins and transitive compatibility must be decided in the actual app repository. This workspace contains no X-AgenticDB package manifest to validate against.
