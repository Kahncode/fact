import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

// Native checkbox and radio, restyled (docs/web/design/DESIGN.md, Components): 16 px on the field fill, a checkbox's
// 4 px corners (a mark inside a control), `primary` when checked; a radio is a circle, the one round control. Each
// takes its words as `children` (a label around both) or stands alone with an `aria-label`.

const MARK =
  "peer inline-grid size-4 shrink-0 cursor-pointer appearance-none place-content-center border border-ink-muted bg-field transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default disabled:opacity-50";

const CHECK =
  "rounded-xs checked:border-primary checked:bg-primary after:hidden checked:after:block after:h-1 after:w-2 after:-translate-y-px after:-rotate-45 after:border-b-2 after:border-l-2 after:border-primary-foreground after:content-['']";

const RADIO =
  "rounded-full checked:border-primary after:hidden checked:after:block after:size-2 after:rounded-full after:bg-primary after:content-['']";

function Option({
  children,
  className,
  input,
}: {
  children?: ReactNode;
  className?: string | undefined;
  input: ReactNode;
}) {
  if (children === undefined) return input;
  return (
    <label className={cn("inline-flex cursor-pointer items-center gap-2 text-sm", className)}>
      {input}
      {children}
    </label>
  );
}

export function Checkbox({
  className,
  children,
  ...props
}: Omit<ComponentProps<"input">, "type"> & { children?: ReactNode }) {
  return (
    <Option
      className={className}
      input={
        <input
          type="checkbox"
          {...props}
          className={cn(MARK, CHECK, children === undefined && className)}
        />
      }
    >
      {children}
    </Option>
  );
}

export function Radio({
  className,
  children,
  ...props
}: Omit<ComponentProps<"input">, "type"> & { children?: ReactNode }) {
  return (
    <Option
      className={className}
      input={
        <input
          type="radio"
          {...props}
          className={cn(MARK, RADIO, children === undefined && className)}
        />
      }
    >
      {children}
    </Option>
  );
}
