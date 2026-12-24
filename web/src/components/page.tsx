import type { ReactNode } from "react";

import { HeaderActions } from "@/components/header-actions";
import { Heading } from "@/components/ui/heading";
import { PAGE_CLASSES, type PageWidth } from "@/lib/page";
import { SideNavInSheetContext, useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The page body (docs/design/patterns.md, UI rules: "Use the screen, keep text readable"). The UI follows
// the window rather than a fixed column: `wide` fills it (data pages and pane layouts), `narrow` stays centered for a
// page with little to show (Settings, New project, Projects). Prose inside either is capped by `.reading`. A tab with
// a left sidebar (`SideNav`) puts it beside its title and content from `lg`; below `lg` (the narrow layout) it is one
// button under the title, opening the sidebar in a sheet (`SideNavInSheetContext`).

/**
 * A page's title, a line under it if any, and its actions at the right: `actions` the main one, `more` the others
 * (`HeaderActions`). Below `lg` the title takes the whole width and the actions go under it.
 */
export function PageTitle({
  title,
  subtitle,
  actions,
  more,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  more?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 max-lg:flex-col max-lg:items-start">
      {/* one structure with and without a subtitle: one that arrives later must not mount the title again */}
      <div className="flex flex-col">
        <Heading level="page">{title}</Heading>
        {subtitle !== undefined && <p className="text-sm text-ink-muted">{subtitle}</p>}
      </div>
      <HeaderActions actions={actions} more={more} />
    </div>
  );
}

/**
 * Where a tab's left sidebar sits. On a screen wide enough (`min-[108rem]`) it hangs in the left margin, outside the
 * page's column, so the content stays exactly where the tab would have it without a sidebar; below that it takes
 * its 13rem beside the content from `lg`. The parent must be `relative`.
 */
export function SidebarSlot({
  children,
  className,
}: {
  children: ReactNode;
  className?: string | undefined;
}) {
  return (
    <div
      className={cn(
        "w-full lg:w-52 lg:shrink-0 min-[108rem]:absolute min-[108rem]:inset-y-0 min-[108rem]:right-full min-[108rem]:mr-6",
        className,
      )}
    >
      {children}
    </div>
  );
}

/**
 * The page's `title`, then its content, beside its left sidebar if it has one. Below `lg` the sidebar is one button
 * between the title and the content.
 */
export function WithSidebar({
  sidebar,
  title,
  children,
}: {
  sidebar?: ReactNode;
  title?: ReactNode;
  children: ReactNode;
}) {
  const narrow = useNarrow();
  if (sidebar === undefined)
    return (
      <>
        {title}
        {children}
      </>
    );
  if (narrow)
    return (
      <div className="flex flex-col gap-6">
        {title}
        <SideNavInSheetContext value>{sidebar}</SideNavInSheetContext>
        {children}
      </div>
    );
  return (
    <div className="relative flex flex-col gap-6 lg:flex-row">
      <SidebarSlot>{sidebar}</SidebarSlot>
      <div className="flex min-w-0 flex-1 flex-col gap-6">
        {title}
        {children}
      </div>
    </div>
  );
}

/** A page's body: its title (with its actions at the right, if any), then its content; a left sidebar beside both. */
export function Page({
  title,
  subtitle,
  actions,
  more,
  sidebar,
  width = "wide",
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** The page's other actions, after the main one (`HeaderActions`). */
  more?: ReactNode;
  sidebar?: ReactNode;
  width?: PageWidth;
  children?: ReactNode;
}) {
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES[width])}>
      <WithSidebar
        sidebar={sidebar}
        title={<PageTitle title={title} subtitle={subtitle} actions={actions} more={more} />}
      >
        {children}
      </WithSidebar>
    </main>
  );
}
