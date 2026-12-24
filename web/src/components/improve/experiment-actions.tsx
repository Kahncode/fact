import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useAnalyzeExperiment, useDecideExperiment } from "@/api/improve-queries";
import { AgentPromptDialog } from "@/components/agent-prompt/agent-prompt-dialog";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart, useMainPlace } from "@/components/agent-prompt/use-agent-start";
import { PickFirst } from "@/components/agent-prompt/pick-first";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/improve/improve-actions";
import { AdminOnly } from "@/components/settings/edit-button";
import { useOpenEdit } from "@/components/settings/use-open-edit";
import { Button } from "@/components/ui/button";
import { rememberChatPlace, type ChatPlace } from "@/lib/chat-place";
import { shipMessage, stopMessage } from "@/lib/improve";

// An experiment's actions (docs/spec/experiments.md, Experiments): Run on a task; Analyze, which has the
// experiment's scorers score the runs they never did, then starts a run of fact's built-in `analyze`; Ship and Stop, each an AI edit seeded with the latest report, an admin's. The last three run in fact or
// with the person's agent (`AgentSplitButton`), whose prompt holds the same.

type Detail = Schemas["ExperimentDetail"];

/** The latest report whole, as Ship's and Stop's prompts hold it. */
function reportOf(experiment: Detail) {
  const [latest] = experiment.reports;
  if (!latest) return undefined;
  return {
    source: `the latest analysis report, run ${latest.run_id}`,
    text: `${latest.recommendation}, ${latest.confidence}\n\n${latest.summary}\n\n${latest.report}`,
  };
}

interface DecisionProps {
  project: string;
  experiment: Detail;
  decide: ReturnType<typeof useDecideExperiment>;
}

/** Ship: which variant first, when there are several, wherever it then runs. */
function Ship({ project, experiment, decide }: DecisionProps) {
  const openEdit = useOpenEdit(project);
  const main = useMainPlace(project, "edit");
  const variants = Object.keys(experiment.variants);
  // where it runs, until the variant is picked
  const [picking, setPicking] = useState<ChatPlace>();
  // the variant whose prompt is open
  const [prompt, setPrompt] = useState<string>();
  const ship = (variant: string, place: ChatPlace) => {
    if (place === "your_agent") setPrompt(variant);
    else
      decide.mutate(
        { decision: "ship", variant },
        {
          onSuccess: () => {
            openEdit();
          },
        },
      );
  };
  const start = (picked?: ChatPlace) => {
    if (picked) rememberChatPlace(picked);
    const place = picked ?? main.place;
    const [only] = variants;
    if (variants.length === 1 && only !== undefined) ship(only, place);
    else setPicking(picking && !picked ? undefined : place);
  };
  const dialog = prompt !== undefined && (
    <AgentPromptDialog
      title="Ship"
      project={project}
      chat={{
        chat: "edit",
        message: shipMessage(experiment.name, prompt),
        attached: reportOf(experiment),
      }}
      onClose={() => {
        setPrompt(undefined);
      }}
    />
  );
  return (
    <AdminOnly>
      {(disabled) => (
        <PickFirst
          open={picking !== undefined}
          onClose={() => {
            setPicking(undefined);
          }}
          menu="Keep the variant"
          choices={variants}
          empty="No variant."
          onPick={(variant) => {
            ship(variant, picking ?? main.place);
          }}
        >
          <AgentSplitButton
            label="Ship"
            start={{ ...main, start, dialog }}
            variant="secondary"
            disabled={disabled || !experiment.declared}
            pending={decide.isPending && decide.variables.decision === "ship"}
          />
        </PickFirst>
      )}
    </AdminOnly>
  );
}

function Stop({ project, experiment, decide }: DecisionProps) {
  const openEdit = useOpenEdit(project);
  const stop = useAgentStart({
    label: "Stop",
    project,
    chat: {
      chat: "edit",
      message: stopMessage(experiment.name),
      attached: reportOf(experiment),
    },
    inFact: () => {
      decide.mutate(
        { decision: "stop" },
        {
          onSuccess: () => {
            openEdit();
          },
        },
      );
    },
  });
  return (
    <AdminOnly>
      {(disabled) => (
        <AgentSplitButton
          label="Stop"
          start={stop}
          variant="secondary"
          disabled={disabled || !experiment.declared}
          pending={decide.isPending && decide.variables.decision === "stop"}
        />
      )}
    </AdminOnly>
  );
}

/** What Analyze waits for: how many runs are left to score before the analysis, which follows by itself. */
function Scoring({ left }: { left: number }) {
  return (
    <p role="status" className="text-sm text-muted-foreground">
      {left === 0
        ? "Every run is scored."
        : `${String(left)} ${left === 1 ? "run" : "runs"} left to score.`}{" "}
      The analysis starts by itself.
    </p>
  );
}

export function ExperimentActions({
  project,
  experiment,
  onRun,
}: {
  project: string;
  experiment: Detail;
  onRun: () => void;
}) {
  const analyze = useAnalyzeExperiment(project, experiment.name);
  const decide = useDecideExperiment(project, experiment.name);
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
  return (
    <div className="flex flex-col items-start gap-1">
      <div className="flex flex-wrap gap-2">
        <Button writes variant="secondary" disabled={!experiment.declared} onClick={onRun}>
          <Icon name="start" />
          Run on a task
        </Button>
        <AgentSplitButton
          label="Analyze"
          start={analysis}
          variant="secondary"
          pending={analyze.isPending}
          disabled={scoring !== null}
        />
        <Ship project={project} experiment={experiment} decide={decide} />
        <Stop project={project} experiment={experiment} decide={decide} />
      </div>
      <ActionError error={analyze.error} what="start the analysis" />
      <ActionError error={decide.error} what="open AI edit" />
      {scoring !== null && <Scoring left={scoring} />}
      {scoring === null && analyze.data?.run_id && (
        <p role="status" className="text-sm text-muted-foreground">
          Analysis started: its report shows here once recorded.
        </p>
      )}
    </div>
  );
}
