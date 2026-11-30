# Validation and test results

Audit date: 2026-11-30. Validation below is divided into structural/evidence checks, checks that failed or were blocked, and checks not executed. CSV parsing and source inspection are not functional tests.

## 1. EXECUTED AND PASSED

- Confirmed the exact workspace root and actual top-level directories: 00_ARCHITECTURE_BASELINE, 01_SOURCE_REPOSITORIES, and 02_CODEX_OUTPUT.
- Confirmed the existing integration output directory and enumerated its 23 pre-audit files and folder structure; reviewed all 23 files. The 05_XADB_ADAPTERS directory was empty.
- Located the V2 ZIP and extracted package. The extracted package has 15 top-level Markdown documents; the source manifest lists all 15 individually with inspection status. For this final correction, confirmed that all seven UML/PUML diagrams cited by the crosswalk exist and read their complete contents; each is recorded FULLY INSPECTED with its inspected scope.
- Captured each repository's remote, branch, HEAD, and available Git status before further repository inspection. Exceptions are recorded below and in source_register.md.
- Parsed all five package CSVs with consistent column counts: source_file_manifest (59 rows, 8 columns), adoption_matrix (13, 8), v2_coverage_matrix (57, 12), v2_evidence_crosswalk (57, 3), and SOURCE_MANIFEST (2, 11). The 59 manifest records comprise 22 V2 artifacts (15 Markdown documents and seven diagrams) plus 37 source-repository evidence rows.
- Checked that coverage IDs COV-001 through COV-057 are unique and sequential, every required coverage field is populated, and the evidence crosswalk has exactly one matching row for each coverage ID.
- Checked source-file manifest statuses use the defined inspection classifications and cover 22 V2 artifact records (15 Markdown documents and seven fully inspected UML/PUML diagrams) plus 37 source-repository evidence records.
- Checked manifest source paths, curated destinations, provenance original/curated paths, every V2 evidence document and diagram reference, required license/notice files, and explicit local Markdown links. All 57 crosswalk IDs match the coverage matrix; all referenced documents/diagrams exist and each cited V2 artifact has a manifest row. No missing referenced path was found.
- Checked that crosswalk document references use exact V2 filenames; section references were matched to actual V2 headings/phase entries, and decision-table references identify exact AR rows where that table is unheaded.
- Compared the SHA-256 of the local Data Formulator MIT LICENSE with the retained license copy; they match.
- Reconciled the 57 coverage IDs against all 21 V2 modules, all AR01 diagram aliases, the 12 derived Candidate stages, and four bounded roles. No module or alias omission was found at this component-level scope.
- Read the curated ResizeHandle and available upstream source; documented preserved behavior, modifications, pointer-capture limits, accessibility gaps, and non-integration status.

These are documentation and provenance checks. They do not establish that application code works.

## 2. EXECUTED AND FAILED / BLOCKED

- Data-Copilot Git status returned exit 128. Git's sh.exe reported it could not create a signal pipe (Win32 error 5); the Git LFS filter-process could not read its greeting and failed the clean filter for assets/video2.GIF. Worktree cleanliness is unknown; no repair or download was attempted.
- MetaGPT Git status succeeded but reported a dirty tree: 1,255 tracked deletions and 191 untracked paths. The metagpt source package and README-referenced DataInterpreter file are absent from the working tree.
- Data Formulator has no Git metadata. The local root pyproject.toml identifies snapshot version 0.7.0, but matching it to the V2 reference commit could not be established.
- Data Science Agent code-reuse check is blocked by absent root LICENSE/COPYING/NOTICE evidence. No code was copied.

These outcomes do not invalidate the pattern-only decisions or the decision to adapt the isolated Data Formulator component, but they limit source-state and exact-revision verification.

## 3. NOT EXECUTED / PLANNED

- TypeScript compilation, lint, frontend build, host-app integration, browser checks, or React-version compatibility checks. No X-AgenticDB frontend package or dependency environment exists here.
- Pointer interaction tests for pointer-up, pointer-cancel, unexpected lostpointercapture, dead-zone boundaries, parent clamping, or resizing after capture loss.
- Keyboard, focus, semantic, screen-reader, orientation, or value-feedback tests for the resizer.
- Backend tests, API/OpenAPI checks, database migration checks, job recovery checks, privacy canaries, end-to-end checks, and performance benchmarks. No X-AgenticDB backend exists.
- Upstream test suites; no upstream packages were installed.
- Exhaustive enumeration and read-open testing of every nested file in all six repositories. Files not listed in source_file_manifest.csv remain uninspected; no unreadable-file count is claimed.
- Exact Data Formulator snapshot-to-commit verification.
- Owner decisions and V2 technical gates remain as recorded in AUDIT_GAPS_AND_LIMITATIONS.md and the implementation backlog.

No build, functional test, or production-readiness result is claimed.
