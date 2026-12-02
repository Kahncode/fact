import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { drillSearch, type Drill } from "@/lib/drill";
import { cn } from "@/lib/utils";

/**
 * An Insights count as a link to the runs it counted: `/projects/<project>/runs?...`, filtered by its workflow,
 * version, range and filter (`drillSearch`). Every count with runs behind it goes through this one link.
 */
export function DrillLink({
  project,
  className,
  children,
  ...drill
}: Drill & {
  project: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Link
      to="/projects/$project/runs"
      params={{ project }}
      search={drillSearch(drill)}
      className={cn("hover:underline", className)}
    >
      {children}
    </Link>
  );
}
