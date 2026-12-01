# X-AgenticDB

X-AgenticDB is intended to provide a local-first workspace for data engineering and predictive modeling, with auditable, approval-gated workflows.

## Development baseline

The repository follows Architecture V2 and the approved v0.3.1 implementation baseline, subject to Architecture V2 decisions and documented fallbacks. Phase 0 is establishing the frontend shell, diagnostics, local API security, and the OpenAPI contract pipeline.

P0-1 validated the original Vite, React, and TypeScript starter with Node.js 24.21.0 and npm 11.19.0. P0-3 adds the minimal application shell and system diagnostics. No backend or application API has been created yet, so the health check currently shows the backend-unavailable notice when `GET /health` cannot be reached. Once health responds, `GET /system/info` is fetched separately; if that endpoint is missing or fails, health remains visible and the page shows a system-information API error.

The dependency set uses TypeScript 5.9.x because openapi-typescript 7.13.0 declares a TypeScript 5 peer dependency; npm 11 rejected the original TypeScript 7.0.2 combination.

## Frontend development

Requirements: Node.js and npm.

From the repository root:

- Install frontend packages: npm --prefix frontend ci
- Start the frontend-only development server: npm --prefix frontend run dev

Available validation commands:

- npm --prefix frontend run lint
- npm --prefix frontend run typecheck
- npm --prefix frontend test
- npm --prefix frontend run build

The API generation script is configured as npm --prefix frontend run gen:api, but it depends on backend/openapi/openapi.json. Do not run it until P0-4 creates the backend and P0-5 exports the backend's actual OpenAPI document. P0-3 does not create or fabricate generated API schemas.

## Architecture references

The authoritative design is the X-AgenticDB-Architecture-Package-Final-v2 baseline. Key documents are:

- 02_ARCHITECTURE_BLUEPRINT.md
- 08_TECHNICAL_DECISION_REGISTER.md
- 09_IMPLEMENTATION_ROADMAP.md
- REFERENCE_MATERIALS/v0.3.1/implementation_v0.3.1.md
- REFERENCE_MATERIALS/v0.3.1/phase_0_to_6_implementation_spec_v0.3.1.md
- REFERENCE_MATERIALS/v0.3.1/frontend_backend_contract_matrix_v0.3.1.md

These documents remain in the Architecture V2 baseline and are not duplicated in this application repository.
