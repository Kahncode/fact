import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { runScoresQuery } from "@/api/run-queries";
import { DataTable } from "@/components/data-table";
import { FoldedCard } from "@/components/ui/folded-card";
import { Section } from "@/components/ui/heading";
import { Tooltip } from "@/components/ui/tooltip";
import { scoreLabel } from "@/lib/improve";
import { useNarrow } from "@/lib/narrow";
import type { Column } from "@/lib/table";

type Score = Schemas["ScoreOut"];

// The run's Scores (docs/spec/experiments.md, Measures): the named numbers its scorers wrote about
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

function ScoringRun({ runId, project }: { runId: string; project: string | undefined }) {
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
}

function columns(project: string | undefined): Column<Score>[] {
  return [
    {
      id: "name",
      header: "Name",
      cell: (score) => (
        <Tooltip content={score.note ?? undefined}>
          <span tabIndex={score.note ? 0 : undefined} className="font-medium">
            {scoreLabel(score.name)}
          </span>
        </Tooltip>
      ),
      sort: (score) => scoreLabel(score.name),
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
      hint: "The scorer that wrote it, with the version: a changed scorer starts a new series.",
      cell: scorer,
      sort: (score) => scorer(score),
      className: "whitespace-nowrap",
    },
    {
      id: "scoring_run",
      header: "Scoring run",
      cell: (score) => {
        const runId = score.scoring_run_id;
        return runId ? <ScoringRun runId={runId} project={project} /> : "—";
      },
      className: "whitespace-nowrap",
    },
  ];
}

const keyOf = (score: Score) =>
  `${scoreLabel(score.name)}:${score.scorer ?? ""}:${score.scorer_version ?? ""}`;

/** The scores as a list, on a narrow window: each with its value, its scorer, the judge's note and the scoring run. */
function ScoreRows({ scores, project }: { scores: readonly Score[]; project: string | undefined }) {
  return (
    <ul aria-label="Scores" className="-mx-4 -my-3 divide-y">
      {scores.map((score) => (
        <li key={keyOf(score)} className="flex items-start gap-3 px-4 py-2 text-sm">
          <span className="min-w-0 flex-1 wrap-anywhere">
            <span className="block font-medium">{scoreLabel(score.name)}</span>
            {score.note && <span className="block">{score.note}</span>}
            <span className="block text-xs text-muted-foreground">{scorer(score)}</span>
            {score.scoring_run_id && (
              <span className="block text-xs">
                <ScoringRun runId={score.scoring_run_id} project={project} />
              </span>
            )}
          </span>
          <span className="shrink-0 font-mono font-semibold">{value(score)}</span>
        </li>
      ))}
    </ul>
  );
}

/** The run's Scores section, or nothing while it has none; on a narrow window a folded card with how many. */
export function ScoresSection({ runId, project }: { runId: string; project: string | undefined }) {
  const narrow = useNarrow();
  const scores = useQuery(runScoresQuery(runId));
  const rows = scores.data ?? [];
  if (rows.length === 0) return null;
  if (narrow)
    return (
      <FoldedCard title="Scores" value={rows.length}>
        <ScoreRows scores={rows} project={project} />
      </FoldedCard>
    );
  return (
    <Section id="run-scores" title="Scores">
      <DataTable label="Scores" columns={columns(project)} rows={rows} rowKey={keyOf} />
    </Section>
  );
}
