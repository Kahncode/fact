import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { comparisonQuery } from "@/api/comparison-queries";
import { Icon } from "@/components/icons";
import { ComparisonName, RunsDone } from "@/components/improve/comparison-parts";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

// A benchmark task a comparison uses now says so, with a link (docs/spec/benchmarks.md, The Benchmarks view): beside
// where it stands in the list, and under its page's header. What a comparison does never shows as the task's progress.

type Use = Schemas["ComparisonUse"];

/** The list's line: a link to each comparison going that uses the task, named when there are several. */
export function InComparison({ project, uses }: { project: string; uses: readonly Use[] }) {
  if (uses.length === 0) return null;
  return (
    <span className="flex flex-col items-start gap-0.5">
      {uses.map((use) => (
        <Link
          key={use.id}
          to="/projects/$project/improve/comparisons/$id"
          params={{ project, id: String(use.id) }}
          className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-muted-foreground hover:underline"
        >
          <Icon name="compare" className="size-3.5" />
          In a comparison
          {uses.length > 1 && <ComparisonName experiment={use.experiment} />}
        </Link>
      ))}
    </span>
  );
}

/** The page's note: which comparison, and how far it is. */
export function ComparisonNote({ project, use }: { project: string; use: Use }) {
  const navigate = useNavigate();
  const comparison = useQuery(comparisonQuery(project, use.id)).data;
  return (
    <Callout
      icon="compare"
      actions={
        <Button
          variant="secondary"
          size="sm"
          onClick={() =>
            void navigate({
              to: "/projects/$project/improve/comparisons/$id",
              params: { project, id: String(use.id) },
            })
          }
        >
          <Icon name="compare" />
          Open the comparison
        </Button>
      }
    >
      <strong>In a comparison</strong>: <ComparisonName experiment={use.experiment} />
      {comparison && (
        <>
          {comparison.state === "waiting" ? " waits for a turn, " : " is running, "}
          <RunsDone comparison={comparison} /> runs done
        </>
      )}
      .
    </Callout>
  );
}
