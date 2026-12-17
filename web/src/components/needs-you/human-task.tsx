import { useState, type ReactNode } from "react";

import { useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DropButton, DropForm } from "@/components/tasks/drop-task";
import { Button } from "@/components/ui/button";

// A human task's card (docs/spec/ui-inbox.md, A human task): Needs human action, with what its notification says
// (to do what the task says, or that a task it waited on closed without being done); the task's text is shown with it,
// under the card in the inbox and on the task's page. Done closes the task as completed and takes no instructions,
// since no run follows; Drop closes it as not planned (its form opens under the card); Chat discusses it. No
// Reschedule: fact never runs it.

export function HumanTaskCard({
  project,
  taskKey,
  reason,
  chatButton,
  error,
}: {
  project: string;
  taskKey: string;
  reason: string;
  /** The held card's Chat button. */
  chatButton: ReactNode;
  error: string | undefined;
}) {
  const release = useReleaseTask(project);
  const [dropping, setDropping] = useState(false);
  return (
    <NeedsYouCard
      reason={reason}
      body={
        dropping && (
          <DropForm
            project={project}
            taskKey={taskKey}
            onDone={() => {
              setDropping(false);
            }}
            onCancel={() => {
              setDropping(false);
            }}
          />
        )
      }
      error={release.error?.message ?? error}
    >
      <Button
        writes
        size="sm"
        pending={release.isPending}
        onClick={() => {
          release.mutate({ key: taskKey, instructions: "" });
        }}
      >
        <Icon name="done" />
        Done
      </Button>
      {!dropping && (
        <DropButton
          size="sm"
          onClick={() => {
            setDropping(true);
          }}
        />
      )}
      {chatButton}
    </NeedsYouCard>
  );
}
