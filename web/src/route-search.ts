/** The `item` search parameter: the opened notification, so a desktop notification can open it. */
export function inboxSearch(search: Record<string, unknown>): { item?: number } {
  const item = Number(search.item);
  return Number.isInteger(item) && item > 0 ? { item } : {};
}

/** A non-empty string search parameter, else nothing. */
function text(value: unknown): string | undefined {
  return typeof value === "string" && value ? value : undefined;
}

/**
 * The user home's search: the opened item, the project its inbox is filtered to, and the project just deleted (its
 * notice).
 */
export function homeSearch(search: Record<string, unknown>): {
  item?: number;
  deleted?: string;
} {
  const deleted = text(search.deleted);
  return { ...inboxSearch(search), ...(deleted && { deleted }) };
}
