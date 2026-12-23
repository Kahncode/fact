import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useNewChat } from "@/components/chats/use-new-chat";
import { useReadOnly } from "@/lib/access";
import { usePageActions } from "@/lib/page-actions";
import { useShortcuts } from "@/lib/shortcuts";

// New task, the Tasks tab's main action (docs/spec/ui-tasks.md, New task): a new chat, as the Chats tab's New chat
// starts one (`useNewChat`). In fact it opens at `/projects/<project>/chats/new`, where the person's first message
// creates the planning session task (`fact:<project>/plan-<n>`) and starts its run. Nothing starts before that message,
// so the command box may offer it ("New task", on the Tasks tab) and `c` does what the button does.

const LABEL = "New task";

export function NewTask({ project }: { project: string }) {
  const chat = useNewChat(project, LABEL);
  const readOnly = useReadOnly();
  const run = () => {
    chat.start();
  };
  // the command box's "New task": the same as the button, never for a read-only viewer
  usePageActions(readOnly ? [] : [{ id: "tasks:new-task", label: LABEL, run }]);
  useShortcuts("Tasks", [{ keys: ["c"], label: LABEL, run }], !readOnly);
  return <AgentSplitButton label={LABEL} start={chat} />;
}
