import { screen } from "@testing-library/react";
import { sse } from "msw";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { AgentTurn } from "@/components/plan/agent-turn";
import { runDetail, step } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A turn that ended, read from its step's transcript once it is in view: an earlier session's from its own run.

beforeEach(() => {
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private readonly seen: (entries: { isIntersecting: boolean }[]) => void) {}
      observe() {
        this.seen([{ isIntersecting: true }]);
      }
      disconnect() {
        return undefined;
      }
    },
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const MESSAGE: Schemas["MessageOut"] = {
  id: 2,
  run_id: "r0",
  stage_id: "plan",
  author_type: "fact",
  author: "fact",
  source: "session",
  questions: [],
  answers: [],
  key: "m1",
  files: [],
  files_deleted: false,
  body: "The turn ended failed_error: usage limit reached",
  at: "2026-11-29T08:01:00Z",
};

test("a failed turn says so and links to its step, with what failed in the background beside it", async () => {
  const events = [
    { event: "tool_call", id: "t1", name: "Bash", input: { command: "make" } },
    { event: "tool_result", id: "t1", output: "in background with ID: b1" },
    {
      event: "notice",
      notice_type: "background_task",
      text: "Background task started: build (task b1)",
      background_task: {
        task_id: "b1",
        task_type: "command",
        task_status: "started",
        description: "build",
        tool_call_id: "t1",
      },
    },
    {
      event: "notice",
      notice_type: "background_task",
      text: "Background task failed: build (task b1)",
      background_task: {
        task_id: "b1",
        task_type: "command",
        task_status: "failed",
        description: "build",
        tool_call_id: "t1",
      },
    },
  ];
  const text = events.map((event) => `${JSON.stringify(event)}\n`).join("");
  const started = { stage_id: "plan", started_at: "2026-11-29T08:00:00Z" };
  const later = { stage_id: "plan", started_at: "2026-11-29T08:02:00Z" };
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(
        runDetail({
          id: params.run_id,
          steps: [
            step({ ...started, id: "s1", attempt: 1 }),
            step({ ...later, id: "s2", attempt: 2 }),
          ],
        }),
      ),
    ),
    sse<{ output: string; end: string }>(
      `${window.location.origin}/api/v1/runs/r0/stages/plan/attempts/1/output/transcript/stream`,
      ({ client }) => {
        client.send({ event: "output", data: JSON.stringify({ offset: text.length, text }) });
        client.send({ event: "end", data: "{}" });
      },
    ),
  );
  renderWithRouter(
    <ol>
      <AgentTurn message={MESSAGE} run={runDetail({ id: "r1" })} project="acme" />
    </ol>,
  );

  expect(await screen.findByRole("button", { name: /build/ })).toHaveTextContent("failed");
  expect(screen.getByRole("alert")).toHaveTextContent("Turn failed · usage limit reached");
  expect(screen.getByRole("link", { name: "Open the step" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/r0?step=s1",
  );
});
