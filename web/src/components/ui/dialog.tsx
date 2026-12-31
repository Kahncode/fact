import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { useCover } from "@/lib/covers";
import { SheetRowsContext } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The one dialog (docs/design/components.md, Components: Dialog): modal, on the modal layer (z 50) over a backdrop,
// the popover surface with `shadow-modal` and the dialog padding (`p-6`). Its title is a section heading with the close
// button at its right; Escape, the close button, a click beside it or Back (`useCover`) closes it. It focuses `initialFocus` (else the
// close button) on opening and gives the focus back to what had it on closing. It is drawn at the document's end
// (a portal), so it shows over the page whatever holds the button that opened it (a closed `Sheet`, kept mounted).
// `size="full"` takes the whole window (a file of a chat): a bar that stays holds the button back to what it covers
// (`back`), its title and its `actions`; its content has the rest.
// Its buttons are a dialog's even then, never the sheet's rows (`SheetRowsContext` passes through the portal).

export function Dialog({
  title,
  onClose,
  initialFocus,
  size = "default",
  back = "Back",
  actions,
  className,
  children,
}: {
  title: ReactNode;
  onClose: () => void;
  /** What takes the focus on opening: a field to type in; the close button without. */
  initialFocus?: RefObject<HTMLElement | null>;
  /** `full`: the whole window, on a phone too. */
  size?: "default" | "full";
  /** The label of a full dialog's closing button: "Back to chat". */
  back?: string;
  /** The buttons at the right of a full dialog's bar. */
  actions?: ReactNode;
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
  useCover(true, onClose);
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
          {size === "full" ? (
            <div className="flex shrink-0 items-center justify-between gap-3 border-b bg-card px-4 py-2">
              <Button
                ref={closeButton}
                type="button"
                variant="ghost"
                size="sm"
                className="max-lg:h-11"
                onClick={onClose}
              >
                <Icon name="back" />
                {back}
              </Button>
              <Heading
                level="section"
                id={titleId}
                className="min-w-0 flex-1 truncate text-center font-sans text-sm font-medium"
              >
                {title}
              </Heading>
              <div className="flex gap-1">{actions}</div>
            </div>
          ) : (
            <div className="flex items-center justify-between gap-2">
              <Heading level="section" id={titleId}>
                {title}
              </Heading>
              <CloseButton ref={closeButton} label="Close" onClick={onClose} className="-mr-2" />
            </div>
          )}
          {children}
        </div>
      </div>
    </SheetRowsContext>,
    document.body,
  );
}
