import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { SheetRowsContext } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The one dialog (docs/design/components.md, Components: Dialog): modal, on the modal layer (z 50) over a backdrop,
// the popover surface with `shadow-modal` and the dialog padding (`p-6`). Its title is a section heading with the close
// button at its right; Escape, the close button or a click beside it closes it. It focuses `initialFocus` (else the
// close button) on opening and gives the focus back to what had it on closing. It is drawn at the document's end
// (a portal), so it shows over the page whatever holds the button that opened it (a closed `Sheet`, kept mounted).
// `size="full"` takes the whole window (a file of a chat): its title is a bar that stays, its content has the rest.
// Its buttons are a dialog's even then, never the sheet's rows (`SheetRowsContext` passes through the portal).

export function Dialog({
  title,
  onClose,
  initialFocus,
  size = "default",
  className,
  children,
}: {
  title: ReactNode;
  onClose: () => void;
  /** What takes the focus on opening: a field to type in; the close button without. */
  initialFocus?: RefObject<HTMLElement | null>;
  /** `full`: the whole window, on a phone too. */
  size?: "default" | "full";
  /** The surface's own classes (its width, a scroll cap). */
  className?: string;
  children: ReactNode;
}) {
  const titleId = useId();
  const closeButton = useRef<HTMLButtonElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    (initialFocus?.current ?? closeButton.current)?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      before?.focus();
    };
    // the focus moves once, on opening
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return createPortal(
    <SheetRowsContext value={false}>
      <div
        className={cn(
          "fixed inset-0 z-50 flex items-start justify-center bg-ink/30",
          size === "default" && "px-4 pt-[10vh]",
        )}
        onClick={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby={titleId}
          className={cn(
            "flex w-full flex-col",
            size === "full"
              ? "h-full bg-background pb-[env(safe-area-inset-bottom)] text-foreground"
              : "max-h-[80vh] max-w-md gap-4 overflow-y-auto rounded-md border bg-popover p-6 text-popover-foreground shadow-modal",
            className,
          )}
        >
          <div
            className={cn(
              "flex items-center justify-between gap-2",
              size === "full" && "shrink-0 border-b bg-card px-4 py-2",
            )}
          >
            <Heading
              level="section"
              id={titleId}
              className={cn(
                size === "full" && "min-w-0 font-sans text-sm font-medium wrap-anywhere",
              )}
            >
              {title}
            </Heading>
            <CloseButton ref={closeButton} label="Close" onClick={onClose} className="-mr-2" />
          </div>
          {children}
        </div>
      </div>
    </SheetRowsContext>,
    document.body,
  );
}
