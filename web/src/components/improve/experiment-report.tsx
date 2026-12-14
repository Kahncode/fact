import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { Recommendation } from "@/components/improve/experiment-parts";
import { Markdown } from "@/components/markdown";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// An experiment's latest report (docs/spec/21-experiments-and-benchmarks.md, Experiments: Analysis is an agent): what
// its analysis recommends and how sure it is, its summary and the whole report, the analysis run that wrote it, and the
// earlier reports folded under it.

type Detail = Schemas["ExperimentDetail"];
type Report = Schemas["ReportOut"];

function ReportBody({ project, report }: { project: string; report: Report }) {
  return (
    <Surface className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Recommendation report={report} detail={false} />
        <span className="text-xs text-muted-foreground">
          {report.confidence} · <RelativeTime value={report.recorded_at} /> · analysis run{" "}
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: report.run_id }}
            className="font-mono text-sage-ink hover:underline"
          >
            {report.run_id.slice(0, 8)}
          </Link>
        </span>
      </div>
      <p className="reading font-medium">{report.summary}</p>
      <Markdown text={report.report} project={project} />
    </Surface>
  );
}

export function ExperimentReport({ project, experiment }: { project: string; experiment: Detail }) {
  const [latest, ...earlier] = experiment.reports;
  return (
    <Section id="latest-report" title="Latest report">
      {latest ? (
        <div className="flex flex-col gap-3">
          <ReportBody project={project} report={latest} />
          {earlier.length > 0 && (
            <details className="flex flex-col gap-3">
              <summary className="cursor-pointer text-sm text-sage-ink">
                Earlier reports ({earlier.length})
              </summary>
              {earlier.map((report) => (
                <ReportBody key={report.run_id} project={project} report={report} />
              ))}
            </details>
          )}
        </div>
      ) : (
        <Empty title="Not analysed yet" sketch="coffee">
          Analyze it when both arms have runs.
        </Empty>
      )}
    </Section>
  );
}
