import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import type { Schemas } from "@/api/client";
import { needsYouCountsQuery, projectActivityQuery, projectsQuery } from "@/api/queries";
import type { ProjectsSearch } from "@/lib/projects-search";
import type { Status } from "@/lib/status";

// One project's summary (docs/spec/ui-home.md, What a project shows): what the user home's cards,
// the open project switcher's rows and the Projects page show of it. How many tasks need you is counted by the API, one
// per task as the inbox groups its items; the rest is the project's activity, read for every project at once.

export type ProjectActivity = Schemas["ProjectActivity"];

export interface ProjectSummary {
  project: Schemas["ProjectOut"];
  needsYou: number;
  activity: ProjectActivity | undefined;
}

/** Those needing you first, then by name. */
export function byNeedsYou(a: ProjectSummary, b: ProjectSummary): number {
  return b.needsYou - a.needsYou || a.project.name.localeCompare(b.project.name);
}

/** The projects in the page's order (`ProjectsSearch.sort`); ties, and none, keep the order they came in. */
export function sortProjects(
  rows: readonly ProjectSummary[],
  sort: ProjectsSearch["sort"],
): ProjectSummary[] {
  if (sort === undefined) return [...rows];
  if (sort === "name") {
    return [...rows].sort((a, b) => a.project.name.localeCompare(b.project.name));
  }
  const value = ({ activity }: ProjectSummary) => {
    if (!activity) return -1;
    return sort === "merged" ? mergedCount(activity) : Number(activity.cost_usd);
  };
  return [...rows].sort((a, b) => value(b) - value(a));
}

/** Every project's summary, sorted with those needing you first; the projects' own query decides loading and errors. */
export function useProjectSummaries() {
  const projects = useQuery(projectsQuery);
  const needs = useQuery(needsYouCountsQuery);
  const activity = useQuery(projectActivityQuery);
  const summaries = useMemo(() => {
    const byName = new Map((activity.data ?? []).map((found) => [found.project, found]));
    return (projects.data ?? [])
      .map((project): ProjectSummary => ({
        project,
        needsYou: needs.data?.[project.name] ?? 0,
        activity: byName.get(project.name),
      }))
      .sort(byNeedsYou);
  }, [projects.data, needs.data, activity.data]);
  return { projects, summaries };
}

/** The change sets merged over the activity's 7 days. */
export function mergedCount(activity: ProjectActivity): number {
  return activity.merged_days.reduce((sum, day) => sum + day.change_sets, 0);
}

export type ProjectState = "Active" | "Onboarding" | "Paused";

/** Where the project stands: onboarding until it is active, then active or paused. */
export function projectState(project: ProjectSummary["project"]): ProjectState {
  if (project.status === "onboarding") return "Onboarding";
  return project.paused ? "Paused" : "Active";
}

export const PROJECT_STATE_STATUS: Record<ProjectState, Status> = {
  Active: "passed",
  Onboarding: "running",
  Paused: "waiting",
};

/** Where a project's card or row leads: its Home, or its setup until it is live. */
export function projectLink(project: ProjectSummary["project"]) {
  return {
    to: project.status === "onboarding" ? "/projects/$project/onboarding" : "/projects/$project",
    params: { project: project.name },
  } as const;
}
