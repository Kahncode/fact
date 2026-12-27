import { TASK_WORDS } from "@/lib/answer-words";
import { useState, type ReactNode } from "react";

import { useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DiscardPlan } from "@/components/needs-you/discard-plan";
import { DropButton, DropForm } from "@/components/tasks/drop-task";
import { Button } from "@/components/ui/button";

// A human task's card (docs/spec/ui-inbox.md, A human task): Needs human action, with what its notification says
// (to do what the task says, or that a task it waited on closed without being done); the task's text is shown with it,
// under the card in the inbox and on the task's page. Done closes the task as completed and takes no instructions,
// since no run follows; Drop closes it as not planned (its form opens under the card); Chat discusses it. No
// Reschedule: fact never runs it. While the task's chat holds a plan, which either answer discards, both ask to
// confirm first.

export function HumanTaskCard({
  project,
  taskKey,
  reason,
  holdsPlan,
  chatButton,
}: {
  project: string;
  taskKey: string;
  reason: string;
  /** Whether the task's chat holds a plan not committed (`chatHoldsPlan`). */
  holdsPlan: boolean;
  /** The held card's Chat button. */
  chatButton: ReactNode;
}) {
  const release = useReleaseTask(project);
  const [dropping, setDropping] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const done = () => {
    release.mutate(
      { key: taskKey, instructions: "" },
      {
        onSettled: () => {
          setConfirming(false);
        },
      },
    );
  };
  return (
    <NeedsYouCard
      reason={reason}
      body={
        dropping && (
          <DropForm
            project={project}
            taskKey={taskKey}
            discardsPlan={holdsPlan}
            onDone={() => {
              setDropping(false);
            }}
            onCancel={() => {
              setDropping(false);
            }}
          />
        )
      }
      error={release.error}
      more={
        !dropping && (
          <DropButton
            size="sm"
            onClick={() => {
              setDropping(true);
            }}
          />
        )
      }
      chat={chatButton}
    >
      <Button
        writes
        size="sm"
        pending={release.isPending}
        onClick={() => {
          if (holdsPlan) setConfirming(true);
          else done();
        }}
      >
        <Icon name={TASK_WORDS.done.icon} />
        {TASK_WORDS.done.label}
      </Button>
      {confirming && (
        <DiscardPlan
          action={TASK_WORDS.done.label}
          runFollows={false}
          pending={release.isPending}
          onConfirm={done}
          onCancel={() => {
            setConfirming(false);
          }}
        />
      )}
    </NeedsYouCard>
  );
}
