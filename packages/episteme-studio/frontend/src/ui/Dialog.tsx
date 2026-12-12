import type {ReactNode, RefObject} from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {X} from "lucide-react";
import {IconButton} from "./Button";

interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  returnFocusRef: RefObject<HTMLElement>;
  title: string;
  description: string;
  icon?: ReactNode;
  children: ReactNode;
}

/** Render a controlled modal with a scrollable body and return focus to its opener. */
export function Dialog({
  open, onOpenChange, returnFocusRef, title, description, icon, children,
}: DialogProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="app-dialog-overlay fixed inset-0 z-50 overflow-y-auto">
          <div className="grid min-h-full place-items-center p-4">
            <DialogPrimitive.Content
              aria-modal="true"
              className="app-dialog-panel flex max-h-[90vh] w-full max-w-xl flex-col overflow-hidden text-xs shadow-2xl"
              onCloseAutoFocus={(event) => {
                const opener = returnFocusRef.current;
                if (opener?.isConnected) {
                  event.preventDefault();
                  opener.focus({preventScroll: true});
                }
              }}
            >
              <div className="flex shrink-0 items-center justify-between gap-3 border-b border-app-border px-5 py-3">
                <div className="flex items-center gap-2">
                  {icon}
                  <div>
                    <DialogPrimitive.Title className="text-sm font-semibold leading-tight text-app-heading">
                      {title}
                    </DialogPrimitive.Title>
                    <DialogPrimitive.Description className="text-[10px] text-app-muted">
                      {description}
                    </DialogPrimitive.Description>
                  </div>
                </div>
                <DialogPrimitive.Close asChild>
                  <IconButton aria-label="Close" title="Close (Esc)">
                    <X className="size-4" aria-hidden="true" />
                  </IconButton>
                </DialogPrimitive.Close>
              </div>
              {children}
            </DialogPrimitive.Content>
          </div>
        </DialogPrimitive.Overlay>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export const DialogClose = DialogPrimitive.Close;
