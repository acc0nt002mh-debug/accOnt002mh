# Source register

Inspection date: 2026-11-30. URLs and source revisions below were read from the local workspace and Git metadata. No network fetch or source update was performed.

## Workspace access evidence

Confirmed root: [LOCAL_WORKSPACE_ROOT].
Actual top-level contents: 00_ARCHITECTURE_BASELINE, 01_SOURCE_REPOSITORIES, 02_CODEX_OUTPUT.
V2 archive: 00_ARCHITECTURE_BASELINE/X-AgenticDB-Architecture-Package-Final-v2.zip.
Extracted package: 00_ARCHITECTURE_BASELINE/X-AgenticDB-Architecture-Package-Final-v2/.
Source repository directories: cgm-agent-release, Data-Copilot, data-formulator-0.7.0, Data-science-agent, flint-chart, MetaGPT.

Read-open check: the workspace root, baseline folder, extracted package top level, and each of the six source repository roots enumerated successfully. All 15 top-level V2 Markdown files and every top-level regular file in the repositories opened read-only and yielded a byte. The individual source files listed in source_file_manifest.csv also opened. This was not an exhaustive read of every nested repository file: a recursive open-every-file probe was stopped because it ran too long. Therefore this report does not claim every nested file is readable.

The V2 ZIP exists and was opened for a first-byte read; its extracted directory was independently enumerated. No original input was written by this task.

## Repository inventory

| Source | Local folder | URL | Local revision evidence | License evidence | Inspection status |
|---|---|---|---|---|---|
| Data Formulator | data-formulator-0.7.0 | https://github.com/microsoft/data-formulator | py-src package version 0.7.0; no .git directory. V2 evidence record states tag 0.7.0, commit 1e12969cc0a51f27cd4eb49118798daabc6633e8; exact snapshot match not independently verified. | MIT LICENSE read locally. | Relevant React component, use site, package manifest, and license inspected. |
| Flint chart | flint-chart | https://github.com/microsoft/flint-chart | branch main; commit cd3c6fb00701e26a3a29ab6499eb2a9f09c599c1; package flint-chart 1.1.1. | MIT LICENSE and package metadata read locally. | React package exports, peer/dependency declarations, and README inspected. |
| MetaGPT | MetaGPT | https://github.com/FoundationAgents/MetaGPT | branch main; commit 11cdf466d042aece04fc6cfd13b28e1a70341b1f. | MIT LICENSE read locally. | README/docs inspected. The checkout has no metagpt package in its working tree; the README-referenced DataInterpreter source could not be inspected. Git status showed extensive pre-existing deletions/untracked files. |
| Data-Copilot | Data-Copilot | https://github.com/ZJU-OmniAI/Data-Copilot | branch main; commit ee9a7dca78eccf4f24be41e1bb230b8384a52041. | MIT LICENSE read locally. | Dispatcher/tool lookup, Gradio app, market-tool module, and requirements inspected. Git status encountered a Git LFS filter-process error on assets/video2.GIF. |
| CGM-Agent | cgm-agent-release | https://github.com/yanjunCC/cgm-agent-release | branch main; commit e5d63e4ef220a3fc55d7c0c9d520f1627d1f17cb. | MIT LICENSE read locally. | DSPy ReAct orchestration, signatures, tool modules, and requirements inspected. No health datasets copied. |
| Data Science Agent | Data-science-agent | https://github.com/Anas-Abd-ElAziz/Data-science-agent | branch master; commit b3ac898eff10765bbf6d8fb78c258c83864a6bcb. | No root LICENSE/COPYING/NOTICE file found. | FastAPI API, LangGraph graph, service/session/checkpoint code, and pinned requirements inspected. No code copied because licensing is unverified. |

The current audit baseline confirms MetaGPT is dirty and Data-Copilot Git status is blocked by a Git LFS subprocess error. This audit used read-only commands and did not edit either source directory; it does not assert when those repository states originated.

## Final audit repository baseline (2026-11-30)

Git metadata was captured before further source inspection. “Clean” means Git status returned only the branch/upstream line. A Git status failure is recorded as BLOCKED, not interpreted as clean. Data Formulator has no .git directory, so its remote, branch, commit, and worktree status are unavailable.

| Source / local directory | Configured origin | Branch | HEAD | Working-tree status at audit start | License evidence | Adoption decision and blocker |
|---|---|---|---|---|---|---|
| Data Formulator / data-formulator-0.7.0 | Not available (no Git metadata) | Not available | Not available | Not available | Root LICENSE, MIT, read fully | ADAPT only src/components/ResizeHandle.tsx; root pyproject.toml says 0.7.0. Match to V2 evidence commit 1e12969cc0a51f27cd4eb49118798daabc6633e8 is UNVERIFIED. |
| Flint / flint-chart | https://github.com/microsoft/flint-chart.git | main | cd3c6fb00701e26a3a29ab6499eb2a9f09c599c1 | Clean (## main...origin/main, status exit 0) | Root LICENSE, MIT, read fully | DEFER until chart DTO, renderer needs, accessibility and bundle impact are evaluated. |
| MetaGPT / MetaGPT | https://github.com/FoundationAgents/MetaGPT.git | main | 11cdf466d042aece04fc6cfd13b28e1a70341b1f | DIRTY: 1,255 tracked deletions and 191 untracked paths (1,446 status entries) | Root LICENSE, MIT, read fully | PATTERN ONLY for documented concepts. The metagpt/ package is absent; no DataInterpreter implementation behavior inferred. Runtime/code-generation reuse rejected. |
| Data-Copilot / Data-Copilot | https://github.com/ZJU-OmniAI/Data-Copilot.git | main | ee9a7dca78eccf4f24be41e1bb230b8384a52041 | BLOCKED: git status exit 128; sh.exe could not create a signal pipe (Win32 error 5), Git LFS filter-process could not read greeting, then assets/video2.GIF: clean filter lfs failed. No repair/download attempted. | Root LICENSE, MIT, read fully | PATTERN ONLY for the inspected allowlisted lookup and named-result reference. Runtime, Gradio UI and finance tools rejected. Worktree cleanliness cannot be verified. |
| CGM-Agent / cgm-agent-release | https://github.com/yanjunCC/cgm-agent-release.git | main | e5d63e4ef220a3fc55d7c0c9d520f1627d1f17cb | Clean (## main...origin/main, status exit 0) | Root LICENSE, MIT, read fully | PATTERN ONLY for separating operation selection from deterministic local computation; no health prompts or code reused. |
| Data Science Agent / Data-science-agent | https://github.com/Anas-Abd-ElAziz/Data-science-agent.git | master | b3ac898eff10765bbf6d8fb78c258c83864a6bcb | Clean (## master...origin/master, status exit 0) | No root LICENSE, COPYING, or NOTICE found | PATTERN ONLY for API/service separation. Code reuse remains blocked pending applicable license evidence; no code copied. |

Data Formulator version correction: its repository-root pyproject.toml declares version 0.7.0; the root frontend package.json declares app version 0.1.0 and React ^18.2.0. The snapshot has no Git metadata. Do not state that the local snapshot matches the V2 reference commit.

## File-level inspection scope

source_file_manifest.csv lists all 15 top-level V2 Markdown documents and, after this traceability closure, the seven exact UML/PUML diagrams cited by the coverage crosswalk. Documents 02 and 03 are PARTIALLY INSPECTED; the other 13 Markdown documents are FULLY INSPECTED. All seven listed diagrams were read in full and are FULLY INSPECTED, with the diagram elements actually reviewed recorded per row. The manifest also lists each selected source path and the three absent root-license candidates for Data Science Agent. Source code files were usually inspected only at the named component/function/boundary, so those entries are PARTIALLY INSPECTED; manifests are METADATA ONLY; complete license texts and the isolated ResizeHandle implementation are FULLY INSPECTED.

The uninspected remainder is every nested repository file not named in source_file_manifest.csv. No exhaustive path-by-path listing, recursive read, or unreadable-file count was produced. The source manifest describes audit scope, not a claim that every file in all six repositories was inspected. MetaGPT's missing source path and Data Science Agent's absent license files are marked NOT AVAILABLE.

## Coverage and provenance reconciliation

The source-file manifest contains 59 records: 22 V2 evidence artifacts (15 Markdown documents and seven fully inspected UML/PUML diagrams) plus 37 source-repository evidence rows (including explicit NOT AVAILABLE rows). This closes the crosswalk-to-manifest gap for its seven diagram references and preserves the earlier V2-document coverage. `06_PROVENANCE_AND_LICENSES/SOURCE_MANIFEST.csv` remains deliberately narrow: it contains the adapted component and retained license-copy records only. It is not the six-repository inventory.

At component level, `v2_component_mapping.md` reconciles all 21 modules from `02_ARCHITECTURE_BLUEPRINT.md` §3 and every AR01 diagram alias; `v2_evidence_crosswalk.csv` points each local COV row to exact V2 document filenames and sections, decision rows, or diagram paths. Its seven diagram paths each have a matching FULLY INSPECTED manifest row. Candidate stages and bounded roles are recorded as derived/recommended design groupings, not implemented Agents.
