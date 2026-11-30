import type { ReactNode } from "react";

// The shared table's columns and sorting (`@/components/data-table`).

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
