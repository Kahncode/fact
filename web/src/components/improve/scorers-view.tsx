import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { scorersQuery, useScorePastRuns } from "@/api/improve-queries";
import { DataTable } from "@/components/data-table";
import { ChoiceButton } from "@/components/improve/improve-actions";
import { ImproveNav } from "@/components/improve/improve-nav";
import { Page } from "@/components/page";
import { EditButton } from "@/components/settings/edit-button";
import { Empty, LiveQuery } from "@/components/states";
import { ActionError } from "@/components/ui/action-error";
import { Tag } from "@/components/ui/chip";
import { formatUsd } from "@/lib/format";
import { NEW_SCORER_PROMPT, shortVersion } from "@/lib/improve";
import type { Column } from "@/lib/table";
import { now } from "@/lib/clock";

// Improve's Scorers view (docs/spec/experiments.md, Scorers): the project's scorers (`.fact/scorers/`,
// its own or its base's), each with the scores it writes, what its scoring runs run as, what asks for it (experiments,
// the benchmarks), its sample rate, the runs it scored and its cost over 30 days; Score past runs asks it to score the
// runs of a recent range, New scorer opens AI edit with the scorer's prompt.

type Scorer = Schemas["ScorerOut"];

const DAY_MS = 86_400_000;
const RANGES = [
  { id: "7", label: "The last 7 days" },
  { id: "30", label: "The last 30 days" },
  { id: "90", label: "The last 90 days" },
];

/** An executor as people read it: an agent session, or a script. */
function runsAs(executors: readonly string[]): string {
  const words = [
    ...new Set(executors.map((executor) => (executor === "agent" ? "Agent" : "Script"))),
  ];
  return words.join(" and ") || "—";
}

function ScorePastRuns({ project, scorer }: { project: string; scorer: string }) {
  const score = useScorePastRuns(project);
  return (
    <div className="flex flex-col items-end gap-1">
      <ChoiceButton
        label="Score past runs"
        icon="scorer"
        menu="Score the runs that ended in"
        size="sm"
        choices={RANGES}
        pending={score.isPending}
        onPick={(days) => {
          const end = now();
          score.mutate({ scorer, start: new Date(end.getTime() - Number(days) * DAY_MS), end });
        }}
      />
      {score.data && (
        <span role="status" className="text-xs text-muted-foreground">
          {score.data.waiting} runs wait for it
        </span>
      )}
      <ActionError error={score.error} what="score past runs" />
    </div>
  );
}

function columns(project: string): Column<Scorer>[] {
  return [
    {
      id: "name",
      header: "Scorer",
      cell: (scorer) => (
        <div className="flex flex-col gap-0.5">
          <span className="font-mono font-medium">{scorer.name}</span>
          <span className="text-xs text-muted-foreground">
            version <span className="font-mono">{shortVersion(scorer.version)}</span> ·{" "}
            {scorer.batch} runs a batch
          </span>
        </div>
      ),
      sort: (scorer) => scorer.name,
    },
    {
      id: "scores",
      header: "Scores",
      cell: (scorer) => (
        <span className="flex flex-wrap gap-1">
          {scorer.scores.map((name) => (
            <Tag key={name}>{name}</Tag>
          ))}
        </span>
      ),
    },
    { id: "runs-as", header: "Runs as", cell: (scorer) => runsAs(scorer.runs_as) },
    {
      id: "used-by",
      header: "Used by",
      hint: "What asks for it beside its sample: the experiments that list it, and the benchmarks.",
      cell: (scorer) =>
        scorer.used_by.length === 0 ? (
          <span className="text-muted-foreground">—</span>
        ) : (
          <span className="flex flex-wrap gap-1">
            {scorer.used_by.map((name) => (
              <Tag key={name} muted>
                {name}
              </Tag>
            ))}
          </span>
        ),
    },
    {
      id: "sample",
      header: "Sample",
      hint: "The share of ended runs it scores on its own.",
      align: "right",
      className: "font-mono",
      cell: (scorer) => `${String(Math.round(scorer.sample * 100))}%`,
    },
    {
      id: "scored",
      header: "Runs scored",
      align: "right",
      className: "font-mono",
      cell: (scorer) => scorer.runs_scored,
    },
    {
      id: "cost",
      header: "Cost (30 d)",
      align: "right",
      className: "font-mono",
      cell: (scorer) => formatUsd(scorer.cost_usd),
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (scorer) => <ScorePastRuns project={project} scorer={scorer.name} />,
    },
  ];
}

export function ScorersView({ project }: { project: string }) {
  const scorers = useQuery(scorersQuery(project));
  return (
    <Page
      title="Scorers"
      subtitle="Project code in .fact/scorers/ that scores finished runs. Built-in measures need none."
      sidebar={<ImproveNav project={project} view="scorers" />}
      actions={
        <EditButton
          project={project}
          label="New scorer"
          message={NEW_SCORER_PROMPT}
          variant="default"
        />
      }
    >
      <LiveQuery
        query={scorers}
        source="the scorers"
        loading="Loading the scorers…"
        failed="Could not load the scorers"
        quiet
      >
        {(data) =>
          data.length === 0 ? (
            <Empty title="No scorers yet" sketch="folder" size="page">
              Nobody is keeping score.
            </Empty>
          ) : (
            <DataTable
              label="Scorers"
              columns={columns(project)}
              rows={data}
              rowKey={(scorer) => scorer.name}
              minWidth="min-w-[56rem]"
            />
          )
        }
      </LiveQuery>
    </Page>
  );
}
