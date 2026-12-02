import { useLinkProps, type LinkOptions } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { Heading } from "@/components/ui/heading";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// The left sidebar a tab picks its view in (docs/spec/11-ui-and-notifications.md, Insights navigation: Left sidebar;
// docs/web/design/DESIGN.md, Components): about 13rem, not collapsible, navigation only. Items are links, so a pick is
// a URL (a search parameter, usually); the current one is `sage-soft` and `aria-current="page"`. A group's title is
// in the Label style and its items sit below it, indented on a left rule, as do an item's sub-items. Insights is the
// first tab to use it.

export interface SideNavItem {
  label: string;
  icon?: IconName | undefined;
  /** How many things the item holds, in mono bold at its right. */
  count?: number | undefined;
  /** The item is the view shown. The caller decides, since a view is often a search parameter among others. */
  current: boolean;
  link: LinkOptions;
  /** Items below this one, indented. */
  items?: readonly SideNavItem[] | undefined;
}

export interface SideNavGroup {
  /** The group's title; a group without one lists its items at the top level. */
  title?: string | undefined;
  items: readonly SideNavItem[];
}

function ItemLink({ item, sub }: { item: SideNavItem; sub: boolean }) {
  // the router marks a link active when its URL matches; the caller's `current` decides here (a view keeps its item
  // current while other search parameters change), so its active state is overridden
  const props = useLinkProps(item.link);
  return (
    <a
      {...props}
      data-status={undefined}
      aria-current={item.current ? "page" : undefined}
      className={cn(
        "flex h-8 items-center gap-2 rounded-md px-2 text-sm text-ink-muted transition-colors hover:bg-paper-sunken hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
        "aria-[current=page]:bg-sage-soft aria-[current=page]:font-medium aria-[current=page]:text-ink",
        sub && "ml-3 rounded-l-none border-l pl-3",
      )}
    >
      {item.icon && <Icon name={item.icon} />}
      <span className="min-w-0 truncate">{item.label}</span>
      {item.count !== undefined && (
        <>
          {/* a flex container drops the space from the layout; it keeps the accessible name apart */}{" "}
          <span className="ml-auto font-mono text-xs font-bold">{item.count}</span>
        </>
      )}
    </a>
  );
}

function Items({ items, sub }: { items: readonly SideNavItem[]; sub: boolean }) {
  return (
    <ul className="flex flex-col">
      {items.map((item) => (
        <li key={item.label}>
          <ItemLink item={item} sub={sub} />
          {item.items && item.items.length > 0 && <Items items={item.items} sub />}
        </li>
      ))}
    </ul>
  );
}

/** A tab's left sidebar: its groups of links, the current view's highlighted. */
export function SideNav({
  label,
  groups,
  className,
}: {
  /** The navigation's accessible name: the tab's ("Insights"). */
  label: string;
  groups: readonly SideNavGroup[];
  className?: string;
}) {
  return (
    <nav
      aria-label={label}
      className={cn(
        "flex w-full shrink-0 flex-col lg:sticky lg:top-6 lg:w-52 lg:self-start",
        className,
      )}
    >
      {groups.map((group, index) =>
        group.title === undefined ? (
          <Items key={index} items={group.items} sub={false} />
        ) : (
          <div key={group.title} role="group" aria-label={group.title}>
            <Heading level="label" className="flex items-center gap-1 px-2 pt-3 pb-1">
              <Icon name="navGroup" />
              {group.title}
            </Heading>
            <Items items={group.items} sub />
          </div>
        ),
      )}
    </nav>
  );
}
