import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { experimentQuery } from "@/api/improve-queries";
import { ArmTable } from "@/components/improve/arm-table";
import { ExperimentActions } from "@/components/improve/experiment-actions";
import { ExperimentReport } from "@/components/improve/experiment-report";
import { ForcedRuns } from "@/components/improve/forced-runs";
import { ImproveNav } from "@/components/improve/improve-nav";
import { RunOnTaskForm } from "@/components/improve/run-on-task";
import { StatTiles, type Tile } from "@/components/insights/stat-tiles";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { StatusChip } from "@/components/ui/chip";
import { formatUsd } from "@/lib/format";
import { change, comparedArms, formatChange } from "@/lib/improve";
import { useNarrowFrame } from "@/lib/narrow";

// An experiment's page (docs/spec/experiments.md, Experiments), `improve/experiments/<name>`: its
// description, Run on a task (a live run of a variant on a task a person picks, its form under the header), Analyze (its
// runs scored first, then a run of fact's built-in `analyze`), Ship and Stop (`ExperimentActions`), its
// headline numbers, its latest report, the By arm table and the forced runs.

type Detail = Schemas["ExperimentDetail"];
type Arm = Schemas["ArmSummary"];

function succeeded(arm: Arm | undefined): string {
  if (!arm || arm.runs === 0) return "—";
  return `${String(Math.round(((arm.outcomes?.succeeded ?? 0) / arm.runs) * 100))}%`;
}

function tiles(experiment: Detail): Tile[] {
  const { base, variant } = comparedArms(experiment);
  const total = experiment.arms.reduce((sum, arm) => sum + arm.runs, 0);
  const cost = (arm: Arm | undefined) => arm?.measures?.cost_usd?.median;
  const costChange = change(cost(base), cost(variant));
  const score = Object.keys(variant?.scores ?? {}).sort()[0];
  return [
    {
      label: "Exposed runs",
      value: total,
      note: experiment.arms.map((arm) => `${String(arm.runs)} ${arm.variant}`).join(", "),
    },
    {
      label: `Cost per run (median, ${variant?.variant ?? "variant"})`,
      value: cost(variant) === undefined ? "—" : formatUsd(cost(variant) ?? 0),
      note:
        costChange === undefined
          ? undefined
          : `${formatChange(costChange)} vs ${formatUsd(cost(base) ?? 0)}`,
    },
    { label: "Succeeded", value: succeeded(variant), note: `default ${succeeded(base)}` },
    ...(score
      ? [
          {
            label: score,
            value: variant?.scores?.[score]?.median.toFixed(2) ?? "—",
            note: `default ${base?.scores?.[score]?.median.toFixed(2) ?? "—"}`,
          },
        ]
      : []),
  ];
}

function Subtitle({ experiment }: { experiment: Detail }) {
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusChip status={experiment.declared ? "running" : "queued"} size="sm">
        {experiment.declared ? "Active" : "Ended"}
      </StatusChip>
      {experiment.description && <span className="reading">{experiment.description}</span>}
    </span>
  );
}

export function ExperimentView({ project, name }: { project: string; name: string }) {
  const experiment = useQuery(experimentQuery(project, name));
  const data = experiment.data;
  const navigate = useNavigate();
  const [running, setRunning] = useState(false);
  useNarrowFrame({
    back: {
      label: "Experiments",
      to: "/projects/$project/improve/experiments",
      params: { project },
    },
  });
  const sidebar = (
    <ImproveNav
      project={project}
      view="experiments"
      sub={{
        label: name,
        link: { to: "/projects/$project/improve/experiments/$name", params: { project, name } },
      }}
    />
  );
  return (
    <Page
      title={name}
      subtitle={data ? <Subtitle experiment={data} /> : undefined}
      sidebar={sidebar}
      actions={
        data ? (
          <ExperimentActions
            project={project}
            experiment={data}
            onRun={() => {
              setRunning(true);
            }}
          />
        ) : undefined
      }
    >
      {data?.declared && running && (
        <RunOnTaskForm
          project={project}
          experiment={name}
          variants={Object.keys(data.variants)}
          onCancel={() => {
            setRunning(false);
          }}
          onStarted={(runId) =>
            void navigate({ to: "/projects/$project/runs/$runId", params: { project, runId } })
          }
        />
      )}
      {experiment.isPending && <Loading label="Loading the experiment…" />}
      {experiment.isError && (
        <ErrorState
          message={`Could not load experiment ${name}.`}
          onRetry={() => void experiment.refetch()}
        />
      )}
      {data && (
        <>
          <StatTiles tiles={tiles(data)} label={`${name} in numbers`} />
          <ExperimentReport project={project} experiment={data} />
          <ArmTable arms={data.arms} />
          <ForcedRuns project={project} runs={data.forced_runs} />
        </>
      )}
    </Page>
  );
}
