import { useLinkProps, type LinkOptions } from "@tanstack/react-router";

import type { ReactNode } from "react";

import { Icon } from "@/components/icons";
import { Heading } from "@/components/ui/heading";
import { Switch } from "@/components/ui/switch";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// The left sidebar a tab picks its view in (docs/spec/ui-insights.md, Insights navigation, drill-down and numbers: Left
// sidebar; docs/design/components.md, Components): about 13rem, not collapsible, navigation only. Items are links, so a
// pick is a URL (a search parameter, usually); the current one is `sage-soft` and `aria-current="page"`. A group's
// title is in the Label style and its items sit below it, indented on a left rule, as do an item's sub-items. Insights
// is the first tab to use it. A project's Inbox tab puts its controls there (Show, Sort by, Include), which live in the
// page's state rather than its URL: an item can be a button instead, `aria-pressed` when current, or a switch row.

interface SideNavItemBase {
  label: string;
  icon?: IconName | undefined;
  /** How many things the item holds, in mono bold at its right. */
  count?: number | string | undefined;
}

/** An item that goes to its view: a link. */
export interface SideNavLink extends SideNavItemBase {
  /** The item is the view shown. The caller decides, since a view is often a search parameter among others. */
  current: boolean;
  link: LinkOptions;
  /** Items below this one, indented. */
  items?: readonly SideNavItem[] | undefined;
}

/** An item that picks a view the page holds in its state: a button, pressed when current. */
export interface SideNavButton extends SideNavItemBase {
  current: boolean;
  onSelect: () => void;
}

/** A row that turns something on or off: its label, then a switch at its right. */
export interface SideNavSwitch extends SideNavItemBase {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}

export type SideNavItem = SideNavLink | SideNavButton | SideNavSwitch;

export interface SideNavGroup {
  /** The group's title; a group without one lists its items at the top level. */
  title?: string | undefined;
  items: readonly SideNavItem[];
}

const ITEM_CLASSES =
  "flex h-8 w-full items-center gap-2 rounded-md px-2 text-sm text-ink-muted transition-colors hover:bg-paper-sunken hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";
const CURRENT_CLASSES =
  "aria-[current=page]:bg-sage-soft aria-[current=page]:font-medium aria-[current=page]:text-ink aria-pressed:bg-sage-soft aria-pressed:font-medium aria-pressed:text-ink";
const SUB_CLASSES = "ml-3 w-[calc(100%-0.75rem)] rounded-l-none border-l pl-3";

/** The item's icon, label and count. */
function ItemBody({ item }: { item: SideNavItemBase }): ReactNode {
  return (
    <>
      {item.icon && <Icon name={item.icon} />}
      <span className="min-w-0 truncate">{item.label}</span>
      {item.count !== undefined && (
        <>
          {/* a flex container drops the space from the layout; it keeps the accessible name apart */}{" "}
          <span className="ml-auto font-mono text-xs font-bold">{item.count}</span>
        </>
      )}
    </>
  );
}

function ItemButton({ item, sub }: { item: SideNavButton; sub: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={item.current}
      onClick={item.onSelect}
      className={cn(ITEM_CLASSES, CURRENT_CLASSES, "cursor-pointer text-left", sub && SUB_CLASSES)}
    >
      <ItemBody item={item} />
    </button>
  );
}

function ItemSwitch({ item, sub }: { item: SideNavSwitch; sub: boolean }) {
  return (
    <Switch
      checked={item.checked}
      onChange={(event) => {
        item.onCheckedChange(event.target.checked);
      }}
      className={cn(ITEM_CLASSES, sub && SUB_CLASSES)}
    >
      <span className="flex min-w-0 items-center gap-2">
        {item.icon && <Icon name={item.icon} />}
        <span className="min-w-0 truncate">{item.label}</span>
      </span>
    </Switch>
  );
}

function ItemLink({ item, sub }: { item: SideNavLink; sub: boolean }) {
  // the router marks a link active when its URL matches; the caller's `current` decides here (a view keeps its item
  // current while other search parameters change), so its active state is overridden
  const props = useLinkProps(item.link);
  return (
    <a
      {...props}
      data-status={undefined}
      aria-current={item.current ? "page" : undefined}
      className={cn(ITEM_CLASSES, CURRENT_CLASSES, sub && SUB_CLASSES)}
    >
      <ItemBody item={item} />
    </a>
  );
}

function Item({ item, sub }: { item: SideNavItem; sub: boolean }) {
  if ("link" in item) return <ItemLink item={item} sub={sub} />;
  if ("onSelect" in item) return <ItemButton item={item} sub={sub} />;
  return <ItemSwitch item={item} sub={sub} />;
}

function Items({ items, sub }: { items: readonly SideNavItem[]; sub: boolean }) {
  return (
    <ul className="flex flex-col">
      {items.map((item) => (
        <li key={item.label}>
          <Item item={item} sub={sub} />
          {"link" in item && item.items && item.items.length > 0 && (
            <Items items={item.items} sub />
          )}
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
  className?: string | undefined;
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
