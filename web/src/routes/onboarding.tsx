import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { onboardingQuery, type Onboarding } from "@/api/onboarding-queries";
import { AbandonButton } from "@/components/onboarding/abandon";
import { ConfigStep } from "@/components/onboarding/config-step";
import { OnboardingSteps, type OnboardingStep } from "@/components/onboarding/onboarding-steps";
import { useRunnerConnected } from "@/components/onboarding/runner-connected";
import { RunnerStep } from "@/components/onboarding/runner-step";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { useAllowed } from "@/lib/access";

// `/projects/<project>/onboarding` (docs/spec/onboarding.md, What the page shows): the first page a new project's person
// sees, a checklist that ticks itself, one step open at a time. The GitHub App reached the home at creation; then the
// home's `.fact/project.yaml` must read, written by the person's own agent from the prompt the page gives; then a
// runner connects. A home that already reads opens on the runner step. Nothing of fact's insides is named: no run,
// stage, log or cost.

function steps(onboarding: Onboarding, connected: boolean): OnboardingStep[] {
  const live = onboarding.status === "active";
  const branch = <span className="font-mono">{onboarding.default_branch}</span>;
  return [
    {
      id: "app",
      state: "done",
      title: (
        <>
          fact reaches <span className="font-mono">{onboarding.home}</span>
        </>
      ),
    },
    {
      id: "config",
      state: live ? "done" : "open",
      title: (
        <>
          <span className="font-mono">.fact/project.yaml</span> reads on {branch}
        </>
      ),
      body: <ConfigStep onboarding={onboarding} />,
    },
    {
      id: "runner",
      state: !live ? "todo" : connected ? "done" : "open",
      unfolded: live,
      title: "Connect a runner",
      body: <RunnerStep project={onboarding.project} />,
    },
  ];
}

function Checklist({
  onboarding,
  onAbandoned,
}: {
  onboarding: Onboarding;
  onAbandoned: () => Promise<void>;
}) {
  const { admin } = useAllowed();
  const live = onboarding.status === "active";
  const connected = useRunnerConnected(onboarding.project, live);
  return (
    <>
      <OnboardingSteps steps={steps(onboarding, connected)} />
      {!live && admin && <AbandonButton project={onboarding.project} onAbandoned={onAbandoned} />}
    </>
  );
}

export function OnboardingPage({
  project,
  onAbandoned,
}: {
  project: string;
  onAbandoned: () => Promise<void>;
}) {
  const client = useQueryClient();
  const { admin } = useAllowed();
  const onboarding = useQuery(onboardingQuery(project));
  const live = onboarding.data?.status === "active";
  // the rest of the app learns it too: the header's tabs, the project's other pages
  useEffect(() => {
    if (live) void client.invalidateQueries({ queryKey: ["projects"], exact: true });
  }, [live, client]);
  return (
    <Page
      title={live ? `${project} is live` : `Set up ${project}`}
      subtitle={live && admin ? "Connect a runner, and fact starts on its tasks." : undefined}
      width="narrow"
    >
      {onboarding.isPending ? (
        <Loading label="Loading the setup…" size="page" />
      ) : onboarding.isError ? (
        <ErrorState
          message="Could not load the setup"
          error={onboarding.error}
          onRetry={() => void onboarding.refetch()}
        />
      ) : (
        <Checklist onboarding={onboarding.data} onAbandoned={onAbandoned} />
      )}
    </Page>
  );
}
