import { useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { AI_EDIT_ADMINS } from "@/components/settings/ai-edit";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useAllowed } from "@/lib/access";
import { EDIT_CHAT } from "@/lib/chats";
import type { IconName } from "@/lib/icons";

// The Improve tab's calls to action (docs/spec/experiments.md, The Improve tab): each a `Button`
// with `writes`, so a `read` viewer sees it disabled with its tooltip. What opens AI edit (New experiment, New scorer,
// Ship, Stop) changes `.fact/` and is an admin's, as AI edit is: a member sees it disabled, saying so.

/** `button`, for whoever is not an admin of the project disabled with AI edit's tooltip (a reader keeps its own). */
export function AdminOnly({ children }: { children: (disabled: boolean) => ReactNode }) {
  const { admin, write } = useAllowed();
  if (admin || !write) return children(false);
  // A disabled button shows no tooltip of its own: its focusable wrapper carries it.
  return (
    <Tooltip content={AI_EDIT_ADMINS}>
      <TooltipTarget>{children(true)}</TooltipTarget>
    </Tooltip>
  );
}

/** Open the project's AI edit with `message` prefilled; nothing starts before Send. */
export function AiEditButton({
  project,
  message,
  primary = false,
  children,
}: {
  project: string;
  message: string;
  primary?: boolean;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  return (
    <AdminOnly>
      {(disabled) => (
        <Button
          writes
          variant={primary ? "default" : "secondary"}
          disabled={disabled}
          onClick={() =>
            void navigate({
              to: "/projects/$project/chats/$key",
              params: { project, key: EDIT_CHAT },
              search: { message },
            })
          }
        >
          <Icon name="ai" />
          {children}
        </Button>
      )}
    </AdminOnly>
  );
}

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
