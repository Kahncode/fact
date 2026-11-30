import type { ReactNode } from "react";

import { followRowLink } from "@/components/data-table";
import { cn } from "@/lib/utils";

// One row of a Home list (Running, Queue): a marker (a status dot or a queue position), the task's title over a line
// of what it is (its project, its key, what its run does), and one value at the right. Clickable anywhere: it follows
// the row's task link (`TaskLink` with `row`), as a table row does.

/** A status dot, in a `bg-status-*` tone. */
export function Dot({ tone, label }: { tone: string; label?: string | undefined }) {
  return (
    <span
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      className={cn("mx-auto mt-1.5 block size-2.5 rounded-full", tone)}
    />
  );
}

/** A project's name, as a small chip on a row of a list across projects. */
export function ProjectChip({ name }: { name: string }) {
  return (
    <span className="rounded bg-paper-sunken px-1.5 font-mono text-[11px] leading-[18px] text-muted-foreground">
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
