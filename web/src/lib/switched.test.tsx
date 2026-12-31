import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { beforeEach, expect, test } from "vitest";

import { DEMO, renderAt, serve } from "@/test/public-view";
import { http, server } from "@/test/server";

// What a switch of project carried over that the project picked turns out to lack (docs/spec/ui.md, Switching
// project), in the app's own routes: `demo` has no workflow and no scorer but those a test serves.

const read: string[] = [];

beforeEach(() => {
  read.length = 0;
  serve("member");
  server.use(
    http.untyped.get("/api/v1/projects", () =>
      HttpResponse.json([DEMO, { ...DEMO, id: 2, name: "shop" }]),
    ),
    http.untyped.get("/api/v1/projects/:project", ({ params }) =>
      HttpResponse.json({ ...DEMO, name: params.project, access: "write", settings: null }),
    ),
    http.get("/api/v1/projects/{project}/workflows", ({ params, response }) => {
      read.push(params.project);
      return response(200).json({
        workflows: params.project === "demo" ? [workflow("standard")] : [workflow("plan")],
      });
    }),
  );
});

function workflow(name: string) {
  return { name, path: `.fact/workflows/${name}.yaml`, stages: [], change_sets: [] };
}

async function switchTo(router: ReturnType<typeof renderAt>, path: string) {
  await act(async () => {
    router.history.push(path, { switchedTo: "demo" });
    await router.load();
  });
}

test("a switch to a project without the workflow opens Insights' overview, and Back returns", async () => {
  const router = renderAt("/projects/demo/insights?range=30d&workflow=standard");
  fireEvent.click(await screen.findByRole("button", { name: "demo" }));
  const menu = await screen.findByRole("menu", { name: "Switch project" });

  fireEvent.click(await within(menu).findByRole("menuitem", { name: /^shop/ }));

  await waitFor(() => {
    expect(router.state.location.search).toEqual({ range: "30d" });
  });
  expect(router.state.location.pathname).toBe("/projects/shop/insights");
  act(() => {
    router.history.back();
  });
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/demo/insights");
  });
  expect(router.state.location.search).toEqual({ range: "30d", workflow: "standard" });
});

test("a workflow no longer defined keeps its dashboard when its address was not opened by a switch", async () => {
  const router = renderAt("/projects/demo/insights?workflow=retired");

  const nav = within(await screen.findByRole("navigation", { name: "Insights" }));
  // the list has loaded, and the dashboard stays
  await nav.findByRole("link", { name: "standard" });
  expect(router.state.location.search).toEqual({ workflow: "retired" });
});

test.each([
  ['workflow=["plan","standard"]&stage=checks', { workflow: ["standard"], stage: "checks" }],
  [
    'workflow=["plan"]&stage=checks&attempts=2&failed_stage=checks&outcome=failed',
    { outcome: "failed" },
  ],
])("a switch drops the workflows the project lacks from Runs: %s", async (query, kept) => {
  const router = renderAt("/projects/demo");

  await switchTo(router, `/projects/demo/runs?${query}`);

  await waitFor(() => {
    expect(router.state.location.search).toEqual(kept);
  });
});

test("nothing is dropped when the workflow list fails to load", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/workflows", () => {
      read.push("failed");
      return new HttpResponse(null, { status: 500 });
    }),
  );
  const router = renderAt("/projects/demo");

  await switchTo(router, "/projects/demo/runs?workflow=plan");

  await screen.findByText("No runs match these filters.");
  await waitFor(() => {
    expect(read).toContain("failed");
  });
  expect(router.state.location.search).toEqual({ workflow: "plan" });
});

test("a switch from a scorer the project lacks opens Scorers", async () => {
  server.use(
    http.get(
      "/api/v1/projects/{project}/scorers/{name}",
      () => new HttpResponse(null, { status: 404 }),
    ),
  );
  const router = renderAt("/projects/demo");

  await switchTo(router, "/projects/demo/improve/scorers/quality");

  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/demo/improve/scorers");
  });
});
