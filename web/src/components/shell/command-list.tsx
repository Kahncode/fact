import { MENU_ROW } from "@/components/ui/menu";
import { POPOVER_SURFACE } from "@/components/ui/surface";
import type { CommandItem } from "@/lib/commands";
import { cn } from "@/lib/utils";

// A combobox's list, not a `Popover`: the focus stays in the field while the arrows move the active option
// (docs/web/design/DESIGN.md, Popover's row). It takes the popover's surface on the dropdown layer.
export function CommandList({
  id,
  items,
  active,
  searching,
  onHover,
  onChoose,
}: {
  id: string;
  items: CommandItem[];
  active: number;
  searching: boolean;
  onHover: (index: number) => void;
  onChoose: (item: CommandItem) => void;
}) {
  return (
    <ul
      id={id}
      role="listbox"
      aria-label="Results"
      className={cn(
        POPOVER_SURFACE,
        "absolute top-full right-0 z-30 mt-1 flex max-h-96 w-[min(28rem,calc(100vw-2rem))] flex-col gap-0.5 overflow-y-auto p-1 text-sm",
      )}
    >
      {items.length === 0 && (
        <li className="px-2 py-1.5 text-muted-foreground">
          {searching ? "Searching…" : "No match"}
        </li>
      )}
      {items.map((item, index) => (
        <li
          key={item.id}
          id={`${id}-${String(index)}`}
          role="option"
          aria-selected={index === active}
          onMouseEnter={() => {
            onHover(index);
          }}
          // Before the input's blur closes the list.
          onMouseDown={(event) => {
            event.preventDefault();
          }}
          onClick={() => {
            onChoose(item);
          }}
          className={cn(MENU_ROW, "cursor-pointer items-baseline", index === active && "bg-accent")}
        >
          {(index === 0 || items[index - 1]?.group !== item.group) && (
            <span className="w-16 shrink-0 text-xs text-muted-foreground">{item.group}</span>
          )}
          {index > 0 && items[index - 1]?.group === item.group && (
            <span className="w-16 shrink-0" />
          )}
          <span
            className={cn(
              "min-w-0 shrink-0 truncate",
              (item.group === "Tasks" || item.group === "Runs" || item.group === "Recent") &&
                "max-w-[45%] font-mono",
              item.done && "text-muted-foreground",
            )}
          >
            {item.label}
          </span>
          {item.detail && (
            <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">
              {item.detail}
            </span>
          )}
          {(item.project ?? item.meta) && (
            <span className="ml-auto shrink-0 text-xs text-muted-foreground">
              {[item.project, item.meta].filter(Boolean).join(" · ")}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
