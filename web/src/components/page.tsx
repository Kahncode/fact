import type { ReactNode } from "react";

import { Heading } from "@/components/ui/heading";
import { PAGE_CLASSES, type PageWidth } from "@/lib/page";
import { cn } from "@/lib/utils";

// The page body (docs/spec/11-ui-and-notifications.md, UI rules: "Use the screen, keep text readable"). The UI follows
// the window rather than a fixed column: `wide` fills it (data pages and pane layouts), `narrow` stays centered for a
// page with little to show (Settings, New project, Projects). Prose inside either is capped by `.reading`. A tab with
// a left sidebar (`SideNav`) puts it beside its title and content from `lg`, above them below.

/** A page's title, a line under it if any, and its actions at the right. */
export function PageTitle({
  title,
  subtitle,
  actions,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      {subtitle === undefined ? (
        <Heading level="page">{title}</Heading>
      ) : (
        <div className="flex flex-col">
          <Heading level="page">{title}</Heading>
          <p className="text-sm text-ink-muted">{subtitle}</p>
        </div>
      )}
      {actions}
    </div>
  );
}

/** The page's content beside its left sidebar, if it has one. */
export function WithSidebar({ sidebar, children }: { sidebar?: ReactNode; children: ReactNode }) {
  if (sidebar === undefined) return children;
  return (
    <div className="flex flex-col gap-6 lg:flex-row">
      {sidebar}
      <div className="flex min-w-0 flex-1 flex-col gap-6">{children}</div>
    </div>
  );
}

/** A page's body: its title (with its actions at the right, if any), then its content; a left sidebar beside both. */
export function Page({
  title,
  subtitle,
  actions,
  sidebar,
  width = "wide",
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  sidebar?: ReactNode;
  width?: PageWidth;
  children?: ReactNode;
}) {
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES[width])}>
      <WithSidebar sidebar={sidebar}>
        <PageTitle title={title} subtitle={subtitle} actions={actions} />
        {children}
      </WithSidebar>
    </main>
  );
}
