import { useState } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useStartEdit } from "@/api/edit-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { Composer } from "@/components/plan/composer";
import { PlanPanel } from "@/components/plan/plan-panel";
import { PrCard } from "@/components/plan/pr-card";
import { DiscardButton } from "@/components/plan/session-actions";
import { SpecChanges } from "@/components/plan/spec-changes";
import { Tag } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";
import type { FileChange } from "@/lib/plan-changes";
import { outputData } from "@/lib/session-outputs";

// The AI edit variant of the session page (docs/spec/ui-chats.md, AI edit): its panel, the `.fact/` diff of the
// session's work branch; the PR's card ending the conversation once a run opened it; and, once the run ended, what
// takes the composer's place: a draft's composer (Send resumes it) beside Discard draft, the open PR's (Send changes
// it), New AI edit once the PR ended, and a message from the navigation, prefilled and editable, that nothing sends
// before Send.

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
export function EditPrCard({ edit, run }: { edit: Edit; run: Run | undefined }) {
  if (!edit.pr) return null;
  const described = outputData(run, "proposal");
  const title =
    typeof described === "object" && described !== null && "title" in described
      ? String(described.title)
      : `PR #${String(edit.pr.number)}`;
  return <PrCard pr={edit.pr} title={title} />;
}

/**
 * The composer's place once no run goes: for a draft, or with a message from the navigation, an editable field whose
 * Send starts or continues the edit (a draft resumes, the message its first prompt), Discard draft beside it; with its
 * PR open, the field whose Send starts a new session on the PR's branch (Review PR on the card is the main action);
 * once it ended, New AI edit alone.
 */
export function EditEnded({
  project,
  edit,
  message,
  asked,
  reading,
  onStarted,
}: {
  project: string;
  edit: Edit;
  message: string | undefined;
  /** What a draft's agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
  onStarted: (key: string) => void;
}) {
  const start = useStartEdit(project);
  const [composing, setComposing] = useState(message ?? "");
  const draft = edit.state === "draft";
  const type = usePrepareOnType(project, { chat: "edit" }, setComposing);
  // a message continuing an open PR is its run's instructions, whose limit is lower; a draft's is its first prompt
  const onPr = edit.state === "open_pr";
  const go = (text: string, answers: QuestionAnswer[] = []) => {
    // its page shows the new run at once, so this part is gone when the start answers: the promise still settles
    start.mutateAsync({ message: text, answers }).then(
      (started) => {
        onStarted(started.key);
      },
      () => undefined,
    );
  };
  const label = edit.state === "ended" ? "New AI edit" : "AI edit";
  const another = useAgentStart({
    label,
    project,
    chat: { chat: "edit" },
    inFact: () => {
      go("");
    },
  });
  const error = start.error && (
    <p role="alert" className="text-sm text-status-failed">
      Could not start the session: {start.error.message}
    </p>
  );
  if (onPr || draft || (message !== undefined && edit.state === "none")) {
    return (
      <Composer
        value={composing}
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
        error={error}
        discard={draft && <DiscardButton project={project} taskKey="" label="Discard draft" />}
      />
    );
  }
  return (
    <div className="flex flex-col items-end gap-2 border-t pt-3 max-lg:border-t-0 max-lg:pt-0">
      <AgentSplitButton label={label} start={another} pending={start.isPending} />
      {error}
    </div>
  );
}
