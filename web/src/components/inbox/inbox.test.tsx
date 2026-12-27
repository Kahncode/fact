import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import { Inbox } from "@/components/inbox/inbox";
import { OpenInbox, reads, serve, unresolvedList } from "@/components/inbox/inbox.fixtures";
import { notification } from "@/test/fixtures";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithQuery, renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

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
      informs: true,
      gate_id: null,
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
      informs: true,
      gate_id: null,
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
      informs: true,
      gate_id: null,
      task_key: "gh:Kahncode/fact#31",
      title: "gh:Kahncode/fact#31 failed",
      dedupe_key: "r2:run_failed",
      created_at: new Date(Date.now() - 60_000).toISOString(),
    }),
    notification({
      id: 3,
      task_key: "gh:Kahncode/fact#32",
      title: "gh:Kahncode/fact#32 needs your answer",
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
  expect(screen.queryByRole("navigation", { name: "Inbox" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Inbox items" })).not.toBeInTheDocument();
});

test("Home's Inbox has a row for a project with a problem to fix, which opens it; the project's own has none", async () => {
  serve([]);
  server.use(
    http.get("/api/v1/problems-to-fix", ({ response }) =>
      response(200).json([
        {
          project: "demo",
          headline: "No runner connected",
          severity: "error",
          more: 0,
          since: "2026-11-29T10:00:00Z",
        },
      ]),
    ),
  );
  const { unmount } = renderWithRouter(<OpenInbox home />);

  const row = await screen.findByRole("link", { name: /No runner connected/ });
  expect(row).toHaveAttribute("href", "/projects/demo");
  expect(row).not.toHaveTextContent("more in the project");
  expect(screen.getByRole("button", { name: /^All\s*1$/ })).toBeInTheDocument();
  // under its severity's filter too, and no other
  fireEvent.click(screen.getByRole("button", { name: /^Warnings/ }));
  expect(screen.queryByRole("link", { name: /No runner connected/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /^Errors\s*1$/ }));
  expect(screen.getByRole("link", { name: /No runner connected/ })).toBeInTheDocument();
  unmount();

  renderWithRouter(<OpenInbox />);
  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /No runner connected/ })).not.toBeInTheDocument();
});

test("a starved project is a row that opens its queue", async () => {
  serve([], { starved: true });
  renderWithRouter(<OpenInbox />);

  const link = await screen.findByRole("link", { name: /Nothing is running/ });
  expect(link).toHaveAttribute("href", "/projects/demo/tasks");
  expect(link).toHaveTextContent("The queue is empty.");
  expect(screen.queryByText("Nothing in your inbox")).not.toBeInTheDocument();
});

test.each([
  ["not starved", { starved: false }],
  ["starved, which the viewer only reads", { starved: true, access: "read" as const }],
  ["starved and fact's own", { starved: true, name: "_fact" }],
])("a project %s has no row in Home's Inbox", async (_case, project) => {
  serve([], project);
  renderWithRouter(<OpenInbox home />);

  expect(await screen.findByText("Nothing in your inbox")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /Nothing is running/ })).not.toBeInTheDocument();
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

test("the first item never opens while the person is leaving: it would pull them back", async () => {
  serve([notification({ id: 1, created_at: new Date().toISOString() })]);
  const opened: (number | undefined)[] = [];
  const inbox = <Inbox project="demo" selected={undefined} onSelect={(id) => opened.push(id)} />;
  let arrive: (() => void) | undefined;
  const root = createRootRoute();
  const routeTree = root.addChildren([
    createRoute({ getParentRoute: () => root, path: "/", component: () => inbox }),
    createRoute({
      getParentRoute: () => root,
      path: "/tasks",
      loader: () => new Promise<void>((resolve) => (arrive = resolve)), // a slow page: the navigation stays pending
    }),
  ]);
  const router = createRouter({ routeTree, history: createMemoryHistory() });
  await router.load();
  renderWithQuery(<RouterProvider router={router} />);

  router.history.push("/tasks"); // the person clicks another tab
  await unresolvedList(); // the list loaded during the navigation

  expect(opened).toEqual([]);
  arrive?.();
});
