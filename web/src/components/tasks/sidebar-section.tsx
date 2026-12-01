import type { ReactNode } from "react";

// One section of a task page's sidebar: its term in the Label style over its value, sections separated by thin rules.

export function Section({ term, children }: { term: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5 border-b py-3 first:pt-0 last:border-b-0">
      <dt className="text-xs font-medium text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

export function None() {
  return <span className="text-muted-foreground">None</span>;
}
