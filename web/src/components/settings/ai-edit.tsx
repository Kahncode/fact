import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";

import { editQuery, useStartEdit } from "@/api/edit-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useAllowed } from "@/lib/access";
import { EDIT_CHAT } from "@/lib/chats";

// Settings' AI edit (docs/spec/ui-chats.md, AI edit): an admin's button that starts the project's edit,
// or continues it (a draft resumes, an open PR gets a new session on its branch), then opens its chat, where the agent
// speaks first; a running edit is only opened. Beside it, the project's one edit while there is one: Edit in review:
// PR #n (the PR on GitHub) or Draft edit (its chat). The factory project's Settings have none of it.

/** Why AI edit is off for whoever is not an admin of the project: its tooltip. */
export const AI_EDIT_ADMINS =
  "AI edit is for the project's admins: it changes .fact/, which runs on the factory.";

export function AiEdit({ project }: { project: string }) {
  const { admin } = useAllowed();
  const current = useQuery(editQuery(project)).data;
  const start = useStartEdit(project);
  const navigate = useNavigate();
  const open = () =>
    void navigate({ to: "/projects/$project/chats/$key", params: { project, key: EDIT_CHAT } });
  const button = (
    <Button
      size="sm"
      disabled={!admin}
      pending={start.isPending}
      onClick={() => {
        if (current?.state === "running") open();
        else start.mutateAsync("").then(open, () => undefined);
      }}
    >
      <Icon name="ai" />
      AI edit
    </Button>
  );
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
      {admin ? (
        button
      ) : (
        // A disabled button shows no tooltip of its own: its focusable wrapper carries it.
        <Tooltip content={AI_EDIT_ADMINS}>
          <TooltipTarget>{button}</TooltipTarget>
        </Tooltip>
      )}
      {start.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not start the AI edit: {start.error.message}
        </p>
      )}
    </>
  );
}
