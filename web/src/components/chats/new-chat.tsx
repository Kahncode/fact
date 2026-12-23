import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { projectProblemsQuery, projectsQuery } from "@/api/queries";
import { AgentPromptDialog } from "@/components/agent-prompt/agent-prompt-dialog";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { noRunner } from "@/components/agent-prompt/chat-off";
import { PickFirst } from "@/components/agent-prompt/pick-first";
import { NEW_CHAT_LABEL as LABEL, useNewChat, useOpenNew } from "@/components/chats/use-new-chat";
import { allowed, useReadOnly } from "@/lib/access";
import { rememberChatPlace, useChatPlace, type ChatPlace } from "@/lib/chat-place";
import { FACTORY_PROJECT } from "@/lib/factory";
import { useShortcuts } from "@/lib/shortcuts";

// New chat (docs/spec/ui-chats.md, Chats): in fact it opens an empty chat in the project, where the first message
// creates the session (nothing exists before it, as New task); with the person's agent, its planning prompt. On Home it
// first asks which project, among the active ones the person may write. `c` does what the button does.

/** A project's New chat. `shortcut`: the Chats tab's own, which `c` presses. */
export function NewChatButton({
  project,
  shortcut = false,
  size = "sm",
}: {
  project: string;
  shortcut?: boolean;
  size?: "default" | "sm";
}) {
  const chat = useNewChat(project);
  const readOnly = useReadOnly();
  useShortcuts(
    "Chats",
    [
      {
        keys: ["c"],
        label: LABEL,
        run: () => {
          chat.start();
        },
      },
    ],
    shortcut && !readOnly,
  );
  return <AgentSplitButton label={LABEL} start={chat} size={size} variant="secondary" />;
}

/** Home's New chat: which project first, then its chat. */
export function NewChatPicker() {
  const open = useOpenNew();
  const client = useQueryClient();
  const projects = useQuery(projectsQuery);
  const place = useChatPlace();
  // the place the arrow's menu picked, until the project is
  const [picking, setPicking] = useState<{ place: ChatPlace }>();
  const [prompt, setPrompt] = useState<{ project: string; why?: string }>();
  const start = (picked?: ChatPlace) => {
    if (picked) rememberChatPlace(picked);
    setPicking(picking && !picked ? undefined : { place: picked ?? place });
  };
  useShortcuts("Chats", [
    {
      keys: ["c"],
      label: LABEL,
      run: () => {
        setPicking({ place });
      },
    },
  ]);
  const writable = (projects.data ?? []).filter(
    (project) =>
      project.status === "active" &&
      allowed({ access: project.access, signedIn: true }).write &&
      project.name !== FACTORY_PROJECT,
  );
  // whether fact can run it is known once the project is: without a runner, the prompt opens, saying why
  const pick = async (project: string) => {
    if (picking?.place === "your_agent") {
      setPrompt({ project });
      return;
    }
    const why = noRunner(await client.query(projectProblemsQuery(project)).catch(() => undefined));
    if (why) setPrompt({ project, why });
    else open(project);
  };
  return (
    <>
      <PickFirst
        open={picking !== undefined}
        onClose={() => {
          setPicking(undefined);
        }}
        menu="Which project?"
        choices={writable.map((project) => project.name)}
        empty="No project you may write."
        onPick={(project) => void pick(project)}
      >
        <AgentSplitButton
          label={LABEL}
          start={{ place, off: undefined, start }}
          size="sm"
          variant="secondary"
        />
      </PickFirst>
      {prompt && (
        <AgentPromptDialog
          title={LABEL}
          project={prompt.project}
          chat={{ chat: "plan" }}
          why={prompt.why && `${prompt.why} Here is the prompt for your own agent instead.`}
          onClose={() => {
            setPrompt(undefined);
          }}
        />
      )}
    </>
  );
}
