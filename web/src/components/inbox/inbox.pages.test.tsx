import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenInbox, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { stubScrolling } from "@/test/scrolling";

// The Inbox past one page of 30 rows: 32 open items, then 3 resolved ones, each about a task of its own.

const LAST_LOADED = 30;

/** Item `at` of the list, from 1; the last one of the first page is item 1, the gate the fake API answers. */
function item(at: number) {
  const key = `gh:Kahncode/fact#${String(100 + at)}`;
  return notification({
    id: at === LAST_LOADED ? 1 : 1000 + at,
    task_key: key,
    title: `${key} waits`,
    read_at: "2026-11-29T09:00:00Z",
    resolved_at: at > 32 ? "2026-11-29T10:00:00Z" : null,
    created_at: new Date(Date.UTC(2026, 10, 29) - at * 60_000).toISOString(),
  });
}

const serveMany = () => serve(Array.from({ length: 35 }, (_, index) => item(index + 1)));
const rows = async () => within(await unresolvedList()).findAllByRole("button");
const opened = () =>
  within(screen.getByRole("complementary", { name: "Inbox item" })).getAllByRole("heading", {
    level: 2,
  })[0]?.textContent;

test("the list's end coming into view loads the next rows, the resolved ones included", async () => {
  const scroll = stubScrolling();
  serveMany();
  renderWithRouter(<OpenInbox resolved />);
  expect(await rows()).toHaveLength(30);

  scroll();
  await expect.poll(async () => (await rows()).length).toBe(35);
  expect((await rows()).at(-1)).toHaveTextContent("#135");
});

test("j on the last loaded row goes on to the next page's first", async () => {
  serveMany();
  renderWithRouter(<OpenInbox />);
  await rows();

  for (let press = 0; press <= LAST_LOADED; press += 1) fireEvent.keyDown(document, { key: "j" });
  await expect.poll(async () => (await rows()).length).toBe(32);
  fireEvent.keyDown(document, { key: "Enter" });
  await expect.poll(opened).toContain("#131");
});

test("an answer on the last loaded row opens the next page's first", async () => {
  serveMany();
  renderWithRouter(<OpenInbox item={1} />);
  await expect.poll(opened).toContain("#130");

  const pane = screen.getByRole("complementary", { name: "Inbox item" });
  fireEvent.click(within(pane).getByRole("button", { name: /^Approve/ }));
  await expect.poll(opened).toContain("#131");
});
