import { act, fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Conversation } from "@/components/plan/conversation";
import { LiveTurn } from "@/components/plan/live-turn";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { server } from "@/test/server";

// A running turn on the planning page: the reply (the answer's `reply`, which the harness streams as text deltas) grows
// as the step's text deltas arrive, then the recorded reply takes its place.

const STREAM = `${window.location.origin}/api/v1/runs/r1/stages/plan/attempts/1/output/transcript/stream`;
const ASKED: Schemas["MessageOut"] = {
  id: 1,
  run_id: "r1",
  stage_id: "plan",
  author_type: "person",
  author: "Ada",
  source: "session",
  questions: [],
  answers: [],
  key: "m1",
  files: [],
  files_deleted: false,
  body: "Export items as CSV",
  at: "2026-11-29T08:00:00Z",
};
const REPLY = "**Round 1**\n\n1.1 Which storage? Recommended: Postgres.";
const SESSION: Schemas["SessionStatus"] = {
  stage_id: "plan",
  state: "thinking",
  turns: 0,
  reply: "",
  output: null,
  can_apply: false,
  plan_complete: false,
  can_commit: false,
  joins_turn: false,
  saving: false,
  discussing: false,
};
const TURN = { stage_id: "plan", started_at: "2026-11-29T08:00:01Z" };
const RUN = runDetail({ status: "running", steps: [step({ ...TURN, status: "running" })] });

function line(event: Record<string, unknown>) {
  return `${JSON.stringify(event)}\n`;
}

test("a running turn shows its reply growing as it is written, then the recorded reply in its place", async () => {
  let send: ((text: string) => void) | undefined;
  let offset = 0;
  server.use(
    sse<{ output: string }>(STREAM, ({ client }) => {
      send = (text) => {
        offset += text.length;
        client.send({
          event: "output",
          id: String(offset),
          data: JSON.stringify({ offset, text }),
        });
      };
    }),
  );
  let replied: () => void = () => undefined;
  function Page() {
    const [state, setState] = useState({ run: RUN, session: SESSION, messages: [ASKED] });
    replied = () => {
      setState({
        run: { ...RUN, steps: [step({ ...TURN, status: "finished" })] },
        session: { ...SESSION, state: "waiting", turns: 1, reply: REPLY },
        messages: [
          ASKED,
          {
            ...ASKED,
            id: 2,
            author_type: "agent",
            author: "Plan",
            body: REPLY,
            at: "2026-11-29T08:01:00Z",
          },
        ],
      });
    };
    return <Conversation project="acme" {...state} />;
  }
  renderWithRouter(<Page />);
  expect(await screen.findByText("Thinking…")).toBeInTheDocument();
  await expect.poll(() => send).toBeDefined(); // the step's stream is open
  const write = (text: string) => {
    send?.(text);
  };
  act(() => {
    write(line({ event: "tool_call", id: "t1", name: "Read", input: {} }));
    write(line({ event: "text_delta", text: "**Round 1**\n\n1.1 Which" }));
  });
  expect(await screen.findByText(/1\.1 Which$/)).toBeInTheDocument();
  expect(screen.getByText("Round 1").tagName).toBe("STRONG"); // markdown as it grows
  expect(screen.getByRole("button", { name: /read 1 file/ })).toBeInTheDocument(); // what it did stays, folded

  act(() => {
    write(line({ event: "text_delta", text: " storage? Recommended: Postgres." }));
  });
  expect(await screen.findByText("1.1 Which storage? Recommended: Postgres.")).toBeInTheDocument();

  act(() => {
    // the deltas were the answer's `reply` as it was written: the call that gives the answer ends them
    write(
      line({ event: "tool_call", id: "t2", name: "StructuredOutput", input: { reply: REPLY } }) +
        line({ event: "notice", notice_type: "rate_limit", severity: "warning", text: "Close" }),
    );
  });
  expect(await screen.findByText("Close")).toBeInTheDocument();
  expect(screen.queryByText(/StructuredOutput|other tool/)).not.toBeInTheDocument(); // the answer is no work
  expect(screen.getAllByText("1.1 Which storage? Recommended: Postgres.")).toHaveLength(1); // still there, once

  act(() => {
    replied();
  });
  expect(screen.queryByText("Thinking…")).not.toBeInTheDocument();
  expect(screen.getAllByText("1.1 Which storage? Recommended: Postgres.")).toHaveLength(1); // in its place, once
  expect(screen.getByText("Planner")).toBeInTheDocument();
});

test("a running turn's reply grows by each batch the stream sends", async () => {
  let send: ((text: string) => void) | undefined;
  let offset = 0;
  server.use(
    sse<{ output: string }>(STREAM, ({ client }) => {
      send = (text) => {
        offset += text.length;
        client.send({
          event: "output",
          id: String(offset),
          data: JSON.stringify({ offset, text }),
        });
      };
    }),
  );
  renderWithRouter(
    <ol>
      <LiveTurn run={RUN} stageId="plan" project="acme" />
    </ol>,
  );
  await expect.poll(() => send).toBeDefined();
  const reply = ["Postgres", " keeps", " the rows", " in order."];
  let written = "";
  for (const batch of reply) {
    // one batch of text deltas, as the runner sends them about every 100 ms: shown before the next comes
    act(() => {
      send?.(line({ event: "text_delta", text: batch }));
    });
    written += batch;
    expect(await screen.findByText(written)).toBeInTheDocument();
  }
});

test("a running turn folds its calls, counts the failed ones, and lists what it started in the background", async () => {
  let send: ((text: string) => void) | undefined;
  server.use(
    sse<{ output: string }>(STREAM, ({ client }) => {
      send = (text) => {
        client.send({
          event: "output",
          id: String(text.length),
          data: JSON.stringify({ offset: text.length, text }),
        });
      };
    }),
  );
  renderWithRouter(
    <ol>
      <LiveTurn run={RUN} stageId="plan" project="acme" />
    </ol>,
  );
  await expect.poll(() => send).toBeDefined();

  const bash = (id: string, command: string) =>
    line({ event: "tool_call", id, name: "Bash", input: { command } });
  act(() => {
    send?.(
      bash("t1", "gh run view") +
        line({ event: "tool_result", id: "t1", output: "HTTP 403", is_error: true }) +
        bash("t2", "uv run pytest") +
        line({
          event: "notice",
          notice_type: "background_task",
          text: "Background task started: the suite (task b1)",
          background_task: {
            task_id: "b1",
            task_type: "command",
            task_status: "started",
            description: "the suite",
            tool_call_id: "t2",
          },
        }) +
        line({ event: "tool_result", id: "t2", output: "running in background with ID: b1" }) +
        line({ event: "notice", notice_type: "compaction", text: "Context compacted" }) +
        line({ event: "progress", text: "result 1" }),
    );
  });

  expect(await screen.findByText("Waiting for 1 command…")).toBeInTheDocument(); // only that goes on
  const tasks = screen.getByRole("list", { name: "In the background" });
  fireEvent.click(within(tasks).getByRole("button", { name: /the suite/ }));
  expect(within(tasks).getByText("uv run pytest")).toBeInTheDocument();

  expect(screen.queryByText("Context compacted")).not.toBeInTheDocument(); // news of the session is folded too
  fireEvent.click(screen.getByRole("button", { name: /ran 1 command.*1 failed/ }));
  const did = screen.getByRole("group", { name: "What it did" });
  expect(within(did).getByText("HTTP 403")).toBeInTheDocument();
  expect(within(did).getByText("Context compacted")).toBeInTheDocument();
  expect(within(did).getByRole("link", { name: "Open the step" })).toBeInTheDocument();
});
