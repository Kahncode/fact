import type { Schemas } from "@/api/client";
import { needOfItem } from "@/components/inbox/model";

// The API's rows of the Inbox, as the tests' stand-in for it gives them: `fact.api.inbox_rows`' answer over a few items.

type Item = Schemas["NotificationOut"];
type Task = Pick<Schemas["TaskOut"], "key" | "title" | "priority">;
type Filter = Schemas["InboxFilter"];

const PRIORITIES = ["urgent", "high", "medium", "low"];

function filterOf(item: Item): Filter {
  const need = needOfItem(item);
  if (need) return need === "action" ? "action" : "instruction";
  if (item.notification_type === "prs_ready") return "review";
  return item.severity === "error" || item.severity === "warning" ? item.severity : "info";
}

function rowsOf(items: readonly Item[], tasks: readonly Task[]): Schemas["InboxRow"][] {
  const groups = new Map<string, Item[]>();
  for (const item of [...items].sort((a, b) => b.created_at.localeCompare(a.created_at))) {
    const key = item.task_key ?? `notification:${String(item.id)}`;
    groups.set(key, [...(groups.get(key) ?? []), item]);
  }
  return [...groups].flatMap(([key, all]) => {
    const open = all.filter((item) => item.resolved_at === null);
    const held = open.length > 0 ? open : all;
    const [item] = held;
    const task = tasks.find((each) => each.key === key);
    if (!item) return [];
    return {
      key,
      item,
      item_ids: held.map((each) => each.id),
      unread: held.some((each) => each.read_at === null),
      task_title: task?.title ?? null,
      priority: task?.priority ?? null,
    };
  });
}

/** The page of rows `query` asks for. */
export function inboxPage(
  items: readonly Item[],
  tasks: readonly Task[],
  query: URLSearchParams,
): Schemas["InboxPage"] {
  const words = (query.get("q") ?? "").toLowerCase().split(/\s+/);
  const item = query.get("item");
  const listing = query.get("asks") === "true" ? items.filter((each) => !each.informs) : items;
  const matching = rowsOf(listing, tasks).filter((row) => {
    const text = [row.item.task_key, row.task_title, row.item.title].join(" ").toLowerCase();
    return words.every((word) => text.includes(word));
  });
  const done = (row: Schemas["InboxRow"]) => row.item.resolved_at !== null;
  const rank = (row: Schemas["InboxRow"]) =>
    row.priority ? PRIORITIES.indexOf(row.priority) : PRIORITIES.length;
  const listed = matching
    .filter(
      (row) =>
        (!done(row) || query.get("resolved") === "true") &&
        (!query.get("filter") || filterOf(row.item) === query.get("filter")) &&
        (!item || row.item_ids.includes(Number(item))),
    )
    .sort(
      (a, b) =>
        Number(done(a)) - Number(done(b)) ||
        (query.get("sort") === "newest" || done(a) ? 0 : rank(a) - rank(b)),
    );
  const open = matching.filter((row) => !done(row));
  const count = (filter: Filter) => open.filter((row) => filterOf(row.item) === filter).length;
  const offset = Number(query.get("offset") ?? 0);
  return {
    rows: listed.slice(offset, offset + Number(query.get("limit") ?? 30)),
    total: listed.length,
    counts: {
      all: open.length,
      action: count("action"),
      instruction: count("instruction"),
      review: count("review"),
      error: count("error"),
      warning: count("warning"),
      info: count("info"),
    },
  };
}
