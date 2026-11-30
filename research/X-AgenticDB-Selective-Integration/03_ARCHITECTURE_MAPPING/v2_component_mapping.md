# V2 architecture-to-implementation mapping

The complete field-level matrix is v2_coverage_matrix.csv. This file explains its identifiers, evidence, and coverage meaning.

## Identifier convention

V2 assigns AR-01 through AR-38 to architecture decisions, and AR01 component-diagram aliases such as SPA, API, RT, CX, PL, PV, EX, VR, RS, TR, DE, DSS, KN, RD, JB, GW, AU, DB, FS, DK, and LP. V2 does not assign a stable ID to every module or every responsibility. Coverage IDs COV-001 through COV-057 are local row keys for this map; they do not alter V2. The matrix marks modules without a V2 component ID as such.

V2 document 03 §2 derives twelve Candidate stages from the v0.3.1 stage map; they are not historical role definitions, and AR-03 remains recommended/awaiting owner approval. Rows COV-042 through COV-053 map those logical service groupings to V2 modules. They do not create twelve agents or duplicate the module rows. The four proposed bounded roles R1-R4 are separately mapped in COV-054 through COV-057; AR-04 approval remains pending.

| V2 candidate stage | Coverage row | Native owning module rows | Role/runtime decision |
|---|---|---|---|
| 1 Intake and Canonicalisation | COV-042 | COV-014, COV-015 | Deterministic ingestion service |
| 2 Profiling | COV-043 | COV-018 | Deterministic profiling service |
| 3 Quality Assessment | COV-044 | COV-019 | Deterministic typed rules and findings |
| 4 Cleaning and Transformation | COV-045 | COV-020 | Deterministic plan; approval before write |
| 5 DE Readiness Gate | COV-046 | COV-021 | Persisted readiness evaluator |
| 6 Exploratory Analysis | COV-047 | COV-031 | Deterministic analysis service |
| 7 Target Definition | COV-048 | COV-032, COV-038 | Guided form with owner inputs |
| 8 Labels and Leakage Audit | COV-049 | COV-032 | Deterministic label and leakage services |
| 9 Feature Engineering | COV-050 | COV-033 | Deterministic feature service |
| 10 Split, Train and Compare | COV-051 | COV-034, COV-038 | Modeling service behind TrainingReady |
| 11 Calibrate and Evaluate | COV-052 | COV-034 | One-shot user-authorized final evaluation |
| 12 Predict, Explain and Report | COV-053 | COV-035, COV-036, COV-037 | Three owning services, not a new orchestrator |

| Bounded role from V2 document 03 | Coverage row | Owner | Limit |
|---|---|---|---|
| R1 Intent assistance | COV-054 | agent.router | Clarification only; no tool calls |
| R2 Structured drafting | COV-055 | quality/analysis/agent.planner | Typed drafts only; validation and review required |
| R3 Narration | COV-056 | agent.responder | Text from Evidence only; numbers checked |
| R4 Document assistance | COV-057 | knowledge | Inferred proposals only; user review; document text cannot select tools |

## Coverage result

V2 is a design package, not a running X-AgenticDB application. The source audit states no application implementation exists. The workspace contains six upstream repositories and one output folder created by this task. Only one small source-derived UI adaptation is curated here. No backend module, API, persistence model, workflow, or user flow is implemented by copying upstream code.

## A. Reusable source code selected and curated

- Data Formulator ResizeHandle at 04_CURATED_COMPONENTS/frontend/data_formulator/ResizeHandle.tsx and ResizeHandle.css. It is a derivative of src/components/ResizeHandle.tsx from the local 0.7.0 snapshot. MIT attribution and license are retained. MUI styling was removed. It remains unintegrated.

## B. Adapted components still requiring integration

- ResizeHandle: add it to the future workspace shell, define parent sizing/clamping, theme it, add keyboard/screen-reader behavior, and build/test in the actual Vite app. The curated file alone does not complete the workspace shell.

## C. New X-AgenticDB components with no suitable reusable source

- All V2 backend modules, API and persistence components, ingestion/versioning, jobs, typed tools and policy, DE/DS domain services, readiness gates, knowledge pipeline, privacy controls, and grounded agent pipeline. Their destinations, dependencies, validation states, and roadmap priorities are listed row by row in the CSV.

## D. Capabilities intentionally deferred

- Flint chart dependency/renderer pending chart contract and bundle evaluation; LangGraph pending Phase 21 parity/benefit criteria; KL2 embeddings/hybrid/reranking/OCR pending KL0 evaluation; Excel/DB/archive ingestion; advanced optimization/anomaly methods; multi-user/cloud infrastructure. These follow V2 decisions and roadmap.

## Coverage semantics

- Existing implementation coverage refers only to code present in an upstream source or curated output. None of that means the X-AgenticDB module is implemented.
- NEW - X-AgenticDB native means no suitable source implementation was selected; the named responsibility must be developed against V2.
- PATTERN ONLY means the upstream idea is recorded but the implementation remains native to X-AgenticDB.
- ADAPT means source-derived code is in the curated output with documented changes and still needs application integration.
- DEFER means V2 or the evidence gates place the capability outside the current integration foundation.
- Validation is source/static inspection unless a row explicitly says otherwise. No application integration or end-to-end tests passed.

## V2 inventory reconciliation (audit, 2026-11-30)

The component/module scope was reconciled against `02_ARCHITECTURE_BLUEPRINT.md` §3 and `UML/architecture/AR01_component_diagram.puml`. Every one of the 21 V2 modules is mapped below. The AR01 aliases are also covered; the external provider alias LP is represented at the LLM gateway boundary in COV-012, not as a new X-AgenticDB module.

| V2 module | Coverage rows |
|---|---|
| `core` | COV-006 |
| `storage` | COV-007, COV-008 |
| `projects` | COV-009 |
| `audit` | COV-010 |
| `jobs` | COV-011 |
| `llm` | COV-012 |
| `ingestion` | COV-014, COV-042 |
| `datasets` | COV-015, COV-016, COV-042 |
| `profiling` | COV-018, COV-043 |
| `quality` | COV-019, COV-044 |
| `cleaning` | COV-020, COV-045 |
| `analysis` | COV-031, COV-047 |
| `targets` | COV-032, COV-038, COV-048, COV-049 |
| `features` | COV-033, COV-050 |
| `modeling` | COV-034, COV-038, COV-051, COV-052 |
| `prediction` | COV-035, COV-053 |
| `explain` | COV-036, COV-053 |
| `reporting` | COV-037, COV-053 |
| `knowledge` | COV-022, COV-023, COV-057 |
| `readiness` | COV-021, COV-038, COV-046 |
| `agent` | COV-024 through COV-030, COV-054 through COV-056 |

| AR01 diagram alias | Coverage rows |
|---|---|
| SPA | COV-001 through COV-004 |
| API | COV-005 |
| RT / CX / PL / PV / EX / VR / RS | COV-025 / COV-024 / COV-026 / COV-027 / COV-028 / COV-029 / COV-030 and COV-054 through COV-056 |
| TR | COV-013 |
| DE | COV-014 through COV-021 and COV-042 through COV-046 |
| DSS | COV-031 through COV-038 and COV-047 through COV-053 |
| KN | COV-022, COV-023, COV-057 |
| RD | COV-021, COV-038, COV-046 |
| JB | COV-011 |
| GW / LP | COV-012 |
| AU | COV-010 |
| DB | COV-007 |
| FS | COV-008, COV-040 |
| DK | COV-017 |

`v2_evidence_crosswalk.csv` identifies the V2 source file and section or diagram for each of the 57 local coverage IDs. COV-013 cites the canonical tool catalog; module rows cite the V2 per-stage/tool or algorithm sections where those details are defined. The matrix is complete against the 21-module and AR01 component inventories, plus the 12 derived Candidate stages and four bounded roles. It is not an atomized one-row-per-tool or one-row-per-algorithm inventory. No module or AR01 alias omission was found in this scope. COV-042 through COV-057 are explicitly derived/recommended mappings, not separately implemented or approved Agents.
