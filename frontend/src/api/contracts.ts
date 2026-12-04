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
export type SourceOut = components["schemas"]["SourceOut"];
export type SourcePage = components["schemas"]["SourcePage"];
export type ImportPathIn = components["schemas"]["ImportPathIn"];
export type SourceListQuery = NonNullable<
  paths["/api/v1/projects/{pid}/sources"]["get"]["parameters"]["query"]
>;
export type ImportRoot = SystemInfoResponse["import_roots"][number];
