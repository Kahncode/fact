import { useNavigate } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { useReadOnly } from "@/lib/access";
import { NEW_CHAT } from "@/lib/chats";
import { usePageActions } from "@/lib/page-actions";
import { useShortcuts } from "@/lib/shortcuts";

// New task, the Tasks tab's main action (docs/spec/11-ui-and-notifications.md, New task): it opens the new chat
// (`/projects/<project>/chats/new`, the Chats tab), where the person's first message creates the planning session task
// (`fact:<project>/plan-<n>`) and starts its run. Nothing starts before that message, so the command box may offer it
// ("New task", on the Tasks tab) and `c` opens it there.

export function NewTask({ project }: { project: string }) {
  const navigate = useNavigate();
  const readOnly = useReadOnly();
  const open = () => {
    void navigate({ to: "/projects/$project/chats/$key", params: { project, key: NEW_CHAT } });
  };
  // the command box's "New task": the same page the button opens, never for a read-only viewer
  usePageActions(readOnly ? [] : [{ id: "tasks:new-task", label: "New task", run: open }]);
  useShortcuts("Tasks", [{ keys: ["c"], label: "New task", run: open }], !readOnly);
  return (
    <Button writes onClick={open}>
      <Icon name="add" />
      New task
    </Button>
  );
}
