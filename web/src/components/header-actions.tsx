import { useContext, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { SheetErrorsContext, SheetRowsContext, useNarrow } from "@/lib/narrow";

// A page's actions in its header (`PageTitle`, `DetailHeader`; docs/design/patterns.md, The narrow layout): `actions`
// is the main one, `more` the others, the destructive one last. From `lg` they sit in one row at the header's right,
// as they always did. Below it the main one sits under the title, then `⋯`, whose sheet holds the others as its rows:
// each `Button` becomes a row there (`SheetRowsContext`), and picking one closes the sheet. A form an action opens
// shows under the header, as on a wide window, and an action's error (`OutsideSheet`) in the header beside `⋯`.

/**
 * What an action shows after its pick (its error): in the header when the action sits in the `⋯` sheet, which closes
 * on the pick; in place anywhere else.
 */
export function OutsideSheet({ children }: { children: ReactNode }) {
  const slot = useContext(SheetErrorsContext);
  return slot ? createPortal(children, slot) : children;
}

/** The `⋯` button and its sheet of a page's, or a card's (`sm`), other actions. */
export function MoreActions({
  size = "default",
  children,
}: {
  size?: "default" | "sm";
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [errors, setErrors] = useState<HTMLElement | null>(null);
  const close = () => {
    setOpen(false);
  };
  return (
    <>
      <Button
        type="button"
        variant="secondary"
        size="icon"
        aria-label="More actions"
        aria-haspopup="dialog"
        aria-expanded={open}
        className={size === "sm" ? "size-9" : "size-11"}
        onClick={() => {
          setOpen(true);
        }}
      >
        <Icon name="actions" />
      </Button>
      {/* kept mounted: an action's state outlives the pick (the confirmation Discard opens) */}
      <Sheet open={open} onClose={close} label="More actions" keepMounted>
        <div
          className="flex flex-col gap-0.5"
          onClick={(event) => {
            if ((event.target as HTMLElement).closest("button, a")) close();
          }}
        >
          <SheetErrorsContext value={errors}>
            <SheetRowsContext value>{children}</SheetRowsContext>
          </SheetErrorsContext>
        </div>
      </Sheet>
      {/* the errors of the sheet's actions, in the header's row (each takes a line of its own, `basis-full`) */}
      <div ref={setErrors} className="contents" />
    </>
  );
}

/** The header's actions: the main one and the others, laid out for the window's width. */
export function HeaderActions({ actions, more }: { actions?: ReactNode; more?: ReactNode }) {
  const narrow = useNarrow();
  if (!more) return actions;
  if (!narrow)
    return (
      <div className="flex flex-wrap items-start justify-end gap-2">
        {actions}
        {more}
      </div>
    );
  return (
    <div className="flex flex-wrap items-center gap-2">
      {actions}
      <MoreActions>{more}</MoreActions>
    </div>
  );
}
