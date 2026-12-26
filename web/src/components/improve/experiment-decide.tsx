import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useDecideExperiment } from "@/api/improve-queries";
import { AgentPromptDialog } from "@/components/agent-prompt/agent-prompt-dialog";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import {
  dropExperimentMessage,
  shipVariantMessage,
  type Report,
} from "@/components/agent-prompt/default-messages";
import { PickFirst } from "@/components/agent-prompt/pick-first";
import { useAgentStart, useMainPlace } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { AdminOnly } from "@/components/settings/edit-button";
import { ActionError } from "@/components/ui/action-error";
import { rememberChatPlace, type ChatPlace } from "@/lib/chat-place";
import { shipMessage, dropMessage } from "@/lib/improve";

// What a person decides of an experiment (docs/spec/experiments.md, Experiments), beside what its report recommends:
// Ship and Drop, each an AI edit started with the click on the latest report, an admin's, in fact or with the person's own agent
// (`AgentSplitButton`), whose prompt holds the same.

type Detail = Schemas["ExperimentDetail"];

/** The latest report whole, as Ship's and Drop's prompts hold it. */
function reportOf(experiment: Detail): Report | undefined {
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
  edit: ReturnType<typeof useChatStart>;
}

/** Ship: which variant first, when there are several, wherever it then runs. */
function Ship({ project, experiment, decide, edit }: DecisionProps) {
  const main = useMainPlace(project, "edit");
  const variants = Object.keys(experiment.variants);
  // where it runs, until the variant is picked
  const [picking, setPicking] = useState<ChatPlace>();
  // the variant whose prompt is open
  const [prompt, setPrompt] = useState<string>();
  const ship = (variant: string, place: ChatPlace) => {
    if (place === "your_agent") setPrompt(variant);
    else
      edit.start(
        { chat: "edit", begin: () => decide.mutateAsync({ decision: "ship", variant }) },
        shipVariantMessage(experiment.name, variant, reportOf(experiment)),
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
            size="sm"
            disabled={disabled || !experiment.declared}
            pending={decide.isPending && decide.variables.decision === "ship"}
          />
        </PickFirst>
      )}
    </AdminOnly>
  );
}

function Drop({ project, experiment, decide, edit }: DecisionProps) {
  const drop = useAgentStart({
    label: "Drop",
    project,
    chat: {
      chat: "edit",
      message: dropMessage(experiment.name),
      attached: reportOf(experiment),
    },
    inFact: () => {
      edit.start(
        { chat: "edit", begin: () => decide.mutateAsync({ decision: "drop" }) },
        dropExperimentMessage(experiment.name, reportOf(experiment)),
      );
    },
  });
  return (
    <AdminOnly>
      {(disabled) => (
        <AgentSplitButton
          label="Drop"
          start={drop}
          variant="secondary"
          size="sm"
          disabled={disabled || !experiment.declared}
          pending={decide.isPending && decide.variables.decision === "drop"}
        />
      )}
    </AdminOnly>
  );
}

export function Decide({ project, experiment }: { project: string; experiment: Detail }) {
  const decide = useDecideExperiment(project, experiment.name);
  const edit = useChatStart(project);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Ship project={project} experiment={experiment} decide={decide} edit={edit} />
      <Drop project={project} experiment={experiment} decide={decide} edit={edit} />
      <ActionError error={edit.error} what="start the AI edit" />
    </div>
  );
}
