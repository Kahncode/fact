import { cn } from "@/lib/utils";

// The tabs inside a panel (docs/web/design/DESIGN.md, Components: ContentTabs): a step's attempts, its Prompt,
// Inputs, Transcript and Log. Square buttons on an underline rule, the selected one on the `secondary` fill. Not the
// project tabs. The panel under them is the caller's `role="tabpanel"` (`tabId` and `panelId` link the two).

export interface ContentTab<T extends string> {
  id: T;
  label: string;
}

export function ContentTabs<T extends string>({
  label,
  tabs,
  value,
  onChange,
  tabId,
  panelId,
  className,
}: {
  /** The tab list's accessible name. */
  label: string;
  tabs: readonly ContentTab<T>[];
  value: T;
  onChange: (value: T) => void;
  /** Each tab's element id, for its panel's `aria-labelledby`. */
  tabId?: (id: T) => string;
  /** Each tab's panel id, for its `aria-controls`. */
  panelId?: (id: T) => string;
  className?: string;
}) {
  return (
    <div
      role="tablist"
      aria-label={label}
      className={cn("flex shrink-0 flex-wrap gap-0.5 border-b pb-1.5", className)}
    >
      {tabs.map((tab) => {
        const selected = tab.id === value;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={tabId?.(tab.id)}
            aria-selected={selected}
            aria-controls={panelId?.(tab.id)}
            onClick={() => {
              onChange(tab.id);
            }}
            className={cn(
              "rounded-md px-2.5 py-1 text-sm text-ink-muted transition-colors hover:bg-accent hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
              selected && "bg-secondary font-medium text-ink",
            )}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}
