import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { experimentQuery } from "@/api/improve-queries";
import { DetailHeader } from "@/components/detail-header";
import { ArmTable } from "@/components/improve/arm-table";
import { useExperimentActions } from "@/components/improve/experiment-actions";
import { ExperimentComparisons } from "@/components/improve/experiment-comparisons";
import { ExperimentReport } from "@/components/improve/experiment-report";
import { ForcedRuns } from "@/components/improve/forced-runs";
import { ImproveNav } from "@/components/improve/improve-nav";
import { RunOnTaskForm } from "@/components/improve/run-on-task";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { StatusChip } from "@/components/ui/chip";
import { useNarrowFrame } from "@/lib/narrow";

// An experiment's page (docs/spec/experiments.md, Experiments), `improve/experiments/<name>`, laid out as a task's: its
// name, whether it is active and its exposed runs per arm, Analyze and Run on a task (a live run of a variant on a task
// a person picks, its form under the header), then its description, its latest report with Ship and Drop, the By arm
// table, its comparisons and the forced runs.

type Detail = Schemas["ExperimentDetail"];

/** How many runs reached the experiment's code, and how many in each arm. */
function Exposed({ experiment }: { experiment: Detail }) {
  const total = experiment.arms.reduce((sum, arm) => sum + arm.runs, 0);
  return (
    <span className="text-sm text-ink-muted">
      <span className="font-mono">{total}</span> exposed {total === 1 ? "run" : "runs"}
      {total > 0 && ": "}
      {total > 0 &&
        experiment.arms.map((arm, index) => (
          <span key={arm.variant}>
            {index > 0 && ", "}
            <span className="font-mono">{arm.variant}</span> {arm.runs}
          </span>
        ))}
    </span>
  );
}

function Header({ project, experiment }: { project: string; experiment: Detail }) {
  const navigate = useNavigate();
  const [running, setRunning] = useState(false);
  const { actions, second, more, notes } = useExperimentActions({
    project,
    experiment,
    onRun: () => {
      setRunning(true);
    },
  });
  return (
    <DetailHeader
      above={<span className="text-sm text-ink-muted">Experiment</span>}
      title={<span className="font-mono">{experiment.name}</span>}
      facts={
        <>
          <StatusChip status={experiment.declared ? "running" : "queued"}>
            {experiment.declared ? "Active" : "Ended"}
          </StatusChip>
          <Exposed experiment={experiment} />
        </>
      }
      actions={actions}
      second={second}
      more={more}
      below={
        <>
          {notes}
          {experiment.declared && running && (
            <RunOnTaskForm
              project={project}
              experiment={experiment.name}
              variants={Object.keys(experiment.variants)}
              onCancel={() => {
                setRunning(false);
              }}
              onStarted={(runId) =>
                void navigate({ to: "/projects/$project/runs/$runId", params: { project, runId } })
              }
            />
          )}
        </>
      }
    />
  );
}

export function ExperimentView({ project, name }: { project: string; name: string }) {
  const experiment = useQuery(experimentQuery(project, name));
  const data = experiment.data;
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
      sidebar={sidebar}
      {...(data ? { header: <Header project={project} experiment={data} /> } : { title: name })}
    >
      {experiment.isPending && <Loading label="Loading the experiment…" />}
      {experiment.isError && (
        <ErrorState
          message={`Could not load experiment ${name}`}
          error={experiment.error}
          onRetry={() => void experiment.refetch()}
        />
      )}
      {data && (
        <>
          {data.description && <p className="reading">{data.description}</p>}
          <ExperimentReport project={project} experiment={data} />
          <ArmTable arms={data.arms} />
          <ExperimentComparisons project={project} experiment={name} />
          <ForcedRuns project={project} runs={data.forced_runs} />
        </>
      )}
    </Page>
  );
}
