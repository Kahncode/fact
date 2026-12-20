import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useStartEdit } from "@/api/edit-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { Icon } from "@/components/icons";
import { Composer } from "@/components/plan/composer";
import { PlanPanel } from "@/components/plan/plan-panel";
import { DiscardButton } from "@/components/plan/session-actions";
import { SpecChanges } from "@/components/plan/spec-changes";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Tag } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import type { FileChange } from "@/lib/plan-changes";
import { isDiscarded } from "@/lib/planning-draft";
import { CHECK } from "@/lib/session-outputs";

// The AI edit variant of the session page (docs/spec/ui-chats.md, AI edit): its panel, the `.fact/`
// diff of the session's work branch; its commit, Open PR, off with its reason until the last turn's `fact-check`
// passed; its guide; and, once the run ended, what takes the composer's place: the PR's link, a draft's composer (Send
// resumes it) beside Discard draft, or a start, and a message from the navigation, prefilled and editable, that
// nothing sends before Send.

type Edit = Schemas["CurrentEdit"];
type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

/** The panel: what the work branch changes in `.fact/`. */
export function EditChanges({
  changes,
  committed,
  live,
}: {
  changes: FileChange[];
  committed: boolean;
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
      <SpecChanges changes={changes} committed={committed} />
    </PlanPanel>
  );
}

/** The callout above the composer: where the session stands and what the person can do. */
export function EditGuide({
  session,
  ready,
  refused,
}: {
  session: Session | undefined;
  ready: boolean;
  /** Open PR's request was refused (a 409, a network or server error): the commit never started. */
  refused?: Error | null;
}) {
  if (refused) {
    return (
      <Callout tone="error" role="alert">
        <b>The PR was not opened:</b> {refused.message} Open PR again to retry.
      </Callout>
    );
  }
  if (session?.commit_error) {
    return (
      <Callout tone="error" role="alert">
        <b>The PR was not opened:</b> {session.commit_error} Open PR again to retry.
      </Callout>
    );
  }
  if (session?.conflict) {
    return (
      <Callout tone="attention">
        <b>Conflict with the default branch:</b> {session.conflict} The agent resolves it on its
        next turn.
      </Callout>
    );
  }
  if (ready) {
    return (
      <Callout tone="success">
        <b>{CHECK} passed.</b> Look the change over on the right, ask for more, or open the PR.
      </Callout>
    );
  }
  if (session?.state === "committing") return <Callout>Opening the PR…</Callout>;
  if (session?.state === "thinking") {
    return (
      <Callout>
        The agent is working. A message you send now waits in the conversation and goes next.
      </Callout>
    );
  }
  if (session?.state !== "waiting") {
    return <Callout>The agent is working. Your message can go once it answers.</Callout>;
  }
  if (session.check_passed === false) {
    return (
      <Callout tone="attention">
        <b>{CHECK} did not pass:</b> {session.check_summary ?? "see the conversation."} Ask the
        agent to fix it.
      </Callout>
    );
  }
  return (
    <Callout>
      Tell the agent what to change in <code>.fact/</code>, or Pause to come back later: the draft
      keeps everything.
    </Callout>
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

function endedWords(edit: Edit, run: Run | undefined): ReactNode {
  if (edit.state === "open_pr" && edit.pr) {
    return (
      <>
        <b>PR open:</b> <PrLink pr={edit.pr} />. Review and merge it on GitHub; fact never merges
        it. Continue starts a new session on its branch, with its review comments.
      </>
    );
  }
  if (edit.state === "draft") {
    return (
      <>
        <b>Draft saved.</b> The conversation, the <code>.fact/</code> changes and the agent&apos;s
        session are kept: a message picks it up where it stopped.
      </>
    );
  }
  if (run && isDiscarded(run)) {
    return (
      <>
        <b>Discarded.</b> The conversation stays; AI edit starts a new session afresh.
      </>
    );
  }
  return (
    <>
      No AI edit open. The agent reads <code>.fact/</code> and the factory&apos;s version, says what
      is out of date and asks what to change.
    </>
  );
}

/** What starting now does, said above a message to send. */
function startWords(edit: Edit): string {
  if (edit.state === "draft") return "Your message resumes the draft. Nothing starts before Send.";
  if (edit.state === "open_pr") {
    return "Your message starts a new session on the PR's branch. Nothing starts before Send.";
  }
  return "Your message starts the AI edit. Nothing starts before Send.";
}

/**
 * The composer's place once no run goes: for a draft, or with a message from the navigation, an editable field
 * whose Send starts or continues the edit (a draft resumes, the message its first prompt), Discard draft beside it;
 * else the edit's state in words with its actions (Continue, AI edit), each starting with no message.
 */
export function EditEnded({
  project,
  edit,
  run,
  message,
  onStarted,
}: {
  project: string;
  edit: Edit;
  run: Run | undefined;
  message: string | undefined;
  onStarted: (key: string) => void;
}) {
  const start = useStartEdit(project);
  const [composing, setComposing] = useState(message ?? "");
  const draft = edit.state === "draft";
  const type = usePrepareOnType(project, { chat: "edit" }, setComposing);
  // a message continuing an open PR is its run's instructions, whose limit is lower; a draft's is its first prompt
  const continues = edit.state === "open_pr";
  const go = (text: string) => {
    // its page shows the new run at once, so this part is gone when the start answers: the promise still settles
    start.mutateAsync(text).then(
      (started) => {
        onStarted(started.key);
      },
      () => undefined,
    );
  };
  const error = start.error && (
    <Callout tone="error" role="alert">
      Could not start the session: {start.error.message}
    </Callout>
  );
  if (message !== undefined || draft) {
    return (
      <Composer
        guide={<Callout>{startWords(edit)}</Callout>}
        value={composing}
        max={continues ? LIMITS.RunStart.instructions : LIMITS.EditIn.message}
        onChange={type}
        onSend={go}
        canSend
        sending={start.isPending}
        sendPrimary
        placeholder={
          draft ? "Answer the agent…" : "What would you improve in this project's workflows?"
        }
        error={error}
        before={draft && <DiscardButton project={project} taskKey="" label="Discard draft" />}
      />
    );
  }
  return (
    <div className="flex flex-col gap-2 border-t pt-3">
      <Callout
        tone={edit.state === "open_pr" ? "success" : "neutral"}
        actions={
          <>
            <Button
              writes
              pending={start.isPending}
              onClick={() => {
                go("");
              }}
            >
              <Icon name="ai" />
              {edit.state === "open_pr" ? "Continue" : "AI edit"}
            </Button>
          </>
        }
      >
        {endedWords(edit, run)}
      </Callout>
      {error}
    </div>
  );
}
