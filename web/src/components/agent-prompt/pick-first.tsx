import type { ReactNode } from "react";

import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";

// What a chat's button asks before it starts the chat, in fact or with the person's agent alike: Home's New chat, which
// project; Ship, which variant. The list opens under the `AgentSplitButton`, its trigger.

export function PickFirst({
  open,
  onClose,
  menu,
  choices,
  empty,
  onPick,
  children,
}: {
  open: boolean;
  onClose: () => void;
  /** The menu's name, and the line above its choices. */
  menu: string;
  choices: readonly string[];
  /** What the menu says without a choice. */
  empty: string;
  onPick: (choice: string) => void;
  /** The button. */
  children: ReactNode;
}) {
  return (
    <Popover open={open} onClose={onClose} align="end" className="w-64 p-1" trigger={children}>
      <p className="px-2 pt-1 pb-1.5 text-xs text-ink-muted">{menu}</p>
      <Menu label={menu}>
        {choices.length === 0 && <p className="px-2 py-1.5 text-sm text-ink-muted">{empty}</p>}
        {choices.map((choice) => (
          <MenuItem
            key={choice}
            onClick={() => {
              onClose();
              onPick(choice);
            }}
          >
            {choice}
          </MenuItem>
        ))}
      </Menu>
    </Popover>
  );
}
