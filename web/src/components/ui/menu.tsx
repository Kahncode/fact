import { Slot } from "@radix-ui/react-slot";
import type { ComponentProps, ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Kbd } from "@/components/ui/chip";
import type { IconName } from "@/lib/icons";
import { moveMenuFocus } from "@/lib/menu-keys";
import { cn } from "@/lib/utils";

// A menu's parts (docs/design/components.md, Components: Menu), inside a `Popover`. Four shapes share them: a
// select's list (the chosen row ticked), an action menu (icon, label, key hint, group titles, a separator before the
// destructive item), a switcher (a search field, the list, a footer action) and a multi-select (checkbox rows, Clear
// and a count). Rows are `px-2 py-1.5`, the hovered or focused row `accent`.

export const MENU_ROW =
  "flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-ink outline-none transition-colors hover:bg-accent focus-visible:bg-accent";

/** The `role="menu"` list, with the keyboard moving through its items. */
export function Menu({
  label,
  onTab,
  className,
  children,
}: {
  label: string;
  onTab?: (() => void) | undefined;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div
      role="menu"
      aria-label={label}
      onKeyDown={(event) => {
        moveMenuFocus(event, onTab);
      }}
      className={cn("flex flex-col gap-0.5 p-1", className)}
    >
      {children}
    </div>
  );
}

/**
 * One row: its icon, its label, a key hint at the right. `danger` is the destructive item (after a separator);
 * `checked` ticks the chosen row of a select's list (`menuitemradio`). `asChild` renders a link as the row.
 */
export function MenuItem({
  icon,
  kbd,
  danger = false,
  checked,
  asChild = false,
  className,
  children,
  ...props
}: ComponentProps<"button"> & {
  icon?: IconName | undefined;
  kbd?: string | undefined;
  danger?: boolean;
  checked?: boolean | undefined;
  asChild?: boolean;
}) {
  const Row = asChild ? Slot : "button";
  const role = checked === undefined ? "menuitem" : "menuitemradio";
  return (
    <Row
      type={asChild ? undefined : "button"}
      role={role}
      aria-checked={checked}
      tabIndex={-1}
      {...props}
      className={cn(MENU_ROW, danger && "text-status-failed", checked && "font-medium", className)}
    >
      {asChild ? (
        children
      ) : (
        <>
          {icon && <Icon name={icon} className={danger ? "" : "text-ink-muted"} />}
          {children}
          {kbd && <Kbd className="ml-auto">{kbd}</Kbd>}
          {checked && <Icon name="copied" className="ml-auto text-sage-ink" />}
        </>
      )}
    </Row>
  );
}

/** A group's title in the Label style. */
export function MenuGroupTitle({ children }: { children: ReactNode }) {
  return (
    <div
      role="presentation"
      className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-muted-foreground"
    >
      {children}
    </div>
  );
}

/** The rule between groups (before the destructive item). */
export function MenuSeparator() {
  return <div role="separator" className="-mx-1 my-1 h-px bg-border" />;
}

/** A switcher's or a multi-select's footer: a rule, then its action (All projects, Clear and a count). */
export function MenuFooter({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("-mx-1 mt-1 -mb-1 border-t p-2", className)}>{children}</div>;
}
