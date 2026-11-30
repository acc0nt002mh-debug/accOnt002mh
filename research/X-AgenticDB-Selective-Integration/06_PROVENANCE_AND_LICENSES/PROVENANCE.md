# Provenance and licensing

The only source-derived code in this curation is the adapted ResizeHandle component from Microsoft Data Formulator. The copyright and MIT notice remain in the source file, and the upstream LICENSE is retained under LICENSES/data-formulator-MIT.txt.

## Ledger scope and audit status

`SOURCE_MANIFEST.csv` is the provenance ledger for curated artifacts only: one adapted component record and one retained-license copy record. It is intentionally not an inventory of the six inspected repositories; that inventory, repository state, inspection scope, and adoption decisions are in `01_SOURCE_INVENTORY/source_register.md`, `source_file_manifest.csv`, and `02_ADOPTION_DECISIONS/adoption_matrix.csv`.

The root `pyproject.toml` in the local Data Formulator snapshot declares version 0.7.0; the repository has no Git metadata, so its match to the V2 evidence commit remains UNVERIFIED. The copied MIT license was SHA-256 compared with the local upstream `LICENSE` and matched. The adapted component has no build or runtime validation.

Original source: 01_SOURCE_REPOSITORIES/data-formulator-0.7.0/src/components/ResizeHandle.tsx.
Curated targets: 04_CURATED_COMPONENTS/frontend/data_formulator/ResizeHandle.tsx; 04_CURATED_COMPONENTS/frontend/data_formulator/ResizeHandle.css.
Source snapshot version: 0.7.0 in the directory and Python package metadata. The snapshot has no .git metadata. V2 reference material records tag 0.7.0 and commit 1e12969cc0a51f27cd4eb49118798daabc6633e8; the local snapshot-to-commit match could not be independently checked.
License: MIT, read from the local upstream LICENSE file.
Changes: MUI Box/sx was replaced with native DOM/CSS; pointer cancellation now finishes an active drag. No X-AgenticDB business logic or data access was added.
Dependencies: React only, supplied by the future V2 frontend; no upstream manifest was copied.
Validation: source file and MIT license were read. No TypeScript build or interaction test was run. Integration is pending.

No source code was copied from Flint, MetaGPT, Data-Copilot, CGM-Agent, or Data-science-agent. Their decisions and evidence are in the adoption matrix and source manifest.
