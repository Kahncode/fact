import { useQuery } from "@tanstack/react-query";

import { projectQuery, runQuery, versionQuery } from "@/api/queries";
import { taskQuery } from "@/api/task-queries";
import { AgentPrompt } from "@/components/agent-prompt/agent-prompt";
import { chatPrompt, type ChatSubject } from "@/components/agent-prompt/chat-prompts";
import type { PromptFacts } from "@/components/agent-prompt/prompt-parts";
import { ErrorState, Loading } from "@/components/states";
import { Callout } from "@/components/ui/callout";
import { Dialog } from "@/components/ui/dialog";

// What With your agent opens (docs/spec/ui-chats.md, In fact or with your agent): the chat's prompt to copy, in place.
// It reads what the prompt is written from as it opens, so a button on a card loads nothing for it.

/**
 * The prompt's facts, once all are read. What the chat is about must read: an error, never a prompt without it. A
 * gate's task is context: when it cannot be read, the prompt names it alone.
 */
function usePromptFacts(project: string, chat: ChatSubject) {
  const detail = useQuery(projectQuery(project));
  const version = useQuery(versionQuery);
  const runId = chat.chat === "gate" ? chat.runId : undefined;
  const run = useQuery({ ...runQuery(runId ?? ""), enabled: runId !== undefined });
  const taskKey = chat.chat === "task" ? chat.taskKey : (run.data?.task_key ?? undefined);
  const task = useQuery({ ...taskQuery(project, taskKey ?? ""), enabled: taskKey !== undefined });
  const needed = [
    detail,
    version,
    ...(runId ? [run] : []),
    ...(chat.chat === "task" ? [task] : []),
  ];
  const failed = needed.filter((query) => query.isError && !query.data);
  const ready =
    detail.data &&
    version.data &&
    needed.every((query) => query.data) &&
    !(taskKey && task.isPending);
  const facts: PromptFacts | undefined = ready
    ? { project: detail.data, version: version.data, task: task.data, run: run.data }
    : undefined;
  return {
    facts,
    error: failed[0]?.error,
    retry: () => {
      for (const query of failed) void query.refetch();
    },
  };
}

export function AgentPromptDialog({
  title,
  project,
  chat,
  why,
  onClose,
}: {
  /** The button's own label: "New chat", "Fix with AI". */
  title: string;
  project: string;
  chat: ChatSubject;
  /** Why fact cannot run the chat, when the prompt is the only way: the title is then the button's label alone. */
  why?: string | undefined;
  onClose: () => void;
}) {
  const { facts, error, retry } = usePromptFacts(project, chat);
  return (
    <Dialog
      title={why ? title : `${title} with your agent`}
      onClose={onClose}
      className="max-w-2xl"
    >
      {why && (
        <Callout tone="attention">{`${why} Here is the prompt for your own agent instead.`}</Callout>
      )}
      {error ? (
        <ErrorState message={`Could not write the prompt: ${error.message}.`} onRetry={retry} />
      ) : facts ? (
        <AgentPrompt repository={facts.project.home_repo} prompt={chatPrompt(facts, chat)} />
      ) : (
        <Loading label="Writing the prompt…" />
      )}
      <p className="text-xs text-muted-foreground">
        fact runs nothing for this chat and records nothing of it.
      </p>
    </Dialog>
  );
}
