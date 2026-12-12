import { createRoute } from "@tanstack/react-router";

import { parseInsightsSearch } from "@/lib/insights";
import { parseRunsSearch } from "@/lib/runs-search";
import { parseTasksSearch } from "@/lib/tasks-search";
import { rootRoute } from "@/root-route";
import { inboxSearch } from "@/route-search";
import { EditPage } from "@/routes/edit";
import { ProjectHomePage } from "@/routes/home";
import { InboxPage } from "@/routes/inbox";
import { InsightsPage } from "@/routes/insights";
import { OnboardingPage } from "@/routes/onboarding";
import { NewPlanPage, PlanPage } from "@/routes/plan";
import { ProjectLayout } from "@/routes/project";
import { RunPage } from "@/routes/run";
import { RunsPage } from "@/routes/runs";
import { SettingsPage } from "@/routes/settings";
import { TaskPage, TasksPage } from "@/routes/tasks";

export const projectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects/$project",
  component: ProjectLayout,
});

// A project's default page: its Home.
export const projectHomeRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "/",
  component: function ProjectHome() {
    const { project } = projectHomeRoute.useParams();
    return <ProjectHomePage project={project} />;
  },
});

export const inboxRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "inbox",
  validateSearch: inboxSearch,
  component: InboxPage,
});

export const projectRunsRoute = createRoute({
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

// The Tasks tab, its view and filters in the URL (`?view=all&state=&type=&text=`).
export const projectTasksRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks",
  validateSearch: parseTasksSearch,
  component: function ProjectTasks() {
    const { project } = projectTasksRoute.useParams();
    const navigate = projectTasksRoute.useNavigate();
    return (
      <TasksPage
        project={project}
        search={projectTasksRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search })}
      />
    );
  },
});

// One task's page; the key (`gh:owner/repo#12`, `fact:<project>/<name>`) is one encoded path segment.
export const projectTaskRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks/$key",
  component: function ProjectTask() {
    const { project, key } = projectTaskRoute.useParams();
    return <TaskPage project={project} taskKey={key} />;
  },
});

// A task's planning view (a session task's page opens on it).
export const projectTaskPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks/$key/plan",
  component: function ProjectTaskPlan() {
    const { project, key } = projectTaskPlanRoute.useParams();
    return <PlanPage project={project} taskKey={key} />;
  },
});

// A new planning session before its first message (New task): Send creates its session task and opens its view.
export const projectNewPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "plan",
  component: function ProjectNewPlan() {
    const { project } = projectNewPlanRoute.useParams();
    return <NewPlanPage project={project} />;
  },
});

// A project's AI edit, the session page's AI edit variant; `?message=` prefills its first message, sent only by Send.
export const projectEditRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "edit",
  validateSearch: (search: Record<string, unknown>): { message?: string | undefined } => ({
    message: typeof search.message === "string" && search.message ? search.message : undefined,
  }),
  component: function ProjectEdit() {
    const { project } = projectEditRoute.useParams();
    const navigate = projectEditRoute.useNavigate();
    return (
      <EditPage
        project={project}
        message={projectEditRoute.useSearch().message}
        onStarted={() => void navigate({ search: {}, replace: true })}
      />
    );
  },
});

// One run's page; the step attempt whose side panel is open is `?step=<id>`.
export const projectRunRoute = createRoute({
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
        onStepChange={(step) => void navigate({ search: { step }, resetScroll: false })}
      />
    );
  },
});

// The Insights tab: the project view, or one workflow's (`?workflow=`, `?version=`), over a time range (`?range=`).
// The page scrolls itself where a change of view asks it to (a version picked further down goes back to the top).
export const projectInsightsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "insights",
  validateSearch: parseInsightsSearch,
  component: function ProjectInsights() {
    const { project } = projectInsightsRoute.useParams();
    const navigate = projectInsightsRoute.useNavigate();
    return (
      <InsightsPage
        project={project}
        search={projectInsightsRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search, resetScroll: false })}
      />
    );
  },
});

export const projectSettingsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "settings",
  component: function ProjectSettings() {
    const { project } = projectSettingsRoute.useParams();
    const navigate = projectSettingsRoute.useNavigate();
    return (
      <SettingsPage
        project={project}
        onDeleted={(deleted) => void navigate({ to: "/", search: { deleted } })}
      />
    );
  },
});

// An onboarding project's one page (`ProjectLayout` sends every other page of it here until it is active).
export const projectOnboardingRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "onboarding",
  component: function ProjectOnboarding() {
    const { project } = projectOnboardingRoute.useParams();
    const navigate = projectOnboardingRoute.useNavigate();
    return (
      <OnboardingPage project={project} onAbandoned={() => void navigate({ to: "/projects" })} />
    );
  },
});
