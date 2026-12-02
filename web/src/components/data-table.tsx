import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { Fragment, useRef, useState, type HTMLAttributes, type MouseEvent } from "react";

import { CARD } from "@/components/ui/surface";
import { Tooltip } from "@/components/ui/tooltip";
import { FOCUSED_ROW, useRowKeys } from "@/lib/row-keys";
import { nextSort, sortRows, type Column, type Direction, type Sort } from "@/lib/table";
import { cn } from "@/lib/utils";

// Every data table of the UI (docs/spec/11-ui-and-notifications.md, Shared patterns): rows light up on hover, a row
// that leads somewhere is clickable anywhere (like GitHub's issue list), and each column with a sort key sorts on a
// click of its header, ascending, then descending, then back to the order the rows came in.
//
// A row leads where its link marked `data-row-link` leads: a click elsewhere in the row follows that link (with the
// click's modifier keys, so Ctrl/⌘-click opens a new tab), while the row's other links and buttons work on their own.
// The row link is also what `j`/`k` move between and Enter follows (with `rowKeys`, the page's name its keys are
// registered under), and its focus marks the row, so the row is keyboard accessible.
//
// With `group`, rows are listed under a heading row per group (in `groups`' order), sorted within each, so one table
// keeps its columns lined up across groups.

const INTERACTIVE = "a, button, input, select, textarea, label, summary, [role=button]";

/** A click on the row, outside its own links and buttons, follows the row's link (a list's rows use it too). */
// eslint-disable-next-line react-refresh/only-export-components -- a helper the list rows share with the table
export function followRowLink(event: MouseEvent<HTMLElement>) {
  followLink(event, event.ctrlKey);
}

/** A middle click on the row opens its link in a new tab, as a Ctrl-click does. */
// eslint-disable-next-line react-refresh/only-export-components -- a helper the list rows share with the table
export function openRowLinkInNewTab(event: MouseEvent<HTMLElement>) {
  if (event.button === 1) followLink(event, true);
}

function followLink(event: MouseEvent<HTMLElement>, ctrlKey: boolean) {
  const target = event.target as HTMLElement;
  if (event.defaultPrevented || target.closest(INTERACTIVE)) return;
  if (window.getSelection()?.toString()) return; // the person is selecting text
  const link = event.currentTarget.querySelector<HTMLElement>("[data-row-link]");
  link?.dispatchEvent(
    new window.MouseEvent("click", {
      bubbles: true,
      cancelable: true,
      ctrlKey,
      metaKey: event.metaKey,
      shiftKey: event.shiftKey,
      altKey: event.altKey,
    }),
  );
}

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

type RowProps = Omit<HTMLAttributes<HTMLTableRowElement>, "children"> &
  Partial<Record<`data-${string}`, string>>;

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

/** The rows under their groups, in `order` (then any other group as first met); one untitled group without `group`. */
function sections<T>(
  rows: readonly T[],
  group: ((row: T) => string) | undefined,
  order: readonly string[] = [],
): { title: string | undefined; rows: T[] }[] {
  if (!group) return [{ title: undefined, rows: [...rows] }];
  const found = new Map<string, T[]>(order.map((title) => [title, []]));
  for (const row of rows) {
    const title = group(row);
    found.set(title, [...(found.get(title) ?? []), row]);
  }
  return [...found]
    .filter(([, each]) => each.length > 0)
    .map(([title, each]) => ({ title, rows: each }));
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
  /** A last row that never sorts, such as a total, in the same columns. */
  footer?: T | undefined;
  /** With `linked`: `j`/`k` and Enter move through and open the rows, registered under this scope (the page's name). */
  rowKeys?: string;
  /** The group a row is listed under, each group under a heading row. */
  group?: (row: T) => string;
  /** The groups' order. */
  groups?: readonly string[];
}) {
  const [sort, setSort] = useState<Sort | null>(defaultSort);
  const container = useRef<HTMLDivElement>(null);
  useRowKeys(rowKeys ?? "", container, linked && rowKeys !== undefined);
  const shown = sections(sortRows(rows, columns, sort), group, groups);
  return (
    // As wide as its area, so tables on one page line up; below its minimum width it scrolls sideways.
    <div ref={container} className={cn(CARD, "w-full overflow-x-auto", className)}>
      <table aria-label={label} className={cn("w-full text-left text-sm", minWidth)}>
        <thead className="text-xs text-muted-foreground">
          <tr>
            {columns.map((column) => (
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
                    colSpan={columns.length}
                    className="px-3 py-1.5 text-xs font-medium text-muted-foreground"
                  >
                    {section.title}
                    <span className="font-mono"> · {section.rows.length}</span>
                  </th>
                </tr>
              )}
              {section.rows.map((row) => (
                <Row
                  key={rowKey(row)}
                  row={row}
                  columns={columns}
                  linked={linked}
                  rowProps={rowProps}
                />
              ))}
            </Fragment>
          ))}
        </tbody>
        {footer !== undefined && (
          <tfoot className="border-t-2 font-semibold">
            <tr>
              <Cells columns={columns} row={footer} />
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
