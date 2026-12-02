import type { ReactNode } from "react";

import { Heading } from "@/components/ui/heading";
import { PAGE_CLASSES, type PageWidth } from "@/lib/page";
import { cn } from "@/lib/utils";

// The page body (docs/spec/11-ui-and-notifications.md, UI rules: "Use the screen, keep text readable"). The UI follows
// the window rather than a fixed column: `wide` fills it (data pages and pane layouts), `narrow` stays centered for a
// page with little to show (Settings, New project, Projects). Prose inside either is capped by `.reading`.

/** A page's body: its title (with its actions at the right, if any), then its content. */
export function Page({
  title,
  actions,
  width = "wide",
  children,
}: {
  title: string;
  actions?: ReactNode;
  width?: PageWidth;
  children?: ReactNode;
}) {
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES[width])}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Heading level="page">{title}</Heading>
        {actions}
      </div>
      {children}
    </main>
  );
}
