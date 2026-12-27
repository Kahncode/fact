import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";

test("one list holds every item, the filters narrow it by what each needs, and Resolved adds the resolved items below", async () => {
  serve([
    notification({
      id: 5,
      notification_type: "task_held",
      title: "gh:Kahncode/fact#30 is held: 3 failed runs in a row",
      held_reason: "3 failed runs in a row",
      created_at: new Date().toISOString(),
    }),
    notification({
      id: 6,
      notification_type: "run_failed",
      informs: true,
      gate_id: null,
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

test.each([false, true])(
  "the filters, the sort and Resolved are in the sidebar, Home's Inbox (%s) as a project's",
  async (home) => {
    serve([
      notification({
        id: 5,
        notification_type: "task_held",
        title: "gh:Kahncode/fact#30 is held: 3 failed runs in a row",
        held_reason: "3 failed runs in a row",
        created_at: new Date(Date.now() - 120_000).toISOString(),
      }),
      notification({
        id: 6,
        notification_type: "run_failed",
        informs: true,
        gate_id: null,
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
    renderWithRouter(<OpenInbox home={home} />);
    const rows = async () =>
      (await within(await unresolvedList()).findAllByRole("button")).map((row) => row.textContent);
    const sidebar = await screen.findByRole("navigation", { name: "Inbox" });
    const show = within(sidebar).getByRole("group", { name: "Show" });

    // nothing above the list: it holds only the list
    const items = screen.getByRole("region", { name: "Inbox items" });
    expect(within(items).queryByRole("switch")).not.toBeInTheDocument();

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
  },
);

test("every row is under exactly one filter, by its need, then its severity; a starved project is a warning", async () => {
  const item = (id: number, fields: Parameters<typeof notification>[0]) =>
    notification({
      id,
      run_id: `r${String(id)}`,
      gate_id: null,
      task_key: `gh:Kahncode/fact#${String(id)}`,
      created_at: "2026-11-29T09:00:00Z",
      ...fields,
    });
  serve(
    [
      item(41, { notification_type: "gate_waiting", human_need: "action", severity: "warning" }),
      item(42, { notification_type: "task_held", severity: "warning" }),
      item(43, { notification_type: "prs_ready", severity: "info" }),
      item(44, { notification_type: "run_failed", severity: "error" }),
      item(45, { notification_type: "secret_scrubbed", severity: "error" }),
      item(46, { notification_type: "secret_scrubbed", severity: "warning" }),
      item(47, { notification_type: "task_filed", severity: "info" }),
      item(48, {
        notification_type: "prs_ready",
        severity: "info",
        resolved_at: "2026-11-29T10:00:00Z",
      }),
    ],
    { starved: true },
  );
  renderWithRouter(<OpenInbox />);
  const show = await screen.findByRole("group", { name: "Show" });
  const starved = () => screen.queryByRole("link", { name: /Nothing is running/ });

  await within(show).findByRole("button", { name: "All 8" });
  expect(
    within(show)
      .getAllByRole("button")
      .map((each) => each.textContent),
  ).toEqual([
    "All 8",
    "Needs human action 1",
    "Needs instruction 1",
    "Reviews 1",
    "Errors 2",
    "Warnings 2",
    "Info 1",
  ]);
  for (const [name, shown] of [
    ["Needs human action 1", false],
    ["Needs instruction 1", false],
    ["Reviews 1", false],
    ["Errors 2", false],
    ["Warnings 2", true],
    ["Info 1", false],
    ["All 8", true],
  ] as const) {
    fireEvent.click(within(show).getByRole("button", { name }));
    expect(starved() !== null, name).toBe(shown);
  }

  // after the open rows, above the resolved ones
  fireEvent.click(screen.getByRole("switch", { name: "Resolved" }));
  await screen.findByRole("list", { name: "Resolved items" });
  const items = screen.getByRole("region", { name: "Inbox items" });
  expect(
    within(items)
      .getAllByRole("list")
      .map((list) => list.getAttribute("aria-label")),
  ).toEqual(["Items", "Starved projects", "Resolved items"]);
});

test("a starved project read after the items leaves their rows mounted", async () => {
  const project = { starved: false };
  serve([notification({ id: 1, created_at: "2026-11-29T09:00:00Z" })], project);
  const { client } = renderWithRouter(<OpenInbox />);
  const row = await within(await unresolvedList()).findByRole("button");

  project.starved = true;
  await client.invalidateQueries({ queryKey: ["projects"] });

  expect(await screen.findByRole("link", { name: /Nothing is running/ })).toBeInTheDocument();
  expect(row).toBeInTheDocument();
});
