import { useEffect, useRef, useState, type FormEvent } from "react";
import { getApiErrorMessage } from "../../api/errors";
import type { ImportRoot } from "../../api/contracts";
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
  const dialogRef = useRef<HTMLDivElement>(null);
  const pathInputRef = useRef<HTMLInputElement>(null);
  const operation = useRef<ImportOperation | null>(null);
  const pendingRef = useRef(false);
  const importPath = useImportProjectSourcePath(pid);

  useEffect(() => {
    pendingRef.current = importPath.isPending;
  }, [importPath.isPending]);

  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    const focusable = () =>
      Array.from(
        dialog?.querySelectorAll<HTMLElement>(
          'button:not(:disabled), input:not(:disabled), select:not(:disabled), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );
    pathInputRef.current?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !pendingRef.current) {
        event.preventDefault();
        setOpen(false);
      } else if (event.key === "Tab") {
        const items = focusable();
        if (items.length === 0) {
          event.preventDefault();
          dialog?.focus();
        } else if (event.shiftKey && document.activeElement === items[0]) {
          event.preventDefault();
          items[items.length - 1]?.focus();
        } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
          event.preventDefault();
          items[0]?.focus();
        }
      }
    }

    dialog?.addEventListener("keydown", onKeyDown);
    return () => {
      dialog?.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus();
    };
  }, [open]);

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
        className="button button--secondary"
        disabled={disabled || roots.length === 0}
        onClick={() => setOpen(true)}
        type="button"
      >
        Import from a configured folder
      </button>
      {open ? (
        <div
          className="modal-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !importPath.isPending) setOpen(false);
          }}
        >
          <div
            aria-describedby="source-import-description"
            aria-labelledby="source-import-title"
            aria-modal="true"
            className="session-modal"
            ref={dialogRef}
            role="dialog"
            tabIndex={-1}
          >
            <header className="session-modal__header">
              <h2 id="source-import-title">Import from a configured folder</h2>
              <button
                aria-label="Close import dialog"
                className="icon-button"
                disabled={importPath.isPending}
                onClick={() => setOpen(false)}
                type="button"
              >
                <span aria-hidden="true">×</span>
              </button>
            </header>
            <p className="session-modal__intro" id="source-import-description">
              Choose a configured folder and enter a path relative to that folder. Server file paths are not shown.
            </p>
            <form className="source-import-form" onSubmit={submit}>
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
              <footer className="session-modal__footer">
                <button className="button" disabled={importPath.isPending || !relativePath.trim()} type="submit">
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
              </footer>
            </form>
          </div>
        </div>
      ) : null}
    </>
  );
}
