import { useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useAnalyzeExperiment } from "@/api/improve-queries";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { Icon } from "@/components/icons";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";

// An experiment's actions, for its header (docs/spec/experiments.md, Experiments): Analyze, the main one, which has the
// experiment's scorers score the runs they never did, then starts a run of fact's built-in `analyze`, in fact or with
// the person's agent (`AgentSplitButton`); Chat, on its results, beside it; behind `⋯`, Compare, which opens New comparison with the experiment chosen; and Run on a
// task. Ship and Drop are beside the report (`Decide`).

type Detail = Schemas["ExperimentDetail"];

/** What Analyze waits for: how many runs are left to score before the analysis, which follows by itself. */
function scoringText(left: number): string {
  const runs = `${String(left)} ${left === 1 ? "run" : "runs"} left to score.`;
  return `${left === 0 ? "Every run is scored." : runs} The analysis starts by itself.`;
}

/** The actions, and what they say under the header (`notes`, or null). */
export function useExperimentActions({
  project,
  experiment,
  onRun,
}: {
  project: string;
  experiment: Detail;
  onRun: () => void;
}): { actions: ReactNode; second: ReactNode; more: ReactNode; notes: ReactNode } {
  const analyze = useAnalyzeExperiment(project, experiment.name);
  const navigate = useNavigate();
  const scoring = experiment.runs_left_to_score ?? null;
  const analysis = useAgentStart({
    label: "Analyze",
    project,
    chat: {
      chat: "analyze",
      experiment: experiment.name,
      description: experiment.description,
      variants: Object.keys(experiment.variants),
    },
    inFact: () => {
      analyze.mutate();
    },
  });
  const started = scoring === null && analyze.data?.run_id;
  return {
    actions: (
      <AgentSplitButton
        label="Analyze"
        start={analysis}
        pending={analyze.isPending}
        disabled={scoring !== null}
      />
    ),
    second: (
      <ResultsChatButton
        project={project}
        about={{ subject: "experiment", name: experiment.name }}
      />
    ),
    more: (
      <>
        <Button
          writes
          variant="secondary"
          disabled={!experiment.declared}
          onClick={() =>
            void navigate({
              to: "/projects/$project/improve/new-comparison",
              params: { project },
              search: { experiment: experiment.name },
            })
          }
        >
          <Icon name="compare" />
          Compare
        </Button>
        <Button writes variant="secondary" disabled={!experiment.declared} onClick={onRun}>
          <Icon name="start" />
          Run on a task
        </Button>
      </>
    ),
    notes:
      analyze.error || scoring !== null || started ? (
        <>
          <ActionError error={analyze.error} what="start the analysis" />
          {(scoring !== null || started) && (
            <p role="status" className="text-sm text-muted-foreground">
              {scoring !== null
                ? scoringText(scoring)
                : "Analysis started: the report shows here once recorded."}
            </p>
          )}
        </>
      ) : null,
  };
}
