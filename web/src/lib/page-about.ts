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

interface Page {
  staticData: { about?: PageAbout };
  params: unknown;
  search: unknown;
}

/** What the page of `matches`, the routes its address matched, is about. */
export function aboutOf(matches: readonly Page[]): AboutRef | undefined {
  const page = matches.findLast((match) => match.staticData.about);
  return page?.staticData.about?.(
    page.params as Record<string, string>,
    page.search as Record<string, unknown>,
  );
}

/** What the open page is about, followed as it changes. */
export function usePageAbout(): AboutRef | undefined {
  return useRouterState({ select: (state) => aboutOf(state.matches), structuralSharing: true });
}

/** What the open page is about at the moment it is asked. */
export function useReadPageAbout(): () => AboutRef | undefined {
  const router: AnyRouter = useRouter();
  return () => aboutOf(router.state.matches);
}

export function sameAbout(one: AboutRef | undefined, other: AboutRef | undefined): boolean {
  return one?.subject === other?.subject && one?.ref === other?.ref;
}
