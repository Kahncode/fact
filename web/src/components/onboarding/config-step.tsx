import type { Onboarding } from "@/api/onboarding-queries";
import { useCheckAgain } from "@/api/onboarding-queries";
import { AgentPrompt } from "@/components/agent-prompt/agent-prompt";
import { Icon } from "@/components/icons";
import { fixPrompt, setupPrompt } from "@/components/onboarding/setup-prompt";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { StatusDot } from "@/components/ui/status-dot";

// The config step, open until the home's `.fact/project.yaml` reads (docs/spec/onboarding.md, What the page shows):
// what is wrong with the last one pushed, if anything; the prompt for the person's agent (the fix's when one is wrong);
// then that fact waits for it, with Check again where no webhook tells the page of a push. A home fact could not read
// (GitHub failed, the App is not there) says so and keeps the setup prompt: nothing is known to be wrong in `.fact/`.

export function ConfigStep({ onboarding }: { onboarding: Onboarding }) {
  const check = useCheckAgain(onboarding.project);
  const problem = onboarding.config_problem;
  const prompt = problem ? fixPrompt(onboarding, problem) : setupPrompt(onboarding);
  return (
    <>
      {onboarding.access_problem && (
        <Callout tone="error" role="alert">
          <span className="font-semibold">
            fact could not read <span className="font-mono">{onboarding.home}</span> on GitHub.
          </span>{" "}
          {onboarding.access_problem}
        </Callout>
      )}
      {problem && (
        <Callout tone="error" role="alert">
          <span className="font-semibold">
            The <span className="font-mono">.fact/project.yaml</span> on{" "}
            <span className="font-mono">{onboarding.default_branch}</span> does not read.
          </span>{" "}
          {problem} Give your agent this prompt to fix it.
        </Callout>
      )}
      <AgentPrompt repository={onboarding.home} prompt={prompt} />
      <div className="flex flex-wrap items-center gap-3" role="status">
        <span className="flex items-center gap-2 text-sm text-ink-muted">
          <StatusDot status="running" pulse />
          <span>
            Waiting for <span className="font-mono">.fact/</span> on{" "}
            <span className="font-mono">{onboarding.default_branch}</span>
          </span>
        </span>
        {(!onboarding.webhooks || onboarding.access_problem) && (
          <Button
            writes
            type="button"
            size="sm"
            variant="secondary"
            pending={check.isPending}
            onClick={() => {
              check.mutate();
            }}
          >
            <Icon name="sync" />
            Check again
          </Button>
        )}
      </div>
      {check.error && (
        <p role="alert" className="text-sm text-status-failed">
          Could not check again: {check.error.message}
        </p>
      )}
    </>
  );
}
