import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";

interface ModalDialogProps {
  id?: string;
  title: string;
  description?: string;
  open: boolean;
  onClose: () => void;
  closeDisabled?: boolean;
  className?: string;
  children: ReactNode;
  footer?: ReactNode;
  initialFocusRef?: RefObject<HTMLElement | null>;
}

export function ModalDialog({
  id,
  title,
  description,
  open,
  onClose,
  closeDisabled = false,
  className = "",
  children,
  footer,
  initialFocusRef,
}: ModalDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const restoreFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      restoreFocusRef.current = document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
      const initialFocus = initialFocusRef?.current ?? dialog.querySelector<HTMLElement>("[autofocus]") ?? dialog.querySelector<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])',
      );
      (initialFocus ?? dialog).focus();
    } else if (!open && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
      restoreFocusRef.current?.focus();
      restoreFocusRef.current = null;
    }
  }, [initialFocusRef, open]);

  useEffect(() => () => {
    const dialog = dialogRef.current;
    if (dialog?.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
    restoreFocusRef.current?.focus();
    restoreFocusRef.current = null;
  }, []);

  function requestClose() {
    if (!closeDisabled) onClose();
  }

  function trapTab(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      requestClose();
      return;
    }
    if (event.key !== "Tab") return;
    const dialog = dialogRef.current;
    const items = Array.from(dialog?.querySelectorAll<HTMLElement>(
      'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
    ) ?? []);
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

  return (
    <dialog
      aria-labelledby={titleId}
      aria-describedby={description ? descriptionId : undefined}
      className={`modal-dialog ${className}`.trim()}
      id={id}
      onCancel={(event) => {
        event.preventDefault();
        requestClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
      onKeyDown={trapTab}
      onClose={() => {
        if (open) requestClose();
        restoreFocusRef.current?.focus();
        restoreFocusRef.current = null;
      }}
      ref={dialogRef}
      tabIndex={-1}
    >
      <header className="modal-dialog__header">
        <h2 id={titleId}>{title}</h2>
        <button
          aria-label={`Close ${title}`}
          className="icon-button"
          disabled={closeDisabled}
          onClick={requestClose}
          type="button"
        >
          <span aria-hidden="true">×</span>
        </button>
      </header>
      <div className="modal-dialog__body">
        {description ? <p className="modal-dialog__description" id={descriptionId}>{description}</p> : null}
        {children}
      </div>
      {footer ? <footer className="modal-dialog__footer">{footer}</footer> : null}
    </dialog>
  );
}
