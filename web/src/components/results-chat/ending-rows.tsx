import type { Schemas } from "@/api/client";
import type { ResultsChat } from "@/api/results-chat-queries";
import { ActionRow } from "@/components/plan/action-row";
import type { TimedRow } from "@/components/plan/conversation";
import { SubjectLink } from "@/components/results-chat/subject-link";
import { ANSWER_WORDS } from "@/lib/chat-commit";
import { ENDINGS } from "@/lib/results-chat";

// The ending the person took, as a row of the conversation at its time: the agent was told to go on, or the runs it
// queued and where they are.

type Message = Schemas["MessageOut"];

function row(chat: ResultsChat, message: Message): TimedRow {
  const { taken } = chat;
  const starts = taken && !ENDINGS[taken.name].changes ? taken : undefined;
  const step = { step_id: "ending", state: "passed" as const, label: "Told the agent to go on" };
  const where =
    starts?.comparison != null
      ? ({ subject: "comparison", name: String(starts.comparison) } as const)
      : chat;
  return {
    at: message.at,
    key: `ending:${String(message.id)}`,
    node: (
      <ActionRow
        outcome="done"
        words={{ ...ANSWER_WORDS, done: starts ? ENDINGS[starts.name].label : message.body }}
        steps={[step]}
        said={
          starts && (
            <>
              {message.body}:{" "}
              <SubjectLink project={chat.project} about={where}>
                {where.subject === "comparison" ? "open the comparison" : "open the benchmark task"}
              </SubjectLink>
            </>
          )
        }
      />
    ),
  };
}

/** The conversation without the endings taken, and those as its rows. */
export function endingRows(chat: ResultsChat, messages: readonly Message[]) {
  const ending = (message: Message) => message.source === "ending";
  return {
    messages: messages.filter((message) => !ending(message)),
    rows: messages.filter(ending).map((message) => row(chat, message)),
  };
}
