import { useId } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { ConnectRunner } from "@/components/runners/connect-runner";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Heading } from "@/components/ui/heading";
import { useAllowed } from "@/lib/access";
import type { WizardStage } from "@/lib/onboarding";
import { HARNESS_SECRETS } from "@/lib/runners";

// The onboarding view's Connect a runner step (docs/spec/12-integrations.md, A runner is connected during
// onboarding): while the `connect` gate is open, beside the stage the agents are at, the Connect a runner panel with
// its token made for the pool onboarding connects, and Connect later, which answers the gate so activation never waits
// on a machine. How the machine runs the pool is New project's Where its tasks run: `--type local` without a sandbox.
// Both are an admin's (making a pool token is): anyone else reads that an admin connects it.

type Choices = Schemas["OnboardingChoices"];

export function ConnectStep({
  project,
  runId,
  stage,
  pool,
  choices,
}: {
  project: string;
  runId: string;
  stage: WizardStage;
  /** The pool onboarding connects (`Onboarding.connect_pool`). */
  pool: string;
  choices: Choices | null | undefined;
}) {
  const id = useId();
  const { admin } = useAllowed();
  const answer = useAnswerGate(runId);
  const gateId = stage.step?.outputs?.gate_id;
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-3">
      <Heading level="section" id={id}>
        Connect a runner
      </Heading>
      <p className="text-sm text-muted-foreground">
        Your project runs on your own machine. Set it up now, while fact writes the config.
      </p>
      {!admin ? (
        <p className="text-sm text-muted-foreground">
          A project admin connects the runner from here.
        </p>
      ) : (
        <>
          <ConnectRunner
            project={project}
            pool={pool}
            runType={choices?.runner_pool === "local" ? "local" : "docker"}
            secrets={choices ? [HARNESS_SECRETS[choices.harness]] : []}
          />
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="secondary"
              size="sm"
              writes
              disabled={typeof gateId !== "string"}
              pending={answer.isPending}
              onClick={() => {
                if (typeof gateId === "string") {
                  answer.mutate({ gateId, decision: "approve", note: "" });
                }
              }}
            >
              <Icon name="time" />
              Connect later
            </Button>
            <span className="text-sm text-muted-foreground">
              The project activates without a runner and waits for one.
            </span>
          </div>
          {answer.isError && (
            <ErrorState message={`Could not answer it: ${answer.error.message}`} />
          )}
        </>
      )}
    </section>
  );
}
