import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { SettingsPage } from "@/routes/settings";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

const SETTINGS = {
  task_source: { kind: "github", path: "tasks", repo: "acme/home" },
  repositories: [{ full_name: "acme/home", role: "backend", default_branch: "trunk" }],
  defaults: { harness: "claude-code", model: "sonnet" },
  runner_pool: "docker",
  require_plan_approval: false,
};

function project(paused: boolean, name = "acme"): Schemas["ProjectDetail"] {
  return {
    id: 1,
    name,
    home_repo: "acme/home",
    path: null,
    repositories: [
      { full_name: "acme/home", role: "backend", default_branch: "trunk", merge_order: 0 },
    ],
    paused,
    held: [],
    settings: SETTINGS,
    settings_error: null,
    settings_lines: { repositories: { start: 3, end: 5 }, task_source: { start: 6, end: 8 } },
    pool: {
      pool: "docker",
      kind: "docker",
      max_concurrent_runs: 3,
      slots: 1,
      active: 2,
      projects: ["acme", "beta"],
      hold: "",
    },
  };
}

const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      types: ["feature"],
      complexities: [],
      stages: [
        { stage: "checks", harness: null, model: "opus", prompt: "fix_checks", max_fixes: 3 },
      ],
      change_sets: [
        {
          step: "ship",
          merge_method: "rebase",
          auto_merge: false,
          classify: {
            schema_paths: ["core/migrations/**"],
            api_paths: [],
            always_review_paths: [],
            review_spec_ambiguous: true,
          },
        },
      ],
      lines: { start: 1, end: 9 },
    },
  ],
};

function serve(state: { paused: boolean; calls: string[] }, name = "acme") {
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json(project(state.paused, name)),
    ),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.post("/api/v1/projects/{project}/pause", ({ response }) => {
      state.calls.push("pause");
      state.paused = true;
      return response(200).json(project(true));
    }),
    http.post("/api/v1/projects/{project}/resume", ({ response }) => {
      state.calls.push("resume");
      state.paused = false;
      return response(200).json(project(false));
    }),
  );
}

test("the danger zone pauses the project, then resumes it", async () => {
  const state = { paused: false, calls: [] as string[] };
  serve(state);
  renderWithQuery(<SettingsPage project="acme" />);

  fireEvent.click(await screen.findByRole("button", { name: "Pause project" }));
  fireEvent.click(await screen.findByRole("button", { name: "Resume project" }));

  expect(await screen.findByRole("button", { name: "Pause project" })).toBeInTheDocument();
  expect(state.calls).toEqual(["pause", "resume"]);
});

test("the header edits the project file on GitHub; each pencil shows its section's lines", async () => {
  serve({ paused: false, calls: [] });
  renderWithQuery(<SettingsPage project="acme" />);

  expect(await screen.findByLabelText("Plan approval")).toHaveTextContent("Not required");
  expect(screen.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/acme/home/edit/trunk/.fact/project.yaml",
  );
  expect(screen.getByRole("button", { name: "AI edit" })).toBeDisabled();
  const repositories = screen.getByRole("region", { name: "Repositories" });
  expect(
    within(repositories).getByRole("link", {
      name: "View .fact/project.yaml on GitHub at this section",
    }),
  ).toHaveAttribute("href", "https://github.com/acme/home/blob/trunk/.fact/project.yaml#L3-L5");
  const pool = screen.getByRole("region", { name: "Runner pool" }); // at its default: not in the file
  expect(
    within(pool).getByRole("link", { name: "View .fact/project.yaml on GitHub at this section" }),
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
  expect(order).toEqual(["General", "Repositories", "Workflows", "Runner pool", "Danger zone"]);
});

test("the factory project's settings are read-only: no edit action and no danger zone", async () => {
  serve({ paused: false, calls: [] }, "factory");
  renderWithQuery(<SettingsPage project="factory" />);

  expect(await screen.findByLabelText("Plan approval")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /on GitHub/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "AI edit" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Pause project" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Danger zone" })).not.toBeInTheDocument();
});

test("merging and classify rules show under the workflow's change set, not the project", async () => {
  serve({ paused: false, calls: [] });
  renderWithQuery(<SettingsPage project="acme" />);

  const step = await screen.findByRole("region", { name: "Change set ship" });
  expect(within(screen.getByRole("article", { name: "standard" })).getByRole("region")).toBe(step);
  expect(within(step).getByLabelText("Merge method")).toHaveTextContent("rebase");
  expect(within(step).getByLabelText("Auto-merge")).toHaveTextContent("Off");
  expect(within(step).getByLabelText("Schema paths")).toHaveTextContent("core/migrations/**");
  const general = screen.getByRole("region", { name: "General" });
  expect(within(general).queryByLabelText("Merge method")).not.toBeInTheDocument();
});

test("the runner pool shows by name with its cap and the load of every project on it", async () => {
  serve({ paused: false, calls: [] });
  renderWithQuery(<SettingsPage project="acme" />);

  const pool = await screen.findByRole("region", { name: "Runner pool" });
  expect(within(pool).getByLabelText("Pool")).toHaveTextContent("docker");
  expect(within(pool).getByLabelText("Active runs")).toHaveTextContent(
    "2 of 3 · shared by acme, beta",
  );
});
