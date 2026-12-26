import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useCommitPlan } from "@/api/planning-queries";
import { gateButtons } from "@/components/gate-chat/gate-send";
import { GateEnded } from "@/components/gate-chat/gate-chat-start";
import { AnswerText } from "@/components/plan/answer-text";
import type { PlanTab } from "@/components/plan/plan-panel";
import { Plan } from "@/components/plan/planning-panel";
import { CreatedTasks } from "@/components/plan/planning-parts";
import { CommitButton } from "@/components/plan/session-actions";
import { SessionView } from "@/components/plan/session-view";
import { AnswerSection } from "@/components/plan/task-answer";
import { useAnswer } from "@/components/plan/use-answer";
import type { SessionModel } from "@/components/plan/use-session";
import type { StoredAnswer } from "@/components/plan/use-stored-answer";
import { Heading } from "@/components/ui/heading";
import { commitWhy } from "@/lib/commit-why";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX } from "@/lib/gate-note";
import { latestChanges } from "@/lib/plan-changes";
import { asApplied, type Proposal } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";

// A gate's chat that ends in a plan (docs/spec/planning-sessions.md, A plan): planning's panel, Spec and Tasks, about
// the gated run's task, and Commit plan. When the task goes on, the gate's answer is above the tabs and the commit
// gives it; when it waits for the new tasks, its next run's instructions are. An edit of either is stored in the
// proposal, as one of a task is.

/** The gate's answer that goes with the plan, which the person may change until they commit. */
function GateAnswerSection({
  chat,
  decision,
  stored,
  editable,
}: {
  chat: Schemas["GateChat"];
  decision: GateAnswer["decision"];
  stored: StoredAnswer;
  editable: boolean;
}) {
  const main = gateButtons(chat.human_need, chat, decision).at(-1);
  return (
    <section aria-label="Answer" className="flex flex-col gap-3">
      <Heading level="section">Your answer</Heading>
      <AnswerText
        stored={stored}
        max={GATE_NOTE_MAX}
        editable={editable}
        label="Your answer"
        hideLabel
        rows={4}
      />
      <p className="text-xs text-muted-foreground">
        Commit plan also sends your answer, as {main?.label}.
      </p>
    </section>
  );
}

export function Planned({
  page,
  chat,
  proposal,
  stored: toGate,
}: {
  /** The gate's answer that goes with the plan, as the person edits it. */
  stored: StoredAnswer;
  /** What the page shows with or without a plan. */
  page: {
    project: string;
    title: string;
    crumbs: ReactNode;
    model: SessionModel;
    placeholder: string;
    lead: ReactNode;
  };
  chat: Schemas["GateChat"];
  proposal: Proposal | undefined;
}) {
  const { project, model } = page;
  const { run, live, waiting, stale } = model;
  const commit = useCommitPlan(model.runId);
  const [tab, setTab] = useState<PlanTab>("tasks");
  const changes = latestChanges(run);
  const gateAnswer = proposal?.gate_answer ?? undefined;
  const editable = waiting && !stale;
  const toTask = useAnswer(project, chat.task_key, model.runId, proposal, changes.length, editable);
  const unstored = toGate.commitWhy ?? toTask.commitWhy;
  const failed = live?.commit_error != null; // Try again commits the same plan; Commit plan waits for a new one
  const ready = waiting && live?.can_commit === true && !stale && !failed;
  const written = asApplied(live?.applied) ?? asApplied(outputData(run, "tasks"));
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  return (
    <SessionView
      {...page}
      sendPrimary={!ready || unstored !== undefined}
      discardKey={chat.key}
      actions={{
        onRetry: () => {
          if (unstored === undefined) commit.mutate();
        },
        retrying: commit.isPending || toGate.storing || toTask.storing,
        refused: commit.error?.message,
        detail: {
          tasks: <CreatedTasks project={project} proposal={proposal} written={written} />,
        },
      }}
      commit={
        <CommitButton
          why={commitWhy(live, { ready, agent: "agent" }) ?? unstored}
          count={`${String(changes.length)} + ${String(taskCount)}`}
          pending={commit.isPending}
          onCommit={() => {
            commit.mutate();
          }}
        />
      }
      ended={
        <GateEnded discarded={false} chat={chat} asked={model.asked} reading={model.reading} />
      }
      panelCount={changes.length + taskCount}
      panel={
        <Plan
          project={project}
          runId={model.runId}
          sessionKey={chat.task_key}
          tab={tab}
          onTabChange={setTab}
          changes={changes}
          proposal={proposal}
          written={written}
          editable={editable}
          live={model.going ? live?.state === "thinking" : undefined}
          onAsk={model.append}
          answer={
            <>
              {gateAnswer && (
                <GateAnswerSection
                  chat={chat}
                  decision={gateAnswer.decision}
                  stored={toGate}
                  editable={editable}
                />
              )}
              {proposal?.answer && (
                <AnswerSection answer={proposal.answer} stored={toTask} editable={editable} />
              )}
            </>
          }
        />
      }
    />
  );
}
