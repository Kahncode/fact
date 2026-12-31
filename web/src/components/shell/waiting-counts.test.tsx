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
    quiet: false,
    visibility: "public",
    access: "write",
    open_runs: 0,
    first_sync_requested: false,
  };
}

/** `acme` has two tasks that need you and one chat; every project, four items, a project with a problem and three chats. */
function serve({ waiting }: { waiting: boolean }) {
  server.use(
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([project(1, "acme"), project(2, "shop")]),
    ),
    http.get("/api/v1/needs-you-counts", ({ response }) =>
      response(200).json(
        waiting
          ? [
              { project: "acme", tasks: 2 },
              { project: "shop", tasks: 1 },
            ]
          : [],
      ),
    ),
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json({ items: [], count: waiting ? 4 : 0 }),
    ),
    http.get("/api/v1/problems-to-fix", ({ response }) =>
      response(200).json(
        waiting
          ? [
              {
                project: "acme",
                headline: "No runner connected",
                severity: "error",
                more: 1,
                since: "2026-11-29T10:00:00Z",
              },
            ]
          : [],
      ),
    ),
    http.get("/api/v1/chat-count", ({ response }) =>
      response(200).json({ your_turn: waiting ? 3 : 0 }),
    ),
    http.get("/api/v1/projects/{project}/chat-count", ({ response }) =>
      response(200).json({ your_turn: waiting ? 1 : 0 }),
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

/** The header's icon of the inbox, a link, or of the chats, which opens one over the page. */
function icon(what: "Notifications" | "Chats") {
  const role = what === "Chats" ? "button" : "link";
  return within(screen.getByRole("banner")).queryByRole(role, { name: new RegExp(`^${what}`) });
}

test("a project's tabs count the project, the header's icons every project", async () => {
  serve({ waiting: true });
  renderShell("acme", true);

  await screen.findByTestId("tabs");
  await expect.poll(() => counted("tabs")).toEqual(["Inbox2", "Chats1"]);
  await expect.poll(() => icon("Notifications")?.textContent).toBe("5");
  await expect.poll(() => icon("Chats")?.textContent).toBe("3");
});

test("Home's tabs count every project, in the tab row and the bottom bar", async () => {
  serve({ waiting: true });
  renderShell(undefined, true);

  await screen.findByTestId("tabs");
  await expect.poll(() => counted("tabs")).toEqual(["Inbox5", "Chats3"]);
  expect(counted("bar")).toEqual(["5Inbox", "3Chats"]);
});

test("nothing waiting shows no badge", async () => {
  serve({ waiting: false });
  const client = renderShell("acme", true);

  await screen.findByTestId("tabs");
  await expect.poll(() => client.isFetching()).toBe(0);
  expect(counted("tabs")).toEqual(["Inbox", "Chats"]);
  expect(icon("Notifications")?.textContent).toBe("");
  expect(icon("Chats")?.textContent).toBe("");
});

test("signed out, a public project's tabs show no count and the header neither icon", async () => {
  serve({ waiting: true });
  const client = renderShell("acme", false);

  await screen.findByTestId("tabs");
  await expect.poll(() => client.isFetching()).toBe(0);
  expect(counted("tabs")).toEqual(["Inbox", "Chats"]);
  expect(counted("bar")).toEqual(["Inbox", "Chats"]);
  expect(icon("Notifications")).toBeNull();
  expect(icon("Chats")).toBeNull();
});
