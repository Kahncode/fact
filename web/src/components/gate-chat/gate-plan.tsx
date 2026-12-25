import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useCommitPlan } from "@/api/planning-queries";
import { AnswerFields } from "@/components/gate-chat/answer-panel";
import { GateEnded } from "@/components/gate-chat/gate-chat-start";
import type { PlanTab } from "@/components/plan/plan-panel";
import { Plan } from "@/components/plan/planning-panel";
import { CreatedTasks } from "@/components/plan/planning-parts";
import { CommitButton } from "@/components/plan/session-actions";
import { SessionView } from "@/components/plan/session-view";
import { AnswerSection } from "@/components/plan/task-answer";
import { useAnswer } from "@/components/plan/use-answer";
import type { SessionModel } from "@/components/plan/use-session";
import { useStoredAnswer } from "@/components/plan/use-stored-answer";
import { Callout } from "@/components/ui/callout";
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
  answer,
  stored,
  editable,
}: {
  answer: GateAnswer;
  stored: ReturnType<typeof useStoredAnswer<GateAnswer>>;
  editable: boolean;
}) {
  return (
    <section aria-label="Answer" className="flex flex-col gap-3" onBlur={stored.store}>
      <Heading level="section">The gate&apos;s answer</Heading>
      <AnswerFields
        answer={{ ...answer, instructions: stored.instructions }}
        rows={4}
        disabled={!editable}
        onDecision={(decision) => {
          stored.change({ decision });
        }}
        onInstructions={stored.setInstructions}
      />
      {stored.storeError && (
        <Callout tone="error" role="alert">
          Could not store the edit: {stored.storeError.message}
        </Callout>
      )}
    </section>
  );
}

export function Planned({
  page,
  chat,
  proposal,
}: {
  /** What the page shows with or without a plan. */
  page: {
    project: string;
    title: string;
    crumbs: ReactNode;
    model: SessionModel;
    placeholder: string;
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
  const toGate = useStoredAnswer<GateAnswer>({
    runId: model.runId,
    proposal,
    answer: gateAnswer,
    alone: false,
    max: GATE_NOTE_MAX,
    withAnswer: (whole, answer) => ({ ...whole, gate_answer: answer }),
  });
  const toTask = useAnswer(project, chat.task_key, model.runId, proposal, changes.length);
  const unstored = toGate.commitWhy ?? toTask.commitWhy;
  const failed = live?.commit_error != null; // Try again commits the same plan; Commit plan waits for a new one
  const ready = waiting && live?.can_commit === true && !stale && !failed;
  const written = asApplied(live?.applied) ?? asApplied(outputData(run, "tasks"));
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  const editable = waiting && !stale;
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
      ended={<GateEnded chat={chat} asked={model.asked} reading={model.reading} />}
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
                <GateAnswerSection answer={gateAnswer} stored={toGate} editable={editable} />
              )}
              {proposal?.answer && (
                <AnswerSection
                  answer={proposal.answer}
                  instructions={toTask.instructions}
                  editable={editable}
                  error={toTask.storeError}
                  onChange={toTask.setInstructions}
                  onDone={toTask.store}
                />
              )}
            </>
          }
        />
      }
    />
  );
}
