# Technical assessment

## Selection rule

V2 is authoritative. Source projects are evidence for bounded components or patterns, not replacement application architectures. Decisions use the task-provided ADOPT, ADAPT, PATTERN ONLY, REJECT, and DEFER classifications. NEW - X-AgenticDB native implementation is used in the coverage matrix where no source was selected.

## Selected source-derived code

Data Formulator ResizeHandle is the only code-derived component curated. Its core pointer-delta behavior fits a small workspace layout need. The derivative removes the MUI Box dependency and retains the upstream MIT attribution. It is not wired into an application and does not implement the workspace shell.

## Pattern-only contributions

- Data Formulator: focused-table and virtualized-preview interaction; do not adopt Redux state, dataset objects, or service API.
- Data-Copilot: allowlisted tool lookup and explicit references to earlier results; V2 requires typed inputs/outputs, side-effect declaration, policy, audit, and approval checks around the X-AgenticDB registry.
- CGM-Agent: select an analytical operation separately from deterministic local computation; use the V2 ToolSpec boundary and write server-telemetry tools natively.
- MetaGPT: the local README names DataInterpreter but its source package is absent. No source-level claim is made. V2 already establishes a deterministic planner/executor and does not adopt a role-agent runtime.
- Data Science Agent: route/API/service separation is a useful concept only. License is absent and implementation state is coupled to pandas, Gemini, Redis/S3, and LangGraph.

## Explicit deduplication decisions

1. One owner for request planning and multi-step execution: V2 agent planner/executor. Data-Copilot and MetaGPT do not add competing orchestrators.
2. One tool contract and registry: V2 ToolSpec/ToolRegistry. CGM and Data-Copilot tool-call code is not imported.
3. One backend: V2 FastAPI modular monolith. No Flask, Gradio, or Streamlit app is adopted.
4. One application state source: V2 SQLite repositories and workspace artifacts. Redis, S3, Redux persistence, and upstream session stores are not adopted.
5. No visualization engine is selected yet. Flint and Data Formulator renderers remain separate candidates; only one renderer may be chosen after a V2 output contract and dependency/bundle evaluation.
6. LangGraph remains deferred as V2 specifies; the brief sentence that calls it the primary runtime is recorded as a conflict and does not override V2.
