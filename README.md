# X-AgenticDB

X-AgenticDB is a local-first data engineering workspace. It keeps project data and processing local, records durable job history, and organizes work behind explicit readiness and approval gates.

## Project status

The repository has moved beyond the original Phase 0 shell. The current implementation includes:

- A React, TypeScript, and Vite application with Project, Source, Dataset, Version, and workflow views.
- A FastAPI API with loopback request protection and generated OpenAPI/TypeScript contracts.
- SQLite metadata storage and additive schema migrations.
- Project-scoped original Source intake, including resumable chunk uploads and integrity metadata.
- Persistent Jobs, event history, worker leases, cancellation, recovery, and publication fencing.
- Local CSV conversion using DuckDB and PyArrow, Parquet artifacts, Dataset Version publication, schema/profile metadata, and a deterministic logical-record completeness check.
- A deterministic, proposal-only Planner and guarded Dataset Version deletion with artifact cleanup.

This is an active development branch, not a production-ready release. The configured maximum input size is a limit, not evidence that conversion at that size has been accepted. Large-file performance and the 1.5 GB acceptance gate remain unverified. Dataset Version deletion has not completed independent acceptance; its cross-platform filesystem behavior and historical R5 source provenance remain limitations. See [publication limitations](docs/architecture/PUBLICATION_LIMITATIONS.md).

There is no autonomous Agent execution, remote model integration, predictive modeling, or Data Science workflow in the current product. The intended progression remains **Data Engineering → readiness gate → Agent Planner → separately approved execution → Data Science**. The Planner does not execute its proposals.

## Architecture and development

- [Dataset lifecycle architecture](docs/architecture/DATASET_LIFECYCLE_AUDIT.md)
- [Data lifecycle and deletion design](docs/architecture/DATA_LIFECYCLE_DELETION_DESIGN.md)
- [Publication limitations and acceptance status](docs/architecture/PUBLICATION_LIMITATIONS.md)
- [Windows development setup, tests, quality checks, and API contract commands](docs/dev-setup.md)

## Decisions and research provenance

- [ADR-0001 — Stack and repository layout](docs/decisions/ADR-0001-stack-and-layout.md)
- [ADR-0002 — Local API security](docs/decisions/ADR-0002-local-api-security.md)
- [ADR-0005 — Persistent Jobs](docs/decisions/ADR-0005-persistent-jobs.md)
- [ADR-0006 — Dataset privacy boundary](docs/decisions/ADR-0006-dataset-privacy-boundary.md)
- [Research provenance and licensing status](docs/provenance.md)

The separately maintained Architecture V2 package and v0.3.1 companion documents remain design inputs; they are not duplicated in this repository. Their implementation proposals should be read alongside the current status and decisions above.
