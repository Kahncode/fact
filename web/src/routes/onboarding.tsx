import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { onboardingQuery } from "@/api/onboarding-queries";
import { runQuery } from "@/api/run-queries";
import { Icon } from "@/components/icons";
import { ConnectStep } from "@/components/onboarding/connect-step";
import { CurrentStage } from "@/components/onboarding/current-stage";
import { OnboardingActions } from "@/components/onboarding/onboarding-actions";
import { SetupAdvice } from "@/components/onboarding/setup-advice";
import { OnboardingStages } from "@/components/onboarding/stages";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { FACTORY_PROJECT } from "@/lib/factory";
import { formatUsd } from "@/lib/format";
import { CONNECT_STAGE, wizardStages } from "@/lib/onboarding";
import { setupOfOutputs } from "@/lib/repository-setup";
import { runState } from "@/lib/run-status";

// `/projects/<project>/onboarding` (docs/spec/11-ui-and-notifications.md, Projects and New project): the onboarding
// run laid out as a wizard, which every page of the project opens until it is active. Its stages down the side, the
// current one in the main pane (with Connect a runner beside it while that is open), its cost (the factory's), the
// links to the run's page under `_factory` and to the onboarding PR, and its actions. Leaving and coming back finds the run where it is: Temporal keeps it.

type Run = Schemas["RunDetail"];
type Onboarding = Schemas["Onboarding"];

function Facts({ run }: { run: Run }) {
  return (
    <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
      <div className="flex gap-1.5">
        <dt className="text-muted-foreground">Run</dt>
        <dd>
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project: FACTORY_PROJECT, runId: run.id }}
            className="text-sage-ink hover:underline"
          >
            {runState(run)} · its page in {FACTORY_PROJECT}
          </Link>
        </dd>
      </div>
      <div className="flex gap-1.5">
        <dt className="text-muted-foreground">Cost</dt>
        <dd>
          <span className="font-mono tabular-nums">
            {formatUsd(run.cost_usd)}
            {run.cost_unknown_steps > 0 && " +?"}
          </span>{" "}
          <span className="text-muted-foreground">paid by the factory</span>
        </dd>
      </div>
      {(run.prs ?? []).map((pr) => (
        <div key={pr.url} className="flex gap-1.5">
          <dt className="text-muted-foreground">Onboarding PR</dt>
          <dd>
            <a
              href={pr.url}
              target="_blank"
              rel="noreferrer"
              className="text-sage-ink hover:underline"
            >
              {pr.repo}#{pr.number} <Icon name="external" />
            </a>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Wizard({ run, onboarding }: { run: Run; onboarding: Onboarding }) {
  const stages = wizardStages(run);
  const current = stages.find((stage) => stage.place === "current");
  // Connect a runner, while open, beside the stage the agents are at
  const connect = stages.find((s) => s.stage === CONNECT_STAGE && s.place === "meanwhile");
  // the `setup` stage's checklist, shown as advice under whichever stage is current once it is recorded
  const setup = setupOfOutputs(stages.find((stage) => stage.stage === "setup")?.step?.outputs);
  return (
    <div className="flex flex-col gap-6 md:flex-row">
      <div className="md:w-60 md:shrink-0">
        <OnboardingStages stages={stages} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-6">
        {connect && onboarding.connect_pool && (
          <ConnectStep
            project={onboarding.project}
            runId={run.id}
            stage={connect}
            pool={onboarding.connect_pool}
            choices={onboarding.choices}
          />
        )}
        <CurrentStage run={run} stage={current} />
        {setup && current?.stage !== "setup" && <SetupAdvice repositories={setup} />}
      </div>
    </div>
  );
}

export function OnboardingPage({
  project,
  onAbandoned,
}: {
  project: string;
  onAbandoned: () => void;
}) {
  const onboarding = useQuery(onboardingQuery(project));
  const runId = onboarding.data?.run?.id;
  const run = useQuery({ ...runQuery(runId ?? ""), enabled: runId !== undefined });
  const title = `Onboarding ${project}`;
  if (onboarding.isPending || (runId !== undefined && run.isPending)) {
    return (
      <Page title={title}>
        <Loading label="Loading the onboarding…" size="page" />
      </Page>
    );
  }
  if (onboarding.isError || run.isError) {
    const retry = () => void (onboarding.isError ? onboarding.refetch() : run.refetch());
    return (
      <Page title={title}>
        <ErrorState message="Could not load the onboarding." onRetry={retry} />
      </Page>
    );
  }
  const detail = run.data;
  return (
    <Page title={title}>
      <p className="-mt-3 text-sm text-muted-foreground">
        The factory&apos;s task <code>{onboarding.data.task.key}</code> sets up the project&apos;s{" "}
        <code>.fact/</code>; the project becomes active once its onboarding PR is merged.
      </p>
      {detail ? (
        <Facts run={detail} />
      ) : (
        <p className="text-sm text-muted-foreground">The onboarding run did not start.</p>
      )}
      <OnboardingActions project={project} run={detail} onAbandoned={onAbandoned} />
      {detail && <Wizard run={detail} onboarding={onboarding.data} />}
    </Page>
  );
}
