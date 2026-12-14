# ADR-0006: Local Dataset Processing and Intelligence Privacy Boundary

- Status: Accepted for the Phase 2 implementation branch
- Date: 2026-12-10

## Decision

Dataset files and row-level values remain inside the local workspace. Conversion,
validation, profiling, and quality processing run locally through DuckDB and
PyArrow. The ingestion and conversion pipeline makes no LLM, remote API, or
embedding calls.

Future model-facing code may receive only a versioned, minimized Dataset
Intelligence Context. Its allowlisted fields are Project, Dataset, and Dataset
Version identifiers; row and column counts; generated column references;
logical types; null percentages; coarse cardinality classes; approved quality
warning codes; lineage identifiers; and resource constraints. Column names,
file names, filesystem paths, cell values, examples, rejected rows, and parser
excerpts are excluded by default. An `unknown` cardinality is used when a
summary was not computed; the system must not fabricate a value.

Column names and statistical summaries can still be sensitive. Any future
expansion of the context requires an explicit classification and allowlist
change, minimization review, redaction behavior, and privacy tests. Local row
previews belong in the local UI and are not model context.

Any future data tools must be typed and allowlisted. They may execute only
locally against an authorized Project and immutable Dataset Version, using
declarative requests with row, time, memory, and output limits. Arbitrary paths,
database connections, unrestricted SQL, and direct model access to files are
prohibited. Tool outputs, errors, logs, memory, and retrieval use the same
classification boundary.

When model providers are introduced, local inference is the default. Remote
providers require an explicit user opt-in and approval of the applicable
information-sharing policy. Routing must never silently fall back to a remote
provider.

## Current implementation

- Source staging, hashing, conversion, Parquet validation, and profiling are
  local operations.
- Dataset Intelligence Context is versioned and excludes source names, paths,
  column names, and raw values.
- The planner currently makes deterministic, proposal-only plans. It does not
  call a model or execute proposed tools.
- Tests assert that synthetic source values, names, and paths do not appear in
  planner responses or persisted model-facing context. There is no LLM client,
  embedding store, or remote-provider fallback in this slice.
