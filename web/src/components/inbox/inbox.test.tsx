import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { Inbox } from "@/components/inbox/inbox";
import { notification, runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

type Item = Schemas["NotificationOut"];

function OpenInbox({ item }: { item?: number }) {
  const [selected, setSelected] = useState<number | undefined>(item);
  return <Inbox project="demo" selected={selected} onSelect={setSelected} />;
}

// An API holding `items`: lists and counts them by the filters the inbox sends, and records what is posted.
function serve(items: Item[]) {
  const posted: { path: string; body?: unknown }[] = [];
  const shown = (query: URLSearchParams) =>
    items.filter(
      (item) =>
        (query.get("resolved") === "all" ||
          (item.resolved_at === null) === (query.get("resolved") !== "true")) &&
        (!query.get("kind") || item.kind === query.get("kind")),
    );
  const set = (id: number, fields: Partial<Item>) => {
    const at = items.findIndex((item) => item.id === id);
    const changed = { ...notification({ id }), ...items[at], ...fields };
    items[at] = changed;
    return changed;
  };
  server.use(
    http.get("/api/v1/notifications", ({ request, response }) =>
      response(200).json(shown(new URL(request.url).searchParams)),
    ),
    http.get("/api/v1/notifications/count", ({ request, response }) =>
      response(200).json({ count: shown(new URL(request.url).searchParams).length }),
    ),
    http.get("/api/v1/notifications/{notification_id}", ({ params, response }) => {
      const id = Number(params.notification_id);
      return response(200).json(items.find((item) => item.id === id) ?? notification({ id }));
    }),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        {
          id: 1,
          name: "demo",
          home_repo: "Kahncode/fact",
          path: null,
          paused: false,
          repositories: [],
          held: [],
        },
      ]),
    ),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(runDetail({ id: params.run_id })),
    ),
    http.post("/api/v1/notifications/{notification_id}/read", ({ params, response }) =>
      response(200).json(set(Number(params.notification_id), { read_at: "2026-11-29T10:00:00Z" })),
    ),
    http.post("/api/v1/notifications/{notification_id}/resolve", ({ params, response }) => {
      posted.push({ path: `resolve ${params.notification_id}` });
      return response(200).json(
        set(Number(params.notification_id), { resolved_at: "2026-11-29T10:00:00Z" }),
      );
    }),
    http.post("/api/v1/notifications/{notification_id}/unresolve", ({ params, response }) => {
      posted.push({ path: `unresolve ${params.notification_id}` });
      return response(200).json(set(Number(params.notification_id), { resolved_at: null }));
    }),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      posted.push({ path: `gate ${params.run_id} ${params.gate_id}`, body: await request.json() });
      set(1, { resolved_at: "2026-11-29T10:00:00Z" }); // the run recorded the answer
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
  return posted;
}

const unresolvedList = () => screen.findByRole("region", { name: "Today" });

test("approving a gate from the side pane sends the note, and the gate leaves the inbox", async () => {
  const posted = serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByRole("button", { name: "Waiting on you 1" })).toBeInTheDocument();
  fireEvent.click(
    within(await unresolvedList()).getByRole("button", { name: /waits for you at gate/ }),
  );
  const pane = await screen.findByRole("complementary", { name: "Notification" });
  fireEvent.change(within(pane).getByLabelText("Note"), { target: { value: "go ahead" } });
  fireEvent.click(within(pane).getByRole("button", { name: /Approve/ }));

  expect(await screen.findByText("Nothing is waiting on you")).toBeInTheDocument();
  expect(posted).toEqual([
    { path: "gate r1 approve_plan-1", body: { decision: "approve", note: "go ahead" } },
  ]);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

test("the keyboard opens the highlighted item and rejects its gate", async () => {
  const posted = serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);
  await unresolvedList();

  fireEvent.keyDown(document, { key: "j" });
  fireEvent.keyDown(document, { key: "Enter" });
  await screen.findByRole("complementary", { name: "Notification" });
  fireEvent.keyDown(document, { key: "x" });

  await expect
    .poll(() => posted)
    .toEqual([{ path: "gate r1 approve_plan-1", body: { decision: "reject", note: "" } }]);
});

test("an item resolved by hand leaves the inbox, and Undo brings it back", async () => {
  const failed = notification({
    id: 2,
    kind: "run_failed",
    severity: "error",
    title: "gh:Kahncode/fact#30 failed",
    dedupe_key: "r1:run_failed",
    created_at: new Date().toISOString(),
  });
  const posted = serve([failed]);
  renderWithRouter(<OpenInbox />);

  fireEvent.click(
    within(await unresolvedList()).getByRole("button", { name: "gh:Kahncode/fact#30 failed" }),
  );
  const pane = await screen.findByRole("complementary", { name: "Notification" });
  expect(within(pane).getByRole("link", { name: "Open the run" })).toHaveAttribute(
    "href",
    "/demo/runs/r1",
  );
  fireEvent.click(within(pane).getByRole("button", { name: /Resolve/ }));
  expect(await screen.findByText("Nothing is waiting on you")).toBeInTheDocument();

  fireEvent.click(await within(pane).findByRole("button", { name: "Undo" }));
  expect(
    await within(await unresolvedList()).findByRole("button", {
      name: "gh:Kahncode/fact#30 failed",
    }),
  ).toBeVisible();
  expect(posted.map((post) => post.path)).toEqual(["resolve 2", "unresolve 2"]);
});

test("each row links its PR, its issue and its repository", async () => {
  serve([
    notification({
      id: 3,
      kind: "prs_ready",
      severity: "info",
      title: "PRs ready",
      created_at: new Date().toISOString(),
    }),
  ]);
  const prs = [
    { repo: "Kahncode/fact", number: 31, url: "https://github.com/Kahncode/fact/pull/31" },
  ];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) =>
      response(200).json(
        runDetail({
          outputs: [
            {
              key: "change_set",
              kind: "change_set",
              state: "open",
              url: null,
              pushed: true,
              data: { prs },
              created_at: "2026-11-29T09:00:00Z",
              updated_at: "2026-11-29T09:00:00Z",
            },
          ],
        }),
      ),
    ),
  );
  renderWithRouter(<OpenInbox />);

  const list = await unresolvedList();
  expect(await within(list).findByRole("link", { name: "PR Kahncode/fact#31" })).toHaveAttribute(
    "href",
    prs[0]?.url,
  );
  expect(within(list).getByRole("link", { name: "Issue Kahncode/fact#30" })).toHaveAttribute(
    "href",
    "https://github.com/Kahncode/fact/issues/30",
  );
  expect(within(list).getByRole("link", { name: "Repository Kahncode/fact" })).toHaveAttribute(
    "href",
    "https://github.com/Kahncode/fact",
  );
});

test("Enter on a focused button is the button's, not the inbox's", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  renderWithRouter(<OpenInbox />);
  await unresolvedList();

  fireEvent.keyDown(document, { key: "j" });
  const history = screen.getByRole("button", { name: /History/ });
  expect(fireEvent.keyDown(history, { key: "Enter" })).toBe(true); // not prevented: the button clicks
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

test("an item the shown filter does not hold still opens by its id", async () => {
  serve([
    notification({
      id: 4,
      kind: "run_failed",
      title: "gh:Kahncode/fact#30 failed",
      resolved_at: "2026-11-29T09:00:00Z",
      created_at: new Date().toISOString(),
    }),
  ]);
  renderWithRouter(<OpenInbox item={4} />);

  const pane = await screen.findByRole("complementary", { name: "Notification" });
  expect(within(pane).getByText("gh:Kahncode/fact#30 failed")).toBeInTheDocument();
  expect(screen.getByText("Nothing is waiting on you")).toBeInTheDocument();
});

test("a list cut at one page says how many it leaves out", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  server.use(
    http.get("/api/v1/notifications/count", ({ response }) => response(200).json({ count: 120 })),
  );
  renderWithRouter(<OpenInbox />);

  expect(await screen.findByText("Showing the newest 1 of 120.")).toBeInTheDocument();
});
