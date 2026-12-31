import type { ReactNode } from "react";

import { InboxSearchButton, InboxSearchField } from "@/components/inbox/search-field";
import type { useInbox } from "@/components/inbox/use-inbox";
import { SidebarSlot, WithSidebar } from "@/components/page";

// Where the Inbox's parts sit: its title, search, sidebar, list and opened item, on a wide window and a narrow one.

/** The list with its controls: the search at the right end of the title's row, or below `lg` behind its own button. */
export function Listing({
  narrow,
  search,
  title,
  sidebar,
  items,
  children,
}: {
  narrow: boolean;
  search: ReturnType<typeof useInbox>["search"];
  title: ReactNode;
  sidebar: ReactNode;
  items: ReactNode;
  /** The opened item, beside the list from `lg`. */
  children: ReactNode;
}) {
  const field = { value: search.text, onChange: search.type };
  if (narrow) {
    return (
      <WithSidebar
        title={title}
        sidebar={sidebar}
        toolbar={<InboxSearchButton open={search.shown} onToggle={search.toggle} />}
      >
        <div className="flex flex-col gap-3">
          {search.shown && <InboxSearchField {...field} focused={search.text === ""} />}
          {items}
        </div>
      </WithSidebar>
    );
  }
  const titleRow = (
    <div className="flex items-center justify-between gap-6">
      {title}
      <InboxSearchField {...field} className="w-70 shrink-0" />
    </div>
  );
  return (
    <Panes title={titleRow} sidebar={sidebar} items={items}>
      {children}
    </Panes>
  );
}

/**
 * From `lg`: the sidebar, level with the title, then the list and the opened item side by side, in columns whose widths
 * never follow what they hold: switching filters, loading or an empty list moves nothing. The title's row keeps its own
 * height: a sidebar taller than a short list grows the list's row, never the gap above the list.
 */
function Panes({
  title,
  sidebar,
  items,
  children,
}: {
  title: ReactNode;
  sidebar: ReactNode;
  items: ReactNode;
  /** The opened item. */
  children: ReactNode;
}) {
  return (
    <div className="relative grid w-full grid-cols-[13rem_clamp(min(16rem,40%),30%,23.75rem)_minmax(0,1fr)] grid-rows-[auto_1fr] items-start gap-6 min-[108rem]:grid-cols-[clamp(min(16rem,40%),34%,26rem)_minmax(0,1fr)]">
      <SidebarSlot className="col-start-1 row-span-2 row-start-1 lg:w-auto min-[108rem]:w-52">
        {sidebar}
      </SidebarSlot>
      <div className="col-span-2 col-start-2 min-[108rem]:col-start-1">{title}</div>
      {items}
      <div className="sticky top-4 min-w-0">{children}</div>
    </div>
  );
}
