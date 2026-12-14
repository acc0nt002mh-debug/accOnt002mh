import { useRef, useState, type FormEvent } from "react";
import { getApiErrorMessage } from "../../api/errors";
import type { ImportRoot } from "../../api/contracts";
import { ModalDialog } from "../../components/ModalDialog";
import { useImportProjectSourcePath } from "./hooks";

interface ImportPathDialogProps {
  pid: string;
  roots: ImportRoot[];
  disabled?: boolean;
}

interface ImportOperation {
  fingerprint: string;
  key: string;
}

export function ImportPathDialog({ pid, roots, disabled = false }: ImportPathDialogProps) {
  const [open, setOpen] = useState(false);
  const [selectedRootId, setSelectedRootId] = useState(roots[0]?.id ?? "");
  const rootId = roots.some((root) => root.id === selectedRootId)
    ? selectedRootId
    : (roots[0]?.id ?? "");
  const [relativePath, setRelativePath] = useState("");
  const pathInputRef = useRef<HTMLInputElement>(null);
  const operation = useRef<ImportOperation | null>(null);
  const importPath = useImportProjectSourcePath(pid);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!rootId || !relativePath.trim() || importPath.isPending) return;
    const command = { root_id: rootId, relative_path: relativePath.trim() };
    const fingerprint = JSON.stringify(command);
    if (operation.current?.fingerprint !== fingerprint) {
      operation.current = { fingerprint, key: window.crypto.randomUUID() };
    }
    importPath.mutate(
      { command, idempotencyKey: operation.current.key },
      {
        onSuccess: () => {
          operation.current = null;
          setRelativePath("");
          setOpen(false);
        },
      },
    );
  }

  return (
    <>
      <button
        aria-expanded={open}
        aria-haspopup="dialog"
        className="button button--secondary"
        disabled={disabled || roots.length === 0}
        onClick={() => setOpen(true)}
        type="button"
      >
        Import from a configured folder
      </button>
      <ModalDialog
        className="source-import-dialog"
        closeDisabled={importPath.isPending}
        description="Choose a configured folder and enter a path relative to that folder. Server file paths are not shown."
        open={open}
        onClose={() => setOpen(false)}
        title="Import from a configured folder"
        initialFocusRef={pathInputRef}
        footer={(
          <>
            <button
              className="button"
              disabled={importPath.isPending || !relativePath.trim()}
              form="source-import-form"
              type="submit"
            >
              {importPath.isPending ? "Importing..." : "Import source"}
            </button>
            <button
              className="button button--secondary"
              disabled={importPath.isPending}
              onClick={() => setOpen(false)}
              type="button"
            >
              Cancel
            </button>
          </>
        )}
      >
        <form className="source-import-form" id="source-import-form" onSubmit={submit}>
          <label className="field__label" htmlFor="source-import-root">Configured folder</label>
          <select
            className="field__input"
            disabled={importPath.isPending}
            id="source-import-root"
            onChange={(event) => {
              setSelectedRootId(event.currentTarget.value);
              importPath.reset();
            }}
            value={rootId}
          >
            {roots.map((root) => (
              <option key={root.id} value={root.id}>
                {root.label} ({root.id})
              </option>
            ))}
          </select>
          <label className="field__label" htmlFor="source-import-path">Relative file path</label>
          <input
            autoComplete="off"
            className="field__input"
            disabled={importPath.isPending}
            id="source-import-path"
            onChange={(event) => {
              setRelativePath(event.currentTarget.value);
              importPath.reset();
            }}
            placeholder="folder/data.csv"
            ref={pathInputRef}
            required
            value={relativePath}
          />
          {importPath.error ? (
            <p className="field__error" role="alert">{getApiErrorMessage(importPath.error)}</p>
          ) : null}
        </form>
      </ModalDialog>
    </>
  );
}
