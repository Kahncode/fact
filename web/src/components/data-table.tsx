import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { Fragment, useRef, useState, type ReactNode } from "react";

import { DataList, GroupTitle } from "@/components/data-list";
import { CARD } from "@/components/ui/surface";
import { Tooltip } from "@/components/ui/tooltip";
import { useNarrow } from "@/lib/narrow";
import { FOCUSED_ROW, useRowKeys } from "@/lib/row-keys";
import { followRowLink, openRowLinkInNewTab } from "@/lib/row-link";
import {
  nextSort,
  sections,
  sortRows,
  type Column,
  type Direction,
  type GroupPages,
  type RowProps,
  type Sort,
} from "@/lib/table";
import { cn } from "@/lib/utils";

// Every data table of the UI (docs/design/patterns.md, Shared patterns): rows light up on hover, a row
// that leads somewhere is clickable anywhere (like GitHub's issue list), and each column with a sort key sorts on a
// click of its header, ascending, then descending, then back to the order the rows came in.
//
// A row leads where its link marked `data-row-link` leads: a click elsewhere in the row follows that link (with the
// click's modifier keys, so Ctrl/⌘-click opens a new tab), while the row's other links and buttons work on their own.
// The row link is also what `j`/`k` move between and Enter follows (with `rowKeys`, the page's name its keys are
// registered under), and its focus marks the row, so the row is keyboard accessible.
//
// With `group`, rows are listed under a heading row per group (in `groups`' order), sorted within each, so one table
// keeps its columns lined up across groups. A group that loads a page at a time (`groupPages`) says how many rows it has
// in all, and ends with what loads the next.
//
// On a narrow window a table whose columns name an item's title (`Column.item`) is a list (`DataList`), in the order the
// rows came in: it has no headers to sort by, so its page sorts it (the filters' sheet).

function SortIcon({ direction }: { direction: Direction | undefined }) {
  const Glyph = direction === "asc" ? ArrowUp : direction === "desc" ? ArrowDown : ChevronsUpDown;
  return <Glyph aria-hidden="true" className={cn("size-3.5", !direction && "opacity-40")} />;
}

function HeaderCell<T>({
  column,
  sort,
  onSort,
}: {
  column: Column<T>;
  sort: Sort | null;
  onSort: (id: string) => void;
}) {
  const direction = sort?.id === column.id ? sort.direction : undefined;
  const right = column.align === "right";
  // a header with a hint is underlined with dots, and its tooltip opens on hover and on focus
  const hinted = column.hint ? "underline decoration-dotted underline-offset-4" : undefined;
  return (
    <th
      scope="col"
      aria-sort={direction ? (direction === "asc" ? "ascending" : "descending") : undefined}
      className={cn("px-3 py-2 font-medium whitespace-nowrap", right && "text-right")}
    >
      {column.sort ? (
        <Tooltip content={column.hint}>
          <button
            type="button"
            onClick={() => {
              onSort(column.id);
            }}
            className={cn(
              "inline-flex items-center gap-1 rounded-md hover:text-foreground",
              right && "flex-row-reverse",
            )}
          >
            <span className={hinted}>{column.header}</span>
            <SortIcon direction={direction} />
          </button>
        </Tooltip>
      ) : (
        <Tooltip content={column.hint}>
          <span tabIndex={column.hint ? 0 : undefined} className={hinted}>
            {column.header}
          </span>
        </Tooltip>
      )}
    </th>
  );
}

function Cells<T>({ columns, row }: { columns: readonly Column<T>[]; row: T }) {
  return columns.map((column) => (
    <td
      key={column.id}
      className={cn("px-3 py-2", column.align === "right" && "text-right", column.className)}
    >
      {column.cell(row)}
    </td>
  ));
}

function Row<T>({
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
  return (
    <tr
      {...data}
      onClick={linked ? followRowLink : onClick}
      onAuxClick={linked ? openRowLinkInNewTab : undefined}
      className={cn(
        "border-t align-top transition-colors hover:bg-paper-sunken/50",
        linked && ["cursor-pointer", FOCUSED_ROW],
        rowClass,
      )}
    >
      <Cells columns={columns} row={row} />
    </tr>
  );
}

/** What loads a group's next page, in a row of its own under the group's; nothing once every row is there. */
function GroupEnd({ end, columns }: { end: ReactNode; columns: number }) {
  if (!end) return null;
  return (
    <tr>
      <td colSpan={columns} className="px-3 py-2">
        {end}
      </td>
    </tr>
  );
}

export function DataTable<T>({
  label,
  columns,
  rows,
  rowKey,
  linked = false,
  rowProps,
  minWidth,
  className,
  defaultSort = null,
  footer,
  rowKeys,
  group,
  groups,
  groupPages,
  groupHeading,
}: {
  /** The table's accessible name. */
  label: string;
  columns: readonly Column<T>[];
  rows: readonly T[];
  rowKey: (row: T) => string;
  /** Each row has a `data-row-link` link: the whole row follows it. */
  linked?: boolean;
  /** Extra attributes of a row (`data-*`, a selected state, handlers of a row linked to another view). */
  rowProps?: (row: T) => RowProps;
  /** The table's minimum width (a Tailwind class such as `min-w-[56rem]`); it scrolls sideways below it. */
  minWidth?: string;
  className?: string;
  /** The sort it opens with, shown on its column's header; none keeps the order the rows came in. */
  defaultSort?: Sort | null;
  /** A last row that never sorts, such as a total, in the same columns; the list has none. */
  footer?: T | undefined;
  /** With `linked`: `j`/`k` and Enter move through and open the rows, registered under this scope (the page's name). */
  rowKeys?: string;
  /** The group a row is listed under, each group under a heading row. */
  group?: (row: T) => string;
  /** The groups' order. */
  groups?: readonly string[];
  /** Each group's pages, by its title, when its rows load a page at a time. */
  groupPages?: ReadonlyMap<string, GroupPages>;
  /** What a group's heading shows instead of its title and count; its groups show without a row too. */
  groupHeading?: ((title: string) => ReactNode) | undefined;
}) {
  const [sort, setSort] = useState<Sort | null>(defaultSort);
  const container = useRef<HTMLDivElement>(null);
  useRowKeys(rowKeys ?? "", container, linked && rowKeys !== undefined);
  const narrow = useNarrow();
  if (narrow && columns.some((column) => column.item === "title")) {
    return (
      <DataList
        container={container}
        label={label}
        columns={columns}
        sections={sections(rows, group, groups, groupHeading !== undefined)}
        groupPages={groupPages}
        groupHeading={groupHeading}
        rowKey={rowKey}
        linked={linked}
        rowProps={rowProps}
        className={className}
      />
    );
  }
  const shown = sections(sortRows(rows, columns, sort), group, groups, groupHeading !== undefined);
  const tableColumns = columns.filter((column) => !column.itemOnly);
  return (
    // As wide as its area, so tables on one page line up; below its minimum width it scrolls sideways.
    <div ref={container} className={cn(CARD, "w-full overflow-x-auto", className)}>
      <table aria-label={label} className={cn("w-full text-left text-sm", minWidth)}>
        <thead className="text-xs text-muted-foreground">
          <tr>
            {tableColumns.map((column) => (
              <HeaderCell
                key={column.id}
                column={column}
                sort={sort}
                onSort={(id) => {
                  setSort(nextSort(sort, id));
                }}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((section) => (
            <Fragment key={section.title ?? ""}>
              {section.title !== undefined && (
                <tr data-group={section.title} className="border-t bg-paper-sunken/40">
                  <th
                    scope="colgroup"
                    colSpan={tableColumns.length}
                    className="px-3 py-1.5 text-xs font-medium text-muted-foreground"
                  >
                    {groupHeading?.(section.title) ?? (
                      <GroupTitle section={section} pages={groupPages} />
                    )}
                  </th>
                </tr>
              )}
              {section.rows.map((row) => (
                <Row
                  key={rowKey(row)}
                  row={row}
                  columns={tableColumns}
                  linked={linked}
                  rowProps={rowProps}
                />
              ))}
              <GroupEnd
                end={groupPages?.get(section.title ?? "")?.end}
                columns={tableColumns.length}
              />
            </Fragment>
          ))}
        </tbody>
        {footer !== undefined && (
          <tfoot className="border-t-2 font-semibold">
            <tr>
              <Cells columns={tableColumns} row={footer} />
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
