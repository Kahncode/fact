import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { runChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { usePlanTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { LIMITS } from "@/api/limits";
import { NewChatButton } from "@/components/chats/new-chat";
import { TaskLink } from "@/components/links";
import { Composer } from "@/components/plan/composer";
import { DiscardButton } from "@/components/plan/session-actions";
import { useAttachments } from "@/components/plan/use-attachments";
import { ActionError } from "@/components/ui/action-error";
import type { ChatQuestion, QuestionAnswer } from "@/lib/chat-questions";
import { holdsDraft, lastRun } from "@/lib/planning-draft";
import type { Applied, Proposal } from "@/lib/proposal";

// The planning variant of the session page (docs/spec/ui-chats.md, Planning view): the tasks Commit plan created, under
// its step, and, once the run ended, its composer: a draft's (Send resumes it, Discard draft beside it), a committed
// plan's (Send starts a new session from this one, New chat beside it), a discarded session task's (Send continues it).
// Nothing starts without a message.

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

/**
 * A message to the ended session: a draft's resumes it (Discard draft beside Send), a committed plan's starts a new
 * session from this one (New chat beside Send), which the page then opens.
 */
function EndedComposer({
  project,
  task,
  run,
  asked,
  reading,
  onStarted,
  answer,
}: {
  answer?: ReactNode;
  project: string;
  task: Task;
  run: Run;
  asked: readonly ChatQuestion[];
  reading: boolean;
  onStarted: (runId: string) => void;
}) {
  const last = lastRun(task.runs);
  // the run read by itself says it ended before the task's copy does: its questions are asked at once
  const draft = holdsDraft(last?.id === run.id ? run : last);
  const navigate = useNavigate();
  const attached = useAttachments(project);
  const [composing, setComposing] = useState("");
  const plan = usePlanTask(project, (started) => {
    setComposing("");
    if (started.key === task.key) {
      onStarted(started.run.run_id);
      return;
    }
    // after a commit, a new session task holds the new session
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: started.key },
    });
  });
  const choices = useQuery(runChoicesQuery(run.id)); // the session's pick: the next one starts on it
  const [picked, setPicked] = useState<string>();
  const committed = run.outcome === "succeeded";
  // a draft's message resumes it, so its session is prepared from the draft; a committed plan's starts a new chat
  const type = usePrepareOnType(
    project,
    { chat: "plan", taskKey: committed ? undefined : task.key },
    setComposing,
  );
  const send = (text: string, answers: QuestionAnswer[] = []) => {
    const files = attached.take();
    plan.mutate(
      { key: task.key, message: text, answers, choice: picked, files },
      {
        onError: () => {
          attached.putBack(files);
        },
      },
    );
  };
  return (
    <Composer
      project={project}
      value={composing}
      attached={attached}
      max={LIMITS.PlanIn.message}
      onChange={type}
      onSend={send}
      asking={
        draft
          ? {
              questions: asked,
              reading,
              sent: plan.isPending || plan.isSuccess,
              refused: plan.isError,
              onAnswer: (answers) => {
                send("", answers);
              },
            }
          : undefined
      }
      canSend
      sending={plan.isPending}
      sendPrimary={!(draft && answer)}
      after={draft ? answer : undefined}
      placeholder={committed ? "Ask for a follow-up…" : "Message the planner…"}
      error={<ActionError error={plan.error} what="start the session" />}
      discard={
        draft && <DiscardButton project={project} taskKey={task.key} label="Discard draft" />
      }
      model={{ choices: choices.data, picked, onPick: setPicked }}
      beside={committed && <NewChatButton project={project} size="default" variant="secondary" />}
    />
  );
}

/** The composer's place once the session ended: its composer, once its run is read (`EndedComposer`). */
export function PlanEnded({
  project,
  task,
  run,
  asked,
  reading,
  onStarted,
  answer,
}: {
  /** The button that sends the answer a draft proposes. */
  answer?: ReactNode;
  project: string;
  task: Task;
  run: Run | undefined;
  /** What a draft's agent asked and nobody answered. */
  asked: readonly ChatQuestion[];
  /** The conversation, which holds what was asked, is being read. */
  reading: boolean;
  /** A message resumed the session in this run, on the same task. */
  onStarted: (runId: string) => void;
}) {
  return run === undefined ? null : (
    <EndedComposer
      project={project}
      task={task}
      run={run}
      asked={asked}
      reading={reading}
      onStarted={onStarted}
      answer={answer}
    />
  );
}
