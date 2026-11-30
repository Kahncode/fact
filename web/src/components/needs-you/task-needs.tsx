import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { NeedsYouCard } from "@/components/needs-you/card";
import { HeldCard } from "@/components/needs-you/held";
import { Button } from "@/components/ui/button";
import { heldReason, taskHold } from "@/lib/holds";

type Detail = Schemas["TaskDetail"];

// The task page's Needs you card: what the task needs from a person (`TaskDetail.needs`, the newest open inbox item
// of it or its runs asking for one, else its hold), with the inbox's actions; a gate is answered in the inbox.

function RunButton({
  project,
  runId,
  primary,
}: {
  project: string;
  runId: string;
  primary?: boolean;
}) {
  return (
    <Button size="sm" variant={primary ? "default" : "outline"} asChild>
      <Link to="/$project/runs/$runId" params={{ project, runId }}>
        Open the run
      </Link>
    </Button>
  );
}

export function TaskNeedsYou({ project, task }: { project: string; task: Detail }) {
  const { needs } = task;
  if (needs?.kind === "gate_waiting") {
    return (
      <NeedsYouCard reason="its run asks you a question.">
        <Button size="sm" asChild>
          <Link to="/$project/inbox" params={{ project }} search={{ item: needs.notification_id }}>
            Answer in the inbox
          </Link>
        </Button>
        {needs.run_id && <RunButton project={project} runId={needs.run_id} />}
      </NeedsYouCard>
    );
  }
  if (needs?.kind === "run_failed" && needs.run_id) {
    return (
      <NeedsYouCard reason="its run failed.">
        <RunButton project={project} runId={needs.run_id} primary />
      </NeedsYouCard>
    );
  }
  const held = task.state === "needs_human" || taskHold(task) === "needs_human";
  if (!held) return null;
  return (
    <HeldCard
      project={project}
      taskKey={task.key}
      runId={needs?.run_id}
      reason={needs ? heldReason(needs.title) : undefined}
    />
  );
}
