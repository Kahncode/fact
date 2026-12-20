import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { runChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { usePlanTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { LIMITS } from "@/api/limits";
import { TaskLink } from "@/components/links";
import { Icon } from "@/components/icons";
import { Composer } from "@/components/plan/composer";
import { ModelPicker } from "@/components/plan/model-picker";
import { DiscardButton } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { NEW_CHAT } from "@/lib/chats";
import { hasDraft, planLabel } from "@/lib/planning-draft";
import type { Applied, Proposal } from "@/lib/proposal";

// The planning variant of the session page (docs/spec/ui-chats.md, Planning view): the tasks Commit plan created, under
// its step, and, once the run ended, what takes the composer's place: a draft's composer (Send resumes it), a committed
// plan's (Send starts a new session from this one, New chat beside it), else Plan alone.

type Task = Schemas["TaskDetail"];
type Run = Schemas["RunDetail"];

/** The tasks the commit created, each linked with its title, under its step. */
export function CreatedTasks({
  project,
  proposal,
  written,
}: {
  project: string;
  proposal: Proposal | undefined;
  written: Applied | undefined;
}) {
  const created = (proposal?.create ?? []).flatMap((task) => {
    const key = written?.created[task.ref];
    return key ? [{ key, title: task.title }] : [];
  });
  if (created.length === 0) return null;
  return (
    <ul aria-label="Tasks created" className="flex flex-col gap-0.5">
      {created.map((task) => (
        <li key={task.key} className="flex items-baseline gap-2">
          <TaskLink project={project} taskKey={task.key} short />
          <span>{task.title}</span>
        </li>
      ))}
    </ul>
  );
}

function Refused({ error }: { error: Error | null }) {
  return (
    error && (
      <p role="alert" className="text-sm text-status-failed">
        Could not start the session: {error.message}
      </p>
    )
  );
}

/**
 * A message to the ended session: a draft's resumes it (Discard draft beside Send), a committed plan's starts a new
 * session from this one (New chat beside Send), which the page then opens.
 */
function EndedComposer({ project, task, run }: { project: string; task: Task; run: Run }) {
  const plan = usePlanTask(project);
  const navigate = useNavigate();
  const [composing, setComposing] = useState("");
  const choices = useQuery(runChoicesQuery(run.id)); // the session's pick: the next one starts on it
  const [picked, setPicked] = useState<string>();
  const committed = run.outcome === "succeeded";
  // a draft's message resumes it, so its session is prepared from the draft; a committed plan's starts a new chat
  const type = usePrepareOnType(
    project,
    { chat: "plan", taskKey: committed ? undefined : task.key },
    setComposing,
  );
  return (
    <Composer
      project={project}
      value={composing}
      max={LIMITS.PlanIn.message}
      onChange={type}
      onSend={(text) => {
        plan.mutate(
          { key: task.key, message: text, choice: picked },
          {
            onSuccess: (started) => {
              setComposing("");
              // after a commit, a new session task holds the new session
              if (started.key !== task.key) {
                void navigate({
                  to: "/projects/$project/chats/$key",
                  params: { project, key: started.key },
                });
              }
            },
          },
        );
      }}
      canSend
      sending={plan.isPending}
      sendPrimary
      placeholder={committed ? "Ask for a follow-up…" : "Message the planner…"}
      error={<Refused error={plan.error} />}
      before={
        <>
          {!committed && (
            <DiscardButton project={project} taskKey={task.key} label="Discard draft" />
          )}
          <ModelPicker choices={choices.data} picked={picked} onPick={setPicked} />
        </>
      }
      beside={
        committed && (
          <Button variant="secondary" asChild>
            <Link to="/projects/$project/chats/$key" params={{ project, key: NEW_CHAT }}>
              <Icon name="ai" />
              New chat
            </Link>
          </Button>
        )
      }
    />
  );
}

/**
 * The composer's place once the session ended (or before a task's first one): while the task holds a draft, or once
 * its plan is committed, the composer stays (`EndedComposer`); else Plan alone.
 */
export function PlanEnded({
  project,
  task,
  run,
}: {
  project: string;
  task: Task;
  run: Run | undefined;
}) {
  const plan = usePlanTask(project);
  if (run !== undefined && (run.outcome === "succeeded" || hasDraft(task))) {
    return <EndedComposer project={project} task={task} run={run} />;
  }
  return (
    <div className="flex flex-col items-end gap-2 border-t pt-3">
      <Button
        writes
        pending={plan.isPending}
        onClick={() => {
          plan.mutate({ key: task.key });
        }}
      >
        <Icon name="ai" />
        {planLabel(task)}
      </Button>
      <Refused error={plan.error} />
    </div>
  );
}
