import { fireEvent, screen } from "@testing-library/react";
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
  auto_merge: true,
  merge_method: "rebase",
  classify: {
    schema_paths: ["core/migrations/**"],
    api_paths: [],
    always_review_paths: [],
    review_spec_ambiguous: true,
  },
};

function project(paused: boolean): Schemas["ProjectDetail"] {
  return {
    id: 1,
    name: "acme",
    home_repo: "acme/home",
    path: null,
    repositories: [
      { full_name: "acme/home", role: "backend", default_branch: "trunk", merge_order: 0 },
    ],
    paused,
    held: [],
    settings: SETTINGS,
    settings_error: null,
    pool: {
      pool: "docker",
      kind: "docker",
      max_concurrent_runs: 3,
      active: 2,
      projects: ["acme", "beta"],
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
    },
  ],
};

function serve(state: { paused: boolean; calls: string[] }) {
  server.use(
    http.get("/api/v1/projects/{name}", ({ response }) =>
      response(200).json(project(state.paused)),
    ),
    http.get("/api/v1/projects/{name}/workflows", ({ response }) => response(200).json(WORKFLOWS)),
    http.post("/api/v1/projects/{name}/pause", ({ response }) => {
      state.calls.push("pause");
      state.paused = true;
      return response(200).json(project(true));
    }),
    http.post("/api/v1/projects/{name}/resume", ({ response }) => {
      state.calls.push("resume");
      state.paused = false;
      return response(200).json(project(false));
    }),
  );
}

test("the pause switch pauses the project, then resumes it", async () => {
  const state = { paused: false, calls: [] as string[] };
  serve(state);
  renderWithQuery(<SettingsPage project="acme" />);

  const toggle = await screen.findByRole("switch", { name: "Pause project" });
  expect(toggle).toHaveAttribute("aria-checked", "false");
  fireEvent.click(toggle);

  expect(await screen.findByText("Paused")).toBeInTheDocument();
  expect(toggle).toHaveAttribute("aria-checked", "true");
  fireEvent.click(toggle);

  expect(await screen.findByText("Running")).toBeInTheDocument();
  expect(state.calls).toEqual(["pause", "resume"]);
});

test("Edit on GitHub opens each config file on the home's default branch", async () => {
  serve({ paused: false, calls: [] });
  renderWithQuery(<SettingsPage project="acme" />);

  expect(await screen.findByLabelText("Merge method")).toHaveTextContent("rebase");
  expect(screen.getByRole("link", { name: "Edit .fact/project.yaml on GitHub" })).toHaveAttribute(
    "href",
    "https://github.com/acme/home/edit/trunk/.fact/project.yaml",
  );
  expect(
    await screen.findByRole("link", { name: "Edit .fact/workflows/standard.yaml on GitHub" }),
  ).toHaveAttribute(
    "href",
    "https://github.com/acme/home/edit/trunk/.fact/workflows/standard.yaml",
  );
});

test("the runner pool shows by name with its cap and the load of every project on it", async () => {
  serve({ paused: false, calls: [] });
  renderWithQuery(<SettingsPage project="acme" />);

  expect(await screen.findByLabelText("Runner pool")).toHaveTextContent("docker");
  expect(screen.getByLabelText("Active runs")).toHaveTextContent("2 of 3 · shared by acme, beta");
});
