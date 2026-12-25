import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Decide } from "@/components/improve/experiment-decide";
import { Recommendation } from "@/components/improve/experiment-parts";
import { Markdown } from "@/components/markdown";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// An experiment's latest report (docs/spec/experiments.md, Experiments: Analysis is an agent): what its analysis
// recommends and how sure it is, its summary, and Ship and Stop beside it; the whole report, then the earlier ones,
// open under it on demand.

type Detail = Schemas["ExperimentDetail"];
type Report = Schemas["ReportOut"];

function Verdict({ project, report }: { project: string; report: Report }) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Recommendation report={report} detail={false} />
        <span className="text-xs text-muted-foreground">
          {report.confidence} · <RelativeTime value={report.recorded_at} /> ·{" "}
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: report.run_id }}
            className="text-sage-ink hover:underline"
          >
            analysis run
          </Link>
        </span>
      </div>
      <p className="reading font-medium">{report.summary}</p>
    </>
  );
}

function Latest({
  project,
  experiment,
  latest,
  earlier,
}: {
  project: string;
  experiment: Detail;
  latest: Report;
  earlier: readonly Report[];
}) {
  const [open, setOpen] = useState(false);
  return (
    <Surface className="flex flex-col gap-3">
      <Verdict project={project} report={latest} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Decide project={project} experiment={experiment} />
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
        <div className="flex flex-col gap-4 border-t pt-3">
          <Markdown text={latest.report} project={project} />
          {earlier.map((report) => (
            <details key={report.run_id} className="flex flex-col gap-3 border-t pt-3">
              <summary className="cursor-pointer text-sm text-sage-ink">
                Report of <RelativeTime value={report.recorded_at} />
              </summary>
              <div className="flex flex-col gap-3 pt-3">
                <Verdict project={project} report={report} />
                <Markdown text={report.report} project={project} />
              </div>
            </details>
          ))}
        </div>
      )}
    </Surface>
  );
}

export function ExperimentReport({ project, experiment }: { project: string; experiment: Detail }) {
  const [latest, ...earlier] = experiment.reports;
  return (
    <Section id="latest-report" title="Latest report">
      {latest ? (
        <Latest project={project} experiment={experiment} latest={latest} earlier={earlier} />
      ) : (
        <div className="flex flex-col items-center">
          <Empty title="Not analysed yet" sketch="coffee" size="section">
            The jury is still out.
          </Empty>
          <Decide project={project} experiment={experiment} />
        </div>
      )}
    </Section>
  );
}
