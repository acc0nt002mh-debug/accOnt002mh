import { useEffect, useRef, useState, type ReactNode } from "react";
import { ModalDialog } from "./ModalDialog";

interface DisclosureDialogProps {
  title: string;
  triggerLabel: string;
  triggerClassName?: string;
  children: ReactNode;
}

export function DisclosureDialog({
  title,
  triggerLabel,
  triggerClassName = "",
  children,
}: DisclosureDialogProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    if (wasOpen.current && !open) triggerRef.current?.focus();
    wasOpen.current = open;
  }, [open]);

  return (
    <>
      <button
        className={`disclosure-dialog__trigger ${triggerClassName}`.trim()}
        onClick={() => setOpen(true)}
        ref={triggerRef}
        type="button"
      >
        {triggerLabel}
      </button>
      <ModalDialog title={title} open={open} onClose={() => setOpen(false)}>
        {children}
      </ModalDialog>
    </>
  );
}
