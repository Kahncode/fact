import { useState } from "react";

import type { Schemas } from "@/api/client";
import { AgentPromptDialog } from "@/components/agent-prompt/agent-prompt-dialog";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import type { ChatSubject } from "@/components/agent-prompt/chat-prompts";
import { DROP_EXPERIMENT, shipVariant } from "@/components/agent-prompt/default-messages";
import { PickFirst } from "@/components/agent-prompt/pick-first";
import { useMainPlace } from "@/components/agent-prompt/use-agent-start";
import { useChatStart } from "@/components/agent-prompt/use-chat-start";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { AdminOnly } from "@/components/settings/edit-button";
import { ActionError } from "@/components/ui/action-error";
import { rememberChatPlace, type ChatPlace } from "@/lib/chat-place";
import { dropMessage, shipMessage } from "@/lib/improve";

// What a person decides of an experiment (docs/spec/experiments.md, Experiments), beside what its report recommends:
// Ship and Drop, an admin's, each opening the experiment's chat with its request sent, in fact or with the person's own
// agent (`AgentSplitButton`), whose prompt holds the latest report.

type Detail = Schemas["ExperimentDetail"];

/** `message` to the person's own agent, with the latest report whole. */
function withReport(experiment: Detail, message: string): ChatSubject {
  const [latest] = experiment.reports;
  return {
    chat: "edit",
    message,
    attached: latest && {
      source: `the latest analysis report, run ${latest.run_id}`,
      text: `${latest.recommendation}, ${latest.confidence}\n\n${latest.summary}\n\n${latest.report}`,
    },
  };
}

/** Ship: which variant first, when there are several, wherever it then runs. */
function Ship({ project, experiment }: { project: string; experiment: Detail }) {
  const chat = useChatStart(project);
  const main = useMainPlace(project, "edit");
  const variants = Object.keys(experiment.variants);
  // where it runs, until the variant is picked
  const [picking, setPicking] = useState<ChatPlace>();
  // the variant whose prompt is open
  const [prompt, setPrompt] = useState<string>();
  const ship = (variant: string, place: ChatPlace) => {
    if (place === "your_agent") setPrompt(variant);
    else
      chat.start(
        { chat: "results", subject: "experiment", name: experiment.name },
        shipVariant(variant),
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
      chat={withReport(experiment, shipMessage(experiment.name, prompt))}
      onClose={() => {
        setPrompt(undefined);
      }}
    />
  );
  return (
    <>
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
              pending={chat.pending}
            />
          </PickFirst>
        )}
      </AdminOnly>
      <ActionError error={chat.error} what="open the chat" />
    </>
  );
}

export function Decide({ project, experiment }: { project: string; experiment: Detail }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Ship project={project} experiment={experiment} />
      <ResultsChatButton
        project={project}
        about={{ subject: "experiment", name: experiment.name }}
        label="Drop"
        message={DROP_EXPERIMENT}
        prompt={withReport(experiment, dropMessage(experiment.name))}
        admins
        size="sm"
        disabled={!experiment.declared}
      />
    </div>
  );
}
