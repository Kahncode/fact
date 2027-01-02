import { useState } from "react";
import { flushSync } from "react-dom";

import type { Schemas } from "@/api/client";
import { isSaid, useStartedChat, type StartedChat } from "@/api/started-chats";
import { useTask } from "@/api/task-queries";
import { taskMessage } from "@/components/agent-prompt/default-messages";
import { AboutRow } from "@/components/chats/about-row";
import { ChatPage } from "@/components/plan/chat-page";
import type { Rest } from "@/components/plan/chat-source";
import { HeldRow } from "@/components/plan/held-row";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { restOfRun, useTaskChat } from "@/components/plan/use-task-chat";
import { Empty, ErrorState, Loading } from "@/components/states";
import { PAGE_CLASSES } from "@/lib/page";
import { holdsDraft, isDiscarded, isEnded, lastSession } from "@/lib/planning-draft";
import { startedTask } from "@/lib/started-task";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// A task's chat, or a session task's (docs/spec/ui-chats.md, Chats), opened beside the Chats list:
// `/projects/<project>/chats/<key>` is the task's latest planning run, on the page of every chat (`ChatPage`). A task
// with no planning run, or a tracker task whose draft was discarded, opens its chat not started: the default message
// Plan and Chat send is in the field, and Send starts its run. One just started shows its run and message at once
// (`useStartedChat`), before the task, which names its runs, is read.

type Task = Schemas["TaskDetail"];

/** The task's latest planning run (trigger `plan`). */
function planningRun(task: Task) {
  return task.runs
    .filter((run) => run.trigger === "plan")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

/** Where the task's chat stands once `run` ended. */
function restOf(task: Task, run: Schemas["RunDetail"]): Rest {
  if (run.outcome === "succeeded" || isEnded(run)) return restOfRun(run);
  const last = lastSession(task.runs);
  // the run read by itself says it ended before the task's copy does: its questions are asked at once
  return holdsDraft(last?.id === run.id ? run : last) ? "draft" : "afresh";
}

function TaskChat({
  project,
  task,
  first,
}: {
  project: string;
  task: Task;
  /** The first message that just started its run. */
  first: StartedChat | undefined;
}) {
  // shown at once: the task, which names its runs, is slower to read again
  const [startedId, setStartedId] = useState<string>();
  const { restart, discard, end } = useTaskChat(project, task.key, (runId) => {
    // rendered before the start's refetch: the run's reads go first, and the ended run's are not made again
    flushSync(() => {
      setStartedId(runId);
    });
  });
  const latest = planningRun(task);
  // the run a message just started, until the task names it
  const ahead = [startedId, first?.runId].find(
    (id) => id !== undefined && !task.runs.some((run) => run.id === id),
  );
  const own = isSessionTaskKey(task.key);
  // a tracker task's discarded chat is one not started
  const over = !own && latest?.status === "finished" && isDiscarded(latest);
  return (
    <ChatPage
      source={{
        project,
        about: own ? { subject: "nothing" } : { subject: "task", taskKey: task.key },
        taskKey: task.key,
        title: task.title,
        crumbs: <TaskCrumbs project={project} taskKey={task.key} />,
        aboutRow: task.chat_about && <AboutRow project={project} about={task.chat_about} />,
        lead: <HeldRow task={task} />,
        opening:
          own && task.body
            ? {
                body: task.body,
                author: task.body_author ?? undefined,
                recorded: task.chat_about != null,
              }
            : undefined,
        empty: (
          <Empty title="What would you like to know?" sketch="cups" size="section">
            Ask anything about this task.
          </Empty>
        ),
        runId: ahead ?? (over ? undefined : latest?.id),
        runStatus: ahead ? "queued" : latest?.status,
        started: first,
        offers: true,
        // a held task's chat may end in its answer alone
        ends: task.state === "needs_human" ? "answer" : "plan",
        discard,
        end,
        rest: (run) => restOf(task, run),
        restart: {
          ...restart,
          // a committed session task's message starts a new chat; a tracker task's goes on with it, on the task
          prepares: (rest) => (own && rest === "committed" ? {} : restart.prepares(rest)),
          first: own ? "" : (taskMessage(task) ?? ""),
        },
      }}
    />
  );
}

/** A task's chat (`/projects/<project>/chats/<key>`): its latest planning session, or its empty chat. */
export function PlanningChat({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  const first = useStartedChat(taskKey);
  // one just started here shows at once, the same page taking the task once read
  const shown = task.data ?? (isSaid(first) ? startedTask(taskKey, first) : undefined);
  return (
    <>
      {!shown && task.isPending && <Loading label="Loading the chat…" size="page" />}
      {task.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message={`Could not load ${taskKey}`}
            error={task.error}
            onRetry={() => void task.refetch()}
          />
        </div>
      )}
      {shown && <TaskChat project={project} task={shown} first={first} />}
    </>
  );
}
