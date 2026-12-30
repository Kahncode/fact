import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { YourProjects } from "@/components/home/your-projects";
import { useProjectSummaries } from "@/components/projects/summary";
import { NARROW_QUERY } from "@/lib/narrow";
import { ProjectsPage } from "@/routes/projects";
import { stubMedia } from "@/test/media";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// What every overview of a project shows: Home's cards and rows and Projects' rows and table (docs/spec/ui-home.md).

function project(
  id: number,
  name: string,
  status: Schemas["ProjectOut"]["status"] = "active",
): Schemas["ProjectOut"] {
  return {
    id,
    name,
    home_repo: `example/${name}`,
    repositories: [],
    status,
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    quiet: false,
    first_sync_requested: false,
    starved: false,
  };
}

function activity(name: string, fields: Partial<Schemas["ProjectActivity"]> = {}) {
  return {
    project: name,
    running: 0,
    paused: 0,
    next_up: 0,
    failed_runs: 0,
    cost_usd: "0",
    cost_unknown_steps: 0,
    merged_days: [],
    ...fields,
  };
}

beforeEach(() => {
  server.use(
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        project(1, "atlas"),
        project(2, "shop"),
        project(3, "widgets", "onboarding"),
      ]),
    ),
    http.get("/api/v1/needs-you-counts", ({ response }) =>
      response(200).json([{ project: "atlas", tasks: 4 }]),
    ),
    http.get("/api/v1/project-activity", ({ response }) =>
      response(200).json([
        activity("atlas", {
          running: 2,
          next_up: 5,
          merged_days: [{ day: "2026-11-29", prs: 7 }],
          last_merged_at: "2026-11-29T10:00:00Z",
          cost_usd: "38.4",
        }),
        activity("shop", { paused: 1, cost_usd: "12.5", cost_unknown_steps: 1 }),
        activity("widgets"),
      ]),
    ),
  );
});

function Home() {
  return <YourProjects summaries={useProjectSummaries()} />;
}

function Projects() {
  return <ProjectsPage search={{}} onSearchChange={() => undefined} />;
}

/** The link of the project, once its numbers are read. */
async function overview(name: string, shows: RegExp) {
  const link = await screen.findByRole("link", { name: new RegExp(`^${name}`) });
  await within(link).findByText(shows);
  return link;
}

describe.each([
  ["Home's cards", <Home key="home" />, false],
  ["Home's narrow rows", <Home key="home" />, true],
  ["Projects' narrow rows", <Projects key="projects" />, true],
])("%s", (_, page, narrow) => {
  beforeEach(() => {
    if (narrow) stubMedia(NARROW_QUERY);
  });

  test("show a project's state, numbers, merges and cost, and its paused runs when it has some", async () => {
    renderWithRouter(page);

    const atlas = await overview("atlas", /7 merged/);
    expect(atlas).toHaveAttribute("href", "/projects/atlas");
    expect(atlas).toHaveTextContent(
      /Active.*4 need you · 2 running · 5 next.*7 merged · .+\$38\.40/,
    );
    expect(atlas).not.toHaveTextContent(/paused|\+\?/);
    const shop = await overview("shop", /0 merged/);
    expect(shop).toHaveTextContent(/1 paused · 0 next.*\$12\.50 \+\?/);
  });

  test("show an onboarding project's repository and no numbers, leading to its setup", async () => {
    renderWithRouter(page);

    await overview("atlas", /7 merged/);
    const widgets = screen.getByRole("link", { name: /^widgets/ });
    expect(widgets).toHaveTextContent(/^widgetsOnboarding(→)?example\/widgets(→)?$/);
    expect(widgets).toHaveAttribute("href", "/projects/widgets/onboarding");
  });
});

test("the wide table leaves an onboarding project's cells after State empty", async () => {
  renderWithRouter(<Projects />);

  const row = (await screen.findByRole("link", { name: "widgets" })).closest("tr");
  await screen.findByText("$38.40");
  const cells = within(row as HTMLElement).getAllByRole("cell");
  expect(cells.slice(2).map((cell) => cell.textContent)).toEqual(["", "", "", ""]);
});
