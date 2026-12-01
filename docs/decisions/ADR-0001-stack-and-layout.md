# ADR-0001: Stack and repository layout

- **Status:** Accepted implementation baseline for the completed Phase 0 foundation; future architecture and unapproved recommendations retain their source statuses below.
- **Authority:** Architecture Package V2, especially `02_ARCHITECTURE_BLUEPRINT.md`, `08_TECHNICAL_DECISION_REGISTER.md`, and the v0.3.1 Phase 0–6 documents.
- **Scope:** Records the stack present in this repository and distinguishes it from the planned product architecture.

## Decision

Continue the existing Python/FastAPI backend and React/Vite/TypeScript frontend as a local-first modular monolith. The frontend calls the versioned backend API; the backend owns application rules and data operations. OpenAPI is the API contract, and frontend API declarations are generated from the backend export.

The owner explicitly authorized the AR-01 option to reuse the v0.3.1 implementation specification and preserve the existing Vite/React starter. The Architecture V2 decision register is a dated baseline snapshot: its 2026-11-27 status view records no AR-nn owner approvals as of that snapshot, and its AR-01 row remains labeled Recommended. This implementation authorization does not update that register or approve other AR-nn recommendations.

## Current repository layout

| Path | Contents and responsibility |
|---|---|
| `backend/app/api/v1/` | Current system routes and API-facing behavior |
| `backend/app/core/` | Settings, local-request security, errors, logging, and identifiers |
| `backend/openapi/openapi.json` | Exported contract from the actual FastAPI application |
| `backend/scripts/` and `backend/tests/` | OpenAPI export/drift tooling and backend tests |
| `frontend/src/app/` | Frontend providers, router, shell, and error boundary |
| `frontend/src/api/` | Central API client, system hooks, and generated schema |
| `frontend/src/features/system/` | Current system diagnostics UI |
| `frontend/src/components/` | Shared frontend components and query boundary |
| `docs/decisions/`, `docs/provenance.md`, `docs/dev-setup.md` | Current decision, provenance, and setup documentation |

The repository does not yet contain the planned backend module tree for projects, ingestion, datasets, jobs, profiling, quality, agents, or persistence.

## Stack and versions

Versions below are taken from the current manifests and lockfile. Python pins are direct declarations in `backend/pyproject.toml`; there is no Python lockfile, so the complete transitive Python environment is not lockfile-reproducible. Frontend versions are the resolved direct dependencies in `frontend/package-lock.json` (lockfile version 3).

### Python and backend

`backend/pyproject.toml` requires Python `>=3.11,<3.12`. The development environment inspected for this record reported Python 3.11.9. The repository does not pin a Python patch release.

| Package | Declared version |
|---|---:|
| setuptools (build) | 84.2.1 |
| duckdb | 2.0.1 |
| fastapi | 0.165.0 |
| pyarrow | 26.0.1 |
| pydantic | 2.14.4 |
| pydantic-settings | 2.16.3 |
| python-multipart | 0.0.34 |
| uvicorn[standard] | 0.55.0 |
| httpx (dev) | 0.29.0 |
| import-linter (dev) | 2.17 |
| mypy (dev) | 2.4.1 |
| pytest (dev) | 9.2.0 |
| ruff (dev) | 0.17.6 |

### JavaScript and frontend

The checked environment reported Node.js 24.21.0 and npm 11.19.0. Those runtime versions are not pinned by `package.json`; use Node 24.x and npm 11.x as the verified project baseline.

| Package | Resolved lockfile version |
|---|---:|
| @tanstack/react-query | 5.108.4 |
| react | 19.3.1 |
| react-dom | 19.3.1 |
| react-router | 8.5.3 |
| @testing-library/jest-dom | 8.0.0 |
| @testing-library/react | 16.3.3 |
| @testing-library/user-event | 14.6.13 |
| @types/node | 24.19.2 |
| @types/react | 19.3.0 |
| @types/react-dom | 19.3.0 |
| @vitejs/plugin-react | 6.3.0 |
| jsdom | 31.0.1 |
| openapi-typescript | 7.13.0 |
| oxlint | 1.94.0 |
| typescript | 5.9.3 |
| vite | 8.3.8 |
| vitest | 5.1.2 |

The exact declared ranges remain in `frontend/package.json`; the table records the versions resolved in the committed npm lockfile. The current frontend package version is `0.0.0`; the backend package version is `0.1.0`.

## Architecture and boundaries

- **Target structure:** a single-workstation modular monolith, with backend domain modules and explicit dependency direction. Architecture V2 records AR-02 as Previously agreed (D-002). The planned FastAPI process may spawn isolated job processes; job execution is not implemented yet.
- **Frontend responsibility:** presentation, navigation, user input, and API calls. It must not own authoritative domain or analytics rules. The SPA uses `/api/v1`; the generated contract is based on FastAPI's OpenAPI output.
- **Backend responsibility:** request validation, API/DTO mapping, security checks, use-case services, domain rules, and persistence. Routers should delegate to backend modules rather than implement analytics.
- **Dependency boundary:** the present backend has `app/core` and `app/api/v1`; its import-linter rule prevents `app.core` from depending on the API or application entry point. The broader module/service/repository boundaries remain the target as those modules are implemented.
- **Analytical storage target:** DuckDB is an ephemeral query/processing engine over Parquet; PyArrow handles Parquet metadata, validation, and batch IO. Parquet is the planned canonical analytical artifact.
- **Metadata target:** SQLite in WAL mode is planned for metadata, application state, jobs, and audit data. The current repository has no SQLite schema, migrations, repository layer, or metadata persistence implementation.

## Current implementation versus planned architecture

| Area | Present in this repository | Planned or not implemented |
|---|---|---|
| Frontend | Minimal X-AgenticDB shell, routing/providers, system diagnostics, API client, tests, light/LTR baseline | Full Activity Bar, contextual resizable/collapsible Sidebar, Projects/Sessions, workflow and data screens |
| Backend | FastAPI app factory; local request guard; Problem+JSON handling; `GET /api/v1/health` and `GET /api/v1/system/info`; OpenAPI export | Project/session persistence, ingestion, data processing, jobs, lineage, profiling, quality, cleaning, agent execution |
| Contract pipeline | `backend/openapi/openapi.json`; generated `frontend/src/api/generated/schema.d.ts`; export, generation, and drift-check scripts | Future contracts are added as their backend routes and models are implemented |
| Data stack | DuckDB and PyArrow dependencies; system diagnostics report installed versions | No current data import, Parquet production, or DuckDB analytics implementation |
| Metadata | None | SQLite/WAL metadata storage and migrations |

The Architecture V2 package includes planning-era statements that no backend or application code existed. Those statements describe the evidence available when that package was authored; they are not descriptions of the current repository. The package itself remains unchanged and authoritative for design.

## Decision status integrity

Statuses below follow `08_TECHNICAL_DECISION_REGISTER.md`; this ADR does not promote recommendations:

- **AR-03:** Recommended, awaiting owner approval — single supervisor with DE/DS capability packs. The v0.3.1 D-007 fallback remains in force unless approved.
- **AR-23:** Recommended, not approved — early read-only assistant/Phase RA1. Preserve the v0.3.1 ordering as fallback.
- **AR-21:** Candidate/Unresolved — PDF library selection requires license and extraction-quality evidence.
- **AR-31:** Unresolved — binary failure-within-H formulation remains an assumption pending OQ-1…6.
- **OQ-1…6 and OQ-13:** unresolved domain inputs.
- **AR-36 / WorkflowRun:** whether a separate WorkflowRun entity is needed remains unresolved for Phase 17.
- **LangGraph:** adoption remains deferred; keep the plain state-machine design unless Phase 21 criteria justify a wrapper.

## References

The authoritative source files are maintained in the separate Architecture V2 baseline: `02_ARCHITECTURE_BLUEPRINT.md` (sections 3 and 9–11); `08_TECHNICAL_DECISION_REGISTER.md`; `09_IMPLEMENTATION_ROADMAP.md`; `REFERENCE_MATERIALS/v0.3.1/implementation_v0.3.1.md`; `REFERENCE_MATERIALS/v0.3.1/phase_0_to_6_implementation_spec_v0.3.1.md`; and `REFERENCE_MATERIALS/v0.3.1/frontend_backend_contract_matrix_v0.3.1.md`.
