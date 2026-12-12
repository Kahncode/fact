import { createRootRoute, createRoute, createRouter, redirect } from "@tanstack/react-router";

import { NotFoundPage } from "@/components/not-found";
import { AppShell } from "@/components/shell/app-shell";
import { AdminPage } from "@/routes/admin";
import { HomePage, ProjectHomePage } from "@/routes/home";
import { InboxPage } from "@/routes/inbox";
import { InsightsPage } from "@/routes/insights";
import { LoginPage } from "@/routes/login";
import { ProjectLayout } from "@/routes/project";
import { NewProjectPage } from "@/routes/new-project";
import { OnboardingPage } from "@/routes/onboarding";
import { EditPage } from "@/routes/edit";
import { NewPlanPage, PlanPage } from "@/routes/plan";
import { ProjectsPage } from "@/routes/projects";
import { RunPage } from "@/routes/run";
import { RunsPage } from "@/routes/runs";
import { SettingsPage } from "@/routes/settings";
import { TaskPage, TasksPage } from "@/routes/tasks";
import { parseInsightsSearch } from "@/lib/insights";
import { parseRunsSearch } from "@/lib/runs-search";
import { parseTasksSearch } from "@/lib/tasks-search";
import { LOGIN_PATH, openSignedOut, signedIn } from "@/lib/session";

// Pages and URLs (docs/spec/11-ui-and-notifications.md): `/` (your inbox across projects), `/projects`,
// `/new/project`, `/admin` (the factory's admin pages, `/admin/pools` first), and a project at `/projects/<project>` with its tabs. URLs are namespaced, never reserved: a path level
// holds fixed words or one parameter, never both (`router.test.ts` checks it), so any project name reaches its pages.
// A signed-out browser sees `/login` (outside the app shell) and the pages of a public project, read only (Public view);
// any other page goes to `/login`, and back to the page it asked for once signed in.

const rootRoute = createRootRoute({
  beforeLoad: async ({ location }) => {
    if (location.pathname === LOGIN_PATH || (await signedIn())) return;
    if (!(await openSignedOut(location.pathname))) {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
      throw redirect({ to: LOGIN_PATH, search: { redirect: location.href } });
    }
  },
  component: AppShell,
  notFoundComponent: NotFoundPage,
});

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: LOGIN_PATH,
  validateSearch: (search: Record<string, unknown>): { redirect?: string | undefined } => ({
    redirect: typeof search.redirect === "string" ? search.redirect : undefined,
  }),
  component: function Login() {
    return <LoginPage redirect={loginRoute.useSearch().redirect} onSignedIn={goTo} />;
  },
});

const projectsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects",
  component: ProjectsPage,
});

const newProjectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/new/project",
  component: function NewProjectRoute() {
    const navigate = newProjectRoute.useNavigate();
    return (
      <NewProjectPage
        onRegistered={(project) =>
          navigate({ to: "/projects/$project/onboarding", params: { project } })
        }
      />
    );
  },
});

// Admin: `/admin` opens its first page, Pools; each page is a fixed word under it.
const adminRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/admin",
});

const adminIndexRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "/",
  beforeLoad: () => {
    // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
    throw redirect({ to: "/admin/pools", replace: true });
  },
});

const adminPoolsRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "pools",
  component: () => <AdminPage page="pools" />,
});

const projectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects/$project",
  component: ProjectLayout,
});

// A project's default page: its Home.
const projectHomeRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "/",
  component: function ProjectHome() {
    const { project } = projectHomeRoute.useParams();
    return <ProjectHomePage project={project} />;
  },
});

/** The `item` search parameter: the opened notification, so a desktop notification can open it. */
function inboxSearch(search: Record<string, unknown>): { item?: number } {
  const item = Number(search.item);
  return Number.isInteger(item) && item > 0 ? { item } : {};
}

/** A non-empty string search parameter, else nothing. */
function text(value: unknown): string | undefined {
  return typeof value === "string" && value ? value : undefined;
}

/**
 * The user home's search: the opened item, the project its inbox is filtered to, and the project just deleted (its
 * notice).
 */
function homeSearch(search: Record<string, unknown>): {
  item?: number;
  deleted?: string;
} {
  const deleted = text(search.deleted);
  return { ...inboxSearch(search), ...(deleted && { deleted }) };
}

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  validateSearch: homeSearch,
  component: HomePage,
});

const inboxRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "inbox",
  validateSearch: inboxSearch,
  component: InboxPage,
});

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

// The Tasks tab, its view and filters in the URL (`?view=all&state=&type=&text=`).
const projectTasksRoute = createRoute({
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
const projectTaskRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks/$key",
  component: function ProjectTask() {
    const { project, key } = projectTaskRoute.useParams();
    return <TaskPage project={project} taskKey={key} />;
  },
});

// A task's planning view (a session task's page opens on it).
const projectTaskPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks/$key/plan",
  component: function ProjectTaskPlan() {
    const { project, key } = projectTaskPlanRoute.useParams();
    return <PlanPage project={project} taskKey={key} />;
  },
});

// A new planning session before its first message (New task): Send creates its session task and opens its view.
const projectNewPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "plan",
  component: function ProjectNewPlan() {
    const { project } = projectNewPlanRoute.useParams();
    return <NewPlanPage project={project} />;
  },
});

// A project's AI edit, the session page's AI edit variant; `?message=` prefills its first message, sent only by Send.
const projectEditRoute = createRoute({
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
        onStepChange={(step) => void navigate({ search: { step }, resetScroll: false })}
      />
    );
  },
});

// The Insights tab: the project view, or one workflow's (`?workflow=`, `?version=`), over a time range (`?range=`).
// The page scrolls itself where a change of view asks it to (a version picked further down goes back to the top).
const projectInsightsRoute = createRoute({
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

const projectSettingsRoute = createRoute({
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
const projectOnboardingRoute = createRoute({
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

export const routeTree = rootRoute.addChildren([
  loginRoute,
  homeRoute,
  projectsRoute,
  newProjectRoute,
  adminRoute.addChildren([adminIndexRoute, adminPoolsRoute]),
  projectRoute.addChildren([
    projectHomeRoute,
    inboxRoute,
    projectTasksRoute,
    projectTaskRoute,
    projectTaskPlanRoute,
    projectNewPlanRoute,
    projectEditRoute,
    projectRunsRoute,
    projectRunRoute,
    projectInsightsRoute,
    projectSettingsRoute,
    projectOnboardingRoute,
  ]),
]);

export const router = createRouter({ routeTree });

function goTo(to: string) {
  void router.navigate({ href: to, replace: true });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
