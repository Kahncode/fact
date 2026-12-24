import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { AI_EDIT_ADMINS } from "@/components/settings/edit-button";
import { SettingsPage } from "@/routes/settings";
import { NO_DELETE, serve, type State } from "@/routes/settings.fixtures";
import { http, server } from "@/test/server";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";

test("the header edits the project file on GitHub; each pencil shows its section's lines", async () => {
  serve({ paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  expect(await screen.findByLabelText("Task tracker")).toHaveTextContent("acme/home");
  expect(screen.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/acme/home/edit/trunk/.fact/project.yaml",
  );
  expect(screen.getByRole("button", { name: "AI edit" })).toBeEnabled();
  const repositories = screen.getByRole("region", { name: "Repositories" });
  expect(
    within(repositories).getByRole("link", {
      name: "View .fact/project.yaml on GitHub at this section",
    }),
  ).toHaveAttribute("href", "https://github.com/acme/home/blob/trunk/.fact/project.yaml#L3-L5");
  const runners = screen.getByRole("region", { name: "Runners" }); // its pools at their default: not in the file
  expect(
    within(runners).getByRole("link", {
      name: "View .fact/project.yaml on GitHub at this section",
    }),
  ).toHaveAttribute("href", "https://github.com/acme/home/edit/trunk/.fact/project.yaml");
  expect(
    await screen.findByRole("link", {
      name: "View .fact/workflows/standard.yaml on GitHub at this section",
    }),
  ).toHaveAttribute(
    "href",
    "https://github.com/acme/home/blob/trunk/.fact/workflows/standard.yaml#L1-L9",
  );
  const order = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
  expect(order).toEqual(["General", "Repositories", "Workflows", "Runners", "Danger zone"]);
});

test("a workflow of the base the project extends says so and opens there", async () => {
  serve({ paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const workflow = await screen.findByRole("article", { name: "plan" });
  expect(workflow).toHaveTextContent("from fact's stock workflows");
  expect(within(workflow).getByRole("link")).toHaveAttribute(
    "href",
    "https://github.com/acme/fact/blob/c79323c/.fact/workflows/plan.yaml#L1-L4",
  );
});

test("AI edit starts the project's edit and opens its chat, where the agent speaks first", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  const { router } = renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "AI edit" }));
  await vi.waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/chats/edit");
  });
  expect(state.calls).toEqual(['edit ""']);
});

test("while an edit's PR is open the header says so, and AI edit continues it", async () => {
  const pr = {
    repo: "acme/home",
    number: 12,
    url: "https://github.com/acme/home/pull/12",
    state: "open" as const,
  };
  const state: State = { paused: false, calls: [], edit: { state: "open_pr", key: "k", pr } };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  expect(await screen.findByRole("link", { name: "Edit in review: PR #12" })).toHaveAttribute(
    "href",
    pr.url,
  );
  fireEvent.click(screen.getByRole("button", { name: "AI edit" }));
  await vi.waitFor(() => {
    expect(state.calls).toEqual(['edit ""']);
  });
});

test("a draft edit shows beside AI edit; a member sees AI edit off, saying why", async () => {
  serve({ paused: false, calls: [], edit: { state: "draft", key: "k", run_id: "r1" } });
  renderWithRouter(asSignedIn("write", <SettingsPage project="acme" onDeleted={NO_DELETE} />));

  expect(await screen.findByRole("link", { name: "Draft edit" })).toHaveAttribute(
    "href",
    "/projects/acme/chats/edit",
  );
  await expectReadOnly(screen.getByRole("button", { name: "AI edit" }), AI_EDIT_ADMINS);
});

test("the factory project's settings are read-only: no edit action and no danger zone, and a factory admin opens its pools", async () => {
  serve({ name: "_factory", paused: false, calls: [] });
  server.use(
    http.get("/api/v1/auth/session", ({ response }) =>
      response(200).json({ auth_class: "user", factory_admin: true, can_invite: false }),
    ),
  );
  renderWithRouter(<SettingsPage project="_factory" onDeleted={NO_DELETE} />);

  expect(await screen.findByLabelText("Task tracker")).toHaveTextContent("acme/home");
  expect(screen.queryByRole("link", { name: /on GitHub/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "AI edit" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Pause project" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete project" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Danger zone" })).not.toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Open Pools" })).toHaveAttribute(
    "href",
    "/admin/pools",
  );
});

test("merging shows under the workflow's change set, not the project, and no classify rules", async () => {
  serve({ paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const step = await screen.findByRole("region", { name: "Change set ship" });
  expect(within(screen.getByRole("article", { name: "standard" })).getByRole("region")).toBe(step);
  expect(within(step).getByLabelText("Merge method")).toHaveTextContent("rebase");
  expect(within(step).getByLabelText("Auto-merge")).toHaveTextContent("Off");
  expect(within(step).queryByLabelText("Schema paths")).not.toBeInTheDocument(); // the project's own code
  const general = screen.getByRole("region", { name: "General" });
  expect(within(general).queryByLabelText("Merge method")).not.toBeInTheDocument();
});

test("a project admin sees the Runners section, with a card per pool; a member and a public visitor do not", async () => {
  serve({ paused: false, calls: [] });
  const admin = renderWithRouter(
    asSignedIn("admin", <SettingsPage project="acme" onDeleted={NO_DELETE} />),
  );

  const runners = await screen.findByRole("region", { name: "Runners" });
  expect(await within(runners).findByRole("region", { name: "Pool docker" })).toBeInTheDocument();
  admin.unmount();

  for (const ui of [
    asSignedIn("write", <SettingsPage project="acme" onDeleted={NO_DELETE} />),
    asReader(<SettingsPage project="acme" onDeleted={NO_DELETE} />),
  ]) {
    const shown = renderWithRouter(ui);
    expect(await screen.findByRole("region", { name: "Workflows" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Runners" })).not.toBeInTheDocument();
    shown.unmount();
  }
});
