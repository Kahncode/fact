import { useState, type ReactNode } from "react";

import { HeaderActions } from "@/components/header-actions";
import { Heading } from "@/components/ui/heading";
import { PAGE_CLASSES, type PageWidth } from "@/lib/page";
import { NarrowToolbarContext, SideNavInSheetContext, useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The page body (docs/design/patterns.md, UI rules: "Use the screen, keep text readable"). The UI follows
// the window rather than a fixed column: `wide` fills it (data pages and pane layouts), `narrow` stays centered for a
// page with little to show (Settings, New project, Projects). Prose inside either is capped by `.reading`. A tab with
// a left sidebar (`SideNav`) puts it beside its title and content from `lg`; below `lg` (the narrow layout) it is one
// button under the title, opening the sidebar in a sheet (`SideNavInSheetContext`).

/**
 * A page's title, a line under it if any, and its actions at the right: `actions` the main one, `second` one more
 * (`HeaderActions`). Below `lg` the title takes the whole width and the actions go under it; `toolbar` sits beside it.
 */
export function PageTitle({
  title,
  subtitle,
  actions,
  second,
  toolbar,
}: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  second?: ReactNode;
  /** The narrow layout's place for the list's Filters button, at the title's right. */
  toolbar?: ReactNode;
}) {
  const heading = (
    <div className="flex flex-col">
      <Heading level="page">{title}</Heading>
      {subtitle !== undefined && <p className="text-sm text-ink-muted">{subtitle}</p>}
    </div>
  );
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 max-lg:flex-col max-lg:items-start">
      {/* one structure with and without a subtitle: one that arrives later must not mount the title again */}
      {toolbar === undefined ? (
        heading
      ) : (
        <div className="flex w-full items-center justify-between gap-3">
          {heading}
          {toolbar}
        </div>
      )}
      <HeaderActions actions={actions} second={second} />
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
 * between the title and the content, with `toolbar` at its right.
 */
export function WithSidebar({
  sidebar,
  title,
  toolbar,
  children,
}: {
  sidebar?: ReactNode;
  title?: ReactNode;
  /** The narrow layout's place for the list's Filters button. */
  toolbar?: ReactNode;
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
        <div className="flex items-center justify-between gap-2">
          <SideNavInSheetContext value>{sidebar}</SideNavInSheetContext>
          {toolbar}
        </div>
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

interface TitleProps {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  /** The page's one other action, after the main one (`HeaderActions`). */
  second?: ReactNode;
  header?: undefined;
}

/** A detail page's own header (`DetailHeader`), which holds its title and its actions. */
interface HeaderProps {
  header: ReactNode;
  title?: undefined;
  subtitle?: undefined;
  actions?: undefined;
  second?: undefined;
}

/**
 * A page's body: its title (with its actions at the right, if any), then its content; a left sidebar beside both. A
 * detail page brings its own `header`, and in the narrow layout leaves out the sidebar: Back is its way to the list.
 */
export function Page({
  title,
  subtitle,
  actions,
  second,
  header,
  sidebar: listed,
  width = "wide",
  children,
}: (TitleProps | HeaderProps) & {
  sidebar?: ReactNode;
  width?: PageWidth;
  children?: ReactNode;
}) {
  const narrow = useNarrow();
  const sidebar = narrow && title === undefined ? undefined : listed;
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const toolbar = narrow ? <div ref={setSlot} className="shrink-0 empty:hidden" /> : undefined;
  return (
    <main className={cn("flex flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES[width])}>
      <NarrowToolbarContext value={narrow ? slot : undefined}>
        <WithSidebar
          sidebar={sidebar}
          toolbar={toolbar}
          title={
            title === undefined ? (
              header
            ) : (
              <PageTitle
                title={title}
                subtitle={subtitle}
                actions={actions}
                second={second}
                toolbar={sidebar === undefined ? toolbar : undefined}
              />
            )
          }
        >
          {children}
        </WithSidebar>
      </NarrowToolbarContext>
    </main>
  );
}
