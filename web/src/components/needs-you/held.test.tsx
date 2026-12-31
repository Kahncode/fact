import { useQuery } from "@tanstack/react-query";
import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { taskQuery } from "@/api/task-queries";
import { heldNeed } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { TASK } from "@/routes/plan.fixtures";
import { servePlanStart } from "@/test/chat-start";
import { runDetail, step, task } from "@/test/fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A held task's card offers Chat beside Done: a person who would rather discuss the task than do what it asks lands in
// its chat, where nothing starts before their first message (docs/spec/ui-inbox.md, Needs you card).

const KEY = "gh:Kahncode/fact#512";

function serveTask(runs: Schemas["RunOut"][]) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: KEY, state: "needs_human", runs }),
    ),
  );
}

test("Chat on a held task's card starts its chat, releasing nothing", async () => {
  const sent = servePlanStart();
  serveTask([]);
  const { router } = renderWithRouter(<NeedsYou need={heldNeed(KEY)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  // no run: a person's action, Done once done; no run is open, so no Stop
  expect(card).toHaveTextContent(/^Needs human action\./);
  expect(within(card).getByLabelText("Instructions (optional)")).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Done" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: /Stop/ })).toBeNull();
  fireEvent.click(within(card).getByRole("button", { name: "Chat" }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/fact/chats/${encodeURIComponent(KEY)}`);
  expect(sent).toEqual(["Why is this held, and what should I do?"]);
});

test("Chat on a held task's card sends what its field holds in place of the default", async () => {
  const sent = servePlanStart();
  serveTask([]);
  renderWithRouter(<NeedsYou need={heldNeed(KEY)} project="fact" />);

  fireEvent.change(await screen.findByLabelText("Instructions (optional)"), {
    target: { value: " Is the token enough? " },
  });
  fireEvent.click(screen.getByRole("button", { name: "Chat" }));

  await expect.poll(() => sent).toEqual(["Is the token enough?"]);
});

// A task its run held says why when the run's stage ended it (`RunDetail.end`): the stage by its label, out of attempts
// or timed out, and a link to that step on the run page; without one it reads as the notification says.

const HELD_NEED = {
  ...heldNeed(KEY),
  notification_id: 7,
  run_id: "r1",
  held_reason: "the run needs you",
  human_need: "instruction" as const,
};
const MANIFEST = [
  {
    id: "wait_for_ci",
    label: "Wait for CI",
    executor: "github" as const,
    loops_to: null,
    place: "main_path" as const,
    hidden_until_started: false,
  },
];
const CI_STEPS = [1, 2, 3].map((attempt) =>
  step({
    id: `ci${String(attempt)}`,
    stage_id: "wait_for_ci",
    executor: "github",
    attempt,
    outcome: "failed_checks",
  }),
);

function heldRun(end: Schemas["RunEnd"] | null) {
  return runDetail({
    status: "finished",
    outcome: "needs_human",
    manifest: MANIFEST,
    steps: CI_STEPS,
    end,
  });
}

test("A held card names the stage that ended the run and its limit of attempts, and links to the step", async () => {
  const run = heldRun({ stage: "wait_for_ci", attempt: 3, limit: 2, cause: "out_of_attempts" });
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={run} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent(
    "Needs instruction. Wait for CI still not passing after 2 attempts.",
  );
  expect(within(card).getByText("Wait for CI").tagName).toBe("STRONG");
  expect((await openMore(card)).getByRole("link", { name: "Open the step" })).toHaveAttribute(
    "href",
    "/projects/fact/runs/r1?step=ci3",
  );
  // held by a run's end: Reschedule and Chat in view, what to open behind `⋯`; the run ended, so no Stop
  const more = screen.getByRole("dialog", { name: "More actions" });
  const names = (all: Iterable<Element>) =>
    [...all].map((each) => each.textContent).filter(Boolean);
  expect(names(more.querySelectorAll("a, button"))).toEqual(["Open the last run", "Open the step"]);
  const buttons = [...card.querySelectorAll("a, button")].filter((each) => !more.contains(each));
  expect(names(buttons)).toEqual(["Reschedule", "Chat"]);
  expect(within(card).queryByRole("button", { name: /Done|Stop/ })).toBeNull();
});

test("A held card says the stage timed out", async () => {
  const run = heldRun({ stage: "wait_for_ci", attempt: 1, limit: 2, cause: "timed_out" });
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={run} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent("Needs instruction. Wait for CI timed out.");
  expect((await openMore(card)).getByRole("link", { name: "Open the step" })).toHaveAttribute(
    "href",
    "/projects/fact/runs/r1?step=ci1",
  );
});

test("A held card whose run recorded no end reads as its notification says", async () => {
  renderWithRouter(<NeedsYou need={HELD_NEED} project="fact" run={heldRun(null)} />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent("Needs instruction. The run needs you.");
  const more = await openMore(card);
  expect(more.queryByRole("link", { name: "Open the step" })).not.toBeInTheDocument();
  expect(more.getByRole("link", { name: "Open the last run" })).toBeInTheDocument();
});

// A hold no run made reads as its notification says: an untrusted issue's says who made it untrusted and how a
// maintainer releases it, never to do what the task says.

test("a run-less hold's card gives its notification's reason", async () => {
  const body =
    "fact will not run this task: it was opened by @stranger, who is not a maintainer of this repository.";
  renderWithRouter(
    <NeedsYou need={{ ...heldNeed(KEY), notification_id: 9, body }} project="fact" />,
  );
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByText(body)).toBeInTheDocument();
  expect(within(card).queryByText(/Do what the task says/)).toBeNull();
});

// A human task's card (docs/spec/ui-inbox.md, A human task): Done closes it, with no instructions since no run
// follows; Drop and Chat stay, and there is no Reschedule.

/** The task loaded beside the card, as the inbox's item and the task's page load it. */
function TaskLoaded() {
  useQuery(taskQuery("fact", KEY));
  return null;
}

test("A human task's card offers Done, Drop and Chat, and Done sends no instructions", async () => {
  const released: unknown[] = [];
  const detail = {
    ...task({ key: KEY, state: "needs_human", labels: ["type:human", "fact:needs-human"] }),
    body: "Turn on the setting.",
    acceptance_criteria: [],
    needs: null,
    can_benchmark: false,
    runs: [],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/release", async ({ request, response }) => {
      released.push(await request.json());
      return response(200).json({ ...task({ key: KEY }), state: "closed" });
    }),
  );
  renderWithRouter(
    <>
      <NeedsYou need={heldNeed(KEY)} project="fact" />
      <TaskLoaded />
    </>,
  );
  // its own card once the task is loaded
  expect((await openMore()).getByRole("button", { name: "Drop" })).toBeEnabled();
  const card = screen.getByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent(/^Needs human action\./);
  expect(within(card).getByRole("button", { name: "Chat" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: "Reschedule" })).toBeNull();
  expect(within(card).queryByLabelText("Instructions (optional)")).toBeNull();
  fireEvent.click(within(card).getByRole("button", { name: "Done" }));

  await expect.poll(() => released).toEqual([{ instructions: "" }]);
});

// A chat never releases a hold: its card stays while the chat goes, its Chat reading Open chat, which opens the chat
// and starts nothing (docs/spec/ui-inbox.md, A held task).
test("A held task whose chat started keeps its card, and Open chat opens the chat", async () => {
  const planned: string[] = [];
  const chat = runDetail({ id: "p1", task_key: KEY, trigger: "plan", status: "waiting" });
  const detail = {
    ...task({ key: KEY, state: "needs_human", labels: ["fact:needs-human"] }),
    body: "Do it.",
    acceptance_criteria: [],
    needs: null,
    can_benchmark: false,
    runs: [chat],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      planned.push(params.key);
      return response(201).json({
        key: params.key,
        run: { run_id: "p2", project: "fact", workflow_id: "wf", workflow_type: "plan" },
      });
    }),
  );
  const { router } = renderWithRouter(
    <>
      <NeedsYou need={heldNeed(KEY)} project="fact" />
      <TaskLoaded />
    </>,
  );
  const open = await screen.findByRole("button", { name: "Open chat" });

  expect(screen.getByRole("button", { name: "Done" })).toBeEnabled();
  fireEvent.click(open);

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/fact/chats/${encodeURIComponent(KEY)}`);
  expect(planned).toEqual([]);
});

test("Reschedule while the task's chat holds a plan asks to confirm that the plan is discarded", async () => {
  const released: unknown[] = [];
  const plan = {
    key: "proposal",
    output_type: "proposal" as const,
    state: null,
    pushed: false,
    url: null,
  };
  const created = "2026-11-01T00:00:00Z";
  const proposal = { ...plan, data: { create: [{ ref: "a", title: "A" }] }, created_at: created };
  const chat = runDetail({
    id: "p1",
    task_key: KEY,
    trigger: "plan",
    status: "waiting",
    outputs: [{ ...proposal, updated_at: created }],
  });
  const detail = {
    ...task({ key: KEY, state: "needs_human", labels: ["fact:needs-human"] }),
    body: "Do it.",
    acceptance_criteria: [],
    needs: null,
    can_benchmark: false,
    runs: [chat],
  };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/release", async ({ request, response }) => {
      released.push(await request.json());
      return response(200).json(detail);
    }),
  );
  renderWithRouter(
    <>
      <NeedsYou need={HELD_NEED} project="fact" run={heldRun(null)} />
      <TaskLoaded />
    </>,
  );
  await screen.findByRole("button", { name: "Open chat" }); // the task is loaded

  fireEvent.click(screen.getByRole("button", { name: "Reschedule" }));
  const dialog = await screen.findByRole("dialog", { name: "Discard the chat's plan?" });
  expect(released).toEqual([]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Reschedule" }));

  await expect.poll(() => released).toEqual([{ instructions: "" }]);
});
