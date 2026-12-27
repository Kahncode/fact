import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { editQuery } from "@/api/edit-queries";
import { AI_EDIT } from "@/components/agent-prompt/default-messages";
import { Icon } from "@/components/icons";
import { EditButton } from "@/components/settings/edit-button";
import { EDIT_CHAT } from "@/lib/chats";

// Settings' AI edit (docs/spec/ui-chats.md, AI edit): an admin's button that starts the project's edit
// (`EditButton`), or opens the one it has, going, a draft or in review. Beside it, the project's one edit while there is
// one: Edit in review: PR #n (the PR on GitHub) or Draft edit (its chat).

export function AiEdit({ project }: { project: string }) {
  const current = useQuery(editQuery(project)).data;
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
      <EditButton
        project={project}
        label="AI edit"
        message={AI_EDIT}
        about={{}}
        variant="default"
        size="sm"
      />
    </>
  );
}
