import { useContext, type ComponentProps, type ReactNode } from "react";

import { FieldState, fieldVariants } from "@/components/ui/field";
import { nearLimit, overLimit, type Limit } from "@/lib/limits";
import { cn } from "@/lib/utils";

// A text field (docs/web/design/DESIGN.md, Components): the field recipe at 36 px (`sm` 32 px for filters and
// toolbars), `mono` for ids, `invalid` with its `FieldHelp` error line (or inside a `Field` with an error or past its
// `limit`). `icon` sits inside at the left (a search).

export function Input({
  size = "default",
  mono = false,
  invalid = false,
  icon,
  className,
  ...props
}: Omit<ComponentProps<"input">, "size"> & {
  size?: "default" | "sm";
  mono?: boolean;
  invalid?: boolean;
  /** An icon inside the field, at its left (a search field's magnifier). */
  icon?: ReactNode;
}) {
  const state = useContext(FieldState);
  const field = (
    <input
      aria-invalid={invalid || state.invalid || undefined}
      {...props}
      className={cn(
        fieldVariants({ size, mono }),
        icon !== undefined && "pl-8",
        !icon && className,
      )}
    />
  );
  if (icon === undefined) return field;
  return (
    <span className={cn("relative inline-flex min-w-0 items-center", className)}>
      <span
        aria-hidden="true"
        className="pointer-events-none absolute left-2.5 flex text-ink-muted [&_svg]:size-4"
      >
        {icon}
      </span>
      {field}
    </span>
  );
}

const count = (n: number) => n.toLocaleString("en-US");

/**
 * A field's label above it, in the Label style; `children` holds the field (and its help) under the words. `limit`
 * (DESIGN.md, Components: Field, Limit) is the API's longest text: a counter shows near it, and past it the field is
 * invalid with the error line saying so (its form disables its submit with `overLimit`).
 */
export function Field({
  label,
  hideLabel = false,
  help,
  error,
  limit,
  className,
  children,
}: {
  label: ReactNode;
  /** The label is for screen readers alone (a composer, a field in a toolbar row). */
  hideLabel?: boolean;
  help?: ReactNode;
  /** What is wrong with the value: shown instead of the help, in the error colour. */
  error?: ReactNode;
  limit?: Limit | undefined;
  className?: string;
  children: ReactNode;
}) {
  const over = limit !== undefined && overLimit(limit.value, limit.max);
  const shown =
    error ??
    (over
      ? `Too long: ${count(limit.max)} characters at most, this has ${count(limit.value.length)}.`
      : undefined);
  const counter = limit !== undefined && nearLimit(limit) && (
    <span
      data-testid="limit-counter"
      className={cn(
        "ml-auto shrink-0 text-xs tabular-nums",
        over ? "text-status-failed" : "text-muted-foreground",
      )}
    >
      {count(limit.value.length)} / {count(limit.max)}
    </span>
  );
  const line = shown ?? help;
  return (
    <label className={cn("flex min-w-0 flex-col gap-1", className)}>
      <span className={cn("text-xs font-medium text-muted-foreground", hideLabel && "sr-only")}>
        {label}
      </span>
      <FieldState value={{ invalid: shown !== undefined }}>{children}</FieldState>
      {(line !== undefined || counter) && (
        <span className="flex items-start gap-2">
          {line !== undefined && <FieldHelp error={shown !== undefined}>{line}</FieldHelp>}
          {counter}
        </span>
      )}
    </label>
  );
}

/** The line under a field: a hint, or (`error`) what is wrong with it. */
export function FieldHelp({ error = false, children }: { error?: boolean; children: ReactNode }) {
  return (
    <span
      role={error ? "alert" : undefined}
      className={cn("text-xs", error ? "text-status-failed" : "text-muted-foreground")}
    >
      {children}
    </span>
  );
}
