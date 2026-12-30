import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useStartEdit } from "@/api/edit-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { AI_EDIT } from "@/components/agent-prompt/default-messages";
import { Composer } from "@/components/plan/composer";
import { startsAfresh } from "@/components/plan/edit-state";
import { PlanPanel } from "@/components/plan/plan-panel";
import { PrCard } from "@/components/plan/pr-card";
import { DiscardButton } from "@/components/plan/session-actions";
import { SpecChanges } from "@/components/plan/spec-changes";
import { useAttachments } from "@/components/plan/use-attachments";
import { useComposing } from "@/components/plan/use-composing";
import { EditButton } from "@/components/settings/edit-button";
import { ActionError } from "@/components/ui/action-error";
import { Tag } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";
import type { FileChange } from "@/lib/plan-changes";
import { outputData } from "@/lib/session-outputs";

// The AI edit variant of the session page (docs/spec/ui-chats.md, AI edit): its panel, the `.fact/` diff of the
// session's work branch; the PR's card ending the conversation once a run opened it; and, once the run ended, what
// takes the composer's place: a draft's composer (Send resumes it) beside Discard draft, the open PR's (Send changes
// it), New AI edit once the PR ended, and not started, or once discarded, the default message in the field, which
// nothing sends before Send.

type Edit = Schemas["CurrentEdit"];
type Run = Schemas["RunDetail"];

/** The panel: what the work branch changes in `.fact/`. */
export function EditChanges({
  changes,
  live,
}: {
  changes: FileChange[];
  live: boolean | undefined;
}) {
  return (
    <PlanPanel
      label="Changes"
      head={
        <span className="flex items-center gap-2">
          <Heading level="section">.fact/ changes</Heading>
          <Tag muted>{changes.length}</Tag>
        </span>
      }
      live={live}
    >
      <SpecChanges changes={changes} />
    </PlanPanel>
  );
}

/** A link to the edit's PR on GitHub. */
export function PrLink({ pr }: { pr: NonNullable<Edit["pr"]> }) {
  return (
    <a href={pr.url} target="_blank" rel="noreferrer" className="text-sage-ink hover:underline">
      PR #{pr.number}
    </a>
  );
}

/** The PR's card ending the conversation, once a run opened it: its title is the agent's. */
export function EditPrCard({ edit, run }: { edit: Pick<Edit, "pr">; run: Run | undefined }) {
  if (!edit.pr) return null;
  const described = outputData(run, "proposal");
  const title =
    typeof described === "object" && described !== null && "title" in described
      ? String(described.title)
      : `PR #${String(edit.pr.number)}`;
  return <PrCard pr={edit.pr} title={title} />;
}

/**
 * The composer's place once no run goes: not started or discarded, a field holding the default message, whose Send
 * starts an edit; for a draft, the field whose Send resumes it, the message its first prompt, Discard draft beside it;
 * with its PR open, the field whose Send starts a new session on the PR's branch (Review PR on the card is the main
 * action); once its PR ended, New AI edit alone.
 */
export function EditEnded({
  project,
  edit,
  message,
  asked,
  reading,
  onSent,
  onStarted,
}: {
  project: string;
  edit: Edit;
  message: string | undefined;
  /** What a draft's agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
  /** Send was pressed, before the start answers: the new run's page must not take `message` again. */
  onSent: () => void;
  onStarted: (key: string) => void;
}) {
  const start = useStartEdit(project);
  const draft = edit.state === "draft";
  const starts = startsAfresh(edit);
  const attached = useAttachments(project);
  const [composing, setComposing] = useComposing(message, starts ? AI_EDIT : "");
  const type = usePrepareOnType(project, { chat: "edit" }, setComposing);
  // a message continuing an open PR is its run's instructions, whose limit is lower; a draft's is its first prompt
  const onPr = edit.state === "open_pr";
  const go = (text: string, answers: QuestionAnswer[] = []) => {
    onSent();
    const files = attached.take();
    // its page shows the new run at once, so this part is gone when the start answers: the promise still settles
    start.mutateAsync({ message: text, answers, files }).then(
      (started) => {
        onStarted(started.key);
      },
      () => {
        attached.putBack(files);
      },
    );
  };
  if (onPr || draft || starts) {
    return (
      <Composer
        value={composing}
        attached={attached}
        max={onPr ? LIMITS.RunStart.instructions : LIMITS.EditIn.message}
        onChange={type}
        onSend={go}
        asking={
          draft
            ? {
                questions: asked,
                reading,
                sent: start.isPending || start.isSuccess,
                refused: start.isError,
                onAnswer: (answers) => {
                  go("", answers);
                },
              }
            : undefined
        }
        canSend
        sending={start.isPending}
        sendPrimary={!onPr}
        placeholder={onPr ? "Ask for a change to this PR…" : "Message the agent…"}
        error={<ActionError error={start.error} what="start the session" />}
        discard={draft && <DiscardButton project={project} taskKey="" label="Discard draft" />}
      />
    );
  }
  return (
    <div className="flex flex-col items-end gap-2 border-t pt-3 max-lg:border-t-0 max-lg:pt-0">
      <EditButton
        project={project}
        label="New AI edit"
        message={AI_EDIT}
        about={{}}
        variant="default"
      />
    </div>
  );
}
