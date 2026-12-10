import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { AI_EDIT_ADMINS } from "@/components/settings/ai-edit";
import { SettingsPage } from "@/routes/settings";
import { task } from "@/test/fixtures";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const SETTINGS = {
  task_source: { type: "github", repo: "acme/home" },
  repositories: [{ full_name: "acme/home", role: "backend", default_branch: "trunk" }],
  runner_pool: "docker",
};

interface State {
  name?: string;
  paused: boolean;
  openRuns?: number;
  visibility?: Schemas["ProjectDetail"]["visibility"];
  /** The repositories the API finds not public when asked to make the project public. */
  privateRepos?: string[];
  /** The project's current AI edit. */
  edit?: Schemas["CurrentEdit"];
  calls: string[];
}

function project(
  paused: boolean,
  openRuns = 0,
  name = "acme",
  visibility: Schemas["ProjectDetail"]["visibility"] = "private",
): Schemas["ProjectDetail"] {
  return {
    id: 1,
    name,
    home_repo: "acme/home",
    status: "active",
    path: null,
    repositories: [
      { full_name: "acme/home", role: "backend", default_branch: "trunk", merge_order: 0 },
    ],
    paused,
    visibility,
    access: "write",
    open_runs: openRuns,
    held: [],
    settings: SETTINGS,
    settings_error: null,
    settings_lines: { repositories: { start: 3, end: 5 }, task_source: { start: 6, end: 8 } },
    pool: {
      pool: "acme/docker",
      pool_type: "docker",
      max_concurrent_runs: 3,
      slots: 1,
      active: 2,
      projects: ["acme"],
      hold: "",
    },
  };
}

const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  secrets: [],
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      types: ["feature"],
      complexities: [],
      stages: [{ stage: "checks", prompt: "fix_checks", max_fixes: 3 }],
      change_sets: [
        {
          step: "ship",
          merge_method: "rebase",
          auto_merge: false,
        },
      ],
      lines: { start: 1, end: 9 },
    },
  ],
};

const INSIGHTS: Schemas["ProjectInsights"] = {
  from: "1970-01-01T00:00:00Z",
  to: "2026-12-01T12:00:00Z",
  project: "acme",
  runs: 12,
  days: [],
  merged_days: [],
  cost_days: [],
  action_days: [],
  tasks_done: 4,
  cost_usd: "42.50",
  cost_unknown_steps: 0,
  cost_per_task_usd: null,
  needed_person_share: null,
  auto_merged_share: null,
  stages: [],
  tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  models: [],
};

function serve(state: State) {
  const current = () => project(state.paused, state.openRuns, state.name, state.visibility);
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(current())),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.post("/api/v1/projects/{project}/pause", ({ response }) => {
      state.calls.push("pause");
      state.paused = true;
      return response(200).json(current());
    }),
    http.post("/api/v1/projects/{project}/resume", ({ response }) => {
      state.calls.push("resume");
      state.paused = false;
      return response(200).json(current());
    }),
    http.put("/api/v1/projects/{project}/visibility", async ({ request, response }) => {
      const { visibility } = await request.json();
      state.calls.push(visibility);
      if (visibility === "public" && state.privateRepos?.length) {
        const detail = `acme cannot be public: not public on GitHub or not readable by the App: ${state.privateRepos.join(", ")}`;
        // the schema declares no 409: the route raises it as an HTTPException
        return response.untyped(HttpResponse.json({ detail }, { status: 409 }));
      }
      state.visibility = visibility;
      return response(200).json(current());
    }),
    http.get("/api/v1/projects/{project}/edit", ({ response }) =>
      response(200).json(state.edit ?? { state: "none" }),
    ),
    http.post("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      const { message } = await request.json();
      state.calls.push(`edit "${message}"`);
      const run = {
        run_id: "r-edit",
        workflow_id: "w",
        workflow_type: "edit",
        project: "_factory",
        temporal_url: "",
      };
      return response(201).json({ key: "fact:_factory/edit-1", run, resumed: false });
    }),
    http.get("/api/v1/projects/{project}/insights", ({ response }) => response(200).json(INSIGHTS)),
    http.get("/api/v1/projects/{project}/repository-setup", ({ response }) =>
      response(200).json({ repositories: [] }),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) =>
      response(200).json([
        {
          name: "acme/docker",
          pool_type: "docker",
          tokens: [],
          max_concurrent_runs: 3,
          hold: "",
          slots_held: 0,
          connections: [],
          waiting: [],
        },
      ]),
    ),
    http.get("/api/v1/projects/{project}/repository-confirmations", ({ response }) =>
      response(200).json({ waiting: [] }),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json([task({ key: "gh:acme/home#1" }), task({ key: "gh:acme/home#2" })]),
    ),
    http.delete("/api/v1/projects/{project}", async ({ request, response }) => {
      const body = await request.json();
      state.calls.push(`delete ${body.name}`);
      return response(204).empty();
    }),
  );
}

const NO_DELETE = () => {
  throw new Error("not deleted");
};

test("the danger zone pauses the project, then resumes it", async () => {
  const state = { paused: false, calls: [] as string[] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Pause project" }));
  fireEvent.click(await screen.findByRole("button", { name: "Resume project" }));

  expect(await screen.findByRole("button", { name: "Pause project" })).toBeInTheDocument();
  expect(state.calls).toEqual(["pause", "resume"]);
});

test("with no open run, typing the project's name enables Delete, which deletes it and leaves", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  const onDeleted = vi.fn();
  renderWithRouter(<SettingsPage project="acme" onDeleted={onDeleted} />);

  fireEvent.click(await screen.findByRole("button", { name: "Delete project" }));
  const dialog = screen.getByRole("dialog", { name: "Delete acme" });
  expect(
    await within(dialog).findByText(/12 runs .* and 2 tasks, its costs \(\$42\.50\)/),
  ).toBeInTheDocument();
  expect(within(dialog).getByText(/Nothing on GitHub changes/)).toBeInTheDocument();
  const confirm = within(dialog).getByRole("button", { name: "Delete project" });
  const name = within(dialog).getByRole("textbox", { name: "Type acme to confirm" });
  fireEvent.change(name, { target: { value: "acm" } });
  expect(confirm).toBeDisabled();
  fireEvent.change(name, { target: { value: "acme" } });
  fireEvent.click(confirm);

  await vi.waitFor(() => {
    expect(onDeleted).toHaveBeenCalledWith("acme");
  });
  expect(state.calls).toEqual(["delete acme"]);
});

test("with open runs, the delete row pauses the project, then offers a disabled Delete", async () => {
  const state: State = { paused: false, openRuns: 2, calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  const row = await screen.findByRole("group", { name: "Delete this project" });
  expect(
    within(row).getByText(
      "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project.",
    ),
  ).toBeInTheDocument();
  fireEvent.click(within(row).getByRole("button", { name: "Pause project" }));

  expect(await within(row).findByRole("button", { name: "Delete project" })).toBeDisabled();
  expect(
    within(row).getByText(
      "A project with a run in progress cannot be deleted. Wait for it, stop it, or pause the project.",
    ),
  ).toBeInTheDocument();
  expect(state.calls).toEqual(["pause"]);
});

test("Make public says what becomes readable, needs the name typed, then the row offers Make private", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Make public" }));
  const dialog = screen.getByRole("dialog", { name: "Make acme public" });
  expect(within(dialog).getByText("step logs and agent transcripts")).toBeInTheDocument();
  expect(within(dialog).getByText(/scrubber is best-effort/)).toBeInTheDocument();
  expect(within(dialog).getByText(/cannot recall what was already seen/)).toBeInTheDocument();
  const confirm = within(dialog).getByRole("button", { name: "Make public" });
  const name = within(dialog).getByRole("textbox", { name: "Type acme to confirm" });
  fireEvent.change(name, { target: { value: "acm" } });
  expect(confirm).toBeDisabled();
  fireEvent.change(name, { target: { value: "acme" } });
  fireEvent.click(confirm);

  const row = await screen.findByRole("group", { name: "This project is public" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  fireEvent.click(within(row).getByRole("button", { name: "Make private" }));

  expect(await screen.findByRole("button", { name: "Make public" })).toBeInTheDocument();
  expect(state.calls).toEqual(["public", "private"]);
});

test("a refused Make public shows the repositories that are not public in the dialog", async () => {
  const state: State = { paused: false, privateRepos: ["acme/home", "acme/api"], calls: [] };
  serve(state);
  renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "Make public" }));
  const dialog = screen.getByRole("dialog", { name: "Make acme public" });
  fireEvent.change(within(dialog).getByRole("textbox"), { target: { value: "acme" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Make public" }));

  expect(await within(dialog).findByText(/acme\/home, acme\/api/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Make private" })).not.toBeInTheDocument();
});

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

test("AI edit starts the project's edit and opens its page, where the agent speaks first", async () => {
  const state: State = { paused: false, calls: [] };
  serve(state);
  const { router } = renderWithRouter(<SettingsPage project="acme" onDeleted={NO_DELETE} />);

  fireEvent.click(await screen.findByRole("button", { name: "AI edit" }));
  await vi.waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/edit");
  });
  expect(state.calls).toEqual(['edit ""']);
});

test("while an edit's PR is open the header says so, and AI edit continues it", async () => {
  const pr = { repo: "acme/home", number: 12, url: "https://github.com/acme/home/pull/12" };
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
    "/projects/acme/edit",
  );
  await expectReadOnly(screen.getByRole("button", { name: "AI edit" }), AI_EDIT_ADMINS);
});

test("the factory project's settings are read-only: no edit action and no danger zone", async () => {
  serve({ name: "_factory", paused: false, calls: [] });
  renderWithRouter(<SettingsPage project="_factory" onDeleted={NO_DELETE} />);

  expect(await screen.findByLabelText("Task tracker")).toHaveTextContent("acme/home");
  expect(screen.queryByRole("link", { name: /on GitHub/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "AI edit" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Pause project" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Delete project" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Danger zone" })).not.toBeInTheDocument();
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
