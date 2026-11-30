# Rejected and deferred candidates

## Rejected for this integration

- Data Formulator full application, Flask/backend workflows, Redux state, agent runtime, and chart pipeline: adds a second application architecture and does not share X-AgenticDB module contracts.
- Data Formulator SelectableDataGrid implementation: tied to MUI, Redux, drag/drop field metadata, and in-memory table DTOs; retain only the interaction pattern.
- Data-Copilot Gradio application, finance/stock/fund tools, Tushare calls, and old dependency set: domain mismatch and conflicts with FastAPI and typed X-AgenticDB tools.
- MetaGPT multi-role runtime and code-writing execution: conflicts with the V2 single-supervisor typed-tool boundary; the implementation package is absent from the local checkout anyway.
- CGM-Agent DSPy ReAct runtime, health prompts, and glucose-specific operations: domain-specific, tightly coupled, and duplicates the V2 tool boundary.
- Data Science Agent source code: no root license file, and the graph/session/storage code imports Gemini, Streamlit, Redis, S3, pandas, and LangGraph.

## Deferred by V2 or pending evidence

- Flint chart dependency and renderer adapter: defer until the frontend chart contract, required chart families, React/Vite scaffold, and bundle impact are evaluated. Do not add its MCP server.
- LangGraph runtime: defer to Phase 21; compare behavior and recovery against the plain V2 state machine before a decision.
- Data Formulator chart rendering: no second chart engine; only revisit if Flint is rejected and a V2 need remains.
- Data Science Agent code reuse: reconsider only after a license is supplied and versioned, but V2 still controls architecture and LangGraph timing.
- MetaGPT Data Interpreter code: unavailable in the checked-out tree; do not infer behavior from the README. Reinspect only if the actual source is later present.
- V2 KL2 embeddings, hybrid retrieval, reranking, OCR, and table/layout ML: deferred until KL0 evaluation demonstrates a gap.
- Excel, database, and compressed archive intake; advanced outlier/optimization methods; multi-user/cloud deployment: retain V2 roadmap deferrals.
