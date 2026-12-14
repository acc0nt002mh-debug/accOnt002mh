import { Link } from "react-router";
import type { JobOut, WorkflowOut } from "../../api/contracts";
import { getProjectAttentionItems } from "./projectOverviewPresentation";

export function ProjectAttentionList({
  projectId,
  workflow,
  jobs,
}: {
  projectId: string;
  workflow: WorkflowOut;
  jobs: JobOut[];
}) {
  const items = getProjectAttentionItems(workflow, jobs, projectId);
  if (items.length === 0) return null;

  return (
    <section aria-labelledby="project-attention-title" className="project-overview-section project-attention">
      <h2 id="project-attention-title">Attention</h2>
      <ul className="project-attention__list">
        {items.map((item) => (
          <li key={item.id}>
            <div>
              <h3>{item.datasetName}</h3>
              <p>{item.versionLabel} · {item.stageLabel}</p>
              <p>{item.message}</p>
            </div>
            <Link className="button button--secondary" to={item.route}>{item.linkLabel}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
