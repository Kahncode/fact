import { LIMITS } from "@/api/limits";
import type { GateButton, GateSend } from "@/components/gate-chat/gate-send";
import { Icon } from "@/components/icons";
import { ActionRow } from "@/components/plan/action-row";
import { WhyOff } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { ANSWER_WORDS } from "@/lib/chat-commit";
import { GATE_NOTE_MAX } from "@/lib/gate-note";
import { overLimit } from "@/lib/limits";
import type { ActionStep } from "@/lib/session-action";

// The composer's buttons that send a gate's chat's answer (`gate-send`), and the click as a row of the conversation.

function whyNot(button: GateButton, text: string): string | undefined {
  const max = button.send === "stop" ? LIMITS.StopIn.reason : GATE_NOTE_MAX;
  if (overLimit(text, max)) return "The text is too long";
  return text.trim() ? undefined : button.needsText;
}

export function GateButtons({
  buttons,
  text,
  why,
  request,
  size,
}: {
  buttons: GateButton[];
  /** What the panel shows, sent with the click. */
  text: string;
  /** Why none may be clicked now. */
  why: string | undefined;
  request: GateSend;
  size?: "sm" | undefined;
}) {
  const shown = buttons.map((button) => {
    const off = why ?? whyNot(button, text);
    return (
      <WhyOff key={button.send} why={off}>
        <Button
          writes
          type="button"
          size={size}
          variant={button.variant}
          disabled={off !== undefined || request.isPending}
          pending={request.isPending && request.sent?.button.send === button.send}
          onClick={() => {
            request.send(button, text);
          }}
        >
          <Icon name={button.icon} />
          {button.label}
        </Button>
      </WhyOff>
    );
  });
  if (buttons.length < 2) return shown;
  // on a narrow window a choice's two buttons have a row of their own, after the bar's others
  return (
    <div className="contents max-lg:order-1 max-lg:flex max-lg:basis-full max-lg:justify-end max-lg:gap-2">
      {shown}
    </div>
  );
}

/** The click as a row of the conversation: sending, failed with Try again, or sent. */
export function GateRow({ request }: { request: GateSend }) {
  const { sent } = request;
  if (!sent) return null;
  const outcome = request.isPending ? "running" : request.error ? "failed" : "done";
  const state = { running: "running", failed: "failed", done: "passed" } as const;
  const step: ActionStep = {
    step_id: "answer",
    label: sent.button.send === "stop" ? sent.button.label : "Send the answer to the gate",
    state: state[outcome],
    started_at: new Date(sent.at).toISOString(),
    error: request.error?.message ?? null,
  };
  return (
    <ActionRow
      outcome={outcome}
      words={ANSWER_WORDS}
      steps={[step]}
      onRetry={() => {
        request.send(sent.button, sent.text);
      }}
      retrying={request.isPending}
    />
  );
}
