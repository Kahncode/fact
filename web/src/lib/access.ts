import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";

import { projectQuery } from "@/api/queries";

// What the viewer may do to the open project (docs/spec/11-ui-and-notifications.md, Public view): `admin`, `write`, or `read`
// only, as an anonymous visitor of a public project. The API says it (`ProjectOut.access`, from its one `can`), and the
// shell reads it once (`useProjectAccess`) and hands it down (`AccessContext`): no component asks who is signed in.
// A `read` viewer sees every call to action, disabled (`Button`'s `writes`, `Writes`), and no Inbox, Settings,
// onboarding or project switcher.

export type Access = "read" | "write" | "admin";

/** The open project's access; `write` outside a project, where only a signed-in person gets. */
export const AccessContext = createContext<Access>("write");

/** Why a call to action is off for a `read` viewer: its tooltip. */
export const READ_ONLY_HINT = "This is a public view: it cannot be modified.";

/** Whether the viewer only reads the open project. */
export function useReadOnly(): boolean {
  return useContext(AccessContext) === "read";
}

/**
 * The one place the access is decided: the project's own answer, `read` until it is known so nothing is offered that
 * the viewer may not do, `write` outside a project.
 */
export function useProjectAccess(project: string | undefined): Access {
  const known = useQuery({ ...projectQuery(project ?? ""), enabled: project !== undefined });
  if (project === undefined) return "write";
  return known.data?.access ?? "read";
}
