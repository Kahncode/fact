import { createRootRoute, redirect } from "@tanstack/react-router";

import { NotFoundPage } from "@/components/not-found";
import { AppShell } from "@/components/shell/app-shell";
import { loadDemo } from "@/lib/demo";
import {
  ADMIN_LOGIN_PATH,
  LOGIN_PATH,
  PRIVACY_PATH,
  loginPathFor,
  openSignedOut,
  signedIn,
} from "@/lib/session";

export const rootRoute = createRootRoute({
  beforeLoad: async ({ location }) => {
    // the demo (lib/demo.ts) has no sign-in: its home and its login page are its one project
    const demo = await loadDemo();
    if (demo && (location.pathname === "/" || location.pathname === LOGIN_PATH)) {
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
      throw redirect({
        to: "/projects/$project",
        params: { project: demo.project },
        replace: true,
      });
    }
    if (
      location.pathname === LOGIN_PATH ||
      location.pathname === ADMIN_LOGIN_PATH ||
      location.pathname === PRIVACY_PATH ||
      (await signedIn())
    )
      return;
    if (!(await openSignedOut(location.pathname))) {
      // a page under `/admin` goes to the admins' login page, with its email link (docs/spec/access.md)
      // eslint-disable-next-line @typescript-eslint/only-throw-error -- TanStack Router redirects by throwing
      throw redirect({ to: loginPathFor(location.pathname), search: { redirect: location.href } });
    }
  },
  component: AppShell,
  notFoundComponent: NotFoundPage,
});
