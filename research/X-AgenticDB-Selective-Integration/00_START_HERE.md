# X-AgenticDB Selective Integration

This is the V2-aligned implementation foundation produced from the corrected workspace. It records the available source code, adoption decisions, the module/component-level coverage crosswalk against V2, and the implementation backlog. It does not implement the X-AgenticDB application.

## Start with these files

1. 03_ARCHITECTURE_MAPPING/v2_coverage_matrix.csv - 57 implementation rows with responsibility, source, classification, destination, coverage, gaps, dependencies, validation and priority.
2. 03_ARCHITECTURE_MAPPING/v2_evidence_crosswalk.csv - V2 documents, sections and diagrams supporting each coverage row.
3. 03_ARCHITECTURE_MAPPING/v2_component_mapping.md - reconciled module/AR01 inventory, coverage scope and A-D status.
4. 08_DECISIONS_AND_FUTURE_WORK/implementation_backlog.md - ordered phases and acceptance gates aligned to the V2 roadmap.
5. 02_ADOPTION_DECISIONS/adoption_matrix.csv and technical_assessment.md - source adoption choices.
6. 01_SOURCE_INVENTORY/source_register.md and source_file_manifest.csv - repository state, license evidence and inspection scope.
7. 06_PROVENANCE_AND_LICENSES/PROVENANCE.md and SOURCE_MANIFEST.csv - curated-artifact provenance ledger (not the six-repository inventory).
8. FINAL_AUDIT_REPORT.md, AUDIT_GAPS_AND_LIMITATIONS.md, and AUDIT_CHANGELOG.md - strict-scope findings, remaining gates, and file-change record.
9. 07_VALIDATION/test_results.md - checks actually executed, blocked checks and checks not run.

## Current result

- One Data Formulator resize-handle component was adapted and curated. It is not integrated into an application.
- No backend component, application shell, API, storage model, agent workflow, data processing service or model capability is implemented.
- The other five source projects contribute patterns, have code reuse rejected, or remain deferred. No complete upstream application or dependency manifest was copied.
- All matrix entries with no suitable source are explicitly marked NEW - X-AgenticDB native.

## Scope guard

Architecture Package V2 remains the authority. AR-01 through AR-38 are V2 decision identifiers; COV-001 through COV-057 are local matrix row identifiers only. V2 recommendations marked awaiting owner approval remain conditional. Source-derived files in this folder are curated inputs, not evidence that their V2 destination is implemented.
