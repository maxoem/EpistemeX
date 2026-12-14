import {useRef, useState, type ReactNode, type RefObject} from "react";
import {AlertTriangle} from "lucide-react";
import {Button} from "./Button";
import {Dialog} from "./Dialog";

interface DangerConfirmProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  returnFocusRef: RefObject<HTMLElement | null>;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  onConfirm: () => void | Promise<void>;
  children?: ReactNode;
}

/**
 * Confirmation modal for destructive actions with async pending lock and focus return.
 */
export function DangerConfirm({
  open,
  onOpenChange,
  returnFocusRef,
  title,
  description,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  onConfirm,
  children,
}: DangerConfirmProps) {
  const [pending, setPending] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);

  const handleOpenChange = (nextOpen: boolean) => {
    if (pending) return;
    onOpenChange(nextOpen);
  };

  const handleConfirm = async () => {
    if (pending) return;
    setPending(true);
    try {
      await onConfirm();
      onOpenChange(false);
    } finally {
      setPending(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={handleOpenChange}
      returnFocusRef={returnFocusRef}
      initialFocusRef={cancelRef}
      title={title}
      description={description}
      icon={<AlertTriangle className="size-4 shrink-0 text-[var(--e-danger)]" aria-hidden="true" />}
    >
      <div className="space-y-4 px-5 py-4">
        {children && <div className="text-small text-app-muted">{children}</div>}
        <div className="flex items-center justify-end gap-2">
          <Button
            ref={cancelRef}
            variant="secondary"
            disabled={pending}
            onClick={() => handleOpenChange(false)}
          >
            {cancelLabel}
          </Button>
          <Button
            variant="danger"
            busy={pending}
            onClick={() => void handleConfirm()}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
