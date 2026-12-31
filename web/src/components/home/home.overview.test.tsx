import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { seed } from "@/components/home/home.fixtures";
import { UserHome } from "@/components/home/user-home";
import { notification, task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Home's Overview, its Needs you: the inbox's first rows across projects, then the chats that are your turn.

/** `count` questions waiting in `acme`, the task of the last one urgent. */
function seedNeeds(count: number, chats: Schemas["ChatOut"][]) {
  seed();
  const keys = Array.from({ length: count }, (_, at) => `gh:acme/app#${String(at + 1)}`);
  const items = keys.map((key, at) =>
    notification({ id: at + 1, task_key: key, run_id: `r${String(at)}`, title: key }),
  );
  server.use(
    http.get("/api/v1/notifications", ({ response }) => response(200).json({ items, count })),
    http.get("/api/v1/chats", ({ response }) => response(200).json(chats)),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(
        taskPage(
          keys.map((key, at) =>
            task({
              key,
              id: String(at + 1),
              title: `Task ${String(at + 1)}`,
              priority: at === count - 1 ? "urgent" : "low",
            }),
          ),
        ),
      ),
    ),
  );
}

function chat(fields: Partial<Schemas["ChatOut"]>): Schemas["ChatOut"] {
  return {
    project: "shop",
    key: "fact:shop/plan-1",
    title: "A chat",
    state: "your_turn",
    last_author_type: "agent",
    last_message: "Which one?",
    last_at: "2026-11-29T10:00:00Z",
    unread: true,
    run_id: "c1",
    workflow: "plan",
    ...fields,
  };
}

async function needsYou() {
  const list = await screen.findByRole("list", { name: "Needs you" });
  await within(list).findByRole("link", { name: /urgent/ }); // the priorities are read, the rows sorted
  return within(list).getAllByRole("link");
}

test("the user home's Needs you: the inbox's first 5 rows by priority, each opening Home's Inbox, and how many more", async () => {
  seedNeeds(7, [chat({}), chat({ key: "fact:shop/plan-2" }), chat({ key: "x", state: "draft" })]);
  renderWithRouter(<UserHome onDismissDeleted={() => undefined} />);

  const rows = await needsYou();
  expect(rows).toHaveLength(5);
  expect(rows[0]).toHaveTextContent(/^Task 7.*acme/);
  expect(rows[0]).toHaveAttribute("href", "/inbox?item=7");
  expect(await screen.findByRole("link", { name: /^Needs you\s*9$/ })).toHaveAttribute(
    "href",
    "/inbox",
  );
  expect(screen.getByRole("link", { name: "2 more in Inbox" })).toHaveAttribute("href", "/inbox");
  expect(screen.getByRole("link", { name: "2 chats are your turn" })).toHaveAttribute(
    "href",
    "/chats?filter=your_turn",
  );
});

test("the chats whose turn it is follow the inbox's rows, newest first, in the room they leave", async () => {
  seedNeeds(3, [
    chat({ key: "fact:shop/plan-1", title: "Oldest", last_at: "2026-11-27T10:00:00Z" }),
    chat({ key: "fact:shop/plan-2", title: "Newest", last_at: "2026-11-29T10:00:00Z" }),
    chat({ key: "fact:shop/plan-3", title: "Middle", last_at: "2026-11-28T10:00:00Z" }),
  ]);
  renderWithRouter(<UserHome onDismissDeleted={() => undefined} />);

  const rows = await needsYou();
  expect(rows.slice(3).map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^Newest/),
    expect.stringMatching(/^Middle/),
  ]);
  expect(rows[3]).toHaveAttribute("href", "/chats?project=shop&key=fact%3Ashop%2Fplan-2");
  expect(screen.getByRole("link", { name: "1 more chat is your turn" })).toBeInTheDocument();
});

test("a project with a problem to fix is one row before the inbox's, which counts as one and opens the project", async () => {
  seedNeeds(5, []);
  server.use(
    http.get("/api/v1/problems-to-fix", ({ response }) =>
      response(200).json([
        {
          project: "shop",
          headline: "Runner not set up: `studio-mac`, pool `docker`",
          severity: "error",
          more: 2,
          since: "2026-11-29T10:00:00Z",
        },
      ]),
    ),
  );
  renderWithRouter(<UserHome onDismissDeleted={() => undefined} />);

  await screen.findByRole("link", { name: /^Needs you\s*6$/ });
  const rows = await needsYou();
  expect(rows).toHaveLength(5);
  expect(rows[0]).toHaveTextContent(
    "Runner not set up: studio-mac, pool dockerProject problem · 2 more in the projectshop",
  );
  expect(rows[0]).toHaveAttribute("href", "/projects/shop");
  expect(screen.getByRole("link", { name: "1 more in Inbox" })).toBeInTheDocument();
});

test("a row keeps its task's title while the tasks of a changed list are read", async () => {
  seedNeeds(2, []);
  const { client } = renderWithRouter(<UserHome onDismissDeleted={() => undefined} />);
  expect((await needsYou()).map((row) => row.textContent)).toEqual([
    expect.stringMatching(/^Task 2/),
    expect.stringMatching(/^Task 1/),
  ]);

  let asked = false;
  const left = notification({ id: 1, task_key: "gh:acme/app#1", run_id: "r0", title: "item 1" });
  server.use(
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [left], count: 1 }),
    ),
    http.get("/api/v1/projects/{project}/tasks", () => {
      asked = true;
      return new Promise<never>(() => undefined); // never answered
    }),
  );
  void client.invalidateQueries({ queryKey: ["notifications"] });
  await expect.poll(() => asked).toBe(true);
  const list = screen.getByRole("list", { name: "Needs you" });
  expect(within(list).getByRole("link")).toHaveTextContent(/^Task 1/);
});
