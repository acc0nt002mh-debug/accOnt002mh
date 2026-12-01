# Research provenance

This ledger describes the evidence used for X-AgenticDB's current application foundation. It distinguishes UI/UX inspiration, architecture or product concepts, and source-code reuse. A design concept is not source-code reuse, and a project appearing here does not imply that its code is present in this repository.

## Verified reference and application use

| Source | Identity and evidence | Relationship to X-AgenticDB | License/provenance status |
|---|---|---|---|
| Microsoft Data Formulator | The Architecture V2 package's v0.3.1 companion, `REFERENCE_MATERIALS/v0.3.1/implementation_v0.3.1.md` `U.5` (research record dated 2026-11-25), records repository `https://github.com/microsoft/data-formulator`, release tag **0.7.0**, titled “Data Formulator 0.7,” released by `Chenglong-MS` on 28 May 2026, tag commit `1e12969cc0a51f27cd4eb49118798daabc6633e8` (GitHub shows a verified signature). It also records PyPI package `data-formulator 0.7.0` (release files dated 28 May 2026) and the Microsoft Research blog post “Data Formulator 0.7: AI-powered data analytics for enterprise data,” published 28 May 2026. `U.5` says later releases exist (including 0.8.0b1) and the main branch is ahead; this record refers only to tag 0.7.0. | **UI/UX inspiration and concept reference only.** V2 records persistent/restorable work sessions as an adopted concept; that does not mean the feature is implemented here. The compact Top Bar, Activity Bar, contextual Sidebar, resizing/collapse behavior, and Model Setup are owner-specified requirements; V2 says their presence in Data Formulator 0.7.0 was not verified. No Data Formulator source code or assets are reused in this application repository. | Architecture V2 `U.5`, researched 2026-11-25, noted the MIT license badge but had not opened the tag's LICENSE. Independent P0-6 review subsequently verified the LICENSE at the exact upstream tag: [`LICENSE`](https://github.com/microsoft/data-formulator/blob/0.7.0/LICENSE), tag commit `1e12969cc0a51f27cd4eb49118798daabc6633e8`, LICENSE blob SHA `9e841e7a26e4eb057b24511e7b92d42b257a80e5`, **MIT License**, verified 2026-12-01. This verifies the tag's license; it does not indicate source-code or asset reuse. |

The `REFERENCE_MATERIALS/v0.3.1/implementation_v0.3.1.md` `U.5` research record says the release notes/blog describe connectors, a data-loading agent, a conversational agent with thread memory (“Data Thread”), an interactive chart-refinement canvas, report export, and persistent sessions/workspaces. That same section explicitly says no source tree, screenshots, or UI code were inspected for the listed shell elements. These descriptions are not claims that X-AgenticDB has those features.

## Other researched projects

The separate selective-integration audit inventory names the projects below. P0-6 did not repeat their repository, revision, file, license, or implementation-use audit. They are therefore marked **UNVERIFIED** for this application's provenance. No external source-code integration is authorized or performed by P0-6.

| Project | Repository as listed in the separate audit inventory | Release/commit, files, license, and actual use in this app | Status |
|---|---|---|---|
| Flint chart | `https://github.com/microsoft/flint-chart` | Not reverified for this app; no source-code adoption is claimed | **UNVERIFIED** |
| MetaGPT | `https://github.com/FoundationAgents/MetaGPT` | Not reverified for this app; no source-code adoption is claimed | **UNVERIFIED** |
| Data-Copilot | `https://github.com/ZJU-OmniAI/Data-Copilot` | Not reverified for this app; no source-code adoption is claimed | **UNVERIFIED** |
| CGM-Agent | `https://github.com/yanjunCC/cgm-agent-release` | Not reverified for this app; no source-code adoption is claimed | **UNVERIFIED** |
| Data Science Agent | `https://github.com/Anas-Abd-ElAziz/Data-science-agent` | Not reverified for this app; no source-code adoption is claimed | **UNVERIFIED** |

The repository URLs above are copied from the source register in the separate research/audit workspace; they are not evidence of a pinned revision or license in this application repository. The earlier audit records a curated ResizeHandle from Data Formulator outside this application repository. It is not integrated here.

## Provenance limits

- The Architecture V2 baseline and research audit package are maintained outside this application repository and are not copied into it.
- No exact source file, license, release, or commit for the five projects marked UNVERIFIED is asserted here.
- No external source code or assets were added in the P0-6 documentation phase.
- Future source reuse requires a separate decision with verified repository/revision, exact files, applicable license, modifications, dependency impact, and validation evidence before integration.
