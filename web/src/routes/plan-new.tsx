import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import { LIMITS } from "@/api/limits";
import { useNewTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { TaskCrumbs } from "@/components/plan/plan-header";
import type { PlanTab } from "@/components/plan/plan-panel";
import { Plan } from "@/components/plan/planning-panel";
import { CommitButton } from "@/components/plan/session-actions";
import { FirstMessage } from "@/components/plan/session-view";
import { Empty } from "@/components/states";
import { notComplete } from "@/lib/commit-why";
import { SessionVariantContext } from "@/lib/session-variant";

// `/projects/<project>/chats/new`, a new planning chat before its first message: nothing exists until Send creates the
// session task and opens its chat. It is about nothing yet, so it has no default message.

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. */
export function NewPlanningChat({ project }: { project: string }) {
  const navigate = useNavigate();
  const create = useNewTask(project, (started) => {
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: started.key },
    });
  });
  const [composing, setComposing] = useState("");
  const [tab, setTab] = useState<PlanTab>("tasks");
  const choices = useQuery(newChatChoicesQuery(project));
  const [picked, setPicked] = useState<string>(); // a new chat starts on the default, never the last pick
  const type = usePrepareOnType(project, { chat: "plan" }, setComposing);
  return (
    <SessionVariantContext value="planning">
      <FirstMessage
        picker={{ choices: choices.data, picked, onPick: setPicked }}
        project={project}
        title="New chat"
        crumbs={<TaskCrumbs project={project} taskKey={undefined} />}
        value={composing}
        max={LIMITS.SessionIn.message}
        onChange={type}
        onSend={(text) => {
          create.mutate({ message: text, choice: picked });
        }}
        pending={create.isPending}
        error={create.error}
        empty={
          <Empty title={`What should ${project} do?`} sketch="cups" size="section">
            Tell me what&apos;s on your mind.
          </Empty>
        }
        placeholder="Message the planner…"
        commit={
          <CommitButton why={notComplete("planner")} count={undefined} onCommit={() => undefined} />
        }
        panel={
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
        }
        panelCount={0}
      />
    </SessionVariantContext>
  );
}
