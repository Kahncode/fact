import { MENU_ROW } from "@/components/ui/menu";
import { POPOVER_SURFACE } from "@/components/ui/surface";
import type { ChatCommand } from "@/lib/chat-commands";
import { cn } from "@/lib/utils";

// The composer's menu of commands (docs/spec/ui-chats.md, The composer: Commands; docs/design/components.md,
// Components: Command menu): above the message field and as wide as it, the repository's skills then the session's
// commands, each with its argument hint and description. A combobox's list, not a `Popover`: the focus stays in the
// field, whose keys move the active option (`useCommandMenu`).

const GROUPS: Record<ChatCommand["origin"], string> = {
  skill: "Skills of the repository",
  session: "Session",
};

export function CommandMenu({
  id,
  commands,
  active,
  onHover,
  onChoose,
}: {
  id: string;
  commands: ChatCommand[];
  active: number;
  onHover: (index: number) => void;
  onChoose: (command: ChatCommand) => void;
}) {
  return (
    <div
      id={id}
      role="listbox"
      aria-label="Commands"
      className={cn(
        POPOVER_SURFACE,
        "absolute right-0 bottom-full left-0 z-30 mb-1 flex max-h-72 flex-col gap-0.5 overflow-y-auto p-1 text-sm",
      )}
    >
      {commands.map((command, index) => (
        <div key={`${command.origin}:${command.name}`} className="contents">
          {commands[index - 1]?.origin !== command.origin && (
            <div className="px-2 pt-1.5 pb-0.5 text-xs font-medium text-muted-foreground">
              {GROUPS[command.origin]}
            </div>
          )}
          <div
            id={`${id}-${String(index)}`}
            role="option"
            aria-selected={index === active}
            onMouseEnter={() => {
              onHover(index);
            }}
            // Before the field loses the focus.
            onMouseDown={(event) => {
              event.preventDefault();
            }}
            onClick={() => {
              onChoose(command);
            }}
            className={cn(
              MENU_ROW,
              "cursor-pointer whitespace-nowrap",
              index === active && "bg-accent",
            )}
          >
            <span className="font-mono text-sm">/{command.name}</span>
            {command.argument_hint && (
              <span className="font-mono text-xs text-muted-foreground">
                {command.argument_hint}
              </span>
            )}
            <span className="min-w-0 truncate text-xs text-muted-foreground">
              {command.description}
            </span>
          </div>
        </div>
      ))}
    </div>
  );
}
