import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Inbox } from "@/components/inbox/inbox";
import { notification, runDetail, step, task } from "@/test/fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

type Item = Schemas["NotificationOut"];

const STEP = step({ run_id: "r1", stage_id: "checks", executor: "shell" });
const TASK = task({
  key: "gh:Kahncode/fact#30",
  id: "30",
  title: "Plan the login",
  priority: "high",
  effective_priority: "high",
});

function OpenInbox({ item, controls }: { item?: number; controls?: "sidebar" }) {
  const [selected, setSelected] = useState<number | undefined>(item);
  return <Inbox project="demo" selected={selected} onSelect={setSelected} controls={controls} />;
}

// The items marked read, in order (`serve` empties it).
const reads: number[] = [];

// An API holding `items`: lists and counts them by the filters the inbox sends, and records what is posted.
function serve(items: Item[]) {
  reads.length = 0;
  const posted: { path: string; body?: unknown }[] = [];
  const shown = (query: URLSearchParams) =>
    items.filter(
      (item) =>
        (query.get("resolved") === "all" ||
          (item.resolved_at === null) === (query.get("resolved") !== "true")) &&
        (!query.get("notification_type") ||
          item.notification_type === query.get("notification_type")),
    );
  const set = (id: number, fields: Partial<Item>) => {
    const at = items.findIndex((item) => item.id === id);
    const changed = { ...notification({ id }), ...items[at], ...fields };
    items[at] = changed;
    return changed;
  };
  const page = (request: Request) => {
    const query = new URL(request.url).searchParams;
    const found = shown(query);
    return { items: query.get("limit") === "0" ? [] : found, count: found.length };
  };
  const one = (id: number) => items.find((item) => item.id === id) ?? notification({ id });
  server.use(
    // every project's (Home), and one project's under it (a project's tab)
    http.get("/api/v1/notifications", ({ request, response }) => response(200).json(page(request))),
    http.get("/api/v1/projects/{project}/notifications", ({ request, response }) =>
      response(200).json(page(request)),
    ),
    http.get("/api/v1/notifications/{notification_id}", ({ params, response }) =>
      response(200).json(one(Number(params.notification_id))),
    ),
    http.get("/api/v1/projects/{project}/notifications/{notification_id}", ({ params, response }) =>
      response(200).json(one(Number(params.notification_id))),
    ),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        {
          id: 1,
          name: "demo",
          home_repo: "Kahncode/fact",
          status: "active",
          path: null,
          paused: false,
          repositories: [],
          held: [],
          visibility: "private",
          access: "write",
          open_runs: 0,
        },
      ]),
    ),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(runDetail({ id: params.run_id })),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([TASK])),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({
        ...TASK,
        body: "The plan.",
        acceptance_criteria: [],
        runs: [],
        needs: null,
      }),
    ),
    http.post("/api/v1/notifications/{notification_id}/read", ({ params, response }) => {
      reads.push(Number(params.notification_id));
      return response(200).json(
        set(Number(params.notification_id), { read_at: "2026-11-29T10:00:00Z" }),
      );
    }),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      posted.push({ path: `gate ${params.run_id} ${params.gate_id}`, body: await request.json() });
      set(1, { resolved_at: "2026-11-29T10:00:00Z" }); // the run recorded the answer
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
  return posted;
}

const unresolvedList = () => screen.findByRole("list", { name: "Items" });

test("answering a question from the side pane sends the answer, and the gate leaves the inbox", async () => {
  const posted = serve([
    notification({ id: 1, human_need: "instruction", created_at: new Date().toISOString() }),
  ]);
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByRole("button", { name: "All 1" })).toBeInTheDocument();
  fireEvent.click(
    await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(within(pane).queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
  fireEvent.change(within(pane).getByLabelText("Your answer"), { target: { value: "go ahead" } });
  fireEvent.click(within(pane).getByRole("button", { name: /Answer/ }));

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(posted).toEqual([
    { path: "gate r1 needs_human-1", body: { decision: "approve", note: "go ahead" } },
  ]);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

// FastAPI's answer to a request that does not validate: a list of problems, each with its field and limit.
const NOTE_TOO_LONG = {
  detail: [
    {
      loc: ["body", "note"],
      msg: "String should have at most 4000 characters",
      type: "string_too_long",
      ctx: { max_length: 4000 },
    },
  ],
};

test("a gate's answer the API refuses as not valid says which field and why", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  server.use(
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", ({ response }) =>
      // the schema types `ctx` as empty: Pydantic fills it all the same
      response.untyped(HttpResponse.json(NOTE_TOO_LONG, { status: 422 })),
    ),
  );
  renderWithRouter(<OpenInbox />);

  fireEvent.click(
    await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(within(pane).getByRole("button", { name: /Reject/ }));

  expect(await within(pane).findByText(/note: at most 4000 characters/)).toBeInTheDocument();
});

// A gate asking no need (onboarding's `review`, checks out of fixes) keeps Approve and Reject.
test("the keyboard opens the highlighted item and rejects a gate asking no need", async () => {
  const posted = serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);
  await unresolvedList();

  fireEvent.keyDown(document, { key: "j" });
  fireEvent.keyDown(document, { key: "Enter" });
  await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.keyDown(document, { key: "x" });

  await expect
    .poll(() => posted)
    .toEqual([{ path: "gate r1 needs_human-1", body: { decision: "reject", note: "" } }]);
});

// An agent's action gate: the steps with a hand, Done (optional instructions) and Stop; `a` is Done, `x` opens Stop's
// form, which asks why as on the run's page.
test("an action gate is Done with its instructions, and the keyboard opens its Stop", async () => {
  const posted = serve([
    notification({
      id: 1,
      human_need: "action",
      body: "needs_human needs you to act: Add the deploy key.\n\nApprove or reject it in the inbox.",
      created_at: new Date().toISOString(),
    }),
  ]);
  server.use(
    http.post("/api/v1/runs/{run_id}/stop", async ({ params, request, response }) => {
      posted.push({ path: `stop ${params.run_id}`, body: await request.json() });
      return response(202).json({ run_id: params.run_id, human_touches: 1, hold_error: "" });
    }),
  );
  renderWithRouter(<OpenInbox item={1} />);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  const card = within(pane).getByRole("region", { name: "Needs you" });

  expect(card).toHaveTextContent(/^Needs human action\. Do this, then choose Done\./);
  expect(card).toHaveTextContent("Add the deploy key.");
  expect(within(card).queryByRole("button", { name: /Approve|Reject/ })).toBeNull();
  fireEvent.keyDown(document, { key: "x" });
  const stop = await within(card).findByRole("form", { name: "Stop run" });
  fireEvent.change(within(stop).getByRole("textbox"), { target: { value: "not now" } });
  fireEvent.click(within(stop).getByRole("button", { name: "Stop run" }));
  await expect
    .poll(() => posted)
    .toEqual([{ path: "stop r1", body: { reason: "not now", force: false } }]);

  fireEvent.change(within(card).getByLabelText("Instructions (optional)"), {
    target: { value: " The key is in. " },
  });
  fireEvent.keyDown(document, { key: "a" });
  await expect
    .poll(() => posted.at(-1))
    .toEqual({
      path: "gate r1 needs_human-1",
      body: { decision: "approve", note: "The key is in." },
    });
});

test("a failed run only informs: its failed step, no new run, no dismiss, and read it leaves", async () => {
  const failed = notification({
    id: 2,
    notification_type: "run_failed",
    severity: "error",
    title: "gh:Kahncode/fact#30 failed",
    dedupe_key: "r1:run_failed",
    created_at: new Date().toISOString(),
  });
  serve([failed]);
  const steps = [
    runDetail({}).steps,
    { ...STEP, id: "s1", outcome: "passed" },
    { ...STEP, id: "s2", outcome: "failed_checks" },
  ].flat();
  const read: number[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({ steps }))),
    http.post("/api/v1/notifications/{notification_id}/read", ({ params, response }) => {
      read.push(Number(params.notification_id));
      // it only informs: the API resolves it as it is read
      Object.assign(failed, {
        read_at: "2026-11-29T10:00:00Z",
        resolved_at: "2026-11-29T10:00:00Z",
      });
      return response(200).json({ ...failed });
    }),
  );
  renderWithRouter(<OpenInbox />);

  fireEvent.click(
    await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(await within(pane).findByRole("link", { name: /^Run/ })).toHaveAttribute(
    "href",
    "/projects/demo/runs/r1?step=s2",
  );
  expect(within(pane).queryByRole("region", { name: "Needs you" })).toBeNull(); // it asks nothing
  expect(within(pane).queryByRole("button", { name: /Run/ })).toBeNull(); // the scheduler retries it
  expect(within(pane).queryByRole("button", { name: /Resolve|Undo/ })).toBeNull();
  await expect.poll(() => read).toContain(2); // opened is read, and the API resolves it
  // it left the list, but stays open to be read until another is opened
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.getByRole("complementary", { name: "Inbox item" })).toBeInTheDocument();
});

test("a scrubbed secret only informs: its type and where, no answer, and read it leaves", async () => {
  const scrubbed = notification({
    id: 3,
    notification_type: "secret_scrubbed",
    severity: "error",
    title: "A secret was scrubbed from the PR body on Kahncode/fact#7",
    body: "fact posted the PR body on Kahncode/fact#7 with `[scrubbed]` where a secret was.",
    dedupe_key: "r1:secret_scrubbed:s1",
    created_at: new Date().toISOString(),
  });
  serve([scrubbed]);
  renderWithRouter(<OpenInbox />);

  const row = await within(await unresolvedList()).findByRole("button", { name: /Plan the login/ });
  expect(within(row).getByText(/Secret scrubbed/)).toBeInTheDocument();
  fireEvent.click(row);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(await within(pane).findByText(/where a secret was/)).toBeInTheDocument();
  expect(within(pane).queryByRole("region", { name: "Needs you" })).toBeNull(); // it asks nothing
  await expect.poll(() => reads).toContain(3); // opened is read, and the API resolves it
});

test("one row per task: its title, what its newest item needs, its priority; the pane shows the task", async () => {
  serve([
    notification({
      id: 3,
      notification_type: "prs_ready",
      severity: "info",
      title: "gh:Kahncode/fact#30: 1 PR ready for review",
      link: "https://github.com/Kahncode/fact/pull/31",
      body: "https://github.com/Kahncode/fact/pull/31",
      created_at: new Date().toISOString(),
    }),
    notification({ id: 2, created_at: new Date(Date.now() - 60_000).toISOString() }),
    notification({
      id: 1,
      notification_type: "error",
      task_key: null,
      run_id: null,
      title: "Could not load demo's workflows",
      created_at: new Date(Date.now() - 120_000).toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox />);

  const list = await unresolvedList();
  const rows = await within(list).findAllByRole("button");
  expect(rows.map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^Plan the loginReview · PR #31 waits for your reviewhigh/),
    expect.stringMatching(/^Could not load demo's workflowsError · /), // a factory item: no task, no priority
  ]);
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  const about = within(pane).getByRole("region", { name: "Task" });
  expect(await within(about).findByText("The plan.")).toBeInTheDocument();
});

test("on Home one list holds every item, the notification type chips above it narrow it, and Resolved adds the resolved items below", async () => {
  serve([
    notification({
      id: 5,
      notification_type: "task_held",
      title: "gh:Kahncode/fact#30 is held: 3 failed runs in a row",
      created_at: new Date().toISOString(),
    }),
    notification({
      id: 6,
      notification_type: "run_failed",
      task_key: "gh:Kahncode/fact#31",
      title: "gh:Kahncode/fact#31 failed",
      created_at: new Date(Date.now() - 60_000).toISOString(),
    }),
    notification({
      id: 7,
      notification_type: "prs_ready",
      task_key: "gh:Kahncode/fact#32",
      title: "gh:Kahncode/fact#32: PR ready",
      resolved_at: "2026-11-29T09:00:00Z",
      created_at: new Date(Date.now() - 120_000).toISOString(),
    }),
    notification({
      id: 8,
      human_need: "action",
      task_key: "gh:Kahncode/fact#33",
      dedupe_key: "r8:gate:needs_human-1",
      body: "needs_human needs you to act: Add the deploy key.",
      created_at: new Date(Date.now() - 180_000).toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox />);
  const rows = async () =>
    (await within(await unresolvedList()).findAllByRole("button")).map((row) => row.textContent);

  expect(await screen.findByRole("button", { name: "All 3" })).toBeInTheDocument();
  // a hold after a run's end needs an instruction; an agent's action gate, a person's action
  expect(await rows()).toEqual([
    expect.stringContaining("Needs instruction · 3 failed runs in a row"),
    expect.stringContaining("Run failed · "),
    expect.stringContaining("Needs human action · needs_human needs you to act"),
  ]);
  fireEvent.click(screen.getByRole("button", { name: "Needs human action 1" }));
  expect(await rows()).toEqual([expect.stringContaining("Needs human action · ")]);
  fireEvent.click(screen.getByRole("button", { name: "Needs instruction 1" }));
  expect(await rows()).toEqual([expect.stringContaining("Needs instruction · ")]);
  fireEvent.click(screen.getByRole("button", { name: "All 3" }));
  fireEvent.click(screen.getByRole("switch", { name: "Resolved" }));
  await expect
    .poll(rows)
    .toEqual([
      expect.stringContaining("Needs instruction · "),
      expect.stringContaining("Run failed · "),
      expect.stringContaining("Needs human action · "),
      expect.stringContaining("Review · "),
    ]);
});

test("in a project's tab the filters, the sort and Resolved are in the sidebar, and each still changes the list", async () => {
  serve([
    notification({
      id: 5,
      notification_type: "task_held",
      title: "gh:Kahncode/fact#30 is held: 3 failed runs in a row",
      created_at: new Date(Date.now() - 120_000).toISOString(),
    }),
    notification({
      id: 6,
      notification_type: "run_failed",
      task_key: "gh:Kahncode/fact#31",
      title: "gh:Kahncode/fact#31 failed",
      created_at: new Date().toISOString(),
    }),
    notification({
      id: 7,
      notification_type: "prs_ready",
      task_key: "gh:Kahncode/fact#32",
      title: "gh:Kahncode/fact#32: PR ready",
      resolved_at: "2026-11-29T09:00:00Z",
      created_at: new Date(Date.now() - 240_000).toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox controls="sidebar" />);
  const rows = async () =>
    (await within(await unresolvedList()).findAllByRole("button")).map((row) => row.textContent);
  const sidebar = await screen.findByRole("navigation", { name: "Inbox" });
  const show = within(sidebar).getByRole("group", { name: "Show" });

  // nothing above the list: it holds only the list
  const items = screen.getByRole("region", { name: "Inbox items" });
  expect(within(items).queryByRole("switch")).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Notification type" })).not.toBeInTheDocument();

  expect(await within(show).findByRole("button", { name: "All 2" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  // the task with a priority (high) leads, then the newest
  expect(await rows()).toEqual([
    expect.stringContaining("Needs instruction · "),
    expect.stringContaining("Run failed · "),
  ]);
  fireEvent.click(within(sidebar).getByRole("button", { name: "Newest" }));
  expect(await rows()).toEqual([
    expect.stringContaining("Run failed · "),
    expect.stringContaining("Needs instruction · "),
  ]);
  fireEvent.click(within(show).getByRole("button", { name: "Needs instruction 1" }));
  expect(await rows()).toEqual([expect.stringContaining("Needs instruction · ")]);
  fireEvent.click(within(show).getByRole("button", { name: "All 2" }));
  fireEvent.click(within(sidebar).getByRole("switch", { name: "Resolved" }));
  await expect
    .poll(rows)
    .toEqual([
      expect.stringContaining("Run failed · "),
      expect.stringContaining("Needs instruction · "),
      expect.stringContaining("Review · "),
    ]);
});

test("Enter on a focused button is the button's, not the inbox's", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);
  await unresolvedList();

  fireEvent.keyDown(document, { key: "j" });
  const chip = screen.getByRole("button", { name: /^All/ });
  expect(fireEvent.keyDown(chip, { key: "Enter" })).toBe(true); // not prevented: the button clicks
});

test("the first item opens by itself, so the pane beside the list is never empty", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByRole("complementary", { name: "Inbox item" })).toBeInTheDocument();
});

test("an open item the list does not hold still opens by its id", async () => {
  const listed = notification({ id: 1, created_at: new Date().toISOString() });
  serve([
    listed,
    notification({
      id: 4,
      notification_type: "run_failed",
      title: "gh:Kahncode/fact#30 failed",
      created_at: new Date().toISOString(),
    }),
  ]);
  // past the list's one page
  server.use(
    http.get("/api/v1/projects/{project}/notifications", ({ response }) =>
      response(200).json({ items: [listed], count: 2 }),
    ),
  );
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  // its key in the title is a task link
  expect(within(pane).getAllByRole("heading", { level: 2 })[0]).toHaveTextContent(
    "gh:Kahncode/fact#30 failed",
  );
});

test("a resolved item is never opened by its id: an empty inbox shows empty", async () => {
  serve([
    notification({
      id: 4,
      notification_type: "run_failed",
      title: "gh:Kahncode/fact#30 failed",
      resolved_at: "2026-11-29T09:00:00Z",
    }),
  ]);
  renderWithRouter(<OpenInbox item={4} />);

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

test("answering an item opens the next one; a type that hides the opened item opens its first", async () => {
  serve([
    notification({ id: 1, human_need: "instruction", created_at: new Date().toISOString() }),
    notification({
      id: 2,
      notification_type: "run_failed",
      task_key: "gh:Kahncode/fact#31",
      title: "gh:Kahncode/fact#31 failed",
      dedupe_key: "r2:run_failed",
      created_at: new Date(Date.now() - 60_000).toISOString(),
    }),
    notification({
      id: 3,
      task_key: "gh:Kahncode/fact#32",
      title: "gh:Kahncode/fact#32 waits for you at gate needs_human-1 (needs_human)",
      dedupe_key: "r3:gate:needs_human-1",
      created_at: new Date(Date.now() - 120_000).toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox item={2} />);
  const title = async () =>
    within(await screen.findByRole("complementary", { name: "Inbox item" })).getAllByRole(
      "heading",
      { level: 2 },
    )[0];

  await expect.poll(async () => (await title())?.textContent).toContain("#31 failed");
  fireEvent.click(await screen.findByRole("button", { name: /^Needs instruction/ }));
  await expect.poll(async () => (await title())?.textContent).toContain("#30");
  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.change(within(pane).getByLabelText("Your answer"), { target: { value: "yes" } });
  fireEvent.click(within(pane).getByRole("button", { name: /Answer/ }));
  await expect.poll(async () => (await title())?.textContent).toContain("#32");
  // a type with nothing open is a filter's miss: a quiet line back to every type, no sketch
  fireEvent.click(screen.getByRole("button", { name: /^Reviews/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Clear filters" }));
  expect(await screen.findByRole("button", { name: /^All/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("a list cut at one page says how many it leaves out", async () => {
  const first = notification({ id: 1, created_at: new Date().toISOString() });
  serve([first]);
  server.use(
    http.get("/api/v1/projects/{project}/notifications", ({ response }) =>
      response(200).json({ items: [first], count: 120 }),
    ),
  );
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByText("Showing the newest 1 of 120.")).toBeInTheDocument();
});

test("an empty inbox shows only its sketch: no filters, no list, no pane", async () => {
  serve([]);
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Notification type" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Inbox items" })).not.toBeInTheDocument();
});

test("a project running nothing is a row that opens its queue, and goes once a run is going", async () => {
  serve([]);
  server.use(http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])));
  renderWithRouter(<OpenInbox />);

  const link = await screen.findByRole("link", { name: /Nothing is running/ });
  expect(link).toHaveAttribute("href", "/projects/demo/tasks");
  expect(screen.queryByText("Nothing in your inbox")).not.toBeInTheDocument();
});

test("a public view's visitor reads a project's Inbox: every answer off, nothing marked read, no list of every project", async () => {
  const posted = serve([
    notification({ id: 1, human_need: "instruction", created_at: new Date().toISOString() }),
  ]);
  const across: string[] = [];
  server.use(
    http.untyped.get("/api/v1/projects", () => {
      across.push("projects");
      return new HttpResponse(null, { status: 401 });
    }),
    http.untyped.get("/api/v1/notifications", () => {
      across.push("notifications");
      return new HttpResponse(null, { status: 401 });
    }),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
  );
  renderWithRouter(asReader(<OpenInbox />));

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  await expectReadOnly(within(pane).getByRole("button", { name: /Answer/ }));
  await expectReadOnly(within(pane).getByRole("button", { name: /Stop/ }));
  await expectReadOnly(within(pane).getByLabelText("Your answer"));
  fireEvent.keyDown(document, { key: "a" });
  expect(screen.queryByRole("link", { name: /Nothing is running/ })).not.toBeInTheDocument();
  expect(posted).toEqual([]);
  expect(reads).toEqual([]);
  expect(across).toEqual([]);
});

// A task a run filed on its own: an idea nobody asked for, or one a person already triaged.
function serveFiled(fields: Partial<Schemas["TaskDetail"]>) {
  const filed = notification({
    id: 4,
    notification_type: "task_filed",
    severity: "info",
    title: "Plan the login",
    body: "Filed by a run.",
    dedupe_key: "r1:task_filed:gh:Kahncode/fact#30",
    created_at: new Date().toISOString(),
  });
  serve([filed]);
  const dropped: unknown[] = [];
  const detail = { ...TASK, body: "", acceptance_criteria: [], runs: [], needs: null, ...fields };
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) => response(200).json([detail])),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/drop",
      async ({ params, request, response }) => {
        dropped.push([params.key, await request.json()]);
        return response(200).json({ ...detail, state: "closed", close_reason: "not_planned" });
      },
    ),
  );
  return dropped;
}

test("a filed idea's item has Drop, whose form drops the task with no note", async () => {
  const dropped = serveFiled({ state: "idea", labels: ["fact:idea"], queue: "not_ready" });
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(await within(pane).findByRole("button", { name: "Drop" }));
  const form = within(pane).getByRole("form", { name: "Drop task" });
  fireEvent.click(within(form).getByRole("button", { name: "Drop" }));

  await expect.poll(() => dropped).toEqual([["gh:Kahncode/fact#30", { note: "" }]]);
});

test("a filed planned task's item has Plan, which starts its planning and opens the planning view", async () => {
  serveFiled({ state: "planned", labels: ["fact:planned"], queue: "not_ready" });
  const planned: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      planned.push(params.key);
      return response(201).json({
        key: params.key,
        run: {
          run_id: "p1",
          project: "demo",
          temporal_url: "",
          workflow_id: "wf",
          workflow_type: "plan",
        },
      });
    }),
  );
  const { router } = renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  fireEvent.click(await within(pane).findByRole("button", { name: "Plan" }));
  expect(within(pane).getByRole("button", { name: "Drop" })).toBeEnabled();

  await expect.poll(() => planned).toEqual(["gh:Kahncode/fact#30"]);
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/demo/tasks/${encodeURIComponent("gh:Kahncode/fact#30")}/plan`);
});

test("a reader sees a filed idea's Plan and Drop disabled", async () => {
  serveFiled({ state: "idea", labels: ["fact:idea"], queue: "not_ready" });
  renderWithRouter(asReader(<OpenInbox item={4} />));

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  await expectReadOnly(await within(pane).findByRole("button", { name: "Plan" }));
  await expectReadOnly(within(pane).getByRole("button", { name: "Drop" }));
});

test("a filed task already ready offers neither Plan nor Drop", async () => {
  serveFiled({ state: "ready", labels: ["fact:ready"], queue: "next" });
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  await within(pane).findByRole("region", { name: "Description" });
  await waitFor(() => {
    expect(within(pane).queryByText("Loading its runs…")).toBeNull(); // the task as its tracker has it now
  });
  expect(within(pane).queryByRole("button", { name: "Drop" })).toBeNull();
  expect(within(pane).queryByRole("button", { name: "Plan" })).toBeNull();
});
