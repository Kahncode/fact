import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { usePlanTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { taskMessage } from "@/components/agent-prompt/default-messages";
import { TaskCrumbs } from "@/components/plan/plan-header";
import type { PlanTab } from "@/components/plan/plan-panel";
import { Plan } from "@/components/plan/planning-panel";
import { CommitButton } from "@/components/plan/session-actions";
import { FirstMessage } from "@/components/plan/first-message";
import { useAttachments } from "@/components/plan/use-attachments";
import { HeldRow } from "@/components/plan/held-row";
import { Empty } from "@/components/states";
import { notComplete } from "@/lib/commit-why";

// A task's chat not started (docs/spec/ui-chats.md, A chat on a task or a gate): opened by its link, or after a discard,
// as Plan and Chat start it with the click. It starts nothing: the default message those buttons send is in the field,
// editable, and Send starts the task's planning run with it as its first turn's prompt (`POST .../tasks/{key}/plan`); the
// page then shows that session. A task neither held nor to plan has no default.

type Task = Schemas["TaskDetail"];

export function TaskFirstMessage({ project, task }: { project: string; task: Task }) {
  const plan = usePlanTask(project);
  const navigate = useNavigate();
  const [composing, setComposing] = useState(() => taskMessage(task) ?? "");
  const attached = useAttachments(project);
  const [tab, setTab] = useState<PlanTab>("tasks");
  const choices = useQuery(newChatChoicesQuery(project));
  const [picked, setPicked] = useState<string>();
  const type = usePrepareOnType(project, { chat: "plan", taskKey: task.key }, setComposing);
  const send = (text: string) => {
    setComposing(text);
    const files = attached.take();
    plan.mutate(
      { key: task.key, message: text, choice: picked, files },
      {
        onError: () => {
          attached.putBack(files);
        },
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
  const held = task.state === "needs_human"; // no panel or Commit plan before a plan or an answer
  return (
    <FirstMessage
      picker={{ choices: choices.data, picked, onPick: setPicked }}
      project={project}
      title={task.title}
      crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
      value={composing}
      attached={attached}
      max={LIMITS.PlanIn.message}
      onChange={type}
      onSend={send}
      pending={plan.isPending}
      error={plan.error}
      lead={<HeldRow task={task} />}
      empty={
        <Empty title="What would you like to know?" sketch="cups" size="section">
          Ask anything about this task.
        </Empty>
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
