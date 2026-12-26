import { useState } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { Sheet, SheetTitle } from "@/components/ui/sheet";
import type { IconName } from "@/lib/icons";
import { useNarrow } from "@/lib/narrow";

// The Improve tab's calls to action (docs/spec/experiments.md, The Improve tab): each a `Button`
// with `writes`, so a `read` viewer sees it disabled with its tooltip. What opens AI edit (New experiment, New scorer,
// Ship, Stop) changes `.fact/` and is an admin's (`AdminOnly`): a member sees it disabled, saying so.

export interface MenuChoice {
  id: string;
  label: string;
}

/**
 * A button that opens a menu of choices, the action taken with the one picked (a range); on a narrow window the
 * menu is a sheet, which opens from the `⋯` sheet too. With `current` it picks what is shown (a scorer's score): the
 * chosen row is ticked, and a viewer may use it, as nothing is written.
 */
export function ChoiceButton({
  label,
  icon,
  menu,
  choices,
  onPick,
  pending = false,
  disabled = false,
  size = "default",
  variant = "secondary",
  current,
}: {
  label: string;
  icon?: IconName;
  /** The menu's name, and the line above its choices. */
  menu: string;
  choices: readonly MenuChoice[];
  onPick: (id: string) => void;
  pending?: boolean;
  disabled?: boolean;
  size?: "default" | "sm";
  variant?: "default" | "secondary";
  /** The choice shown now, for a picker of what is shown. */
  current?: string;
}) {
  const picks = current !== undefined;
  const [open, setOpen] = useState(false);
  const narrow = useNarrow();
  const close = () => {
    setOpen(false);
  };
  const trigger = (
    <Button
      writes={!picks}
      variant={variant}
      size={size}
      pending={pending}
      disabled={disabled}
      aria-label={picks ? `${menu}: ${label}` : undefined}
      aria-expanded={open}
      aria-haspopup="menu"
      onClick={() => {
        setOpen(!open);
      }}
    >
      {icon && <Icon name={icon} />}
      {label}
      <Icon name="picker" />
    </Button>
  );
  const list = (
    <Menu label={menu}>
      {choices.map((choice) => (
        <MenuItem
          key={choice.id}
          checked={picks ? choice.id === current : undefined}
          onClick={() => {
            close();
            onPick(choice.id);
          }}
        >
          {choice.label}
        </MenuItem>
      ))}
    </Menu>
  );
  if (narrow)
    return (
      <>
        {trigger}
        <Sheet open={open} onClose={close} label={menu}>
          <SheetTitle>{menu}</SheetTitle>
          {list}
        </Sheet>
      </>
    );
  return (
    <Popover
      open={open}
      onClose={close}
      align={picks ? "start" : "end"}
      className="w-64 p-1"
      trigger={trigger}
    >
      {!picks && <p className="px-2 pt-1 pb-1.5 text-xs text-ink-muted">{menu}</p>}
      {list}
    </Popover>
  );
}

/** What a refused action said, under the actions. */
export function ActionError({ error, what }: { error: Error | null; what: string }) {
  if (!error) return null;
  return (
    <p role="alert" className="text-sm text-status-failed">
      Could not {what}: {error.message}
    </p>
  );
}
