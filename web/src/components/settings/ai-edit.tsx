import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { editQuery, useStartEdit } from "@/api/edit-queries";
import { AgentSplitButton } from "@/components/agent-prompt/agent-split-button";
import { useAgentStart } from "@/components/agent-prompt/use-agent-start";
import { Icon } from "@/components/icons";
import { AdminOnly } from "@/components/settings/edit-button";
import { useOpenEdit } from "@/components/settings/use-open-edit";
import { EDIT_CHAT } from "@/lib/chats";

// Settings' AI edit (docs/spec/ui-chats.md, AI edit): an admin's button that starts the project's edit,
// or continues it (a draft resumes, an open PR gets a new session on its branch), then opens its chat, where the agent
// speaks first; a running edit is only opened. With the person's agent, its prompt asks for the same. Beside it, the project's one edit while there is one: Edit in review:
// PR #n (the PR on GitHub) or Draft edit (its chat). The factory project's Settings have none of it.

export function AiEdit({ project }: { project: string }) {
  const current = useQuery(editQuery(project)).data;
  const start = useStartEdit(project);
  const open = useOpenEdit(project);
  const edit = useAgentStart({
    label: "AI edit",
    project,
    chat: { chat: "edit" },
    inFact: () => {
      if (current?.state === "running") open();
      else
        start.mutateAsync("").then(
          () => {
            open();
          },
          () => undefined,
        );
    },
  });
  return (
    <>
      {current?.pr ? (
        <a
          href={current.pr.url}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 text-sm text-sage-ink hover:underline"
        >
          <Icon name="pr" />
          Edit in review: PR #{current.pr.number}
        </a>
      ) : (
        (current?.state === "draft" || current?.state === "running") && (
          <Link
            to="/projects/$project/chats/$key"
            params={{ project, key: EDIT_CHAT }}
            className="text-sm text-sage-ink hover:underline"
          >
            Draft edit
          </Link>
        )
      )}
      <AdminOnly>
        {(disabled) => (
          <AgentSplitButton
            label="AI edit"
            start={edit}
            size="sm"
            disabled={disabled}
            pending={start.isPending}
          />
        )}
      </AdminOnly>
      {start.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not start the AI edit: {start.error.message}
        </p>
      )}
    </>
  );
}
