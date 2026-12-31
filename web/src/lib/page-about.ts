import { useRouter, useRouterState, type AnyRouter } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";

// What the open page is about (docs/spec/ui-chats.md, A chat over any page), which a chat opened over it is about too.
// Its route says it, in its `staticData` (`about`), and nothing else does: a page whose route says nothing is about
// nothing in particular.

/** One thing of a project: a task by its key, a run or a step by its id, a comparison, an experiment, a benchmark task. */
export type AboutRef = Schemas["ChatAboutIn"];

/** `subject` named by `ref`, a part of the page's address; nothing when the address has none. */
export function aboutRef(
  subject: AboutRef["subject"],
  ref: string | undefined,
): AboutRef | undefined {
  return ref ? { subject, ref } : undefined;
}

/** What a page's address says it is about. */
export type PageAbout = (
  params: Record<string, string>,
  search: Record<string, unknown>,
) => AboutRef | undefined;

declare module "@tanstack/react-router" {
  interface StaticDataRouteOption {
    about?: PageAbout;
  }
}

/** A page a chat opens over: its project, none on Home, and what it is about. */
export interface PageRef {
  project?: string | undefined;
  about?: AboutRef | undefined;
}

interface Match {
  staticData: { about?: PageAbout };
  params: unknown;
  search: unknown;
}

/** The page of `matches`, the routes its address matched. */
export function pageOf(matches: readonly Match[]): PageRef {
  const said = matches.findLast((match) => match.staticData.about);
  const params = matches.at(-1)?.params as { project?: string } | undefined;
  return {
    project: params?.project,
    about: said?.staticData.about?.(
      said.params as Record<string, string>,
      said.search as Record<string, unknown>,
    ),
  };
}

/** The open page, followed as it changes. */
export function usePage(): PageRef {
  return useRouterState({ select: (state) => pageOf(state.matches), structuralSharing: true });
}

/** The open page at the moment it is asked. */
export function useReadPage(): () => PageRef {
  const router: AnyRouter = useRouter();
  return () => pageOf(router.state.matches);
}

/** Whether both are of one project and about the same thing of it. */
export function samePage(one: PageRef, other: PageRef): boolean {
  return (
    one.project === other.project &&
    one.about?.subject === other.about?.subject &&
    one.about?.ref === other.about?.ref
  );
}
