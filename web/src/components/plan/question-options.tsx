import type { ReactNode } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Kbd } from "@/components/ui/chip";
import { Surface } from "@/components/ui/surface";
import type { QuestionOption } from "@/lib/chat-questions";
import { useShortcuts } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

// The options of a question an agent asks, the same in every chat (`QuestionCard`) and on the card of a run's question
// (needs-you/gate.tsx): numbered rows, the recommended one marked. A click, or the option's number while no field has
// the focus, picks it.

const ROW =
  "flex w-full items-start gap-3 rounded-md p-2 text-left text-sm transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50";

function OptionText({ option }: { option: QuestionOption }) {
  return (
    <span className="min-w-0 flex-1">
      <span className="font-medium">{option.label}</span>
      {option.recommended && " "}
      {option.recommended && <span className="text-xs text-sage-ink">recommended</span>}
      {option.meaning && (
        <span className="block text-xs text-muted-foreground">{option.meaning}</span>
      )}
    </span>
  );
}

function OptionRow({
  option,
  number,
  several,
  chosen,
  disabled,
  onPick,
}: {
  option: QuestionOption;
  number: number;
  several: boolean;
  chosen: boolean;
  disabled: boolean;
  onPick: () => void;
}) {
  const look = cn(
    ROW,
    disabled ? "opacity-50" : "cursor-pointer hover:bg-paper-sunken",
    chosen && !several && "bg-sage-soft hover:bg-sage-soft", // chosen before, on a question looked back at
  );
  const cap = (
    <span aria-hidden="true" className="max-lg:hidden">
      <Kbd>{number}</Kbd>
    </span>
  );
  if (several)
    return (
      <label className={look}>
        {cap}
        <Checkbox
          checked={chosen}
          disabled={disabled}
          aria-keyshortcuts={String(number)}
          className="mt-0.5"
          onChange={onPick}
        />
        <OptionText option={option} />
      </label>
    );
  return (
    <button
      type="button"
      className={look}
      disabled={disabled}
      aria-pressed={chosen}
      aria-keyshortcuts={String(number)}
      onClick={onPick}
    >
      {cap}
      <OptionText option={option} />
    </button>
  );
}

/** The frame of what the agent asks; past 45% of the window's height it scrolls. */
export function AskSurface({
  label = "The agent asks",
  children,
  onClick,
}: {
  label?: string;
  children: ReactNode;
  /** The card folded: a press anywhere on it, and its padding is that of one line. */
  onClick?: () => void;
}) {
  return (
    <Surface
      role="group"
      aria-label={label}
      padding="compact"
      className={cn(
        "flex max-h-[calc(var(--popup-height,100vh)*0.45)] flex-col gap-1 overflow-y-auto",
        onClick && "cursor-pointer py-1 pr-2 pl-3",
      )}
      onClick={onClick}
    >
      {children}
    </Surface>
  );
}

const NONE: readonly string[] = [];

export function QuestionOptions({
  scope,
  options,
  several = false,
  chosen = NONE,
  disabled,
  blocked = () => false,
  onPick,
}: {
  /** What the `?` sheet lists the number keys under. */
  scope: string;
  options: readonly QuestionOption[];
  /** Whether more than one may be picked: checkboxes. */
  several?: boolean;
  /** The labels picked. */
  chosen?: readonly string[];
  disabled: boolean;
  /** Whether this option alone cannot be picked now. */
  blocked?: (option: QuestionOption) => boolean;
  onPick: (option: QuestionOption) => void;
}) {
  useShortcuts(
    scope,
    options.map((option, index) => ({
      keys: [String(index + 1)],
      label: `Pick option ${String(index + 1)} of the agent's question`,
      run: (event: KeyboardEvent) => {
        if (!event.repeat && !blocked(option)) onPick(option); // a key held down never answers the next question too
      },
    })),
    !disabled,
  );
  return options.map((option, index) => (
    <OptionRow
      key={option.label}
      option={option}
      number={index + 1}
      several={several}
      chosen={chosen.includes(option.label)}
      disabled={disabled || blocked(option)}
      onPick={() => {
        onPick(option);
      }}
    />
  ));
}
