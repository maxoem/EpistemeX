import type {ReactNode, RefObject} from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import {clsx} from "clsx";
import {X} from "lucide-react";
import {IconButton} from "./Button";

interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  returnFocusRef: RefObject<HTMLElement | null>;
  initialFocusRef?: RefObject<HTMLElement | null>;
  onCloseAutoFocus?: (event: Event) => void;
  title: string;
  description: string;
  icon?: ReactNode;
  variant?: "standard" | "palette";
  children: ReactNode;
}

/** Render a controlled modal with a scrollable body and return focus to its opener. */
export function Dialog({
  open, onOpenChange, returnFocusRef, initialFocusRef, onCloseAutoFocus,
  title, description, icon, variant = "standard", children,
}: DialogProps) {
  const isPalette = variant === "palette";

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="app-dialog-overlay fixed inset-0 z-50 overflow-y-auto">
          <div className={clsx(
            "grid min-h-full justify-items-center p-4",
            isPalette ? "items-start pt-20" : "items-center",
          )}>
            <DialogPrimitive.Content
              aria-modal="true"
              className={clsx(
                "app-dialog-panel flex w-full flex-col overflow-hidden text-small",
                isPalette
                  ? "max-h-[calc(100dvh-6rem)] max-w-2xl select-none rounded-overlay animate-in fade-in zoom-in-95 duration-100"
                  : "max-h-[90vh] max-w-xl shadow-2xl",
              )}
              onOpenAutoFocus={(event) => {
                const initialFocus = initialFocusRef?.current;
                if (initialFocus) {
                  event.preventDefault();
                  initialFocus.focus({preventScroll: true});
                }
              }}
              onCloseAutoFocus={(event) => {
                onCloseAutoFocus?.(event);
                if (event.defaultPrevented) return;

                const opener = returnFocusRef.current;
                if (opener?.isConnected) {
                  event.preventDefault();
                  opener.focus({preventScroll: true});
                }
              }}
            >
              {isPalette ? (
                <>
                  <DialogPrimitive.Title className="sr-only">{title}</DialogPrimitive.Title>
                  <DialogPrimitive.Description className="sr-only">{description}</DialogPrimitive.Description>
                </>
              ) : (
                <div className="flex shrink-0 items-center justify-between gap-3 border-b border-app-border px-5 py-3">
                  <div className="flex items-center gap-2">
                    {icon}
                    <div>
                      <DialogPrimitive.Title className="text-title font-semibold text-app-heading">
                        {title}
                      </DialogPrimitive.Title>
                      <DialogPrimitive.Description className="text-fine text-app-muted">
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
              )}
              {children}
            </DialogPrimitive.Content>
          </div>
        </DialogPrimitive.Overlay>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export const DialogClose = DialogPrimitive.Close;
