import type { components, paths } from "./generated/schema";

export type HealthResponse = components["schemas"]["HealthOut"];
export type SystemInfoResponse = components["schemas"]["SystemInfoOut"];
export type ProjectCreate = components["schemas"]["ProjectCreate"];
export type ProjectOut = components["schemas"]["ProjectOut"];
export type ProjectPage = components["schemas"]["ProjectPage"];
export type ProjectPatch = components["schemas"]["ProjectPatch"];
export type ProjectStatus = ProjectOut["status"];
export type ProjectListQuery = NonNullable<
  paths["/api/v1/projects"]["get"]["parameters"]["query"]
>;
export type WorkflowOut = components["schemas"]["WorkflowOut"];
export type WorkflowSourceDetail = components["schemas"]["WorkflowSourceDetail"];
export type WorkflowReasonCount = components["schemas"]["WorkflowReasonCount"];
export type SourceOut = components["schemas"]["SourceOut"];
export type SourcePage = components["schemas"]["SourcePage"];
export type ImportPathIn = components["schemas"]["ImportPathIn"];
export type SourceListQuery = NonNullable<
  paths["/api/v1/projects/{pid}/sources"]["get"]["parameters"]["query"]
>;
export type ImportRoot = SystemInfoResponse["import_roots"][number];
export type JobOut = components["schemas"]["JobOut"];
export type JobPage = components["schemas"]["JobPage"];
export type ConversionCreate = components["schemas"]["ConversionCreateIn"];
export type DatasetSummary = components["schemas"]["DatasetSummary"];
export type DatasetCreate = components["schemas"]["DatasetCreateIn"];
export type DatasetVersion = components["schemas"]["DatasetVersion"];
export type DatasetVersionDetail = components["schemas"]["DatasetVersionDetail"];
export type DatasetVersionWorkflow = components["schemas"]["DatasetVersionWorkflowOut"];
export type DatasetVersionDeletionPreview = components["schemas"]["DatasetVersionDeletionPreviewOut"];
export type DatasetVersionDeletionConfirm = components["schemas"]["DatasetVersionDeletionConfirmIn"];
export type DeletionOperation = components["schemas"]["DeletionOperationOut"];
export type DeletionEventBatch = components["schemas"]["DeletionEventBatch"];
export type WorkflowNode = components["schemas"]["WorkflowNodeOut"];
export type WorkflowNodeStage = WorkflowNode["stage"];
export type WorkflowNodeState = WorkflowNode["state"];
export type WorkflowNodeReason = NonNullable<WorkflowNode["reason_code"]>;
export type WorkflowActionRef = components["schemas"]["WorkflowActionRef"];
export type WorkflowReadNextAction = components["schemas"]["WorkflowReadNextAction"];
export type UploadSessionCreate = components["schemas"]["UploadSessionCreateIn"];
export type UploadSessionOut = components["schemas"]["UploadSessionOut"];
export type UploadSessionState = UploadSessionOut["state"];
export type UploadChunkOut = components["schemas"]["UploadChunkOut"];
export type AnalysisPlanRequest = components["schemas"]["AnalysisPlanRequest"];
export type AnalysisPlan = components["schemas"]["AnalysisPlan"];
