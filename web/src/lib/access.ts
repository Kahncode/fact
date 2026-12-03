import { useQuery } from "@tanstack/react-query";
import { createContext, createElement, useContext, type ReactNode } from "react";

import { projectQuery, sessionQuery } from "@/api/queries";

// What the viewer may do to the open project (docs/spec/11-ui-and-notifications.md, Public view;
// docs/spec/16-decisions.md, Access comes from GitHub, one way). The API says it (`ProjectOut.access`, from its one
// `can`): `admin`, `write` (a `member`), or `read` (a signed-in `viewer`, or an anonymous visitor of a public project).
// The shell reads it once, with whether anyone is signed in (`useProjectAccess`), and hands it down (`AccessContext`);
// `allowed` turns the two into what the page shows. This is the one place either is looked at: a component asks
// `useAllowed()` what it may show, never which role the viewer has (`access.test.ts` greps for it).

export type Access = "read" | "write" | "admin";

/** Who looks at the open project: the project's access, and whether a person is signed in (undefined: not known yet). */
export interface Viewing {
  access: Access;
  signedIn: boolean | undefined;
}

/** What a viewer may see and do on the open project, from `allowed`. */
export interface Allowed {
  /**
   * Every call to action is enabled; else each is shown disabled with `hint` (`Button`'s `writes`, `Writes`). The Inbox
   * is every reader's, read only without it: its answers are calls to action, and nothing is marked read.
   */
  write: boolean;
  /** The onboarding view, whose actions run the onboarding. */
  onboarding: boolean;
  /** The Settings tab, its Danger zone and the admin actions (Resume, Abandon, the GitHub check, the label sync). */
  admin: boolean;
  /** A person is signed in: the project switcher, notifications, search across projects, the whole stream. */
  signedIn: boolean;
  /** The banner on top of the project's pages: `public` for an anonymous visitor, `reader` for a signed-in viewer. */
  banner: "public" | "reader" | undefined;
  /** A disabled call to action's tooltip. */
  hint: string;
}

/** Why a call to action is off for an anonymous visitor of a public project: its tooltip. */
export const READ_ONLY_HINT = "This is a public view: it cannot be modified.";

/** Why a call to action is off for a signed-in viewer: its tooltip. */
export const VIEWER_HINT =
  "You can view this project, not change it: that needs write access to its repository on GitHub.";

/** Outside a project, where only a signed-in person gets: everything a page there offers (nothing there is an admin's). */
const OUTSIDE: Viewing = { access: "admin", signedIn: true };

/** The open project's viewing, as the shell decided it. */
export const AccessContext = createContext<Viewing>(OUTSIDE);

/** The one decision: what `viewing` allows. */
export function allowed({ access, signedIn }: Viewing): Allowed {
  const write = access !== "read";
  const reader = !write && signedIn !== undefined;
  return {
    write,
    onboarding: write,
    admin: access === "admin",
    signedIn: signedIn === true,
    banner: reader ? (signedIn ? "reader" : "public") : undefined,
    hint: signedIn ? VIEWER_HINT : READ_ONLY_HINT,
  };
}

/**
 * `children` as a signed-in person with `access` on the project they are about sees them: an item of another project in
 * the inbox across projects, whose answers its project's role decides. Unknown yet, it reads.
 */
export function ProjectAccess({
  access,
  children,
}: {
  access: Access | undefined;
  children: ReactNode;
}) {
  return createElement(
    AccessContext,
    { value: { access: access ?? "read", signedIn: true } },
    children,
  );
}

/** What the viewer may see and do on the open project. */
export function useAllowed(): Allowed {
  return allowed(useContext(AccessContext));
}

/** Whether the viewer only reads the open project: every call to action is disabled. */
export function useReadOnly(): boolean {
  return !useAllowed().write;
}

/**
 * The one place the access is read: the project's own answer, `read` until it is known so nothing is offered that the
 * viewer may not do; outside a project, everything. Whether a person is signed in is the session's
 * answer: a 401 is an anonymous visitor.
 */
export function useProjectAccess(project: string | undefined): Viewing {
  const known = useQuery({ ...projectQuery(project ?? ""), enabled: project !== undefined });
  const session = useQuery({ ...sessionQuery, retry: false, enabled: project !== undefined });
  if (project === undefined) return OUTSIDE;
  const signedIn = session.isSuccess ? true : session.isError ? false : undefined;
  return { access: known.data?.access ?? "read", signedIn };
}
