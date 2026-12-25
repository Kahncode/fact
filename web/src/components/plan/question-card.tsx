import { Icon } from "@/components/icons";
import type { Questions } from "@/components/plan/use-questions";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Kbd } from "@/components/ui/chip";
import { Surface } from "@/components/ui/surface";
import { useReadOnly } from "@/lib/access";
import type { ChatQuestion } from "@/lib/chat-questions";
import { useShortcuts } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";

// What the agent asks, on top of the message field of every chat (docs/spec/ui-chats.md, Questions;
// docs/design/components-product.md, Composer): one question at a time with its place and Back, its options numbered,
// the recommended one marked. A click, or the option's number while no field has the focus, picks it.

const ROW =
  "flex w-full items-start gap-3 rounded-md p-2 text-left text-sm transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50";

type Option = NonNullable<ChatQuestion["options"]>[number];

function OptionText({ option }: { option: Option }) {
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
  option: Option;
  number: number;
  several: boolean;
  chosen: boolean;
  disabled: boolean;
  onPick: () => void;
}) {
  const look = cn(
    ROW,
    disabled ? "opacity-50" : "cursor-pointer hover:bg-paper-sunken",
    chosen && !several && "bg-paper-sunken", // what Back shows was picked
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

export function QuestionCard({
  questions,
  disabled,
}: {
  questions: Questions;
  /** An action runs. */
  disabled: boolean;
}) {
  const { question, at, of, chosen, last, answered, pick, next, skip, back, takeAll } = questions;
  const off = useReadOnly() || disabled;
  const options = question.options ?? [];
  const several = question.several;
  useShortcuts(
    "Chats",
    options.map((option, index) => ({
      keys: [String(index + 1)],
      label: `Pick option ${String(index + 1)} of the agent's question`,
      run: (event: KeyboardEvent) => {
        if (!event.repeat) pick(option.label); // a key held down never answers the next question too
      },
    })),
    !off,
  );
  return (
    <Surface
      role="group"
      aria-label="The agent asks"
      padding="compact"
      className="flex max-h-[45vh] flex-col gap-1 overflow-y-auto"
    >
      <div className="flex items-start gap-2 px-1 pb-1 text-sm">
        <p aria-live="polite" className="min-w-0 flex-1 font-medium">
          {question.text}
        </p>
        {of > 1 && (
          <>
            <span className="font-mono text-xs leading-5 whitespace-nowrap text-muted-foreground">
              {at + 1} of {of}
            </span>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              className="-my-1.5"
              aria-label="Previous question"
              disabled={off || at === 0}
              onClick={back}
            >
              <Icon name="back" />
            </Button>
          </>
        )}
      </div>
      {options.map((option, index) => (
        <OptionRow
          key={option.label}
          option={option}
          number={index + 1}
          several={several}
          chosen={chosen.includes(option.label)}
          disabled={off}
          onPick={() => {
            pick(option.label);
          }}
        />
      ))}
      {(of > 1 || several) && (
        <div className="flex flex-wrap justify-end gap-2">
          {of > 1 && (
            <Button
              writes
              type="button"
              size="sm"
              variant="tertiary"
              disabled={off || answered}
              onClick={skip}
            >
              Skip
            </Button>
          )}
          {takeAll && (
            <Button
              writes
              type="button"
              size="sm"
              variant="tertiary"
              disabled={off}
              onClick={takeAll}
            >
              <Icon name="approve" />
              Take every recommendation
            </Button>
          )}
          {several && (
            <Button
              writes
              type="button"
              size="sm"
              variant="secondary"
              disabled={off || !answered}
              onClick={next}
            >
              {last && <Icon name="send" />}
              {last ? "Send" : "Next"}
            </Button>
          )}
        </div>
      )}
    </Surface>
  );
}
