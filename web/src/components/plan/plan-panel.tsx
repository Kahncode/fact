import type { ReactNode } from "react";

import { NarrowSession, type PanelTab } from "@/components/plan/narrow-session";
import { PanelHandle } from "@/components/ui/panel-handle";
import { Segmented } from "@/components/ui/segmented";
import { StatusDot } from "@/components/ui/status-dot";
import { ToEndContext, useFollowEnd } from "@/lib/follow-end";
import { useNarrow } from "@/lib/narrow";
import { PAGE_CLASSES } from "@/lib/page";
import { SPLIT_PX, usePanelWidth, type PanelType } from "@/lib/use-panel-width";
import { cn } from "@/lib/utils";

// The session page's side panel (docs/spec/ui-chats.md, Planning view; AI edit): what the session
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
  foot,
  children,
}: {
  /** What stays at the narrow layout's bottom edge: an answer's buttons. */
  foot?: ReactNode;
  /** The panel's name: Plan, Changes. */
  label: string;
  head?: ReactNode;
  /** Thinking: the panel changes live; false: up to date; undefined: the session ended, no indicator. */
  live: boolean | undefined;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={label}
      className="flex min-h-0 flex-1 flex-col gap-3 px-4 pt-6 max-lg:pt-4"
    >
      {(head !== undefined || live !== undefined) && (
        <div className="flex items-center gap-3">
          {head}
          {live !== undefined && (
            <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
              <StatusDot status={live ? "running" : "passed"} size={8} pulse={live} />
              {live ? "editing live" : "up to date"}
            </span>
          )}
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto pb-10">{children}</div>
      {foot && (
        <div className="-mx-4 flex shrink-0 flex-wrap justify-end gap-2 border-t bg-paper-raised px-3 pt-2.5 pb-[calc(0.625rem+env(safe-area-inset-bottom))] [&_button]:h-11">
          {foot}
        </div>
      )}
    </section>
  );
}

const PLAN_PANEL: PanelType = {
  name: "side panel",
  storageKey: "fact:plan-panel-width",
  minPx: 320,
  maxShare: 0.45,
  defaultShare: 0.28,
};

/**
 * The session page's layout (DESIGN.md, Layout): the header, the conversation and its docked composer centered in their
 * room, as wide as a page at most, and from 1280 px the side panel at the window's right edge, resizable with its drag
 * handle, each as tall as the page (`FillMain`) and scrolling on its own. From 1024 to 1280 px the panel sits
 * under them, and the composer stays clear of the version line in the window's corner. Below, the conversation and the
 * panel show one at a time (`NarrowSession`). What scrolls the conversation follows its end at every width.
 */
export function PlanLayout({
  header,
  conversation,
  composer,
  panel,
  tab,
}: {
  header: ReactNode;
  conversation: ReactNode;
  composer: ReactNode;
  /** None: the session has nothing to show beside the conversation yet. */
  panel: ReactNode;
  /** The panel in the narrow layout's switch. */
  tab: PanelTab;
}) {
  const narrow = useNarrow();
  const sized = usePanelWidth(PLAN_PANEL);
  const split = sized.windowWidth >= SPLIT_PX;
  const { ref: scrollRef, toEnd } = useFollowEnd();
  if (narrow) {
    return (
      <ToEndContext value={toEnd}>
        <NarrowSession {...{ header, conversation, composer, panel, tab, scrollRef }} />
      </ToEndContext>
    );
  }
  return (
    <div className="flex min-w-0 flex-col xl:flex-row">
      <div className="min-w-0 shrink-0 lg:h-(--fill) xl:flex-1">
        <div className={cn("flex h-full flex-col pt-6 pb-10 xl:pb-4", PAGE_CLASSES.wide)}>
          <div className="pb-4">{header}</div>
          <div ref={scrollRef} data-scroll="conversation" className="min-h-0 flex-1 overflow-auto">
            {conversation}
          </div>
          <ToEndContext value={toEnd}>{composer}</ToEndContext>
        </div>
      </div>
      {panel != null && (
        <div
          className="flex shrink-0 border-t bg-card xl:h-(--fill) xl:border-t-0"
          style={split ? { width: `${String(sized.width)}px` } : undefined}
        >
          {split && <PanelHandle name={PLAN_PANEL.name} sized={sized} />}
          <div className="flex min-w-0 flex-1 flex-col xl:border-l">{panel}</div>
        </div>
      )}
    </div>
  );
}
