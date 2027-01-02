import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { NextSteps } from "@/components/improve/next-steps";
import { Markdown } from "@/components/markdown";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Section } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { counted, isHalted, NEXT_STEPS } from "@/lib/comparisons";

// A comparison's report (docs/spec/benchmarks.md, Results: The report): the next step an agent recommends, if any, its line,
// the setups ranked, the next steps as buttons, and the whole of it on demand; before it, what it waits for. One that ended before the last run has none by itself.

type Report = Schemas["ComparisonReportOut"];

function ReportCard({
  project,
  comparison,
  report,
}: {
  project: string;
  comparison: Schemas["ComparisonOut"];
  report: Report;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Surface className="flex flex-col gap-3">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        {report.next_step && (
          <>
            <span className="text-xs text-muted-foreground">Next step</span>
            <strong className="font-medium">{NEXT_STEPS[report.next_step]}</strong>
            <span className="text-xs text-muted-foreground">·</span>
          </>
        )}
        <span className="text-xs text-muted-foreground">
          <RelativeTime value={report.recorded_at} /> ·{" "}
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: report.run_id }}
            className="text-sage-ink hover:underline"
          >
            analysis run
          </Link>
        </span>
      </p>
      <p className="reading font-medium">{report.summary}</p>
      <ol className="flex list-decimal flex-col gap-1 pl-5">
        {report.ranking.map(({ setup, reason }) => (
          <li key={setup}>
            <span className="font-mono text-sm font-medium">{setup}</span>{" "}
            <span className="text-sm text-muted-foreground">{reason}</span>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <NextSteps project={project} comparison={comparison} report={report} />
        <Button
          variant="link"
          size="sm"
          className="px-0"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
          }}
        >
          {open ? "Hide the report" : "Read the report"}
        </Button>
      </div>
      {open && (
        <div className="border-t pt-3">
          <Markdown text={report.report} project={project} />
        </div>
      )}
    </Surface>
  );
}

/** What the next report waits for; undefined when none is coming. */
function comingText({
  runs_left_to_score: left,
  analysis_run_id: run,
}: Schemas["ComparisonOut"]): string | undefined {
  if (left)
    return `${counted(left, "run")} left to score. The report is written by itself after that.`;
  if (left === 0) return "Every run is scored. The report is written by itself.";
  return run ? "An agent is writing the report." : undefined;
}

export function ComparisonReport({
  project,
  comparison,
}: {
  project: string;
  comparison: Schemas["ComparisonOut"];
}) {
  const { report } = comparison;
  const coming = comingText(comparison);
  const none = !report && !coming;
  if (none && !isHalted(comparison)) return null;
  return (
    <Section id="report" title="Report">
      {coming && (
        <Callout icon="time" role="status">
          {coming}
        </Callout>
      )}
      {report && <ReportCard project={project} comparison={comparison} report={report} />}
      {none && (
        <div className="flex flex-col items-center">
          <Empty title="No report" sketch="coffee" size="section">
            Half a race still has a leader.
          </Empty>
          <p className="text-center text-sm text-muted-foreground">
            A comparison that ended before the last run is not analysed by itself.
          </p>
        </div>
      )}
    </Section>
  );
}
