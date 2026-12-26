import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Markdown } from "@/components/markdown";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { isGoing, NEXT_STEPS } from "@/lib/comparisons";

// A comparison's report (docs/spec/benchmarks.md, Results: The report): the next step an agent recommends, its line, the
// variants ranked, and the whole of it on demand. One that ended before its last run has none by itself.

type Report = Schemas["ComparisonReport"];

function ReportCard({ project, report }: { project: string; report: Report }) {
  const [open, setOpen] = useState(false);
  return (
    <Surface className="flex flex-col gap-3">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-xs text-muted-foreground">Next step</span>
        <strong className="font-medium">{NEXT_STEPS[report.next_step]}</strong>
        <span className="text-xs text-muted-foreground">
          · <RelativeTime value={report.recorded_at} /> ·{" "}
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
        {report.ranking.map(({ variant, reason }) => (
          <li key={variant}>
            <span className="font-mono text-sm font-medium">{variant}</span>{" "}
            <span className="text-sm text-muted-foreground">{reason}</span>
          </li>
        ))}
      </ol>
      <Button
        variant="link"
        size="sm"
        className="self-start px-0"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
      >
        {open ? "Hide the report" : "Read the report"}
      </Button>
      {open && (
        <div className="border-t pt-3">
          <Markdown text={report.report} project={project} />
        </div>
      )}
    </Surface>
  );
}

export function ComparisonReport({
  project,
  comparison,
}: {
  project: string;
  comparison: Schemas["ComparisonOut"];
}) {
  const { report } = comparison;
  if (!report && (isGoing(comparison) || comparison.state === "finished")) return null;
  return (
    <Section id="report" title="Report">
      {report ? (
        <ReportCard project={project} report={report} />
      ) : (
        <div className="flex flex-col items-center">
          <Empty title="No report" sketch="coffee" size="section">
            Half a race still has a leader.
          </Empty>
          <p className="text-center text-sm text-muted-foreground">
            A comparison that ended before its last run is not analysed by itself.
          </p>
        </div>
      )}
    </Section>
  );
}
