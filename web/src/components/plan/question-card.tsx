import { Icon } from "@/components/icons";
import { AskSurface, QuestionOptions } from "@/components/plan/question-options";
import type { Questions } from "@/components/plan/use-questions";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";

// What the agent asks, on top of the message field of every chat (docs/spec/ui-chats.md, Questions;
// docs/design/components-product.md, Composer): one question at a time with its place and the arrows that look at the
// others, over its options (`QuestionOptions`), or folded to one line.

function IconButton({
  icon,
  label,
  disabled = false,
  onClick,
}: {
  icon: "back" | "forward" | "fold" | "unfold";
  label: string;
  disabled?: boolean;
  onClick?: () => void;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon-sm"
      className="-my-1.5 shrink-0"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
    >
      <Icon name={icon} />
    </Button>
  );
}

/** The card folded: the question and how many are answered; a press anywhere on it unfolds it. */
function Folded({ questions }: { questions: Questions }) {
  const { question, of, count, fold } = questions;
  return (
    <AskSurface
      onClick={() => {
        fold(false);
      }}
    >
      <div className="flex items-center gap-2 text-sm">
        <Icon name="question" />
        <p className="min-w-0 flex-1 truncate font-medium">{question.text}</p>
        {of > 1 && (
          <span className="font-mono text-xs whitespace-nowrap text-muted-foreground">
            {count} of {of} answered
          </span>
        )}
        {/* its press reaches the card, which unfolds: no `onClick` of its own */}
        <IconButton icon="unfold" label="Show the question" />
      </div>
    </AskSurface>
  );
}

function Head({ questions, off }: { questions: Questions; off: boolean }) {
  const { question, at, of, look, fold } = questions;
  return (
    <div className="flex items-start gap-1 px-1 pb-1 text-sm">
      <p aria-live="polite" className="min-w-0 flex-1 font-medium">
        {question.text}
      </p>
      {of > 1 && (
        <>
          <span className="mx-1 font-mono text-xs leading-5 whitespace-nowrap text-muted-foreground">
            {at + 1} of {of}
          </span>
          <IconButton
            icon="back"
            label="Previous question"
            disabled={off || at === 0}
            onClick={() => {
              look(-1);
            }}
          />
          <IconButton
            icon="forward"
            label="Next question"
            disabled={off || at + 1 === of}
            onClick={() => {
              look(1);
            }}
          />
        </>
      )}
      <IconButton
        icon="fold"
        label="Fold the question"
        onClick={() => {
          fold(true);
        }}
      />
    </div>
  );
}

function Actions({ questions, off }: { questions: Questions; off: boolean }) {
  const { question, of, chosen, typed, last, next, skip, takeAll } = questions;
  const several = question.several;
  if (of === 1 && !several) return null;
  const checked = several && chosen.length > 0;
  return (
    <div className="flex flex-wrap justify-end gap-2">
      {of > 1 && (
        <Button
          writes
          type="button"
          size="sm"
          variant="tertiary"
          disabled={off || checked || typed}
          onClick={skip}
        >
          Skip
        </Button>
      )}
      {takeAll && (
        <Button writes type="button" size="sm" variant="tertiary" disabled={off} onClick={takeAll}>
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
          disabled={off || !(checked || typed)}
          onClick={next}
        >
          {last && <Icon name="send" />}
          {last ? "Send" : "Next"}
        </Button>
      )}
    </div>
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
  const { question, chosen, folded, pick } = questions;
  const off = useReadOnly() || disabled;
  if (folded) return <Folded questions={questions} />;
  return (
    <AskSurface>
      <Head questions={questions} off={off} />
      <QuestionOptions
        scope="Chats"
        options={question.options ?? []}
        several={question.several}
        chosen={chosen}
        disabled={off}
        onPick={(option) => {
          pick(option.label);
        }}
      />
      <Actions questions={questions} off={off} />
    </AskSurface>
  );
}
