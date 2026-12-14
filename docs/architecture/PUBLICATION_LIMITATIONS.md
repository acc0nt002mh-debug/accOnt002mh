# Implementation and Publication Limitations

This document records known limits of the current development branch so that implementation status is not mistaken for independent acceptance.

## Dataset Version deletion

The current code has operation-scoped authorization, active scope barriers, append-only lineage protections, and attempt-safe artifact cleanup. Migration 0011 adds a guard that prevents leaving the `protecting` state while the deletion operation's scope barrier remains active. The normal deletion path retires the barrier before transitioning state.

The exact historical source snapshot for the earlier R5 changes was not recoverable from the reviewed worktree and available research files. The current code can be reviewed as a single implementation, but its exact R5-versus-original-Phase-2 diff is not established here. Do not describe R5 as independently accepted on the basis of this repository history alone.

Windows filesystem behavior requires the Windows-specific cleanup tests to pass in CI or another verified Windows test environment. Merely having Windows test cases in the repository is not proof of platform safety.

## Data conversion

The configured maximum input size is a policy limit, not a conversion-capacity guarantee. The large-file acceptance target, resource behavior, and 4 GiB conversion have not been accepted by this document. Dataset Version publication must remain fail-closed when the independent CSV logical-record completeness check is uncertain or disagrees with the generated Raw Text Parquet.

## Planner and later product stages

The current Planner is deterministic and proposal-only. Agent execution and Data Science/predictive-model capabilities are future stages, after the Data Engineering readiness gate and separately approved execution path.
