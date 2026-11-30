# Validation plan

## Completed static checks

- Confirmed the exact workspace root and enumerated the actual three top-level folders.
- Located and read-opened the V2 ZIP and extracted package; all 15 top-level package Markdown documents were opened read-only.
- Enumerated each source repository root and opened every root-level regular file; the source candidate paths recorded in source_file_manifest.csv were also read.
- Read local MIT license text for Data Formulator, Flint, MetaGPT, Data-Copilot and CGM-Agent. Confirmed Data-science-agent has no root license file.
- Inspected the adapted ResizeHandle source, direct use site, frontend manifest, and the V2 component/roadmap contracts.
- Retained Data Formulator MIT license and attribution in the curated output.

## Required before integration

1. Confirm the Data Formulator snapshot commit match or record the exact vendor snapshot hash at adoption.
2. Run TypeScript type/build checks in the actual V2 React/Vite repository.
3. Exercise pointer drag direction, pointer capture outside the element, dead-zone threshold, pointer-up/cancel and parent clamping.
4. Add and verify keyboard/screen-reader behavior before exposing a resizer in the app.
5. Check no duplicate React package or style collision in the host frontend.
6. Review the source manifest for complete provenance, license and modification records before release.
7. For each backend module, run its V2 acceptance tests and verify API contracts, migrations, state transitions, privacy constraints and recovery.
8. Verify source repository state against a trustworthy baseline. MetaGPT was already dirty/missing files, and Data-Copilot status hit a Git LFS filter error during this task.

## Explicit limits

The recursive attempt to open every nested workspace file was stopped because it was taking too long. The successful read checks cover the root, top-level package documents, each repository root file, and the selected candidate files; they do not establish universal nested-file readability. No installation, test suite, app build, browser test, or end-to-end integration was run.
