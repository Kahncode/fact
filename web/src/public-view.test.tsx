import { screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import { inboxPage } from "@/components/inbox/inbox.server.fixtures";
import { READ_ONLY_HINT, VIEWER_HINT } from "@/lib/access";
import { ACCESS, DEMO, renderAt, serve } from "@/test/public-view";
import { notification, runDetail } from "@/test/fixtures";
import { expectReadOnly } from "@/test/read-only";
import { http, server } from "@/test/server";

// The public view and each role through the app's own routes and shell (docs/spec/ui.md, Public
// view): signed out, a public project's pages open read only; `/` and a private or unknown project go to the login
// page. Signed in, what the viewer may do comes from the project's `access` alone: a viewer reads, a member acts, an
// admin also has Settings.

test.each(["/", "/projects/secret/runs", "/projects"])(
  "signed out, %s goes to the login page",
  async (path) => {
    serve("anonymous");
    const router = renderAt(path);
    await expect.poll(() => router.state.location.pathname).toBe("/login");
    expect(router.state.location.search).toEqual({ redirect: path });
  },
);

test.each(["/admin", "/admin/danger-zone"])(
  "signed out, %s goes to the factory admins' login page",
  async (path) => {
    serve("anonymous");
    const router = renderAt(path);
    await expect.poll(() => router.state.location.pathname).toBe("/admin/login");
    expect(router.state.location.search).toEqual({ redirect: path });
  },
);

test("signed out, a public project's page shows read only: the banner, its Inbox, Chats and Improve, no Settings or switcher", async () => {
  serve("anonymous");
  const router = renderAt("/projects/demo/runs");

  const banner = await screen.findByText("Public view, read only.");
  expect(banner.closest("[role=status]")).toHaveTextContent("Sign in to interact.");
  expect(router.state.location.pathname).toBe("/projects/demo/runs");
  const tabs = within(screen.getByRole("navigation", { name: "Project" }));
  expect(tabs.getAllByRole("link").map((link) => link.textContent)).toEqual([
    "Home",
    "Inbox",
    "Chats",
    "Tasks",
    "Runs",
    "Insights",
    "Improve",
  ]);
  expect(screen.queryByRole("button", { expanded: false, name: /^demo/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /^Notifications/ })).not.toBeInTheDocument();
  await router.navigate({ to: "/projects/$project/tasks", params: { project: "demo" } });
  await expectReadOnly(await screen.findByRole("button", { name: "New task" }));
});

test("signed out, a public project's Settings opens its Home", async () => {
  serve("anonymous");
  const router = renderAt("/projects/demo/settings");
  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo");
});

/** The project's tabs, once the shell shows them. */
async function tabsShown(expected: string[]) {
  const tabs = within(await screen.findByRole("navigation", { name: "Project" }));
  await expect
    .poll(() => tabs.getAllByRole("link").map((link) => link.textContent))
    .toEqual(expected);
}

test("a signed-in viewer reads: the viewer's banner, its Inbox, no Settings, every call to action off", async () => {
  serve("viewer");
  renderAt("/projects/demo/tasks");

  const banner = await screen.findByText("Read only.");
  expect(banner.closest("[role=status]")).toHaveTextContent(
    "You can view this project. Your access comes from GitHub: write access to the repository lets you act here.",
  );
  expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
  expect(screen.queryByText("Public view, read only.")).not.toBeInTheDocument();
  await tabsShown(["Home", "Inbox", "Chats", "Tasks", "Runs", "Insights", "Improve"]);
  expect(screen.getByRole("button", { expanded: false, name: /^demo/ })).toBeInTheDocument();
  await expectReadOnly(await screen.findByRole("button", { name: "New task" }), VIEWER_HINT);
});

test.each([
  ["anonymous", 0],
  ["viewer", 0],
  ["member", 1],
] as const)("opening a quiet project as %s asks to catch it up %i times", async (role, times) => {
  serve(role);
  let asked = 0;
  server.use(
    http.untyped.get("/api/v1/projects/:project", () =>
      HttpResponse.json({ ...DEMO, access: ACCESS[role], paused: true, quiet: true }),
    ),
    http.post("/api/v1/projects/{project}/catch-up", ({ response }) => {
      asked += 1;
      return response(202).json({ started: true });
    }),
  );
  renderAt("/projects/demo/tasks");

  await screen.findByRole("button", { name: "New task" });
  await expect.poll(() => asked).toBe(times);
});

test.each(["viewer", "member"] as const)(
  "a signed-in %s's settings, an admin's page, opens the project's Home",
  async (role) => {
    serve(role);
    const router = renderAt("/projects/demo/settings");
    await expect.poll(() => router.state.location.pathname).toBe("/projects/demo");
  },
);

test.each([
  ["anonymous", READ_ONLY_HINT],
  ["viewer", VIEWER_HINT],
] as const)("a public project's Inbox opens to the %s, its answers off", async (role, hint) => {
  serve(role);
  server.use(
    http.get("/api/v1/projects/{project}/inbox", ({ request, response }) =>
      response(200).json(
        inboxPage([notification({ id: 1, project_id: 1 })], [], new URL(request.url).searchParams),
      ),
    ),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(runDetail({ id: params.run_id })),
    ),
  );
  const router = renderAt("/projects/demo/inbox");

  const pane = await screen.findByRole("complementary", { name: "Inbox item" });
  expect(router.state.location.pathname).toBe("/projects/demo/inbox");
  await expectReadOnly(within(pane).getByRole("button", { name: /Approve/ }), hint);
  await expectReadOnly(within(pane).getByRole("button", { name: /Decline/ }), hint);
});

test("a member acts: the Inbox, no Settings, New task on, no banner", async () => {
  serve("member");
  const router = renderAt("/projects/demo/tasks");

  await tabsShown(["Home", "Inbox", "Chats", "Tasks", "Runs", "Insights", "Improve"]);
  // every reader has the Inbox tab: New task turns on once the member's access is known
  await waitFor(() => {
    expect(screen.getByRole("button", { name: "New task" })).toBeEnabled();
  });
  expect(screen.queryByText("Read only.")).not.toBeInTheDocument();
  expect(screen.queryByText("Public view, read only.")).not.toBeInTheDocument();

  await router.navigate({ to: "/projects/$project/settings", params: { project: "demo" } });
  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo");
});

test("an admin has every tab, the switcher, and Settings with its Danger zone", async () => {
  serve("admin");
  renderAt("/projects/demo/settings");

  await tabsShown(["Home", "Inbox", "Chats", "Tasks", "Runs", "Insights", "Improve", "Settings"]);
  expect(screen.getByRole("button", { expanded: false, name: /^demo/ })).toBeInTheDocument();
  expect(await screen.findByText("Danger zone")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Pause project" })).toBeEnabled();
  expect(screen.queryByText("Public view, read only.")).not.toBeInTheDocument();
});

test.each([
  ["anonymous", READ_ONLY_HINT],
  ["viewer", VIEWER_HINT],
] as const)(
  "a public project's Chats and Improve open to the %s, their actions off",
  async (role, hint) => {
    serve(role);
    server.use(
      http.get("/api/v1/projects/{project}/benchmarks", ({ response }) => response(200).json([])),
    );
    const router = renderAt("/projects/demo/chats");

    await expectReadOnly(await screen.findByRole("button", { name: /New chat/ }), hint);
    expect(router.state.location.pathname).toBe("/projects/demo/chats");
    await router.navigate({ to: "/projects/$project/improve", params: { project: "demo" } });
    await expect
      .poll(() => router.state.location.pathname)
      .toBe("/projects/demo/improve/benchmarks");
    expect(await screen.findByText("No benchmark tasks yet")).toBeInTheDocument();
    await expectReadOnly(screen.getByRole("button", { name: /Add task/ }), hint);
  },
);

test("Improve, after Insights, opens Benchmarks with its sidebar item current", async () => {
  serve("member");
  server.use(
    http.get("/api/v1/projects/{project}/benchmarks", ({ response }) => response(200).json([])),
  );
  const router = renderAt("/projects/demo/improve");

  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo/improve/benchmarks");
  const nav = within(await screen.findByRole("navigation", { name: "Improve" }));
  expect(nav.getByRole("link", { name: /^Benchmarks/ })).toHaveAttribute("aria-current", "page");
  expect(nav.getByRole("link", { name: /^Experiments/ })).not.toHaveAttribute("aria-current");
  expect(await screen.findByText("No benchmark tasks yet")).toBeInTheDocument();
  const tabs = within(screen.getByRole("navigation", { name: "Project" }));
  expect(tabs.getByRole("link", { name: "Improve" })).toHaveAttribute("aria-current", "page");
});
