import { useQuery } from "@tanstack/react-query";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import type { ChatSource } from "@/components/plan/chat-source";
import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { CommitButton, DiscardButton, PauseButton } from "@/components/plan/session-actions";
import { useRestart } from "@/components/plan/use-restart";
import { ActionError } from "@/components/ui/action-error";
import { commitOf } from "@/lib/chat-commit";

// The page of a chat (`ChatPage`) before its first message: a new chat, or one on a task or a gate opened by its link,
// or discarded. Its default message is in the field, editable, and Send starts it. It has no panel, as it holds nothing;
// Discard, Pause and the commit are off until then.

const BEFORE = "Nothing exists before your first message";

export function FirstMessage({ source }: { source: ChatSource }) {
  const { project, restart } = source;
  const choices = useQuery({ ...newChatChoicesQuery(project), enabled: source.offers }).data;
  const { composing, attached, picked, setPicked, type, send } = useRestart(source);
  const pending = restart.isPending;
  const blocked = choices?.blocked; // no runner pool can run it
  const commit = commitOf(
    {
      about: source.about,
      ends: source.ends,
      proposal: undefined,
      written: undefined,
      spec: [],
      fact: [],
      changed: false,
      answer: false,
      asks: false,
    },
    source.taskKey,
    undefined,
    false,
  );
  return (
    <PlanLayout
      about={source.aboutRow}
      header={
        <PlanHeader
          project={project}
          title={source.title}
          crumbs={source.crumbs}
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
          pending={pending ? [{ text: composing, answers: [], files: attached.sent }] : undefined}
          lead={source.lead}
          empty={source.empty && <li>{source.empty}</li>}
        />
      }
      composer={
        <Composer
          commandsOf={source.offers ? project : undefined}
          value={composing}
          attached={attached}
          max={restart.max}
          onChange={type}
          onSend={send}
          canSend={!blocked}
          sending={pending}
          sendPrimary
          placeholder="Message the agent…"
          error={
            blocked ? (
              <p role="status" className="text-sm text-status-failed">
                This chat cannot start: {blocked}.
              </p>
            ) : (
              <ActionError error={restart.error} what="start the session" />
            )
          }
          discard={
            !source.discard.needsPlan && (
              <DiscardButton discard={source.discard} disabled why={BEFORE} />
            )
          }
          pause={<PauseButton disabled why={BEFORE} pending={false} onPause={() => undefined} />}
          model={source.offers ? { choices, picked, onPick: setPicked } : undefined}
          after={commit && <CommitButton commit={commit} onCommit={() => undefined} />}
        />
      }
      panel={undefined}
      tab={{ label: "Plan" }}
    />
  );
}
