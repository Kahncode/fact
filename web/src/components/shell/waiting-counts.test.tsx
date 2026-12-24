import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRouter,
  RouterProvider,
} from "@tanstack/react-router";
import { render, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { BottomBar } from "@/components/shell/bottom-bar";
import { Header } from "@/components/shell/header";
import { HomeTabs } from "@/components/shell/home-tabs";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { AccessContext } from "@/lib/access";
import { notification } from "@/test/fixtures";
import { http, server } from "@/test/server";

// What waits on the person, counted in the shell (docs/spec/ui.md, Navigation): the tabs count one project, the
// header's icons and Home's tabs every project.

function project(id: number, name: string): Schemas["ProjectOut"] {
  return {
    id,
    name,
    home_repo: `example/${name}`,
    repositories: [],
    status: "active",
    paused: false,
    visibility: "public",
    access: "write",
    open_runs: 0,
    quiet: false,
    first_sync_requested: false,
    starved: false,
  };
}

function chat(key: string, state: Schemas["ChatOut"]["state"]): Schemas["ChatOut"] {
  return {
    project: "acme",
    key,
    title: key,
    workflow: "plan",
    state,
    run_id: key,
    last_author_type: "agent",
    last_message: "Which one?",
    last_at: "2026-11-29T09:00:00Z",
    unread: false,
  };
}

const TURNS = [chat("a", "your_turn"), chat("b", "your_turn"), chat("c", "your_turn")];

/** `acme` has two tasks that need you (one twice) and one chat; every project, four items and three chats. */
function serve({ waiting }: { waiting: boolean }) {
  const items = [
    notification({ id: 1, project_id: 1, task_key: "gh:acme/app#1" }),
    notification({ id: 2, project_id: 1, task_key: "gh:acme/app#1" }),
    notification({ id: 3, project_id: 1, task_key: "gh:acme/app#2" }),
    notification({ id: 4, project_id: 2, task_key: "gh:shop/app#1" }),
  ];
  server.use(
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([project(1, "acme"), project(2, "shop")]),
    ),
    http.get("/api/v1/project-activity", ({ response }) => response(200).json([])),
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json(waiting ? { items, count: 4 } : { items: [], count: 0 }),
    ),
    http.get("/api/v1/chats", ({ response }) => response(200).json(waiting ? TURNS : [])),
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json(waiting ? TURNS.slice(0, 1) : [chat("d", "draft")]),
    ),
  );
}

function renderShell(open: string | undefined, signedIn: boolean) {
  const Shell = () => (
    <AccessContext value={{ access: signedIn ? "write" : "read", signedIn }}>
      <header>
        <Header onHelp={() => undefined} />
      </header>
      <div data-testid="tabs">{open ? <ProjectTabs project={open} /> : <HomeTabs />}</div>
      <div data-testid="bar">
        <BottomBar project={open} />
      </div>
    </AccessContext>
  );
  const router = createRouter({
    routeTree: createRootRoute({ component: Shell }),
    history: createMemoryHistory({ initialEntries: [open ? `/projects/${open}` : "/"] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return client;
}

/** The text of the Inbox and Chats links in `place`: the label, and the count when there is one. */
function counted(place: string): (string | null)[] {
  return within(screen.getByTestId(place))
    .getAllByRole("link")
    .map((link) => link.textContent)
    .filter((text) => /Inbox|Chats/.test(text));
}

function icon(name: RegExp) {
  return within(screen.getByRole("banner")).queryByRole("link", { name });
}

test("a project's tabs count the project, the header's icons every project", async () => {
  serve({ waiting: true });
  renderShell("acme", true);

  await screen.findByTestId("tabs");
  await expect.poll(() => counted("tabs")).toEqual(["Inbox2", "Chats1"]);
  await expect.poll(() => icon(/^Notifications/)?.textContent).toBe("4");
  await expect.poll(() => icon(/^Chats/)?.textContent).toBe("3");
  expect(icon(/^Chats/)).toHaveAttribute("href", "/chats");
});

test("Home's tabs count every project, in the tab row and the bottom bar", async () => {
  serve({ waiting: true });
  renderShell(undefined, true);

  await screen.findByTestId("tabs");
  await expect.poll(() => counted("tabs")).toEqual(["Inbox4", "Chats3"]);
  expect(counted("bar")).toEqual(["4Inbox", "3Chats"]);
});

test("nothing waiting shows no badge", async () => {
  serve({ waiting: false });
  const client = renderShell("acme", true);

  await screen.findByTestId("tabs");
  await expect.poll(() => client.isFetching()).toBe(0);
  expect(counted("tabs")).toEqual(["Inbox", "Chats"]);
  expect(icon(/^Notifications/)?.textContent).toBe("");
  expect(icon(/^Chats/)?.textContent).toBe("");
});

test("signed out, a public project's tabs show no count and the header neither icon", async () => {
  serve({ waiting: true });
  const client = renderShell("acme", false);

  await screen.findByTestId("tabs");
  await expect.poll(() => client.isFetching()).toBe(0);
  expect(counted("tabs")).toEqual(["Inbox", "Chats"]);
  expect(counted("bar")).toEqual(["Inbox", "Chats"]);
  expect(icon(/^Notifications/)).toBeNull();
  expect(icon(/^Chats/)).toBeNull();
});
