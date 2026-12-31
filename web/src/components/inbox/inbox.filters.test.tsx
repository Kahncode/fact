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
  await expect
    .poll(rows)
    .toEqual([
      expect.stringContaining("Needs instruction · 3 failed runs in a row"),
      expect.stringContaining("Run failed · "),
      expect.stringContaining("Needs human action · needs_human needs you to act"),
    ]);
  fireEvent.click(screen.getByRole("button", { name: "Needs human action 1" }));
  await expect.poll(rows).toEqual([expect.stringContaining("Needs human action · ")]);
  fireEvent.click(screen.getByRole("button", { name: "Needs instruction 1" }));
  await expect.poll(rows).toEqual([expect.stringContaining("Needs instruction · ")]);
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
    await expect
      .poll(rows)
      .toEqual([
        expect.stringContaining("Needs instruction · "),
        expect.stringContaining("Run failed · "),
      ]);
    fireEvent.click(within(sidebar).getByRole("button", { name: "Newest" }));
    await expect
      .poll(rows)
      .toEqual([
        expect.stringContaining("Run failed · "),
        expect.stringContaining("Needs instruction · "),
      ]);
    fireEvent.click(within(show).getByRole("button", { name: "Needs instruction 1" }));
    await expect.poll(rows).toEqual([expect.stringContaining("Needs instruction · ")]);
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
