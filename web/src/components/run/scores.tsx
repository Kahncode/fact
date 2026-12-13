import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { runScoresQuery } from "@/api/run-queries";
import { DataTable } from "@/components/data-table";
import { Section } from "@/components/ui/heading";
import { Tooltip } from "@/components/ui/tooltip";
import type { Column } from "@/lib/table";

type Score = Schemas["ScoreOut"];

// The run's Scores (docs/spec/21-experiments-and-benchmarks.md, Measures): the named numbers its scorers wrote about
// it, any time after it ended, under its Usage and only when it has any. One row per score: its name (the judge's
// note in a tooltip), its value, the scorer and its version (a `.fact/` tree hash, shortened), the scoring run.

const VERSION_CHARS = 7;

function value(score: Score): string {
  return score.value.toLocaleString("en-US", { maximumFractionDigits: 3 });
}

function scorer(score: Score): string {
  if (!score.scorer) return "—";
  const version = score.scorer_version?.slice(0, VERSION_CHARS);
  return version ? `${score.scorer} @ ${version}` : score.scorer;
}

function columns(project: string | undefined): Column<Score>[] {
  return [
    {
      id: "name",
      header: "Name",
      cell: (score) => (
        <Tooltip content={score.note ?? undefined}>
          <span tabIndex={score.note ? 0 : undefined} className="font-medium">
            {score.name}
          </span>
        </Tooltip>
      ),
      sort: (score) => score.name,
    },
    {
      id: "value",
      header: "Value",
      cell: value,
      sort: (score) => score.value,
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    {
      id: "scorer",
      header: "Scorer",
      hint: "The scorer that wrote it and its version: a changed scorer starts a new series.",
      cell: scorer,
      sort: (score) => scorer(score),
      className: "whitespace-nowrap",
    },
    {
      id: "scoring_run",
      header: "Scoring run",
      cell: (score) => {
        const runId = score.scoring_run_id;
        if (!runId) return "—";
        if (!project) return <span className="font-mono">{runId}</span>;
        return (
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId }}
            className="font-mono hover:underline"
          >
            {runId}
          </Link>
        );
      },
      className: "whitespace-nowrap",
    },
  ];
}

/** The run's Scores section, or nothing while it has none. */
export function ScoresSection({ runId, project }: { runId: string; project: string | undefined }) {
  const scores = useQuery(runScoresQuery(runId));
  const rows = scores.data ?? [];
  if (rows.length === 0) return null;
  return (
    <Section id="run-scores" title="Scores">
      <DataTable
        label="Scores"
        columns={columns(project)}
        rows={rows}
        rowKey={(score) => `${score.name}:${score.scorer ?? ""}:${score.scorer_version ?? ""}`}
      />
    </Section>
  );
}
