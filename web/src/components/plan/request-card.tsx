import type { Schemas } from "@/api/client";
import { useAnswerRequest } from "@/api/chat-request-queries";
import { Icon } from "@/components/icons";
import { AskSurface } from "@/components/plan/question-options";
import { RequestText } from "@/components/plan/request-text";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { useNarrow } from "@/lib/narrow";

// What the agent needs allowed before it acts in fact, on top of the message field of every chat and before any question
// (docs/spec/ui-chats.md, A request to act; docs/design/components-product.md, Composer): one request at a time, the
// oldest first. Only the person it acts as answers it; the others read whom the chat waits for.

type ChatRequest = Schemas["ChatRequestOut"];

function Answers({ request }: { request: ChatRequest }) {
  const answer = useAnswerRequest(request);
  const narrow = useNarrow();
  const button = (allow: boolean) => ({
    writes: true,
    type: "button" as const,
    size: "sm" as const,
    className: narrow ? "h-11" : undefined,
    disabled: answer.isPending,
    pending: answer.isPending && answer.variables === allow,
    onClick: () => {
      answer.mutate(allow);
    },
  });
  return (
    <>
      <div className="flex flex-wrap justify-end gap-2 pt-1">
        <Button {...button(false)} variant="tertiary">
          Deny
        </Button>
        <Button {...button(true)}>
          <Icon name="approve" />
          {request.level === "easy" ? "Allow in this chat" : "Allow"}
        </Button>
      </div>
      <ActionError error={answer.error} className="px-1" />
    </>
  );
}

export function RequestCard({ asks }: { asks: readonly ChatRequest[] }) {
  const [request] = asks;
  if (!request) return null;
  return (
    <AskSurface label="The agent asks to act">
      <div className="flex items-start gap-1 px-1 pb-1 text-sm">
        <Icon name="approve" className="mt-0.5" />
        <p aria-live="polite" className="min-w-0 flex-1 font-medium wrap-anywhere">
          <RequestText text={request.ask} object={request.object} />?
        </p>
        {asks.length > 1 && (
          <span className="mx-1 font-mono text-xs leading-5 whitespace-nowrap text-muted-foreground">
            1 of {asks.length}
          </span>
        )}
      </div>
      {request.detail && (
        <p className="px-1 text-sm wrap-anywhere text-muted-foreground">{request.detail}</p>
      )}
      {request.mine ? (
        // keyed apart: the next request starts with neither the last one's error nor its spinner
        <Answers key={request.id} request={request} />
      ) : (
        <p className="px-1 text-sm text-muted-foreground">This chat waits for {request.person}</p>
      )}
    </AskSurface>
  );
}
