import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// Facts as key and value (docs/web/design/DESIGN.md, Components: KeyValue, the task sidebar): rows of a muted key on
// the left and its value on the right (mono for a number or an id, `mono={false}` for words and links).

export interface KeyValueRow {
  key: string;
  value: ReactNode;
  /** The value is words or a link, not a number or an id. */
  mono?: boolean;
}

export function KeyValue({
  label,
  rows,
  className,
}: {
  /** The list's accessible name. */
  label: string;
  rows: readonly KeyValueRow[];
  className?: string;
}) {
  return (
    <dl aria-label={label} className={cn("grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5", className)}>
      {rows.map((row) => (
        <div key={row.key} className="contents">
          <dt className="text-muted-foreground">{row.key}</dt>
          <dd className={cn("min-w-0", row.mono !== false && "font-mono")}>{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}
