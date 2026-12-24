import { createRoute, createRouter, redirect, useLocation } from "@tanstack/react-router";

import {
  inboxRoute,
  projectChatRoute,
  projectChatsRoute,
  projectHomeRoute,
  projectInsightsRoute,
  projectNewPlanRoute,
  projectOnboardingRoute,
  projectRoute,
  projectRunRoute,
  projectRunsRoute,
  projectSettingsRoute,
  projectTaskPlanRoute,
  projectTaskRoute,
  projectTasksRoute,
} from "@/project-routes";
import { IMPROVE_ROUTES } from "@/improve-routes";
import { rootRoute } from "@/root-route";
import { inboxSearch } from "@/route-search";
import { AdminPage } from "@/routes/admin";
import { ApiTokensPage } from "@/routes/api-tokens";
import { GitHubInstalledPage } from "@/routes/github-installed";
import { homeChatsSearch } from "@/lib/chats-search";
import { HomeChatsPage } from "@/routes/chats";
import { HomePage } from "@/routes/home";
import { HomeInboxPage } from "@/routes/inbox";
import { LoginPage } from "@/routes/login";
import { NewProjectPage } from "@/routes/new-project";
import { ProjectsPage } from "@/routes/projects";
import { parseProjectsSearch } from "@/lib/projects-search";
import { LOGIN_PATH } from "@/lib/session";

// Pages and URLs (docs/spec/ui.md): `/` (what needs you and your projects),
// `/inbox` (every project's inbox), `/chats` (every project's chats), `/projects`,
// `/new/project`, `/github/installed` (where GitHub returns after the App's install), `/account/api-tokens` (a person's API tokens), `/admin` (the factory's admin pages, `/admin/pools` first), and a project at `/projects/<project>` with its tabs. URLs are namespaced, never reserved: a path level
// holds fixed words or one parameter, never both (`router.test.ts` checks it), so any project name reaches its pages.
// A signed-out browser sees `/login` and `/admin/login` (outside the app shell) and the pages of a public project, read
// only (Public view); a page under `/admin` goes to `/admin/login`, any other to `/login`, and back to the page it asked
// for once signed in.

function loginSearch(search: Record<string, unknown>): { redirect?: string | undefined } {
  return { redirect: typeof search.redirect === "string" ? search.redirect : undefined };
}

const loginRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: LOGIN_PATH,
  validateSearch: loginSearch,
  component: function Login() {
    return <LoginPage redirect={loginRoute.useSearch().redirect} onSignedIn={goTo} />;
  },
});

const projectsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects",
  validateSearch: parseProjectsSearch,
  component: function ProjectsRoute() {
    const navigate = projectsRoute.useNavigate();
    return (
      <ProjectsPage
        search={projectsRoute.useSearch()}
        onSearchChange={(search) => void navigate({ search })}
      />
    );
  },
});

const newProjectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/new/project",
  component: function NewProjectRoute() {
    const navigate = newProjectRoute.useNavigate();
    return (
      <NewProjectPage
        deleted={useLocation({ select: ({ state }) => state.deletedProject })}
        onDismiss={() => void navigate({ replace: true })}
        onRegistered={(project) =>
          navigate({ to: "/projects/$project/onboarding", params: { project } })
        }
      />
    );
  },
});

const githubRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/github",
});

const githubInstalledRoute = createRoute({
  getParentRoute: () => githubRoute,
  path: "installed",
  validateSearch: (search: Record<string, unknown>): { state?: string | undefined } => ({
    state: typeof search.state === "string" ? search.state : undefined,
  }),
  component: function GitHubInstalled() {
    return <GitHubInstalledPage state={githubInstalledRoute.useSearch().state} />;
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

// The factory admins' login page, signed out and outside the app shell (`FRAMELESS`).
const adminLoginRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "login",
  validateSearch: loginSearch,
  component: function AdminLogin() {
    return <LoginPage admin redirect={adminLoginRoute.useSearch().redirect} onSignedIn={goTo} />;
  },
});

const adminPoolsRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "pools",
  component: () => <AdminPage page="pools" />,
});

const adminInviteRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "invite",
  component: () => <AdminPage page="invite" />,
});

const adminDangerZoneRoute = createRoute({
  getParentRoute: () => adminRoute,
  path: "danger-zone",
  component: () => <AdminPage page="danger-zone" />,
});

// A person's own pages: each a fixed word under `/account`.
const accountRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/account",
});

const accountApiTokensRoute = createRoute({
  getParentRoute: () => accountRoute,
  path: "api-tokens",
  component: ApiTokensPage,
});

const homeChatsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/chats",
  validateSearch: homeChatsSearch,
  component: HomeChatsPage,
});

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: HomePage,
});

const homeInboxRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/inbox",
  validateSearch: inboxSearch,
  component: HomeInboxPage,
});

export const routeTree = rootRoute.addChildren([
  loginRoute,
  homeRoute,
  homeInboxRoute,
  homeChatsRoute,
  projectsRoute,
  newProjectRoute,
  githubRoute.addChildren([githubInstalledRoute]),
  accountRoute.addChildren([accountApiTokensRoute]),
  adminRoute.addChildren([
    adminIndexRoute,
    adminLoginRoute,
    adminPoolsRoute,
    adminInviteRoute,
    adminDangerZoneRoute,
  ]),
  projectRoute.addChildren([
    projectHomeRoute,
    inboxRoute,
    projectChatsRoute,
    projectChatRoute,
    projectTasksRoute,
    projectTaskRoute,
    projectTaskPlanRoute,
    projectNewPlanRoute,
    projectRunsRoute,
    projectRunRoute,
    projectInsightsRoute,
    ...IMPROVE_ROUTES,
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
