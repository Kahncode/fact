import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Popover } from "@/components/ui/popover";
import { Sheet } from "@/components/ui/sheet";
import { SheetErrorsContext, SheetRowsContext, useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// A page's actions in its header (`PageTitle`, `DetailHeader`; docs/design/patterns.md, Actions): `actions` is the main
// one, `second` the one other in view, `more` the rest, the destructive one last. From `lg` at most two buttons are in
// view, at the header's right, then `⋯`, whose menu holds the rest. Below it the main one alone sits under the title, then
// `⋯`, whose sheet holds the others. Each `Button` in `⋯` is a row (`SheetRowsContext`), and picking one closes it. A form
// an action opens shows under the header, and an action's error (`OutsideSheet`) in the header beside `⋯`.

/**
 * What an action shows after its pick (its error): in the header when the action sits in `⋯`, which closes
 * on the pick; in place anywhere else.
 */
export function OutsideSheet({ children }: { children: ReactNode }) {
  const slot = useContext(SheetErrorsContext);
  return slot ? createPortal(children, slot) : children;
}

/** The rule over the destructive row parts it from the others: none when it comes first (alone, or in `WhyOff`). */
const NO_FIRST_RULE =
  "[&>:first-child:is(button)]:mt-0 [&>:first-child:is(button)]:rounded-t-md [&>:first-child:is(button)]:border-t-0 [&>:first-child>button]:mt-0 [&>:first-child>button]:rounded-t-md [&>:first-child>button]:border-t-0";

/** A menu's row height and padding, over the sheet's 44 px rows. */
const MENU_ROWS =
  "[&_:is(a,button)]:min-h-8 [&_:is(a,button)]:gap-2 [&_:is(a,button)]:px-2 [&_p]:pl-8";

/**
 * The `⋯` button and the other actions of a page, a card (`sm`) or the composer: a menu under it, a bottom sheet on a
 * narrow window. `align` and `side` place the menu.
 */
export function MoreActions({
  size = "default",
  align = "end",
  side = "bottom",
  children,
}: {
  size?: "default" | "sm";
  align?: "start" | "end";
  side?: "bottom" | "top";
  children: ReactNode;
}) {
  const narrow = useNarrow();
  const [open, setOpen] = useState(false);
  const [errors, setErrors] = useState<HTMLElement | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const rows = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // the sheet moves the focus itself
    if (open && !narrow)
      rows.current?.querySelector<HTMLElement>("a, button:enabled, input:enabled")?.focus();
  }, [open, narrow]);
  const close = () => {
    setOpen(false);
  };
  const button = (
    <Button
      ref={trigger}
      type="button"
      variant="secondary"
      size={size === "sm" && !narrow ? "icon-sm" : "icon"}
      aria-label="More actions"
      aria-haspopup="dialog"
      aria-expanded={open}
      className={narrow && size === "default" ? "size-11" : undefined}
      onClick={() => {
        setOpen(!open);
      }}
    >
      <Icon name="actions" />
    </Button>
  );
  const content = (
    <div
      ref={rows}
      className={cn("flex flex-col gap-0.5", NO_FIRST_RULE, !narrow && MENU_ROWS)}
      onClick={(event) => {
        if (!rows.current?.contains(event.target as Node)) return; // a dialog an action opened (a portal)
        if (!(event.target as HTMLElement).closest("button, a")) return;
        close();
        if (!narrow) trigger.current?.focus(); // a form the action opens then takes it
      }}
    >
      <SheetErrorsContext value={errors}>
        <SheetRowsContext value>{children}</SheetRowsContext>
      </SheetErrorsContext>
    </div>
  );
  // kept mounted: an action's state outlives the pick (the confirmation Discard opens)
  return (
    <>
      {narrow ? (
        <>
          {button}
          <Sheet open={open} onClose={close} label="More actions" keepMounted>
            {content}
          </Sheet>
        </>
      ) : (
        <Popover
          open={open}
          onClose={close}
          align={align}
          side={side}
          className="w-56 p-1"
          keepMounted
          trigger={button}
        >
          <div role="dialog" aria-label="More actions">
            {content}
          </div>
        </Popover>
      )}
      {/* the errors of its actions, in the row it sits in (each takes a line of its own, `basis-full`) */}
      <div ref={setErrors} className="contents" />
    </>
  );
}

/** A header's actions: the main one, one more in view on a wide window, and the others behind `⋯`. */
export function HeaderActions({
  actions,
  second,
  more,
}: {
  actions?: ReactNode;
  second?: ReactNode;
  more?: ReactNode;
}) {
  const narrow = useNarrow();
  if (!second && !more) return actions;
  if (!narrow)
    return (
      <div className="flex flex-wrap items-start justify-end gap-2">
        {actions}
        {second}
        {more && <MoreActions>{more}</MoreActions>}
      </div>
    );
  return (
    <div className="flex flex-wrap items-center gap-2">
      {actions}
      <MoreActions>
        {second}
        {more}
      </MoreActions>
    </div>
  );
}
