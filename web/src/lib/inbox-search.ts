import type { Schemas } from "@/api/client";

// The Inbox's search in the address, a project's and Home's: the opened item, `?item=`, and what the list shows, `?q=`
// (the words searched), `?filter=`, `?sort=newest` and `?resolved=true`. What is by default is left out.

const FILTERS: Record<Schemas["InboxFilter"], true> = {
  action: true,
  instruction: true,
  review: true,
  error: true,
  warning: true,
  info: true,
};

/** What the list shows: the search field's and the sidebar's choices. */
export interface InboxControls {
  q?: string;
  filter?: Schemas["InboxFilter"];
  sort?: "newest";
  resolved?: true;
}

export interface InboxSearch extends InboxControls {
  /** The opened notification, so a device's notification can open it. */
  item?: number;
}

function isFilter(value: unknown): value is Schemas["InboxFilter"] {
  return typeof value === "string" && Object.hasOwn(FILTERS, value);
}

export function inboxSearch(search: Record<string, unknown>): InboxSearch {
  const item = Number(search.item);
  // the router parses search values as JSON, so a search for `12` arrives as a number
  const q = typeof search.q === "number" ? String(search.q) : search.q;
  return {
    ...(typeof q === "string" && q && { q }),
    ...(isFilter(search.filter) && { filter: search.filter }),
    ...(search.sort === "newest" && { sort: "newest" }),
    ...(search.resolved === true && { resolved: true }),
    ...(Number.isInteger(item) && item > 0 && { item }),
  };
}

/** The choices without those named. */
export function controlsWithout(
  controls: InboxControls,
  ...names: (keyof InboxControls)[]
): InboxControls {
  const left = { ...controls };
  for (const name of names) Reflect.deleteProperty(left, name);
  return left;
}

/** Whether the text holds every word of the search, in any case and order, as the API reads one. */
export function holdsWords(text: string, q: string): boolean {
  const held = text.toLowerCase();
  return q
    .toLowerCase()
    .split(/\s+/)
    .every((word) => held.includes(word));
}
