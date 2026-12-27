import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { scorersQuery } from "@/api/scorer-queries";
import { DataTable } from "@/components/data-table";
import { NEW_SCORER } from "@/components/agent-prompt/default-messages";
import { ImproveNav } from "@/components/improve/improve-nav";
import { ScorePastRuns } from "@/components/improve/score-past-runs";
import { Page } from "@/components/page";
import { EditButton } from "@/components/settings/edit-button";
import { Empty, LiveQuery } from "@/components/states";
import { StatusChip, Tag } from "@/components/ui/chip";
import { formatUsd } from "@/lib/format";
import { NEW_SCORER_PROMPT, scoreLabel, shortVersion } from "@/lib/improve";
import type { Column } from "@/lib/table";

// Improve's Scorers view (docs/spec/experiments.md, Scorers): the project's scorers (`.fact/scorers/`,
// its own or its base's), each with the scores it writes, what its scoring runs run as, what asks for it (experiments,
// the benchmarks), its sample rate, the runs it scored and its cost over 30 days; Score past runs asks it to score the
// runs of a recent range, and a scorer whose task is held says it needs you. A row opens the scorer. New scorer opens AI edit with the scorer's prompt.

type Scorer = Schemas["ScorerOut"];

/** An executor as people read it: an agent session, or a script. */
function runsAs(executors: readonly string[]): string {
  const words = [
    ...new Set(executors.map((executor) => (executor === "agent" ? "Agent" : "Script"))),
  ];
  return words.join(" and ") || "—";
}

function NameLink({ project, name }: { project: string; name: string }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/improve/scorers/$name"
      params={{ project, name }}
      className="font-mono font-medium hover:underline focus-visible:outline-none"
    >
      {name}
    </Link>
  );
}

/** Its scorer task is held for a person: it scores nothing until they reschedule it, on its page. */
function Held({ scorer }: { scorer: Scorer }) {
  if (!scorer.held) return null;
  return (
    <StatusChip status="waiting" size="sm">
      Needs you
    </StatusChip>
  );
}

function columns(project: string): Column<Scorer>[] {
  return [
    {
      id: "name",
      header: "Scorer",
      cell: (scorer) => (
        <div className="flex flex-col gap-0.5">
          <span className="flex flex-wrap items-center gap-2">
            <NameLink project={project} name={scorer.name} />
            <Held scorer={scorer} />
          </span>
          <span className="text-xs text-muted-foreground">
            version <span className="font-mono">{shortVersion(scorer.version)}</span> ·{" "}
            {scorer.batch} runs a batch
          </span>
        </div>
      ),
      sort: (scorer) => scorer.name,
      item: "title",
      itemCell: (scorer) => <NameLink project={project} name={scorer.name} />,
    },
    {
      id: "held",
      header: "Status",
      cell: (scorer) => (scorer.held ? <Held scorer={scorer} /> : null),
      item: 0,
      itemOnly: true,
    },
    {
      id: "scores",
      header: "Scores",
      cell: (scorer) => (
        <span className="flex flex-wrap gap-1">
          {scorer.scores.map((name) => (
            <Tag key={name}>{scoreLabel(name)}</Tag>
          ))}
        </span>
      ),
      item: 2,
      itemCell: (scorer) =>
        scorer.scores.length > 0 && `scores ${scorer.scores.map(scoreLabel).join(", ")}`,
    },
    {
      id: "runs-as",
      header: "Runs as",
      cell: (scorer) => runsAs(scorer.runs_as),
      item: 1,
      itemCell: (scorer) => scorer.runs_as.length > 0 && runsAs(scorer.runs_as),
    },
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
      item: 3,
      itemCell: (scorer) => `sample ${String(Math.round(scorer.sample * 100))}%`,
    },
    {
      id: "scored",
      header: "Runs scored",
      align: "right",
      className: "font-mono",
      cell: (scorer) => scorer.runs_scored,
      item: 4,
      itemCell: (scorer) =>
        `${String(scorer.runs_scored)} ${scorer.runs_scored === 1 ? "run" : "runs"} scored`,
    },
    {
      id: "cost",
      header: "Cost (30 d)",
      align: "right",
      className: "font-mono",
      cell: (scorer) => formatUsd(scorer.cost_usd),
      item: 5,
    },
    {
      id: "actions",
      header: "",
      align: "right",
      cell: (scorer) => <ScorePastRuns project={project} scorer={scorer.name} size="sm" />,
      item: 6,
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
          message={NEW_SCORER}
          about={{ message: NEW_SCORER_PROMPT }}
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
              linked
              rowKeys="Scorers"
              minWidth="min-w-[56rem]"
            />
          )
        }
      </LiveQuery>
    </Page>
  );
}
