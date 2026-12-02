import type { ReactNode } from "react";

import { followRowLink, openRowLinkInNewTab } from "@/components/data-table";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";

// One row of a Home list (Running, Queue): a marker (a status dot or a queue position), the task's title over a line
// of what it is (its project, its key, what its run does), and one value at the right. Clickable anywhere: it follows
// the row's task link (`TaskLink` with `row`), as a table row does.

/** A row's status dot, named for assistive technology when it says something its row does not. */
export function Dot({ status, label }: { status: Status; label?: string | undefined }) {
  const dot = <StatusDot status={status} className="mx-auto mt-1.5 block" />;
  return label ? (
    <span role="img" aria-label={label} className="contents">
      {dot}
    </span>
  ) : (
    dot
  );
}

/** A project's name, as a small chip on a row of a list across projects. */
export function ProjectChip({ name }: { name: string }) {
  return (
    <span className="rounded-md bg-paper-sunken px-1.5 font-mono text-xs text-muted-foreground">
      {name}
    </span>
  );
}

export function HomeRow({
  marker,
  title,
  sub,
  right,
}: {
  marker: ReactNode;
  title: string;
  sub: ReactNode;
  right: ReactNode;
}) {
  return (
    <li
      onClick={followRowLink}
      onAuxClick={openRowLinkInNewTab}
      className="grid cursor-pointer grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-2 px-3 py-1.5 text-sm hover:bg-paper-sunken/50"
    >
      <span className="text-center">{marker}</span>
      <span className="flex min-w-0 flex-col">
        <span className="truncate">{title}</span>
        <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground">
          {sub}
        </span>
      </span>
      <span className="text-xs whitespace-nowrap text-muted-foreground">{right}</span>
    </li>
  );
}
