import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { scoreWeeksQuery } from "@/api/scorer-queries";
import { spreadRows, type SpreadColumn } from "@/components/improve/spread-column";
import { SpreadPlot } from "@/components/improve/spread-plot";
import { SCORE } from "@/components/insights/spread-format";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { dayLabel } from "@/lib/day-chart";
import { formatScore, scoreLabel } from "@/lib/improve";

// One of a scorer's scores over the last 90 days (docs/spec/experiments.md, The Improve tab): the newest week's median,
// then each week's, over the band from its lowest to its highest live run. No colour says better or worse: fact does not
// know which way a score is better.

type Week = Schemas["ScoreWeek"];

function column({ week, spread }: Week): SpreadColumn {
  return {
    key: week,
    spread: spread ?? null,
    date: dayLabel(week),
    title: `Week of ${dayLabel(week)}`,
    rows: spread ? spreadRows(spread, SCORE) : [{ key: "runs", label: "Runs", value: 0 }],
  };
}

function Weeks({ score, weeks }: { score: string; weeks: readonly Week[] }) {
  const last = weeks.findLast((week) => week.spread)?.spread;
  if (!last)
    return (
      <Empty title="No live run scored in 90 days" sketch="clock" size="small">
        Only live runs count here.
      </Empty>
    );
  return (
    <>
      <p className="font-mono text-lg font-bold">{formatScore(last.median)}</p>
      <SpreadPlot shown={weeks.map(column)} label={scoreLabel(score)} format={SCORE} />
    </>
  );
}

export function ScoreChart({
  project,
  scorer,
  score,
}: {
  project: string;
  scorer: string;
  score: string;
}) {
  const weeks = useQuery(scoreWeeksQuery(project, scorer, score));
  return (
    <Surface padding="compact" className="min-w-0">
      <section aria-labelledby="score-weeks" className="flex flex-col gap-1">
        <Heading id="score-weeks" level="label" as="h2">
          {scoreLabel(score)}, median of each week&apos;s live runs
        </Heading>
        {weeks.data ? (
          <Weeks score={score} weeks={weeks.data} />
        ) : weeks.isError ? (
          <ErrorState
            message="Could not load the scores"
            error={weeks.error}
            onRetry={() => void weeks.refetch()}
          />
        ) : (
          <Loading label="Loading the scores…" />
        )}
      </section>
    </Surface>
  );
}
