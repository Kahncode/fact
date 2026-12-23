import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useStartEdit } from "@/api/edit-queries";
import { LIMITS } from "@/api/limits";
import { useCommitPlan } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { CommitButton } from "@/components/plan/session-actions";
import { SpecChanges } from "@/components/plan/spec-changes";
import { EditPrCard } from "@/components/plan/edit-parts";
import { useActionRows } from "@/components/plan/use-action-rows";
import { useSession, type SessionModel } from "@/components/plan/use-session";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { StatusDot } from "@/components/ui/status-dot";
import { latestChanges } from "@/lib/plan-changes";
import { openPrWhy } from "@/lib/session-outputs";

// A new project's setup as a chat (docs/spec/onboarding.md, The page): AI edit's session and its parts, with nothing a
// newcomer does not need. The agent speaks first and shows the config it found; the person answers, then opens the PR
// and merges it on GitHub. A message after that continues on the same PR. No stage, log, cost or run is shown.

type Edit = Schemas["CurrentEdit"];
type Run = Schemas["RunDetail"];

/** How often the going session is read again: its run is the factory's, whose hints may not reach this page. */
const POLL_MS = 3_000;

function ErrorLine({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="text-sm text-status-failed">
      {children}
    </p>
  );
}

/** The session going: the person answers, asks for changes, and opens the PR. */
function Talking({
  model,
  commit,
  abandon,
}: {
  model: SessionModel;
  commit: ReturnType<typeof useCommitPlan>;
  abandon: ReactNode;
}) {
  const why = openPrWhy(model.live, model.stale);
  return (
    <Composer
      value={model.composing}
      max={LIMITS.MessageIn.text}
      onChange={model.setComposing}
      onSend={model.onSend}
      canSend={model.canSend}
      disabled={model.live?.state === "committing"}
      sending={model.send.isPending}
      sendPrimary={why !== undefined}
      placeholder={why ? "Say how you build and test, or ask a question…" : "Ask for a change…"}
      fieldRef={model.field}
      error={model.actionError && <ErrorLine>{model.actionError.message}</ErrorLine>}
      before={abandon}
      after={
        <CommitButton
          why={why}
          count={undefined}
          pending={commit.isPending}
          onCommit={() => {
            commit.mutate();
          }}
        />
      }
    />
  );
}

/** The PR to merge on GitHub, ending the conversation, and the wait for it. */
function Merge({ edit, run }: { edit: Edit; run: Run | undefined }) {
  return (
    <>
      <EditPrCard edit={edit} run={run} />
      {edit.pr?.state === "open" && (
        <li role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
          <StatusDot status="running" size={8} pulse />
          Waiting for the PR to be merged
        </li>
      )}
    </>
  );
}

/** No session goes: a message resumes the draft, or changes the open PR. */
function Continue({ project, edit, abandon }: { project: string; edit: Edit; abandon: ReactNode }) {
  const start = useStartEdit(project);
  const [composing, setComposing] = useState("");
  const onPr = edit.state === "open_pr" && edit.pr;
  return (
    <Composer
      value={composing}
      max={onPr ? LIMITS.RunStart.instructions : LIMITS.EditIn.message}
      onChange={setComposing}
      onSend={(text) => {
        start.mutate(text);
      }}
      before={abandon}
      canSend
      sending={start.isPending}
      sendPrimary={!onPr}
      placeholder={onPr ? "Ask for a change to this PR…" : "Message the agent…"}
      error={start.error && <ErrorLine>Could not send it: {start.error.message}</ErrorLine>}
    />
  );
}

/** Nothing open: the setup never started, or its PR was closed without merging. */
function StartAgain({
  project,
  problem,
  abandon,
}: {
  project: string;
  problem: string | null | undefined;
  abandon: ReactNode;
}) {
  const start = useStartEdit(project);
  return (
    <div className="flex flex-col gap-2">
      <Callout
        tone="attention"
        actions={
          <Button
            writes
            pending={start.isPending}
            onClick={() => {
              start.mutate("");
            }}
          >
            <Icon name="ai" />
            Set it up
          </Button>
        }
      >
        {problem ? (
          <>
            <b>The config on the default branch does not work yet.</b> {problem} fact can fix it in
            a new PR.
          </>
        ) : (
          <>
            <b>{project} is not set up.</b> No setup is open: it did not start, or the setup PR was
            closed without merging.
          </>
        )}
      </Callout>
      {start.error && <ErrorLine>Could not start: {start.error.message}</ErrorLine>}
      <div>{abandon}</div>
    </div>
  );
}

export function SetupChat({
  project,
  edit,
  problem,
  abandon,
}: {
  project: string;
  edit: Edit;
  /** Why the `.fact/` already on the default branch does not make the project live, if it has one. */
  problem: string | null | undefined;
  /** Abandon, at the bottom left; none for a person who may not. */
  abandon: ReactNode;
}) {
  const running = edit.state === "running";
  const model = useSession(edit.run_id ?? undefined, running ? "running" : "finished", POLL_MS);
  const changes = latestChanges(model.run);
  const commit = useCommitPlan(model.runId);
  const { rows, refused } = useActionRows(model, {
    onRetry: () => {
      commit.mutate();
    },
    retrying: commit.isPending,
    refused: commit.error?.message,
    keepDone: false,
  });
  if (edit.state === "none")
    return <StartAgain project={project} problem={problem} abandon={abandon} />;
  return (
    <>
      <Conversation
        project={project}
        run={model.run}
        session={model.live}
        messages={model.messages}
        sending={model.send.isPending}
        onPick={model.append}
        onSend={model.onSend}
        pending={model.pending}
        cancelling={model.cancel.isPending}
        onCancel={model.onCancel}
        rows={rows}
        tail={
          <>
            {refused}
            {!model.going && edit.pr && <Merge edit={edit} run={model.run} />}
          </>
        }
      />
      {changes.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-sage-ink">Show the files fact writes</summary>
          <div className="mt-2 flex max-h-[40vh] flex-col gap-3 overflow-auto">
            <SpecChanges changes={changes} />
          </div>
        </details>
      )}
      {model.going ? (
        <Talking model={model} commit={commit} abandon={abandon} />
      ) : (
        <Continue project={project} edit={edit} abandon={abandon} />
      )}
    </>
  );
}
