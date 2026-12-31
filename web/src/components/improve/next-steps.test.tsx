import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ComparisonView } from "@/components/improve/comparison-page";
import { COMPARISON, serveComparison } from "@/components/improve/comparisons.fixtures";
import { PROJECT } from "@/components/improve/improve.fixtures";
import { VIEWER_HINT, type Access } from "@/lib/access";
import { STARTED } from "@/routes/plan.fixtures";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// What opens a comparison's chat (docs/spec/experiments.md, A chat on the results): Chat, and its report's next steps.

const KEY = `fact:${PROJECT}/results-comparison.1.1`;
const REPORT: Schemas["ComparisonReportOut"] = {
  next_step: "run_more",
  best_setup: "tool",
  summary: "One run each decides nothing.",
  run_id: "analysis1",
  recorded_at: "2026-12-10T19:00:00Z",
  ranking: [],
  report: "Two runs.",
};

/** Serve the comparison with its report and `chat`, its open one; return what is sent to it. */
function serveChat(chat: Partial<Schemas["ResultsChat"]> = {}, declared = true) {
  serveComparison({ ...COMPARISON, declared, report: REPORT });
  const sent: string[] = [];
  const about = { project: PROJECT, subject: "comparison", name: "1", title: "tool" } as const;
  server.use(
    http.get("/api/v1/projects/{project}/results-chat", ({ response }) =>
      response(200).json({ ...about, state: "none", ...chat }),
    ),
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      const { message, about: of } = await request.json();
      sent.push(`start on ${String(of?.subject)} ${String(of?.name)}: ${message}`);
      return response(201).json({ key: KEY, run: STARTED });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ request, response }) => {
      sent.push(`go on: ${String((await request.json())?.message)}`);
      return response(201).json({ key: KEY, run: STARTED });
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push(`send: ${(await request.json()).text}`);
      return response(200).json({ run_id: "c1", human_touches: 1, queued: false, replaced: false });
    }),
  );
  return sent;
}

const RUNNING = { key: KEY, state: "running", run_id: "c1" } as const;

test.each([
  ["Chat", {}, ["start on comparison 1: Help me decide what to do with these results."]],
  ["Chat", RUNNING, []],
  ["Run more", {}, ["start on comparison 1: Run more."]],
  ["Run more", RUNNING, ["send: Run more."]],
  ["Ship", { ...RUNNING, state: "draft" as const }, ["go on: Ship this variant: tool."]],
  ["Drop", { ...RUNNING, state: "open_pr" as const }, ["go on: Drop this experiment."]],
])("%s opens the comparison's one chat (%o)", async (name, chat, expected) => {
  const sent = serveChat(chat);
  const { router } = renderWithRouter(
    asSignedIn("write", <ComparisonView project={PROJECT} id={1} />),
  );

  fireEvent.click(await screen.findByRole("button", { name }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/${PROJECT}/chats/${encodeURIComponent(KEY)}`);
  expect(sent).toEqual(expected);
});

const STEPS = /^(Ship|Try on live runs|Run more|Drop)$/;

async function steps(access: Access) {
  renderWithRouter(asSignedIn(access, <ComparisonView project={PROJECT} id={1} />));
  const report = within(await screen.findByRole("region", { name: "Report" }));
  return report.getAllByRole("button", { name: STEPS });
}

test("the step the report recommends is first, and each is a member's", async () => {
  serveChat();
  const [first, ...others] = await steps("write");

  expect(first).toHaveTextContent("Run more");
  expect(others.map((each) => each.textContent)).toEqual(["Ship", "Try on live runs", "Drop"]);
  for (const each of [first, ...others]) expect(each).toBeEnabled();
});

test("a viewer takes no step", async () => {
  serveChat();
  for (const each of await steps("read")) await expectReadOnly(each, VIEWER_HINT);
});

test("no step is offered once the experiment ended", async () => {
  serveChat({}, false);
  for (const each of await steps("admin")) expect(each).toBeDisabled();
});
