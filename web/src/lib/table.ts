import type { HTMLAttributes, ReactNode } from "react";

// The shared table's columns, groups and sorting (`@/components/data-table`), and what its list on a narrow window
// (`@/components/data-list`) shows of each column.

export type SortValue = string | number | null | undefined;

export interface Column<T> {
  id: string;
  header: string;
  /** What the column means, in a tooltip on its header: explained once there, not in every row. */
  hint?: string;
  cell: (row: T) => ReactNode;
  /** The value the column sorts by; a column without one does not sort. */
  sort?: (row: T) => SortValue;
  align?: "left" | "right";
  /** Classes of the column's cells. */
  className?: string;
  /**
   * Where an item of the list shows the column on a narrow window: its title, or its place on the muted line. The list
   * leaves out a column without one, and a table where no column is the title stays a table, in its own scrolling box.
   */
  item?: "title" | number;
  /** What an item shows of it, when not the table's cell; null takes no place. */
  itemCell?: (row: T) => ReactNode;
  /** Shown in the list alone, never as a column of the table. */
  itemOnly?: boolean;
}

/** Extra attributes of a row or an item: `data-*`, a selected state, handlers. */
export type RowProps = Omit<HTMLAttributes<HTMLElement>, "children"> &
  Partial<Record<`data-${string}`, string>>;

/** The rows under one group's heading. */
export interface Section<T> {
  title: string | undefined;
  rows: T[];
}

/** A group whose rows load a page at a time: how many it has in all, and what follows its last loaded row. */
export interface GroupPages {
  count: number;
  end: ReactNode;
}

/**
 * The rows under their groups, in `order` (then any other group as first met); one untitled group without `group`. A
 * group without a row is left out, but with `keepEmpty`.
 */
export function sections<T>(
  rows: readonly T[],
  group: ((row: T) => string) | undefined,
  order: readonly string[] = [],
  keepEmpty = false,
): Section<T>[] {
  if (!group) return [{ title: undefined, rows: [...rows] }];
  const found = new Map<string, T[]>(order.map((title) => [title, []]));
  for (const row of rows) {
    const title = group(row);
    found.set(title, [...(found.get(title) ?? []), row]);
  }
  return [...found]
    .filter(([, each]) => keepEmpty || each.length > 0)
    .map(([title, each]) => ({ title, rows: each }));
}

export type Direction = "asc" | "desc";

export interface Sort {
  id: string;
  direction: Direction;
}

/** Empty values last whatever the direction; numbers by value, text by locale. */
function compare(a: SortValue, b: SortValue, direction: Direction): number {
  const emptyA = a === null || a === undefined || a === "";
  const emptyB = b === null || b === undefined || b === "";
  if (emptyA || emptyB) return Number(emptyA) - Number(emptyB);
  const order =
    typeof a === "number" && typeof b === "number"
      ? a - b
      : String(a).localeCompare(String(b), undefined, { numeric: true });
  return direction === "asc" ? order : -order;
}

export function sortRows<T>(
  rows: readonly T[],
  columns: readonly Column<T>[],
  sort: Sort | null,
): T[] {
  const key = sort && columns.find((column) => column.id === sort.id)?.sort;
  if (!sort || !key) return [...rows];
  return rows
    .map((row, index) => ({ row, index, value: key(row) }))
    .sort((a, b) => compare(a.value, b.value, sort.direction) || a.index - b.index)
    .map(({ row }) => row);
}

export function nextSort(current: Sort | null, id: string): Sort | null {
  if (current?.id !== id) return { id, direction: "asc" };
  return current.direction === "asc" ? { id, direction: "desc" } : null;
}
