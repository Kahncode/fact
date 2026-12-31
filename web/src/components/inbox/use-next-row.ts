import { useCallback, useEffect, useRef } from "react";

import { loadedRows, placeOf, type InboxRow } from "@/api/inbox-queries";
import type { Rows } from "@/components/inbox/use-rows";
import type { SelectItem } from "@/components/inbox/use-inbox";

/**
 * Going on to the next row, over the pages: on the last one loaded, the next page is read first. `step` moves the
 * cursor (`j`, `k`), `openNext` opens what follows an item just answered: after the very last one, the one before, or
 * the list on a narrow window.
 */
export function useNextRow({
  found: { rows, pages },
  narrow,
  selected,
  onSelect,
  cursor,
  setCursor,
}: {
  found: Rows;
  narrow: boolean;
  selected: number | undefined;
  onSelect: SelectItem;
  cursor: number | undefined;
  setCursor: (move: (cursor: number | undefined) => number | undefined) => void;
}) {
  const { hasNextPage, fetchNextPage } = pages;
  const open = useRef(selected);
  useEffect(() => {
    open.current = selected;
  }, [selected]);

  /** The row after the item's, once the next page is read; an item that left the list has its place taken. */
  const readAfter = useCallback(
    async (id: number, at: number): Promise<InboxRow | undefined> => {
      const loaded = loadedRows((await fetchNextPage()).data);
      const now = placeOf(loaded, id);
      return loaded[now === -1 ? at : now + 1];
    },
    [fetchNextPage],
  );

  const step = (by: 1 | -1) => {
    const at = placeOf(rows, cursor);
    if (cursor !== undefined && at === rows.length - 1 && by === 1 && hasNextPage) {
      void readAfter(cursor, at).then((row) => {
        setCursor((now) => (now === cursor && row ? row.item.id : now));
      });
      return;
    }
    const to = rows[Math.min(Math.max(at + by, 0), rows.length - 1)];
    setCursor(() => to?.item.id);
  };

  const openNext = async (id: number) => {
    const at = placeOf(rows, id);
    let after = rows[at + 1];
    if (!after && hasNextPage) {
      after = await readAfter(id, at);
      if (open.current !== id) return; // another was opened meanwhile
    }
    onSelect((after ?? (narrow ? undefined : rows[at - 1]))?.item.id);
  };
  return { step, openNext };
}
