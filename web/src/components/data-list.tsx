import type { ReactNode, RefObject } from "react";

import { CARD } from "@/components/ui/surface";
import { followRowLink, openRowLinkInNewTab } from "@/lib/row-link";
import { FOCUSED_ROW } from "@/lib/row-keys";
import type { Column, GroupPages, RowProps, Section } from "@/lib/table";
import { cn } from "@/lib/utils";

// `DataTable` on a narrow window (docs/design/patterns.md, The narrow layout: A table is a list), when its columns say
// where an item shows them (`Column.item`): each row is its title, whole, over one muted line that wraps. The whole
// item follows its row link, as a table's row does, and its other links work on their own.

/** The columns on the muted line, in their order. */
function lineOf<T>(columns: readonly Column<T>[]): Column<T>[] {
  const place = (column: Column<T>) => (typeof column.item === "number" ? column.item : Infinity);
  return columns
    .filter((column) => typeof column.item === "number")
    .sort((a, b) => place(a) - place(b));
}

function Item<T>({
  row,
  columns,
  linked,
  rowProps,
}: {
  row: T;
  columns: readonly Column<T>[];
  linked: boolean;
  rowProps: ((row: T) => RowProps) | undefined;
}) {
  const { className: rowClass, onClick, ...data } = rowProps?.(row) ?? {};
  const shown = (column: Column<T>) => (column.itemCell ?? column.cell)(row);
  const title = columns.find((column) => column.item === "title");
  return (
    <li
      {...data}
      onClick={linked ? followRowLink : onClick}
      onAuxClick={linked ? openRowLinkInNewTab : undefined}
      className={cn(
        "flex min-h-14 flex-col justify-center gap-0.5 p-3 transition-colors",
        linked && ["cursor-pointer hover:bg-paper-sunken/50", FOCUSED_ROW],
        rowClass,
      )}
    >
      <div className="text-sm font-medium wrap-anywhere">{title && shown(title)}</div>
      {/* one size for all it holds: a cell keeps the table's own sizes; a cell with nothing to say takes no place */}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted-foreground [&_*]:text-xs">
        {lineOf(columns).map((column) => (
          <span
            key={column.id}
            className="inline-flex max-w-full min-w-0 items-center wrap-anywhere empty:hidden"
          >
            {shown(column)}
          </span>
        ))}
      </div>
    </li>
  );
}

/** A group's heading: its title and how many rows it has in all. */
export function GroupTitle<T>({
  section,
  pages,
}: {
  section: Section<T>;
  pages: ReadonlyMap<string, GroupPages> | undefined;
}) {
  return (
    <>
      {section.title}
      <span className="font-mono">
        {" "}
        · {pages?.get(section.title ?? "")?.count ?? section.rows.length}
      </span>
    </>
  );
}

export function DataList<T>({
  container,
  label,
  columns,
  sections,
  groupPages,
  groupHeading,
  rowKey,
  linked,
  rowProps,
  className,
}: {
  container: RefObject<HTMLDivElement | null>;
  label: string;
  columns: readonly Column<T>[];
  sections: readonly Section<T>[];
  groupPages: ReadonlyMap<string, GroupPages> | undefined;
  groupHeading?: ((title: string) => ReactNode) | undefined;
  rowKey: (row: T) => string;
  linked: boolean;
  rowProps: ((row: T) => RowProps) | undefined;
  className: string | undefined;
}) {
  return (
    <div ref={container} className={cn(CARD, "w-full divide-y", className)}>
      {sections.map((section) => (
        <div key={section.title ?? ""} data-group={section.title} className="divide-y">
          {section.title !== undefined && (
            <div className="bg-paper-sunken/40 px-3 py-1.5 text-xs font-medium text-muted-foreground">
              {groupHeading?.(section.title) ?? <GroupTitle section={section} pages={groupPages} />}
            </div>
          )}
          <ul
            aria-label={section.title === undefined ? label : `${label}: ${section.title}`}
            className="divide-y"
          >
            {section.rows.map((row) => (
              <Item
                key={rowKey(row)}
                row={row}
                columns={columns}
                linked={linked}
                rowProps={rowProps}
              />
            ))}
          </ul>
          {groupPages?.get(section.title ?? "")?.end && (
            <div className="p-3">{groupPages.get(section.title ?? "")?.end}</div>
          )}
        </div>
      ))}
    </div>
  );
}
