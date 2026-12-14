import { describe, expect, it } from "vitest";
import {
  getSafeWorkflowAction,
  getVersionWorkflowStageLabel,
  getWorkflowNextActionMessage,
  getWorkflowReasonMessage,
  getWorkflowStatusClass,
  getWorkflowStatusLabel,
} from "../workflowStatusPresentation";

const projectId = "01ARZ3NDEKTSV4RRFFQ69G5FAV";
const datasetId = "01ARZ3NDEKTSV4RRFFQ69G5FAW";
const versionId = "01ARZ3NDEKTSV4RRFFQ69G5FAX";
const sourceId = "01ARZ3NDEKTSV4RRFFQ69G5FAY";
const context = { projectId, datasetId, versionId, sourceId };

describe("workflow status presentation", () => {
  it.each([
    ["unavailable", "Not available yet"],
    ["blocked", "Blocked by a prerequisite"],
    ["ready", "Ready"],
    ["running", "Running"],
    ["done", "Done"],
    ["failed", "Needs attention"],
    ["cancelled", "Cancelled"],
    ["not_started", "Not started"],
    ["needs_attention", "Needs attention"],
    ["stale", "Needs refresh"],
  ])("maps %s to a user-facing label", (state, label) => {
    expect(getWorkflowStatusLabel(state)).toBe(label);
  });

  it("labels ready as waiting only when it is selected and has an action", () => {
    expect(getWorkflowStatusLabel("ready")).toBe("Ready");
    expect(getWorkflowStatusLabel("ready", true)).toBe("Waiting for you");
    expect(getWorkflowStatusLabel("future_status")).toBe("Status unavailable");
    expect(getWorkflowStatusLabel({ toString: () => "done" })).toBe("Status unavailable");
  });

  it("uses closed stage and reason mappings and safely handles unknown codes", () => {
    expect(getVersionWorkflowStageLabel("baseline_profile")).toBe("Baseline Profile");
    expect(getVersionWorkflowStageLabel("future_stage")).toBeNull();
    expect(getWorkflowReasonMessage("canonical", "integrity_mismatch")).toContain("Source integrity did not match");
    expect(getWorkflowReasonMessage("baseline_profile", "baseline_profile_valid")).toContain("baseline profile matches");
    expect(getWorkflowReasonMessage("quality", "quality_unavailable")).toContain("not available yet");
    expect(getWorkflowReasonMessage("quality", "unexpected_reason")).toBe("No safe reason details are available.");
    expect(getWorkflowReasonMessage("future_stage", "failure/path/details")).not.toContain("failure/path/details");
    expect(getWorkflowReasonMessage("constructor", "prototype")).toBe("No safe reason details are available.");
  });

  it("covers each stable reason mapping used by the Version workflow panel", () => {
    const mappings: Array<[string, string]> = [
      ["canonical", "canonical_valid"], ["canonical", "integrity_mismatch"],
      ["canonical", "publication_metadata_invalid"], ["canonical", "publication_invalid"],
      ["canonical", "canonical_required"], ["canonical", "intake_failed"],
      ["canonical", "intake_cancelled"], ["canonical", "intake_in_progress"],
      ["canonical", "conversion_failed"], ["canonical", "conversion_cancelled"],
      ["canonical", "conversion_in_progress"], ["canonical", "source_without_version"],
      ["canonical", "no_source"], ["canonical", "no_dataset"],
      ["baseline_profile", "baseline_profile_valid"], ["baseline_profile", "baseline_profile_missing"],
      ["baseline_profile", "baseline_profile_invalid"], ["baseline_profile", "canonical_required"],
      ["extended_profile", "profile_run_unavailable"], ["explore", "explore_unavailable"],
      ["quality", "quality_unavailable"], ["cleaning_proposal", "cleaning_proposal_unavailable"],
      ["plan", "plan_unavailable"],
    ];
    for (const [stage, reason] of mappings) {
      expect(getWorkflowReasonMessage(stage, reason), `${stage}/${reason}`).not.toBe(
        "No safe reason details are available.",
      );
    }
  });

  it("limits workflow links to known routes for the exact Project and Dataset Version", () => {
    expect(getSafeWorkflowAction({ kind: "open_sources", route: `/p/${projectId}/sources` }, context)).toEqual({
      label: "Open Sources",
      route: `/p/${projectId}/sources`,
    });
    expect(getSafeWorkflowAction({ kind: "open_datasets", route: `/p/${projectId}/datasets` }, context)?.label).toBe("Open Datasets");
    expect(getSafeWorkflowAction({
      kind: "open_dataset_version",
      route: `/p/${projectId}/datasets/${datasetId}/versions/${versionId}`,
    }, context)?.label).toBe("Open Dataset Version");
    expect(getSafeWorkflowAction({
      kind: "choose_dataset_for_conversion",
      route: `/p/${projectId}/sources#source-${sourceId}`,
    }, context)?.label).toBe("Choose Dataset for conversion");
    expect(getSafeWorkflowAction({ kind: "open_sources", route: "https://example.invalid" }, context)).toBeNull();
    expect(getSafeWorkflowAction({ kind: "unknown", route: `/p/${projectId}/sources` }, context)).toBeNull();
  });

  it("does not promote optional Explore into the required next action", () => {
    expect(getWorkflowNextActionMessage({ kind: "capability_unavailable", stage: "explore" })).toBeNull();
    expect(getWorkflowNextActionMessage({ kind: "capability_unavailable", stage: "quality" })).toBe("Quality is not available yet.");
  });

  it("keeps Project workflow status styling allowlisted", () => {
    expect(getWorkflowStatusClass("done")).toBe("done");
    expect(getWorkflowStatusClass("needs_attention")).toBe("needs_attention");
    expect(getWorkflowStatusClass("unexpected")).toBe("neutral");
  });
});
