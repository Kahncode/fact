import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { useState, type ComponentProps, type CSSProperties, type ReactNode } from "react";

import { POPOVER_SURFACE } from "@/components/ui/surface";
import { cn } from "@/lib/utils";

// The one tooltip of the UI (docs/design/components.md, Components: Tooltip): the popover surface, the Small style
// (12 px), at most 288 px wide, no arrow, on the tooltip layer (z 60), opening on hover and on keyboard focus. Radix
// gives it `role="tooltip"`, the trigger's `aria-describedby`, Escape to close and a position that stays in view.
// Never use a native `title=` to explain something: it does not open on focus and cannot be styled. A chart's tooltip
// is the same surface (`ChartTooltip`), placed by the chart.

const DELAY_MS = 250;

/** The tooltip's surface, shared by the hover tooltip and a chart's tooltip. */
const TOOLTIP_SURFACE = cn(POPOVER_SURFACE, "max-w-72 px-3 py-2 text-xs");

export interface TooltipProps {
  /** What the tooltip says; nothing (empty or undefined) leaves the trigger alone. */
  content: ReactNode;
  /** The trigger: one element that takes a ref and focus (a button, a link, or a span with `tabIndex`). */
  children: ReactNode;
  side?: "top" | "right" | "bottom" | "left";
  align?: "start" | "center" | "end";
  /** A tap opens it too, on a phone, where nothing hovers: for a trigger that does nothing itself (`TooltipTarget`). */
  opensOnTap?: boolean;
  /** How long the pointer rests before it opens: longer where it would cover what pointing brings out. */
  delay?: number;
  className?: string;
}

export function Tooltip({
  content,
  children,
  side = "top",
  align = "center",
  opensOnTap = false,
  delay = DELAY_MS,
  className,
}: TooltipProps) {
  const [open, setOpen] = useState(false);
  if (content === undefined || content === null || content === "") return <>{children}</>;
  return (
    // A provider per tooltip: no app-wide wrapper to forget, in the app or in a component test.
    <TooltipPrimitive.Provider delayDuration={delay} skipDelayDuration={300}>
      <TooltipPrimitive.Root open={open} onOpenChange={setOpen}>
        <TooltipPrimitive.Trigger
          asChild
          onClick={(event) => {
            if (!opensOnTap) return;
            event.preventDefault(); // Radix closes it on a click otherwise
            setOpen(true);
          }}
        >
          {children}
        </TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content
            side={side}
            align={align}
            sideOffset={6}
            collisionPadding={8}
            className={cn(
              TOOLTIP_SURFACE,
              "z-60",
              "animate-in fade-in-0 zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0",
              className,
            )}
          >
            {content}
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  );
}

/** One series row of a chart's tooltip: its swatch, its name, its value in mono. */
export interface ChartTooltipRow {
  key: string;
  label: ReactNode;
  value: ReactNode;
  /** The swatch's colour class (`bg-chart-*`); none for a row without a series (a total). */
  swatch?: string | undefined;
}

/**
 * A chart's tooltip: the tooltip's surface with a title and series rows, placed by the chart over its plot (`style`,
 * `className` for the position). It is not focusable: the chart's own legend and labels carry the numbers.
 */
export function ChartTooltip({
  title,
  rows,
  footer,
  className,
  style,
}: {
  title: ReactNode;
  rows: readonly ChartTooltipRow[];
  footer?: ReactNode;
  className?: string;
  style?: CSSProperties;
}) {
  return (
    <div
      role="tooltip"
      style={style}
      className={cn(
        TOOLTIP_SURFACE,
        "pointer-events-none absolute z-60 flex w-max min-w-44 flex-col gap-1",
        className,
      )}
    >
      <span className="font-medium">{title}</span>
      {rows.map((row) => (
        <span key={row.key} className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className={cn("size-2 shrink-0 rounded-xs", row.swatch ?? "bg-transparent")}
          />
          {row.label}
          <span className="ml-auto pl-4 font-mono font-bold tabular-nums">{row.value}</span>
        </span>
      ))}
      {footer}
    </div>
  );
}

/**
 * A focusable wrapper for a trigger that cannot take focus or pointer events itself (a disabled button, an icon), so
 * its tooltip still opens on hover and keyboard focus. `label` names it for a screen reader when it holds only an icon.
 */
export function TooltipTarget({
  children,
  label,
  className,
  ...rest
}: ComponentProps<"span"> & { label?: string }) {
  return (
    <span
      {...rest}
      tabIndex={0}
      role={label ? "img" : undefined}
      aria-label={label}
      className={cn(
        "inline-flex rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
        className,
      )}
    >
      {children}
    </span>
  );
}
