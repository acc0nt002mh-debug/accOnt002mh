import { describe, expect, it } from "vitest";
import type { JobOut, WorkflowNode, WorkflowOut, WorkflowReadNextAction } from "../../api/contracts";
import { makeWorkflowResponse, PROJECT_ALPHA_ID, PROJECT_BETA_ID } from "../../test/factories";
import {
  getActiveProjectJobs,
  getProjectAttentionItems,
  getProjectNextActionPresentation,
} from "./projectOverviewPresentation";

const DATASET_A = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const DATASET_B = "01ARZ3NDEKTSV4RRFFQ69G5FAZ";
const VERSION_A = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
const SOURCE_A = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const JOB_A = "01ARZ3NDEKTSV4RRFFQ69G5FAW";

type Dataset = WorkflowOut["datasets"][number];

function node(stage: WorkflowNode["stage"], state: WorkflowNode["state"], overrides: Partial<WorkflowNode> = {}): WorkflowNode {
  return {
    stage,
    scope: "version",
    state,
    reason_code: null,
    depends_on: [],
    action: null,
    evidence_refs: [],
    optional: false,
    ...overrides,
  };
}

function dataset(overrides: Partial<Dataset> = {}): Dataset {
  return {
    dataset_id: DATASET_A,
    name: "Dataset A",
    version_count: 1,
    latest_valid_version: { version_id: VERSION_A, version_number: 2, row_count: 20, created_at: "2026-12-03T00:00:00Z" },
    latest_valid_nodes: [
      node("canonical", "done", { reason_code: "canonical_valid", evidence_refs: ["dataset_version"] }),
      node("baseline_profile", "done", { reason_code: "baseline_profile_valid", evidence_refs: ["baseline_profile"] }),
      node("quality", "unavailable", { reason_code: "quality_unavailable" }),
      node("cleaning_proposal", "unavailable", { reason_code: "cleaning_proposal_unavailable" }),
    ],
    last_activity: "2026-12-03T00:00:00Z",
    attention_state: "none",
    attention_version_id: null,
    attention_stage: null,
    attention_reason_code: null,
    latest_operation: null,
    ...overrides,
  };
}

function workflow(options: {
  datasets?: Dataset[];
  nextAction?: WorkflowReadNextAction | null;
  omitNextAction?: boolean;
} = {}): WorkflowOut {
  const base = makeWorkflowResponse({ datasets: options.datasets ?? [] });
  const result = { ...base } as WorkflowOut & { next_action?: WorkflowReadNextAction | null };
  if (!options.omitNextAction) result.next_action = options.nextAction ?? null;
  else delete result.next_action;
  return result;
}

function job(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: JOB_A,
    project_id: PROJECT_ALPHA_ID,
    source_id: SOURCE_A,
    dataset_id: DATASET_A,
    kind: "source_conversion",
    state: "queued",
    progress: { stage: "queued", completed: 0, total: 0, unit: "items" },
    phase: null,
    result: null,
    error_code: null,
    error_category: null,
    failure_stage: null,
    attempt: 1,
    created_at: "2026-12-03T00:00:00Z",
    updated_at: "2026-12-03T00:00:00Z",
    started_at: null,
    finished_at: null,
    last_event_id: 0,
    ...overrides,
  };
}

describe("Project overview next action", () => {
  it("opens the exact valid Dataset Version described by the structured action", () => {
    const result = getProjectNextActionPresentation(workflow({
      datasets: [dataset()],
      nextAction: { kind: "open_dataset_version", dataset_id: DATASET_A, version_id: VERSION_A },
    }), PROJECT_ALPHA_ID);
    expect(result.message).toBe("Dataset A, Version 2 is available to review.");
    expect(result.link).toEqual({
      label: "Open Dataset Version",
      route: `/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}/versions/${VERSION_A}`,
    });
  });

  it("points an unresolved Version failure to its exact Dataset and Version", () => {
    const target = dataset({
      attention_state: "needs_attention",
      attention_version_id: VERSION_A,
      attention_stage: "baseline_profile",
      attention_reason_code: "baseline_profile_invalid",
    });
    const result = getProjectNextActionPresentation(workflow({
      datasets: [target],
      nextAction: {
        kind: "attention_required",
        dataset_id: DATASET_A,
        version_id: VERSION_A,
        stage: "baseline_profile",
        reason_code: "baseline_profile_invalid",
      },
    }), PROJECT_ALPHA_ID);
    expect(result.message).toContain("Dataset A, Version 2 needs attention in Baseline Profile.");
    expect(result.message).toContain("The baseline profile did not match this Dataset Version.");
    expect(result.link?.route).toBe(`/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}/versions/${VERSION_A}`);
  });

  it("uses only the Job and Dataset identified by a running structured action", () => {
    const target = dataset({
      dataset_id: DATASET_B,
      name: "Dataset B",
      latest_operation: {
        job_id: JOB_A,
        source_id: SOURCE_A,
        state: "running",
        stage: "converting",
        phase: "raw_text_writing",
        recovered: false,
      },
    });
    const targetJob = job({
      id: JOB_A,
      dataset_id: DATASET_B,
      phase: "raw_text_writing",
      state: "running",
      progress: { stage: "converting", completed: 4, total: 9, unit: "rows" },
    });
    const result = getProjectNextActionPresentation(workflow({
      datasets: [dataset(), target],
      nextAction: { kind: "wait_for_job", dataset_id: DATASET_B, source_id: SOURCE_A, job_id: JOB_A },
    }), PROJECT_ALPHA_ID, [targetJob]);
    expect(result.message).toContain("Dataset Version conversion for Dataset B: Running · Stage raw text · 4 of 9 rows.");
    expect(result.message).not.toContain("Dataset A");
  });

  it("guides a Project with no Sources to add the first Source", () => {
    const result = getProjectNextActionPresentation(workflow({ nextAction: {
      kind: "add_source", stage: "intake", reason_code: "no_source",
    } }), PROJECT_ALPHA_ID);
    expect(result.message).toBe("Add the first Source to this Project.");
    expect(result.link?.route).toBe(`/p/${PROJECT_ALPHA_ID}/sources`);
  });

  it("guides a Project with Sources but no Dataset to create a Dataset", () => {
    const result = getProjectNextActionPresentation(workflow({ nextAction: {
      kind: "create_dataset", stage: "canonical", reason_code: "no_dataset",
    } }), PROJECT_ALPHA_ID);
    expect(result.message).toContain("Create a Dataset");
    expect(result.link?.route).toBe(`/p/${PROJECT_ALPHA_ID}/datasets`);
  });

  it("offers conversion selection for a stored Source without inventing a Dataset", () => {
    const result = getProjectNextActionPresentation(workflow({ nextAction: {
      kind: "choose_dataset_for_conversion", source_id: SOURCE_A, stage: "canonical",
      reason_code: "source_without_version",
      action: { kind: "choose_dataset_for_conversion", route: `/p/${PROJECT_ALPHA_ID}/sources#source-${SOURCE_A}` },
    } }), PROJECT_ALPHA_ID);
    expect(result.message).toContain("Choose a Dataset for the stored Source");
    expect(result.link).toEqual({ label: "Choose a Dataset", route: `/p/${PROJECT_ALPHA_ID}/sources#source-${SOURCE_A}` });
  });

  it("does not invent an action for unavailable Quality", () => {
    const result = getProjectNextActionPresentation(workflow({
      datasets: [dataset()],
      nextAction: { kind: "capability_unavailable", dataset_id: DATASET_A, version_id: VERSION_A, stage: "quality", reason_code: "quality_unavailable" },
    }), PROJECT_ALPHA_ID);
    expect(result.message).toContain("Quality is not available yet.");
    expect(result.message).toContain("complete for Dataset A");
    expect(result.link).toBeNull();
  });

  it("never presents Explore as the next action", () => {
    const result = getProjectNextActionPresentation(workflow({
      nextAction: { kind: "capability_unavailable", stage: "explore", reason_code: "explore_unavailable" },
    }), PROJECT_ALPHA_ID);
    expect(result.message).toBe("Optional Explore capabilities are not available yet.");
    expect(result.link).toBeNull();
    expect(result.message).not.toMatch(/next\s*:\s*explore/i);
  });

  it("separates completion of available work from unavailable future capabilities", () => {
    const result = getProjectNextActionPresentation(workflow({ datasets: [dataset()] }), PROJECT_ALPHA_ID);
    expect(result.complete).toBe(true);
    expect(result.message).toBe("Canonical data and baseline profiles are complete for every Dataset. Further capabilities are not available yet.");
    expect(result.link).toBeNull();
  });

  it("uses safe fallback copy for unknown actions and missing structured action fields", () => {
    const unknown = workflow({ nextAction: { kind: "secret_action" as never } });
    expect(getProjectNextActionPresentation(unknown, PROJECT_ALPHA_ID).message)
      .toBe("No supported next action is available.");
    const missing = workflow({ omitNextAction: true });
    const result = getProjectNextActionPresentation(missing, PROJECT_ALPHA_ID);
    expect(result.message).toContain("unavailable");
    expect(result.message).not.toContain("Intake");
  });
});

describe("Project attention and active job selectors", () => {
  it("lists only genuine Dataset attention and keeps failures Project/Dataset scoped", () => {
    const failed = dataset({
      attention_state: "needs_attention",
      attention_version_id: VERSION_A,
      attention_stage: "baseline_profile",
      attention_reason_code: "baseline_profile_invalid",
    });
    const healthy = dataset({ dataset_id: DATASET_B, name: "Dataset B" });
    const foreignJob = job({ project_id: PROJECT_BETA_ID, state: "failed", error_code: "SECRET_ERROR" });
    const items = getProjectAttentionItems(workflow({ datasets: [failed, healthy] }), [foreignJob], PROJECT_ALPHA_ID);
    expect(items).toHaveLength(1);
    expect(items[0]?.datasetName).toBe("Dataset A");
    expect(items[0]?.route).toBe(`/p/${PROJECT_ALPHA_ID}/datasets/${DATASET_A}/versions/${VERSION_A}`);
    expect(items[0]?.stageLabel).toBe("Baseline Profile");
  });

  it("treats a newer successful API summary as resolving an older failed Job", () => {
    const resolved = dataset({ latest_operation: {
      job_id: JOB_A, source_id: SOURCE_A, state: "succeeded", stage: "publishing", phase: "publication", recovered: false,
    } });
    const oldFailure = job({ state: "failed", error_code: "CONVERSION_FAILED", failure_stage: "schema_census", error_category: "conversion" });
    const newSuccess = job({ id: "01ARZ3NDEKTSV4RRFFQ69G5FAA", state: "succeeded", updated_at: "2026-12-04T00:00:00Z" });
    expect(getProjectAttentionItems(workflow({ datasets: [resolved] }), [oldFailure, newSuccess], PROJECT_ALPHA_ID)).toEqual([]);
  });

  it("does not promote cancelled operations or every historical failed Job into attention", () => {
    const neutral = dataset({ latest_operation: {
      job_id: JOB_A, source_id: SOURCE_A, state: "cancelled", stage: null, phase: null, recovered: false,
    } });
    const oldFailure = job({ state: "failed", error_code: "CONVERSION_FAILED" });
    expect(getProjectAttentionItems(workflow({ datasets: [neutral] }), [oldFailure], PROJECT_ALPHA_ID)).toEqual([]);
  });

  it("uses generic safe copy for unknown failure codes and never renders exception text", () => {
    const failed = dataset({
      attention_state: "needs_attention",
      attention_version_id: null,
      attention_stage: "canonical",
      attention_reason_code: "conversion_failed",
      latest_operation: {
        job_id: JOB_A, source_id: SOURCE_A, state: "failed", stage: "converting", phase: null, recovered: false,
      },
    });
    const jobWithUnsafeText = {
      ...job({ state: "failed", error_code: "PRIVATE_CODE", error_category: "worker_internal", failure_stage: "schema_census" }),
      exception_message: "XADB_EXCEPTION_ARG_SENTINEL_C:\\Users\\synthetic\\private.csv",
    } as JobOut;
    const items = getProjectAttentionItems(workflow({ datasets: [failed] }), [jobWithUnsafeText], PROJECT_ALPHA_ID);
    expect(items).toHaveLength(1);
    expect(items[0]?.message).toContain("The operation could not be completed.");
    expect(items[0]?.message).not.toContain("PRIVATE_CODE");
    expect(items[0]?.message).not.toContain("XADB_EXCEPTION_ARG_SENTINEL");
  });

  it("includes only queued, running and cancellation-pending Jobs for the current Project", () => {
    const active = [
      job({ id: "queued", state: "queued" }),
      job({ id: "running", state: "running" }),
      job({ id: "cancel", state: "cancel_requested" }),
      job({ id: "done", state: "succeeded" }),
      job({ id: "failed", state: "failed" }),
      job({ id: "foreign", project_id: PROJECT_BETA_ID, state: "running" }),
    ];
    expect(getActiveProjectJobs(active, PROJECT_ALPHA_ID).map((item) => item.id).sort())
      .toEqual(["cancel", "queued", "running"]);
  });
});
