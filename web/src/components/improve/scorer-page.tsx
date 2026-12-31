import { useQuery } from "@tanstack/react-query";
import { Navigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { NoScorerError, scorerQuery } from "@/api/scorer-queries";
import { taskQuery } from "@/api/task-queries";
import { DetailHeader, Figure } from "@/components/detail-header";
import { ChoiceButton } from "@/components/improve/improve-actions";
import { ImproveNav } from "@/components/improve/improve-nav";
import { ScoreChart } from "@/components/improve/score-chart";
import { ScorePastRuns } from "@/components/improve/score-past-runs";
import { ScoredRuns } from "@/components/improve/scored-runs";
import { TaskNeedsYou } from "@/components/needs-you/task-needs";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Tag } from "@/components/ui/chip";
import { formatUsd } from "@/lib/format";
import { scoreLabel } from "@/lib/improve";
import { useNarrowFrame } from "@/lib/narrow";
import { orderedScores, type ScorerSearch } from "@/lib/scorer-search";
import { useSwitched } from "@/lib/switched";

// A scorer's page (docs/spec/experiments.md, The Improve tab), `improve/scorers/<name>`, laid out as a task's: its name,
// how it scores and its cost over Score past runs, then what asks for it, one of its scores over the last 90 days and the
// runs it scored. A scorer that writes several scores shows one at a time, picked above its chart. While its task is held
// (`ScorerOut.held`) its Needs you card, the task's own, comes first: that task is in no list.

type Scorer = Schemas["ScorerOut"];

/** What scores the runs, in a sentence: its last scoring run's executors, when it ran. */
function howItScores({ runs_as: executors, batch }: Scorer): string {
  const agent = executors.includes("agent");
  const script = executors.some((executor) => executor !== "agent");
  const pace = `${String(batch)} at a time`;
  if (agent && script) return `A script and an agent score each run, ${pace}`;
  if (agent) return `An agent judges each run, ${pace}`;
  if (script) return `A script scores each run, ${pace}`;
  return `Scores runs ${pace}`;
}

function Header({ project, scorer }: { project: string; scorer: Scorer }) {
  return (
    <DetailHeader
      above={<span className="text-sm text-ink-muted">Scorer</span>}
      title={<span className="font-mono">{scorer.name}</span>}
      facts={
        <>
          <span className="text-sm text-ink-muted">{howItScores(scorer)}</span>
          <span className="inline-flex items-center gap-2">
            <Figure label="Cost over 30 days" icon="cost">
              {formatUsd(scorer.cost_usd)}
            </Figure>
            <span className="text-sm text-ink-muted">over 30 days</span>
          </span>
        </>
      }
      actions={<ScorePastRuns project={project} scorer={scorer.name} variant="default" />}
    />
  );
}

/** What asks for it, the share of the runs it scores on its own, and its file. */
function Uses({ scorer }: { scorer: Scorer }) {
  const path = `.fact/scorers/${scorer.name}.py`;
  const share = scorer.sample === 0 ? "none" : `${String(Math.round(scorer.sample * 1000) / 10)}%`;
  const used = scorer.used_by.length > 0;
  return (
    <p className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm text-muted-foreground">
      {used && "Used by"}
      {scorer.used_by.map((name) => (
        <Tag key={name} muted>
          {name}
        </Tag>
      ))}
      <span>
        {used ? `· scores ${share} of the other runs ·` : `Scores ${share} of the runs by itself ·`}
      </span>
      {scorer.file_url ? (
        <a
          href={scorer.file_url}
          target="_blank"
          rel="noreferrer"
          className="font-mono wrap-anywhere text-sage-ink hover:underline"
        >
          {path}
        </a>
      ) : (
        <span className="font-mono wrap-anywhere">{path}</span>
      )}
    </p>
  );
}

/** The Needs you card of the scorer's held task, as the task's page shows it. */
function HeldTask({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(taskQuery(project, taskKey));
  if (task.data) return <TaskNeedsYou project={project} task={task.data} />;
  if (task.isError)
    return (
      <ErrorState
        message="Could not load what this held scorer needs"
        error={task.error}
        onRetry={() => void task.refetch()}
      />
    );
  return <Loading label="Loading what it needs…" />;
}

function Scores({
  project,
  scorer,
  search,
  onSearchChange,
}: {
  project: string;
  scorer: Scorer;
  search: ScorerSearch;
  onSearchChange: (search: ScorerSearch) => void;
}) {
  const scores = orderedScores(scorer);
  const shown = scores.find((name) => name === search.score) ?? scores[0];
  if (shown === undefined)
    return (
      <Empty title="No runs scored yet" sketch="folder" size="section">
        Nobody is keeping score.
      </Empty>
    );
  return (
    <>
      {scores.length > 1 && (
        <div className="flex items-center gap-2">
          <span aria-hidden="true" className="text-xs font-medium text-muted-foreground">
            Score
          </span>
          <ChoiceButton
            label={scoreLabel(shown)}
            menu="Score"
            size="sm"
            choices={scores.map((name) => ({ id: name, label: scoreLabel(name) }))}
            current={shown}
            onPick={(score) => {
              onSearchChange({ ...search, score: score === scores[0] ? undefined : score });
            }}
          />
        </div>
      )}
      <ScoreChart project={project} scorer={scorer.name} score={shown} />
      <ScoredRuns
        project={project}
        scorer={scorer.name}
        score={shown}
        order={search.order ?? "latest"}
        onOrder={(order) => {
          onSearchChange({ ...search, order: order === "latest" ? undefined : order });
        }}
      />
    </>
  );
}

export function ScorerView({
  project,
  name,
  search,
  onSearchChange,
}: {
  project: string;
  name: string;
  search: ScorerSearch;
  onSearchChange: (search: ScorerSearch) => void;
}) {
  const scorer = useQuery(scorerQuery(project, name));
  const data = scorer.data;
  const switched = useSwitched(project);
  useNarrowFrame({
    back: { label: "Scorers", to: "/projects/$project/improve/scorers", params: { project } },
  });
  const sidebar = (
    <ImproveNav
      project={project}
      view="scorers"
      sub={{
        label: name,
        link: { to: "/projects/$project/improve/scorers/$name", params: { project, name } },
      }}
    />
  );
  // a switch of project carried the name over, and this one has no scorer of it
  if (switched && scorer.error instanceof NoScorerError) {
    return <Navigate to="/projects/$project/improve/scorers" params={{ project }} replace />;
  }
  return (
    <Page
      sidebar={sidebar}
      {...(data ? { header: <Header project={project} scorer={data} /> } : { title: name })}
    >
      {scorer.isPending && <Loading label="Loading the scorer…" />}
      {scorer.isError &&
        !data &&
        (scorer.error instanceof NoScorerError ? (
          <Empty title="There is no such scorer" sketch="signpost" size="page">
            Wrong turn?
          </Empty>
        ) : (
          <ErrorState
            message="Could not load the scorer"
            error={scorer.error}
            onRetry={() => void scorer.refetch()}
          />
        ))}
      {data && (
        <>
          <Uses scorer={data} />
          {data.held && <HeldTask project={project} taskKey={data.task_key} />}
          <Scores project={project} scorer={data} search={search} onSearchChange={onSearchChange} />
        </>
      )}
    </Page>
  );
}
