import { createRootRoute, createRoute, createRouter } from "@tanstack/react-router";

import { Page } from "@/components/page";
import { AppShell } from "@/components/shell/app-shell";
import { Empty } from "@/components/states";
import { HomePage } from "@/routes/home";
import { ProjectLayout, ProjectTabPage } from "@/routes/project";
import { ProjectsPage } from "@/routes/projects";
import { RunPage } from "@/routes/run";
import { RunsPage } from "@/routes/runs";
import { parseRunsSearch } from "@/lib/runs-search";

// Pages and URLs (docs/spec/11-ui-and-notifications.md): `/`, `/projects`, `/runs`, and a project at `/<project>` with its
// tabs. Static paths win over `$project`, so a project cannot be reached under a name the app uses itself.

const rootRoute = createRootRoute({
  component: AppShell,
  notFoundComponent: () => (
    <Page title="Not found">
      <Empty title="There is no page here" />
    </Page>
  ),
});

const homeRoute = createRoute({ getParentRoute: () => rootRoute, path: "/", component: HomePage });

const projectsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects",
  component: ProjectsPage,
});

// Runs across projects; a project's Runs tab is the same page scoped to it.
const runsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/runs",
  validateSearch: parseRunsSearch,
  component: function AllRuns() {
    const navigate = runsRoute.useNavigate();
    return (
      <RunsPage
        search={runsRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search })}
      />
    );
  },
});

const projectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "$project",
  component: ProjectLayout,
});

function tab<const TPath extends string>(path: TPath, title: string) {
  return createRoute({
    getParentRoute: () => projectRoute,
    path,
    component: () => <ProjectTabPage title={title} />,
  });
}

const projectRunsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "runs",
  validateSearch: parseRunsSearch,
  component: function ProjectRuns() {
    const { project } = projectRunsRoute.useParams();
    const navigate = projectRunsRoute.useNavigate();
    return (
      <RunsPage
        project={project}
        search={projectRunsRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search })}
      />
    );
  },
});

// One run's page; the step attempt whose side panel is open is `?step=<id>`.
const projectRunRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "runs/$runId",
  validateSearch: (search: Record<string, unknown>): { step?: string | undefined } => ({
    step: typeof search.step === "string" && search.step ? search.step : undefined,
  }),
  component: function ProjectRun() {
    const { project, runId } = projectRunRoute.useParams();
    const navigate = projectRunRoute.useNavigate();
    return (
      <RunPage
        runId={runId}
        project={project}
        step={projectRunRoute.useSearch().step}
        onStepChange={(step) => void navigate({ search: { step } })}
      />
    );
  },
});

const routeTree = rootRoute.addChildren([
  homeRoute,
  projectsRoute,
  runsRoute,
  projectRoute.addChildren([
    tab("/", "Home"),
    tab("inbox", "Inbox"),
    tab("tasks", "Tasks"),
    projectRunsRoute,
    projectRunRoute,
    tab("insights", "Insights"),
    tab("settings", "Settings"),
  ]),
]);

export const router = createRouter({ routeTree });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
