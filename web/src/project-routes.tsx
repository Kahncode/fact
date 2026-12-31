import { createRoute, redirect } from "@tanstack/react-router";

import { NEW_CHAT } from "@/lib/chats";
import { parseInsightsSearch, type InsightsSearch } from "@/lib/insights";
import { useNarrow } from "@/lib/narrow";
import { aboutRef } from "@/lib/page-about";
import { parseRunsSearch } from "@/lib/runs-search";
import { parseTasksSearch } from "@/lib/tasks-search";
import { rootRoute } from "@/root-route";
import { inboxSearch } from "@/lib/inbox-search";
import { chatsSearch } from "@/lib/chats-search";
import { ProjectChatPage, ProjectChatsPage } from "@/routes/chats";
import { ProjectHomePage } from "@/routes/home";
import { InboxPage } from "@/routes/inbox";
import { InsightsPage } from "@/routes/insights";
import { OnboardingPage } from "@/routes/onboarding";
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
  staticData: { about: ({ key }) => aboutRef("task", key) },
  component: function ProjectTask() {
    const { project, key } = projectTaskRoute.useParams();
    return <TaskPage project={project} taskKey={key} />;
  },
});

// A task's planning view, now its chat (a session task's page opens on it).
export const projectTaskPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "tasks/$key/plan",
  beforeLoad: ({ params }) => {
    // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
    throw redirect({ to: "/projects/$project/chats/$key", params, replace: true });
  },
});

// New task's empty planning page, now a new chat.
export const projectNewPlanRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "plan",
  beforeLoad: ({ params }) => {
    // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
    throw redirect({
      to: "/projects/$project/chats/$key",
      params: { project: params.project, key: NEW_CHAT },
      replace: true,
    });
  },
});

// The Chats tab: the project's unsettled chats, and one opened beside them (`new`: a new chat before its first message).
export const projectChatsRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "chats",
  validateSearch: chatsSearch,
  component: ProjectChatsPage,
});

export const projectChatRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "chats/$key",
  validateSearch: chatsSearch,
  component: ProjectChatPage,
});

// One run's page; the open step attempt is `?step=<id>`.
export const projectRunRoute = createRoute({
  getParentRoute: () => projectRoute,
  path: "runs/$runId",
  staticData: {
    about: ({ runId }, { step }) =>
      typeof step === "string" && step ? aboutRef("step", step) : aboutRef("run", runId),
  },
  validateSearch: (search: Record<string, unknown>): { step?: string | undefined } => ({
    step: typeof search.step === "string" && search.step ? search.step : undefined,
  }),
  component: function ProjectRun() {
    const { project, runId } = projectRunRoute.useParams();
    const { step } = projectRunRoute.useSearch();
    const navigate = projectRunRoute.useNavigate();
    const narrow = useNarrow();
    // on a narrow window the step takes the run's place: opening it adds an entry whose state says the run is behind it
    // (Back), and another attempt takes the open one's
    const entry = !narrow
      ? {}
      : step === undefined
        ? { state: { listBehind: true } }
        : { replace: true, state: true as const };
    return (
      <RunPage
        runId={runId}
        project={project}
        step={step}
        onStepChange={(next) =>
          void navigate({ search: { step: next }, resetScroll: false, ...entry })
        }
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
    const search = projectInsightsRoute.useSearch();
    const narrow = useNarrow();
    // on a narrow window an open stage takes the dashboard's place, as a run's step does: opening it adds an entry whose
    // state says the dashboard is behind it (Back), and a change made while it is open takes the open one's
    const entry = (next: InsightsSearch) => {
      if (!narrow || next.stage === undefined) return {};
      return search.stage === undefined
        ? { state: { listBehind: true } }
        : { replace: true, state: true as const };
    };
    return (
      <InsightsPage
        project={project}
        search={search}
        onSearchChange={(next) =>
          void navigate({ search: next, resetScroll: false, ...entry(next) })
        }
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
        onDeleted={(deleted) => void navigate({ to: "/", state: { deletedProject: deleted } })}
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
    return <OnboardingPage project={project} onAbandoned={() => navigate({ to: "/" })} />;
  },
});
