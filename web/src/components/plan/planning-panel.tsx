import type { ReactNode } from "react";

import { PlanPanel, PlanTabs, type PlanTab } from "@/components/plan/plan-panel";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { SpecChanges } from "@/components/plan/spec-changes";
import { Section } from "@/components/ui/heading";
import { useNarrow } from "@/lib/narrow";
import type { FileChange } from "@/lib/plan-changes";
import type { asApplied, Proposal } from "@/lib/proposal";

// The planning chat's side panel (docs/spec/ui-chats.md, Planning view): the answer the planner proposes for the task,
// when there is one, above the plan in its Spec and Tasks tabs, shared by a session's page and a chat's before its first
// message. On a narrow window it has no tabs: the tasks, then the spec files, one under the other.

/** Planning's panel: the plan in its Spec and Tasks tabs. */
export function Plan({
  project,
  runId,
  sessionKey,
  tab,
  onTabChange,
  changes,
  proposal,
  written,
  editable,
  live,
  onAsk,
  answer,
}: {
  /** The answer for the task (`AnswerSection`), above the tabs. */
  answer?: ReactNode;
  project: string;
  runId: string;
  sessionKey: string;
  tab: PlanTab;
  onTabChange: (tab: PlanTab) => void;
  changes: FileChange[];
  proposal: Proposal | undefined;
  written: ReturnType<typeof asApplied>;
  editable: boolean;
  live: boolean | undefined;
  onAsk: (text: string) => void;
}) {
  const narrow = useNarrow();
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  const spec = <SpecChanges changes={changes} subject={proposal?.commit_title ?? undefined} />;
  const tasks = (
    <ProposalTasks
      project={project}
      runId={runId}
      sessionKey={sessionKey}
      proposal={proposal}
      written={written}
      editable={editable}
      onAsk={onAsk}
    />
  );
  if (narrow) {
    const hasSpec = changes.length > 0;
    const hasTasks = taskCount > 0 || written !== undefined;
    return (
      <PlanPanel label="Plan" live={live}>
        {answer}
        {hasTasks && (
          <Section id="plan-tasks" title="Tasks" count={taskCount || null}>
            {tasks}
          </Section>
        )}
        {hasSpec && (
          <Section id="plan-spec" title="Spec" count={changes.length}>
            {spec}
          </Section>
        )}
        {!answer && !hasTasks && !hasSpec && tasks}
      </PlanPanel>
    );
  }
  return (
    <PlanPanel
      label="Plan"
      head={
        <PlanTabs
          tab={tab}
          onTabChange={onTabChange}
          specCount={changes.length}
          taskCount={taskCount}
        />
      }
      live={live}
    >
      {answer}
      {tab === "spec" ? spec : tasks}
    </PlanPanel>
  );
}
