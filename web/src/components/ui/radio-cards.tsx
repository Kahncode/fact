import { type ReactNode, useId } from "react";

import { Radio } from "@/components/ui/checkbox";
import { Heading } from "@/components/ui/heading";
import { cn } from "@/lib/utils";

// One choice among a few, each explained (docs/web/design/DESIGN.md, Components): a subsection heading naming the
// group, then one card per option, the native `Radio` beside its title and a muted line saying what it means. The
// chosen card takes `sage-soft` with a `sage-ink` border, as a pressed filter chip does.

export interface RadioCardOption<T extends string> {
  value: T;
  title: ReactNode;
  help: ReactNode;
}

export function RadioCards<T extends string>({
  title,
  value,
  options,
  onChange,
}: {
  /** The group's heading, which names its radio group. */
  title: string;
  value: T;
  options: readonly RadioCardOption<T>[];
  onChange: (value: T) => void;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-2">
      <Heading level="subsection" id={id}>
        {title}
      </Heading>
      <div role="radiogroup" aria-labelledby={id} className="flex flex-col gap-2">
        {options.map((option) => {
          const chosen = option.value === value;
          return (
            <label
              key={option.value}
              className={cn(
                "flex cursor-pointer items-start gap-3 rounded-md border px-4 py-3 text-sm transition-colors",
                chosen ? "border-sage-ink bg-sage-soft" : "bg-card hover:bg-accent",
              )}
            >
              <Radio
                name={id}
                value={option.value}
                checked={chosen}
                onChange={() => {
                  onChange(option.value);
                }}
                className="mt-0.5"
              />
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="font-medium">{option.title}</span>
                <span className="text-muted-foreground">{option.help}</span>
              </span>
            </label>
          );
        })}
      </div>
    </div>
  );
}
