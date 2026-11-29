import type { ReactNode } from "react";

import { PullRequestLinks, TaskLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import type { Notification, RunDetail } from "@/components/inbox/model";
import { StatusBadge } from "@/components/runs/run-bits";
import { OUTCOME_LABELS } from "@/lib/run-status";

// The facts of an opened inbox item's task and run, beside its text when the pane has room (under it otherwise).

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

export function TaskFacts({
  item,
  run,
  project,
}: {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
}) {
  const taskKey = run?.task_key ?? item.task_key;
  return (
    <dl
      aria-label="About the task"
      className="flex flex-col gap-3 border-t pt-3 2xl:border-t-0 2xl:border-l 2xl:pt-0 2xl:pl-4"
    >
      {taskKey && (
        <Fact term="Task">
          <TaskLink project={project} taskKey={taskKey} url={run?.task_url} />
          {run?.task_title && <p className="text-muted-foreground">{run.task_title}</p>}
        </Fact>
      )}
      {project && <Fact term="Project">{project}</Fact>}
      {run && (
        <Fact term="Run">
          <span className="inline-flex flex-wrap items-center gap-2">
            <StatusBadge run={run} />
            {run.outcome && <span>{OUTCOME_LABELS[run.outcome] ?? run.outcome}</span>}
          </span>
        </Fact>
      )}
      {run && (run.prs ?? []).length > 0 && (
        <Fact term="Pull requests">
          <PullRequestLinks prs={run.prs} />
        </Fact>
      )}
      <Fact term="Sent">
        <RelativeTime value={item.created_at} />
      </Fact>
    </dl>
  );
}
