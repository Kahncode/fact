import { useState } from "react";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import type { IconName } from "@/lib/icons";

// The Improve tab's calls to action (docs/spec/experiments.md, The Improve tab): each a `Button`
// with `writes`, so a `read` viewer sees it disabled with its tooltip. What opens AI edit (New experiment, New scorer,
// Ship, Stop) changes `.fact/` and is an admin's (`AdminOnly`): a member sees it disabled, saying so.

export interface MenuChoice {
  id: string;
  label: string;
}

/** A button that opens a menu of choices, the action taken with the one picked (Compare's experiment, a range). */
export function ChoiceButton({
  label,
  icon,
  menu,
  choices,
  empty,
  onPick,
  onOpen,
  pending = false,
  disabled = false,
  size = "default",
}: {
  label: string;
  icon: IconName;
  /** The menu's name, and the line above its choices. */
  menu: string;
  choices: readonly MenuChoice[];
  /** What the menu says without a choice. */
  empty: string;
  onPick: (id: string) => void;
  /** Called as the menu opens: choices that must be read are read then. */
  onOpen?: () => void;
  pending?: boolean;
  disabled?: boolean;
  size?: "default" | "sm";
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover
      open={open}
      onClose={() => {
        setOpen(false);
      }}
      align="end"
      className="w-64 p-1"
      trigger={
        <Button
          writes
          variant="secondary"
          size={size}
          pending={pending}
          disabled={disabled}
          aria-expanded={open}
          aria-haspopup="menu"
          onClick={() => {
            if (!open) onOpen?.();
            setOpen(!open);
          }}
        >
          <Icon name={icon} />
          {label}
        </Button>
      }
    >
      <p className="px-2 pt-1 pb-1.5 text-xs text-ink-muted">{menu}</p>
      <Menu label={menu}>
        {choices.length === 0 && <p className="px-2 py-1.5 text-sm text-ink-muted">{empty}</p>}
        {choices.map((choice) => (
          <MenuItem
            key={choice.id}
            onClick={() => {
              setOpen(false);
              onPick(choice.id);
            }}
          >
            {choice.label}
          </MenuItem>
        ))}
      </Menu>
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
