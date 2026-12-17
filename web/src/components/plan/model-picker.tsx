import { useState } from "react";

import type { Schemas } from "@/api/client";
import { HarnessMark, Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuGroupTitle, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

// The composer's model picker (docs/spec/ui-chats.md, The model picker; DESIGN.md, Components: `ModelPicker`): beside
// Discard and Pause, a button showing the chat's choice with its harness's icon. It opens, above it, a menu of the
// step's choices grouped by harness, each row with its icon, the default marked and the chosen one ticked; a choice
// that cannot be picked now is off, its reason in place of the mark. A pick goes with the next message. A chat whose
// step offers no choice shows nothing.

type ChatChoices = Schemas["ChatChoices"];
type Choice = Schemas["ChoiceOut"];

/** The choices grouped by their harness's label, in the step's order. */
function byHarness(choices: Choice[]): [string, Choice[]][] {
  const groups = new Map<string, Choice[]>();
  for (const choice of choices)
    groups.set(choice.label, [...(groups.get(choice.label) ?? []), choice]);
  return [...groups];
}

export function ModelPicker({
  choices,
  picked,
  onPick,
}: {
  choices: ChatChoices | undefined;
  /** The person's pick, not sent yet; undefined: the chat's own (`choices.pick`). */
  picked: string | undefined;
  onPick: (name: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const all = choices?.choices ?? [];
  const current = all.find((c) => c.name === (picked ?? choices?.pick)) ?? all[0];
  if (!choices?.step || !current) return null;
  return (
    <Popover
      open={open}
      side="top"
      onClose={() => {
        setOpen(false);
      }}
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
      <Menu
        label="Model"
        onTab={() => {
          setOpen(false);
        }}
      >
        {byHarness(all).map(([label, group]) => (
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
                    "whitespace-nowrap",
                    off && "text-muted-foreground hover:bg-transparent",
                  )}
                  onClick={() => {
                    onPick(choice.name);
                    setOpen(false);
                  }}
                >
                  <HarnessMark icon={choice.icon} />
                  {choice.name}
                  {note && (
                    <span className="min-w-0 truncate text-xs font-normal text-muted-foreground">
                      {note}
                    </span>
                  )}
                </MenuItem>
              );
            })}
          </div>
        ))}
      </Menu>
    </Popover>
  );
}
