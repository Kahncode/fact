/** The `item` search parameter: the opened notification, so a device's notification can open it. */
export function inboxSearch(search: Record<string, unknown>): { item?: number } {
  const item = Number(search.item);
  return Number.isInteger(item) && item > 0 ? { item } : {};
}
