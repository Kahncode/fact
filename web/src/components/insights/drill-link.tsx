import { Link } from "@tanstack/react-router";
import type { CSSProperties, FocusEventHandler, MouseEventHandler, ReactNode } from "react";

import { drillSearch, type DrillTarget } from "@/lib/drill";
import { cn } from "@/lib/utils";

/**
 * An Insights count as a link to the runs it counted: `/projects/<project>/runs?...`, filtered by its workflow,
 * version, range and filter (`drillSearch`). Every count with runs behind it goes through this one link.
 */
export function DrillLink({
  project,
  workflow,
  version,
  range,
  filter,
  className,
  children,
  ...rest
}: DrillTarget & {
  className?: string;
  children?: ReactNode;
  style?: CSSProperties;
  title?: string;
  "aria-label"?: string;
  onMouseEnter?: MouseEventHandler<HTMLAnchorElement>;
  onFocus?: FocusEventHandler<HTMLAnchorElement>;
}) {
  return (
    <Link
      {...rest}
      to="/projects/$project/runs"
      params={{ project }}
      search={drillSearch({ workflow, version, range, filter })}
      className={cn("hover:underline", className)}
    >
      {children}
    </Link>
  );
}
