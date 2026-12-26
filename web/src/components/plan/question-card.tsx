import { Icon } from "@/components/icons";
import { AskSurface, QuestionOptions } from "@/components/plan/question-options";
import type { Questions } from "@/components/plan/use-questions";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";

// What the agent asks, on top of the message field of every chat (docs/spec/ui-chats.md, Questions;
// docs/design/components-product.md, Composer): one question at a time with its place and Back, over its options
// (`QuestionOptions`).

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
  const several = question.several;
  return (
    <AskSurface>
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
      <QuestionOptions
        scope="Chats"
        options={question.options ?? []}
        several={several}
        chosen={chosen}
        disabled={off}
        onPick={(option) => {
          pick(option.label);
        }}
      />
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
    </AskSurface>
  );
}
