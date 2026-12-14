import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiProblemError, getApiErrorMessage } from "../../api/errors";
import { EmptyState } from "../../components/EmptyState";
import { ErrorPanel } from "../../components/ErrorPanel";
import { useProject } from "../projects/hooks";
import { useCreateProjectDataset, useProjectDatasets } from "./hooks";

export function DatasetCatalogPage() {
  const pid = useParams().pid;
  const project = useProject(pid);
  const datasets = useProjectDatasets(pid, project.isSuccess);
  const createDataset = useCreateProjectDataset(pid ?? "");
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  if (!pid) return <EmptyState title="Project not found" description="The Project ID is missing from this route." />;
  if (project.isPending) return <p className="query-loading" role="status">Loading Project...</p>;
  if (project.isError) return <ErrorPanel title="Project unavailable" message={getApiErrorMessage(project.error)} onRetry={() => void project.refetch()} />;
  const projectId = pid;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createDataset.mutate(
      { name: name.trim(), description: description.trim() || null },
      { onSuccess: (dataset) => void navigate(`/p/${encodeURIComponent(projectId)}/datasets/${encodeURIComponent(dataset.id)}`) },
    );
  }

  const duplicateName = createDataset.error instanceof ApiProblemError && createDataset.error.code === "DATASET_NAME_EXISTS";
  return (
    <div className="dataset-catalog-page">
      <header className="page-heading">
        <Link to={`/p/${encodeURIComponent(pid)}`}>{project.data.name}</Link>
        <h1>Datasets</h1>
        <p>Named collections of immutable versions. Each version records the Source used to create it.</p>
      </header>
      <section className="source-list-section" aria-labelledby="dataset-create-title">
        <h2 id="dataset-create-title">Create Dataset</h2>
        <form className="dataset-create-form" onSubmit={submit}>
          <label className="field__label" htmlFor="dataset-name">Name</label>
          <input
            autoComplete="off"
            className="field__input"
            id="dataset-name"
            maxLength={120}
            onChange={(event) => setName(event.currentTarget.value)}
            required
            value={name}
          />
          <label className="field__label" htmlFor="dataset-description">Description (optional)</label>
          <textarea
            className="field__input"
            id="dataset-description"
            maxLength={2000}
            onChange={(event) => setDescription(event.currentTarget.value)}
            rows={2}
            value={description}
          />
          {createDataset.isError ? (
            <p className="field__error" role="alert">
              {duplicateName ? "A Dataset with this name already exists in this Project." : getApiErrorMessage(createDataset.error)}
            </p>
          ) : null}
          <div>
            <button className="button" disabled={project.data.status === "archived" || createDataset.isPending || !name.trim()} type="submit">
              {createDataset.isPending ? "Creating…" : "Create Dataset"}
            </button>
          </div>
          {project.data.status === "archived" ? <p role="note">Archived Projects cannot create Datasets.</p> : null}
        </form>
      </section>
      <section className="source-list-section" aria-labelledby="dataset-list-title">
        <h2 id="dataset-list-title">Project Datasets</h2>
        {datasets.isPending ? <p className="query-loading" role="status">Loading Datasets...</p> : null}
        {datasets.isError ? <ErrorPanel title="Datasets unavailable" message={getApiErrorMessage(datasets.error)} onRetry={() => void datasets.refetch()} /> : null}
        {datasets.isSuccess && datasets.data.length === 0 ? (
          <EmptyState title="No Datasets yet" description="Create a named Dataset to organize immutable versions." />
        ) : null}
        {datasets.isSuccess && datasets.data.length > 0 ? (
          <ul className="dataset-list">
            {datasets.data.map((dataset) => (
              <li key={dataset.id}>
                <div>
                  <Link to={`/p/${encodeURIComponent(pid)}/datasets/${encodeURIComponent(dataset.id)}`}>{dataset.name}</Link>
                  {dataset.description ? <p>{dataset.description}</p> : null}
                </div>
                <span>{dataset.version_count} {dataset.version_count === 1 ? "Version" : "Versions"}</span>
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    </div>
  );
}
