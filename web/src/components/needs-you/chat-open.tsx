import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DiscardDraftButton } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";

// A forgotten chat's card (`chat_open`, docs/spec/ui-inbox.md, Needs you card): a chat nobody wrote in for 24 hours
// keeps a ready task from starting. Open chat goes back to it; Discard chat deletes its draft, once confirmed
// (`DiscardDraftButton`), which settles the chat and lets the scheduler start the task. The card leaves by itself once
// someone writes in the chat, the chat is settled, or the task starts or is no longer ready.

const WHY =
  "Nobody wrote in this chat for 24 hours, and the task does not start while it is open. Open the chat to go on, or discard it so the task can start.";

export function ChatOpenCard({ project, taskKey }: { project: string; taskKey: string }) {
  return (
    <NeedsYouCard
      reason={WHY}
      more={
        <DiscardDraftButton project={project} taskKey={taskKey} label="Discard chat" size="sm" />
      }
    >
      <Button size="sm" asChild>
        <Link to="/projects/$project/chats/$key" params={{ project, key: taskKey }}>
          <Icon name="ai" />
          Open chat
        </Link>
      </Button>
    </NeedsYouCard>
  );
}
