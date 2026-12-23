import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import { gateChatQuery } from "@/api/gate-chat-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";

// Chat on every gate's card (docs/spec/ui-inbox.md, Answering a gate): it opens the gate's chat in its project's Chats
// (`/projects/<project>/chats/<key>`), read first to learn where it lives, and starts nothing: the person's first
// message there does. Secondary, the `ai` icon, as on a held task's card; for those who may answer the gate (`writes`).

export function GateChatButton({ runId, gateId }: { runId: string; gateId: string }) {
  const navigate = useNavigate();
  const client = useQueryClient();
  const open = useMutation({
    mutationFn: () => client.query(gateChatQuery(runId, gateId)),
    onSuccess: (chat) =>
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project: chat.project, key: chat.key },
      }),
  });
  return (
    <>
      <Button
        writes
        type="button"
        size="sm"
        variant="secondary"
        pending={open.isPending}
        onClick={() => {
          open.mutate();
        }}
      >
        <Icon name="ai" />
        Chat
      </Button>
      {open.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not open the chat: {open.error.message}
        </p>
      )}
    </>
  );
}
