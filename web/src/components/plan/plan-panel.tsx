import type { ReactNode } from "react";

import { Segmented } from "@/components/ui/segmented";
import { StatusDot } from "@/components/ui/status-dot";

// The session page's side panel (docs/spec/11-ui-and-notifications.md, Planning view; AI edit): what the session
// changes, under its head (planning's two tabs, Spec and Tasks, each with its count; AI edit's `.fact/` changes and
// their count), and whether it is changing now (the agent works: the dot pulses) or up to date. Its body scrolls on
// its own.

export type PlanTab = "spec" | "tasks";

/** Planning's head: its Spec and Tasks tabs. */
export function PlanTabs({
  tab,
  onTabChange,
  specCount,
  taskCount,
}: {
  tab: PlanTab;
  onTabChange: (tab: PlanTab) => void;
  specCount: number;
  taskCount: number;
}) {
  return (
    <Segmented
      label="Plan"
      segments={[
        { id: "spec", label: "Spec", count: specCount },
        { id: "tasks", label: "Tasks", count: taskCount },
      ]}
      value={tab}
      onChange={onTabChange}
    />
  );
}

export function PlanPanel({
  label,
  head,
  live,
  children,
}: {
  /** The panel's name: Plan, Changes. */
  label: string;
  head: ReactNode;
  /** Thinking: the panel changes live; false: up to date; undefined: the session ended, no indicator. */
  live: boolean | undefined;
  children: ReactNode;
}) {
  return (
    <section aria-label={label} className="flex min-h-0 flex-col gap-3">
      <div className="flex items-center gap-3">
        {head}
        {live !== undefined && (
          <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
            <StatusDot status={live ? "running" : "passed"} size={8} pulse={live} />
            {live ? "editing live" : "up to date"}
          </span>
        )}
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto pb-3">{children}</div>
    </section>
  );
}

/**
 * The session page's layout (DESIGN.md, Layout): the conversation column, its composer docked at the bottom, beside
 * the 400 px side panel, the two filling the viewport under the header so each scrolls on its own. Below `lg` they stack.
 */
export function PlanLayout({
  conversation,
  composer,
  panel,
}: {
  conversation: ReactNode;
  composer: ReactNode;
  panel: ReactNode;
}) {
  return (
    <div className="grid gap-6 lg:h-[calc(100vh-250px)] lg:min-h-[560px] lg:grid-cols-[minmax(0,1fr)_400px]">
      <div className="flex min-h-0 flex-col">
        {conversation}
        {composer}
      </div>
      {panel}
    </div>
  );
}
