import type { Schemas } from "@/api/client";
import { NoticeRow } from "@/components/output/notice-row";
import type { TimedRow } from "@/components/plan/conversation";
import { RequestText } from "@/components/plan/request-text";

// What an agent was allowed, denied or did in fact, as rows of the conversation (docs/spec/chat-access.md, How it asks).

type ChatRequest = Schemas["ChatRequestOut"];

/** How it stands, after its words: "allowed by you", "denied by ada". */
function outcomeOf({ state, allowed_by, mine, person }: ChatRequest): string {
  const who = mine ? "you" : person;
  if (state === "denied") return `denied by ${who}`;
  const allowed = `allowed by ${allowed_by === "allow_all" ? "Allow all actions" : who}`;
  return state === "failed" ? `${allowed}, but it failed` : allowed;
}

/** The requests answered or done, each a row of the conversation at its time. */
export function requestRows(acts: readonly ChatRequest[]): TimedRow[] {
  return acts.map((act) => ({
    at: act.at,
    key: `request:${act.id}`,
    node: (
      <li>
        <NoticeRow
          notice={{ noticeType: "compaction", severity: "info", text: "", nativeType: undefined }}
          glyph={null}
          className="py-0"
        >
          <RequestText text={act.state === "done" ? act.done : act.ask} object={act.object} /> ·{" "}
          {outcomeOf(act)}
        </NoticeRow>
      </li>
    ),
  }));
}
