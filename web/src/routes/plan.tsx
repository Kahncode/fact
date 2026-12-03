import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { conversationQuery, sessionQuery, useSendMessage } from "@/api/planning-queries";
import { runQuery } from "@/api/run-queries";
import { useTask } from "@/api/task-queries";
import { Conversation } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { SpecCommits } from "@/components/plan/spec-commits";
import { ErrorState, Loading } from "@/components/states";
import { Segmented } from "@/components/ui/segmented";
import { PAGE_CLASSES } from "@/lib/page";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// `/projects/<project>/tasks/<key>/plan` (docs/spec/11-ui-and-notifications.md, Planning view; a session task's page opens on
// it): the task's planning run, its conversation on the left and the plan on the right in two tabs, Tasks (the
// proposal, its cards and Apply) and Spec (what the session pushed). The run is the task's latest planning run; once it
// ended, the header offers Continue.

type Task = Schemas["TaskDetail"];

const TABS = [
  { id: "tasks", label: "Tasks" },
  { id: "spec", label: "Spec" },
] as const;

/** The task's latest planning run (trigger `plan`). */
function planningRun(task: Task) {
  return task.runs
    .filter((run) => run.trigger === "plan")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

function Planning({ project, task }: { project: string; task: Task }) {
  const latest = planningRun(task);
  const runId = latest?.id ?? "";
  const run = useQuery({ ...runQuery(runId), enabled: latest !== undefined });
  const going = latest !== undefined && (run.data?.status ?? latest.status) !== "finished";
  const session = useQuery(sessionQuery(runId, going));
  const busy = session.data !== undefined && session.data.state !== "waiting";
  const conversation = useQuery({
    ...conversationQuery(runId, busy),
    enabled: latest !== undefined,
  });
  const send = useSendMessage(runId);
  const [tab, setTab] = useState<"tasks" | "spec">("tasks");
  const [composing, setComposing] = useState("");
  const composer = useRef<HTMLTextAreaElement>(null);
  const sessionData = going ? session.data : undefined;
  return (
    <>
      <PlanHeader
        project={project}
        task={task}
        run={run.data}
        session={sessionData}
        onStarted={() => void run.refetch()}
      />
      <div className="grid gap-6 border-t pt-4 lg:grid-cols-2">
        <Conversation
          project={project}
          run={run.data}
          session={sessionData}
          messages={conversation.data ?? []}
          opening={isSessionTaskKey(task.key) ? task.body : undefined}
          composing={composing}
          onComposingChange={setComposing}
          composerRef={composer}
          sending={send.isPending}
          sendError={send.error}
          onSend={(text) => {
            send.mutate(text, {
              onSuccess: () => {
                setComposing("");
              },
            });
          }}
        />
        <section aria-label="Plan" className="flex min-w-0 flex-col gap-3">
          <Segmented
            label="Plan"
            segments={TABS}
            value={tab}
            onChange={setTab}
            className="self-start"
          />
          {tab === "tasks" ? (
            <ProposalTasks
              project={project}
              runId={runId}
              // once the run ended, the last session read keeps its proposal and what it created in view
              session={session.data}
              finished={!going}
              result={run.data?.outputs?.find((output) => output.output_type === "tasks")?.data}
              onAsk={(about) => {
                setComposing(composing.trim() ? `${composing.trimEnd()}\n${about}` : about);
                composer.current?.focus();
              }}
            />
          ) : (
            <SpecCommits run={run.data} />
          )}
        </section>
      </div>
    </>
  );
}

export function PlanPage({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <main className={cn("flex flex-col gap-4 py-6 sm:py-8", PAGE_CLASSES.wide)}>
      {task.isPending && <Loading label="Loading the planning…" size="page" />}
      {task.isError && (
        <ErrorState message={`Could not load ${taskKey}.`} onRetry={() => void task.refetch()} />
      )}
      {task.data && <Planning project={project} task={task.data} />}
    </main>
  );
}
