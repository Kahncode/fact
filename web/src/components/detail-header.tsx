import type { ReactNode } from "react";

import { HeaderActions } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { Heading } from "@/components/ui/heading";

// The header a task's page and a run's page share (docs/spec/ui-tasks.md, Task detail): the task's
// key above its title, then one row of what matters now (its status chip, time and cost as figures, its PRs), its
// actions at the right as on every page, and what the page says under it (a note, an open form). A thin rule ends it.
// Below `lg` the title takes the whole width, its main action and `⋯` (the others, `HeaderActions`) under it.

/** A big number of the header, with its icon: a duration or a cost. */
export function Figure({
  label,
  icon,
  children,
}: {
  label: string;
  icon: "time" | "cost";
  children: ReactNode;
}) {
  return (
    <div role="group" aria-label={label} className="flex items-center gap-1.5">
      <Icon name={icon} className="text-ink-muted" />
      <span className="font-mono text-lg font-bold">{children}</span>
    </div>
  );
}

export function DetailHeader({
  above,
  title,
  facts,
  actions,
  second,
  more,
  below,
}: {
  /** The line over the title: the task's key. */
  above: ReactNode;
  title: ReactNode;
  /** The row under the title: status chip, figures, PRs. */
  facts: ReactNode;
  /** The main action; `second` the one other in view; `more` the rest, behind `⋯`, the destructive one last. */
  actions?: ReactNode;
  second?: ReactNode;
  more?: ReactNode;
  below?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-3 border-b pb-4">
      <div className="flex flex-wrap items-start justify-between gap-4 max-lg:flex-col max-lg:items-stretch">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">{above}</div>
          <Heading level="page" className="wrap-anywhere">
            {title}
          </Heading>
        </div>
        <HeaderActions actions={actions} second={second} more={more} />
      </div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">{facts}</div>
      {below}
    </header>
  );
}
