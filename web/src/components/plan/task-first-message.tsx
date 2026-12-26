import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { usePlanTask } from "@/api/planning-queries";
import { usePrepareOnOpen } from "@/api/prepare-queries";
import { Icon } from "@/components/icons";
import { TaskCrumbs } from "@/components/plan/plan-header";
import type { PlanTab } from "@/components/plan/plan-panel";
import { Plan } from "@/components/plan/planning-panel";
import { CommitButton } from "@/components/plan/session-actions";
import { FirstMessage } from "@/components/plan/session-view";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";
import { notComplete } from "@/lib/commit-why";
import { taskStatus } from "@/lib/task-status";

// A task's chat before its first message (docs/spec/ui-chats.md, A chat on a task or a gate): Plan or Chat opened it,
// starting nothing. The session is prepared as the page opens, and Send starts the task's planning run with the message
// as its first turn's prompt (`POST .../tasks/{key}/plan`); the page then shows that session. On an idea or a planned
// task, where the person may have nothing to add, **Plan this task** sends that message in one click.

type Task = Schemas["TaskDetail"];

/** The one-click first message of an idea or a planned task. */
export const PLAN_THIS_TASK = "Plan this task";

const TO_PLAN = new Set(["idea", "planned"]);

export function TaskFirstMessage({ project, task }: { project: string; task: Task }) {
  const plan = usePlanTask(project);
  const navigate = useNavigate();
  const [composing, setComposing] = useState("");
  const [tab, setTab] = useState<PlanTab>("tasks");
  const choices = useQuery(newChatChoicesQuery(project));
  const [picked, setPicked] = useState<string>();
  const readOnly = useReadOnly();
  usePrepareOnOpen(project, { chat: "plan", taskKey: task.key }, !readOnly);
  const send = (text: string) => {
    setComposing(text);
    plan.mutate(
      { key: task.key, message: text, choice: picked },
      {
        onSuccess: (started) => {
          // a committed session task's Continue holds the new session under a new key
          if (started.key !== task.key) {
            void navigate({
              to: "/projects/$project/chats/$key",
              params: { project, key: started.key },
            });
          }
        },
      },
    );
  };
  const toPlan = TO_PLAN.has(taskStatus(task).state);
  const held = task.state === "needs_human"; // no panel or Commit plan before a plan or an answer
  return (
    <FirstMessage
      picker={{ choices: choices.data, picked, onPick: setPicked }}
      project={project}
      title={task.title}
      crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
      value={composing}
      max={LIMITS.PlanIn.message}
      onChange={setComposing}
      onSend={send}
      pending={plan.isPending}
      error={plan.error}
      empty={
        <div className="flex flex-col items-center gap-3">
          <Empty title="What would you like to know?" sketch="cups" size="section">
            Ask anything about this task.
          </Empty>
          {toPlan && (
            <Button
              writes
              variant="secondary"
              disabled={plan.isPending}
              onClick={() => {
                send(PLAN_THIS_TASK);
              }}
            >
              <Icon name="ai" />
              {PLAN_THIS_TASK}
            </Button>
          )}
        </div>
      }
      placeholder="Message the planner…"
      commit={
        held ? undefined : (
          <CommitButton why={notComplete("planner")} count={undefined} onCommit={() => undefined} />
        )
      }
      panel={
        held ? undefined : (
          <Plan
            project={project}
            runId=""
            sessionKey=""
            tab={tab}
            onTabChange={setTab}
            changes={[]}
            proposal={undefined}
            written={undefined}
            editable={false}
            live={undefined}
            onAsk={setComposing}
          />
        )
      }
      panelCount={0}
    />
  );
}
