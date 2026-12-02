import type { ComponentProps, ReactNode } from "react";

import { fieldVariants } from "@/components/ui/field";
import { cn } from "@/lib/utils";

// A text field (docs/web/design/DESIGN.md, Components): the field recipe at 36 px (`sm` 32 px for filters and
// toolbars), `mono` for ids, `invalid` with its `FieldHelp` error line. `icon` sits inside at the left (a search).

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
  const field = (
    <input
      aria-invalid={invalid || undefined}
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

/** A field's label above it, in the Label style; `children` holds the field (and its help) under the words. */
export function Field({
  label,
  help,
  error,
  className,
  children,
}: {
  label: ReactNode;
  help?: ReactNode;
  /** What is wrong with the value: shown instead of the help, in the error colour. */
  error?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <label className={cn("flex min-w-0 flex-col gap-1", className)}>
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      {children}
      {(error ?? help) !== undefined && (
        <FieldHelp error={error !== undefined}>{error ?? help}</FieldHelp>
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
