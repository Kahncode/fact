import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { CARD } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

/**
 * A closed card a long narrow page folds what is read less often into (docs/design/patterns.md, The narrow layout):
 * its title, its one number or few words at the right, and its content once opened. `open` starts it unfolded (a run's
 * handoff note).
 */
export function FoldedCard({
  title,
  value,
  open = false,
  children,
}: {
  title: ReactNode;
  value?: ReactNode;
  open?: boolean;
  children: ReactNode;
}) {
  return (
    <details
      open={open}
      aria-label={typeof title === "string" ? title : undefined}
      className={cn(CARD, "group min-w-0")}
    >
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-md px-4 text-sm outline-none select-none focus-visible:ring-[3px] focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 font-medium">{title}</span>
        <span className="ml-auto text-xs text-muted-foreground">{value}</span>
        <Icon name="more" className="text-ink-muted transition-transform group-open:rotate-90" />
      </summary>
      <div className="min-w-0 border-t px-4 py-3">{children}</div>
    </details>
  );
}
