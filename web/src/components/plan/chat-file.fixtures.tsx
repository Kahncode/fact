import type { Schemas } from "@/api/client";
import { AgentTurn } from "@/components/plan/agent-turn";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";

// An agent's reply and its files, for the tests of what a chat's file shows.

type Message = Schemas["MessageOut"];
export const PICTURE = { id: "a1", name: "my chart.png", media_type: "image/png", size: 10 };
export const FILES = "/api/v1/runs/r1/messages/turn%2F1/files";

/** The recorded reply, as the conversation shows it. */
export function turn(fields: Partial<Message>) {
  const message: Message = {
    id: 1,
    run_id: "r1",
    key: "turn/1",
    stage_id: "plan",
    author_type: "agent",
    author: "Plan",
    source: "session",
    questions: [],
    answers: [],
    files: [],
    files_deleted: false,
    body: "",
    at: "2026-11-29T08:01:00Z",
    ...fields,
  };
  return (
    <ol>
      <AgentTurn message={message} run={runDetail({ id: "r1" })} project="acme" />
    </ol>
  );
}

export function reply(fields: Partial<Message>) {
  renderWithRouter(turn(fields));
}
