import type { ReactNode } from "react";

// One section of a task page's sidebar: its term in the Label style over its value, sections separated by thin rules.
// Below `lg` (the Details card, the Inbox item's Details) the term sits at the value's left.

export function Section({ term, children }: { term: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5 border-b py-3 first:pt-0 last:border-b-0 max-lg:grid max-lg:grid-cols-[6rem_minmax(0,1fr)] max-lg:items-baseline max-lg:gap-3 max-lg:last:pb-0">
      <dt className="text-xs font-medium text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

export function None() {
  return <span className="text-muted-foreground">None</span>;
}
