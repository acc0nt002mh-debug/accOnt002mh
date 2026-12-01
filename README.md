# X-AgenticDB

X-AgenticDB is a local-first workspace for data engineering and predictive modeling, designed around auditable, approval-gated workflows.

## Current application status

This repository is an early application foundation, not a completed product. The completed Phase 0 foundation includes a React/Vite frontend shell with system diagnostics, a FastAPI backend with health and system-information endpoints, a loopback local-request guard, and an OpenAPI-to-TypeScript contract pipeline.

Project/session management, data import and processing, SQLite metadata persistence, background jobs, agent workflows, and predictive-model features are not implemented yet. DuckDB and PyArrow are declared backend dependencies, but the current application does not yet provide data-processing workflows. SQLite/WAL metadata storage and Parquet artifacts remain architectural plans.

The implementation follows the v0.3.1 specification subject to explicit Architecture V2 amendments, fallbacks, and decision-status labels. The Architecture V2 baseline remains the authority; it is maintained separately and is not copied into this repository.

## Development

See [docs/dev-setup.md](docs/dev-setup.md) for the Windows-first setup, local URLs, validation commands, and OpenAPI generation/drift checks.

## Decision records and provenance

- [ADR-0001 — Stack and repository layout](docs/decisions/ADR-0001-stack-and-layout.md)
- [ADR-0002 — Local API security](docs/decisions/ADR-0002-local-api-security.md)
- [Research provenance](docs/provenance.md)

## Architecture authority

Use the separately maintained X-AgenticDB Architecture Package V2 and its v0.3.1 companion documents as the design authority:

- `02_ARCHITECTURE_BLUEPRINT.md`
- `08_TECHNICAL_DECISION_REGISTER.md`
- `09_IMPLEMENTATION_ROADMAP.md`
- `REFERENCE_MATERIALS/v0.3.1/implementation_v0.3.1.md`
- `REFERENCE_MATERIALS/v0.3.1/phase_0_to_6_implementation_spec_v0.3.1.md`
- `REFERENCE_MATERIALS/v0.3.1/frontend_backend_contract_matrix_v0.3.1.md`

The Architecture V2 files are intentionally not duplicated or modified here.
