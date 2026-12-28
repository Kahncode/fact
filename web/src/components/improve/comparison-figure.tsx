import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Change } from "@/components/improve/change";
import { formatScore } from "@/lib/improve";

// One figure of a comparison's tables (docs/spec/benchmarks.md, Results): a setup's cost, machine time or a score, with
// its change against the reference.

type Measured = Schemas["ComparedMeasure"];

/** A score's change as a difference, with a true minus: `−0.14`, `0`. */
function signedScore(change: number): string {
  const size = formatScore(Math.abs(change));
  if (size === "0") return size;
  return `${change < 0 ? "−" : "+"}${size}`;
}

const Quiet = ({ children }: { children: ReactNode }) => (
  <span className="font-sans text-xs whitespace-nowrap text-muted-foreground">{children}</span>
);

/** A measure and, under it, its change against the reference; `whole` over every task, where chance is told apart. */
export function Figure({
  measured,
  few,
  whole,
  score = false,
  format,
}: {
  measured: Measured | null | undefined;
  few: boolean;
  whole: boolean;
  score?: boolean;
  format: (value: number) => string;
}) {
  if (!measured) return <span className="text-muted-foreground">—</span>;
  const change = measured.change ?? undefined;
  return (
    <span className="inline-flex flex-col items-end max-lg:flex-row max-lg:items-baseline max-lg:gap-1.5">
      {format(measured.value)}
      {change !== undefined &&
        (few ? (
          <Quiet>too few runs</Quiet>
        ) : whole && !measured.clear ? (
          <Quiet>no clear change</Quiet>
        ) : score ? (
          // a score's change is a difference, as a score may be zero
          <Change fraction={change} better="unknown">
            {signedScore(change)}
          </Change>
        ) : (
          <Change fraction={change} />
        ))}
    </span>
  );
}
