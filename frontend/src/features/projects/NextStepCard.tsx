import { Link } from "react-router";
import type { JobOut, WorkflowOut } from "../../api/contracts";
import { getProjectNextActionPresentation } from "./projectOverviewPresentation";

export function NextStepCard({
  projectId,
  workflow,
  jobs = [],
}: {
  projectId: string;
  workflow: WorkflowOut;
  jobs?: JobOut[];
}) {
  const presentation = getProjectNextActionPresentation(workflow, projectId, jobs);
  return (
    <section
      aria-labelledby="project-next-action-title"
      className={`next-step-card${presentation.complete ? " next-step-card--complete" : ""}`}
    >
      <h2 id="project-next-action-title">Next Action</h2>
      <p>{presentation.message}</p>
      {presentation.link ? <Link to={presentation.link.route}>{presentation.link.label}</Link> : null}
    </section>
  );
}
