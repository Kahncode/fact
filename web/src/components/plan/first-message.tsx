import type { ReactNode } from "react";

import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { DiscardButton, PauseButton } from "@/components/plan/session-actions";
import type { Frame } from "@/components/plan/session-view";
import type { Attachments } from "@/components/plan/use-attachments";
import { ActionError } from "@/components/ui/action-error";
import type { ModelPick } from "@/lib/model-choice";
import { useSessionCopy } from "@/lib/session-variant";

// The session page (`SessionView`) of a chat not started: its frame, an empty conversation and the composer that starts it.

/**
 * A session before its first message (New chat; a task's or a gate's chat opened by its link, or discarded): an empty
 * conversation and a composer whose Send starts the session; Discard, Pause and the commit are off until then.
 */
export function FirstMessage({
  project,
  title,
  crumbs,
  panel,
  panelCount,
  panelName,
  commit,
  value,
  max,
  onChange,
  onSend,
  pending,
  error,
  lead,
  empty,
  placeholder,
  picker,
  attached,
  discard = true,
}: Frame & {
  /** The model picker, after Discard and Pause, when the chat offers choices. */
  picker?: ModelPick;
  /** Whether the session will keep a draft Discard deletes: a gate's chat has none. */
  discard?: boolean;
  value: string;
  attached: Attachments;
  /** The API's longest first message (`LIMITS`), of the call Send makes. */
  max: number;
  onChange: (text: string) => void;
  onSend: (text: string) => void;
  pending: boolean;
  error: Error | null;
  /** The conversation's first row (`Conversation`). */
  lead?: ReactNode;
  /** What the empty conversation says. */
  empty?: ReactNode;
  placeholder: string;
}) {
  const copy = useSessionCopy();
  const before = "Nothing exists before your first message";
  const blocked = picker?.choices?.blocked; // no runner pool can run it
  return (
    <PlanLayout
      header={
        <PlanHeader
          project={project}
          title={title}
          crumbs={crumbs}
          run={undefined}
          session={undefined}
          state={pending ? "answering" : undefined}
        />
      }
      conversation={
        <Conversation
          project={project}
          run={undefined}
          session={undefined}
          messages={[]}
          pending={pending ? [{ text: value, answers: [], files: attached.sent }] : undefined}
          lead={lead}
          empty={empty && <li>{empty}</li>}
        />
      }
      composer={
        <Composer
          project={project}
          value={value}
          attached={attached}
          max={max}
          onChange={onChange}
          onSend={onSend}
          canSend={!blocked}
          sending={pending}
          sendPrimary
          placeholder={placeholder}
          error={
            blocked ? (
              <p role="status" className="text-sm text-status-failed">
                This chat cannot start: {blocked}.
              </p>
            ) : (
              <ActionError error={error} what="start the session" />
            )
          }
          discard={discard && <DiscardButton project={project} taskKey="" disabled why={before} />}
          pause={<PauseButton disabled why={before} pending={false} onPause={() => undefined} />}
          model={picker}
          after={commit}
        />
      }
      panel={panel}
      tab={{ label: panelName ?? copy.panel, count: panelCount }}
    />
  );
}
