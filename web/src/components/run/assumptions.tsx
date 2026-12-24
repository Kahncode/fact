import type { Schemas } from "@/api/client";
import { LinkifiedText } from "@/components/linkified-text";
import { FoldedCard } from "@/components/ui/folded-card";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// The assumptions the run's agent steps wrote, folded, under the handoff note; shown only when there are some.

/** Every agent step's `assumptions`, once each, in order. */
function assumptions(run: Run): string[] {
  const found: string[] = [];
  for (const step of run.steps) {
    const listed: unknown = step.outputs?.assumptions;
    if (!Array.isArray(listed)) continue;
    for (const item of listed) {
      if (typeof item === "string" && item.trim() && !found.includes(item.trim()))
        found.push(item.trim());
    }
  }
  return found;
}

export function AssumptionsSection({ run }: { run: Run }) {
  const narrow = useNarrow();
  const assumed = assumptions(run);
  if (assumed.length === 0) return null;
  const list = (className: string) => (
    <ul className={cn("list-disc pl-5 text-sm wrap-anywhere", className)}>
      {assumed.map((item) => (
        <li key={item}>
          <LinkifiedText text={item} />
        </li>
      ))}
    </ul>
  );
  if (narrow)
    return (
      <FoldedCard title="Assumptions" value={assumed.length}>
        {list("")}
      </FoldedCard>
    );
  return (
    <details aria-label="Assumptions" className={cn(CARD, "group p-3")}>
      <summary className="cursor-pointer">
        <Heading level="section" className="inline">
          Assumptions
        </Heading>
      </summary>
      {list("mt-2")}
    </details>
  );
}
