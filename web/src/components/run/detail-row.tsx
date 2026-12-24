import type { ReactNode } from "react";

/** One term and its value in a step's details (`StepPanel`): the term left, the value right, a dashed rule under. */
export function DetailRow({ term, children }: { term: ReactNode; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b border-dashed py-1">
      <dt className="shrink-0 text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-right wrap-anywhere">{children}</dd>
    </div>
  );
}
