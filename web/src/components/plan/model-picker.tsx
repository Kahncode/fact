import { useContext, useState } from "react";

import type { Schemas } from "@/api/client";
import { HarnessMark, Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuGroupTitle, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { Sheet } from "@/components/ui/sheet";
import { currentChoice, type ModelPick } from "@/lib/model-choice";
import { SheetRowsContext } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The composer's model picker (docs/spec/ui-chats.md, The model picker; DESIGN.md, Components: `ModelPicker`): beside
// Discard and Pause, a button showing the chat's choice with its harness's icon. It opens, above it, a menu of the
// step's choices grouped by harness, each row with its icon, the default marked and the chosen one ticked; a choice
// that cannot be picked now is off, its reason in place of the mark. A pick goes with the next message. A chat whose
// step offers no choice shows nothing. In the composer's `⋯` sheet (a narrow window) it is a row, Change model, whose
// menu opens in a sheet of its own, each reason written whole.

type Choice = Schemas["ChoiceOut"];

/** The choices grouped by their harness's label, in the step's order. */
function byHarness(choices: Choice[]): [string, Choice[]][] {
  const groups = new Map<string, Choice[]>();
  for (const choice of choices)
    groups.set(choice.label, [...(groups.get(choice.label) ?? []), choice]);
  return [...groups];
}

/** The step's choices grouped by harness, the current one ticked. `wraps`: a reason takes the lines it needs. */
function ChoiceMenu({
  choices,
  current,
  wraps,
  onPick,
  onTab,
}: {
  choices: Choice[];
  current: Choice;
  wraps: boolean;
  onPick: (name: string) => void;
  onTab?: () => void;
}) {
  return (
    <Menu label="Model" onTab={onTab}>
      {byHarness(choices).map(([label, group]) => (
        <div key={label} role="group" aria-label={label} className="flex flex-col gap-0.5">
          <MenuGroupTitle>{label}</MenuGroupTitle>
          {group.map((choice) => {
            const off = choice.name === current.name ? null : (choice.off ?? null);
            const note = off ?? (choice.default ? "default" : "");
            return (
              <MenuItem
                key={choice.name}
                checked={choice.name === current.name}
                disabled={off !== null}
                aria-disabled={off !== null}
                className={cn(
                  !wraps && "whitespace-nowrap",
                  off && "text-muted-foreground hover:bg-transparent",
                )}
                onClick={() => {
                  onPick(choice.name);
                }}
              >
                <HarnessMark icon={choice.icon} />
                {choice.name}
                {note && (
                  <span
                    className={cn(
                      "min-w-0 text-xs font-normal text-muted-foreground",
                      !wraps && "truncate",
                    )}
                  >
                    {note}
                  </span>
                )}
              </MenuItem>
            );
          })}
        </div>
      ))}
    </Menu>
  );
}

export function ModelPicker(pick: ModelPick) {
  const [open, setOpen] = useState(false);
  const inSheet = useContext(SheetRowsContext);
  const current = currentChoice(pick);
  if (!current) return null;
  const close = () => {
    setOpen(false);
  };
  const menu = {
    choices: pick.choices?.choices ?? [],
    current,
    onPick: (name: string) => {
      pick.onPick(name);
      close();
    },
  };
  if (inSheet)
    return (
      <>
        <Button
          type="button"
          aria-haspopup="dialog"
          onClick={() => {
            setOpen(true);
          }}
        >
          <HarnessMark icon={current.icon} />
          <span className="flex-1">Change model</span>
          <span className="text-xs text-ink-muted">{current.name}</span>
        </Button>
        <Sheet open={open} onClose={close} label="Model">
          <ChoiceMenu {...menu} wraps />
        </Sheet>
      </>
    );
  return (
    <Popover
      open={open}
      side="top"
      onClose={close}
      className="w-96 p-0"
      trigger={
        <Button
          type="button"
          variant="secondary"
          aria-haspopup="menu"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
        >
          <HarnessMark icon={current.icon} />
          {current.name}
          <Icon name="picker" />
        </Button>
      }
    >
      <ChoiceMenu {...menu} wraps={false} onTab={close} />
    </Popover>
  );
}
