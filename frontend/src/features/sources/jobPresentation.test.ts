import { describe, expect, it } from "vitest";
import type { JobOut } from "../../api/contracts";
import { getJobPresentation } from "./jobPresentation";

function input(overrides: Partial<JobOut> = {}) {
  return {
    state: "running" as const,
    progress: { stage: "converting" as const, completed: 0, total: 0, unit: "items" as const },
    phase: null,
    ...overrides,
  };
}

describe("getJobPresentation", () => {
  it("shows queued work as waiting even when the snapshot retains an earlier phase and counters", () => {
    const result = getJobPresentation(input({
      state: "queued",
      phase: "schema_census",
      progress: { stage: "converting", completed: 8, total: 14, unit: "items" },
    }));

    expect(result).toMatchObject({
      stateLabel: "Waiting for a worker",
      summary: "Waiting for a worker",
      activePhase: null,
      phaseLabel: null,
      progressLabel: null,
    });
  });

  it("labels a running current phase and only reports authoritative count progress", () => {
    const result = getJobPresentation(input({
      phase: "raw_text_writing",
      progress: { stage: "converting", completed: 12, total: 20, unit: "rows" },
    }));

    expect(result).toMatchObject({
      stateLabel: "Running",
      summary: "Running · Stage raw text · 12 of 20 rows",
      activePhase: "raw_text_writing",
      phaseLabel: "Stage raw text",
      progressLabel: "12 of 20 rows",
    });
    expect(result.summary).not.toMatch(/%|ETA|next/i);
  });

  it("does not invent a current phase when a running snapshot has none", () => {
    const result = getJobPresentation(input({ phase: null }));
    expect(result.activePhase).toBeNull();
    expect(result.phaseLabel).toBeNull();
    expect(result.summary).toBe("Running · Converting");
    expect(result.summary).not.toMatch(/\d+%|ETA|next/i);
  });

  it("treats a recovered running snapshot without a phase as running without an active phase", () => {
    const result = getJobPresentation(input({ state: "running", phase: null }));
    expect(result.summary).toBe("Running · Converting");
    expect(result.activePhase).toBeNull();
  });

  it("marks recovered work and suppresses phase, stage, and counters retained from an earlier attempt", () => {
    const result = getJobPresentation({
      ...input({ phase: "schema_census", progress: { stage: "converting", completed: 8, total: 14, unit: "items" } }),
      recovered: true,
    });
    expect(result).toMatchObject({
      stateLabel: "Running — recovered",
      summary: "Running — recovered",
      activePhase: null,
      phaseLabel: null,
      progressLabel: null,
    });
    expect(result.summary).not.toContain("schema");
    expect(result.summary).not.toContain("8 of 14");
  });

  it("uses a closed failure mapping and never returns an unknown error code or diagnostic", () => {
    const safeCases = [
      ["EMPTY_DATASET_OUTPUT", "raw_text_writing", "conversion", "No data records were parsed; no Dataset Version was published."],
      ["SOURCE_INTEGRITY_MISMATCH", "source_integrity_check", "integrity", "The Source integrity check failed."],
      ["SOURCE_INTEGRITY_METADATA_MISSING", "source_integrity_check", "integrity", "Source integrity metadata is unavailable."],
      ["SOURCE_FORMAT_UNSUPPORTED", "csv_sniffing", "input_format", "This Source format is not supported for conversion."],
      ["SOURCE_TOO_LARGE", "resource_preflight", "resource_limit", "The Source exceeds the configured conversion size limit."],
      ["INSUFFICIENT_DISK_SPACE", "resource_preflight", "resource_limit", "Available storage is insufficient to begin conversion."],
      ["SOURCE_ARTIFACT_UNAVAILABLE", "source_loading", "storage_io", "The stored Source artifact is unavailable."],
      ["STORAGE_UNAVAILABLE", "source_loading", "storage_io", "Required local storage is unavailable."],
    ] as const;
    for (const [error_code, failure_stage, error_category, message] of safeCases) {
      const known = getJobPresentation({ state: "failed", error_code, failure_stage, error_category });
      expect(known.failureMessage).toBe(message);
    }

    const conversionFailure = getJobPresentation({
      state: "failed",
      error_code: "CONVERSION_FAILED",
      failure_stage: "schema_census",
      error_category: "conversion",
    });
    expect(conversionFailure.failureMessage).toBe("Conversion stopped during infer schema.");

    const unknown = getJobPresentation({
      state: "failed",
      error_code: "PRIVATE_DIAGNOSTIC_SENTINEL",
      failure_stage: "raw_text_writing",
      error_category: "conversion",
    });
    expect(unknown.failureMessage).toBe("The operation could not be completed. Review its safe workflow status.");
    expect(unknown.failureMessage).not.toContain("PRIVATE_DIAGNOSTIC_SENTINEL");

    const mismatched = getJobPresentation({
      state: "failed",
      error_code: "EMPTY_DATASET_OUTPUT",
      failure_stage: "schema_census",
      error_category: "conversion",
    });
    expect(mismatched.failureMessage).toBe("The operation could not be completed. Review its safe workflow status.");
  });

  it("describes cancellation pending and terminal states without stale phase or counts", () => {
    const common = { phase: "publication" as const, completed: 1, total: 2, unit: "items" as const };
    for (const [state, label] of [
      ["cancel_requested", "Cancellation pending"],
      ["succeeded", "Completed"],
      ["failed", "Failed"],
      ["cancelled", "Cancelled"],
    ] as const) {
      const result = getJobPresentation({
        state,
        stage: "publishing",
        ...common,
      });
      expect(result.stateLabel).toBe(label);
      expect(result.summary).toBe(label);
      expect(result.activePhase).toBeNull();
      expect(result.progressLabel).toBeNull();
    }
  });
});
