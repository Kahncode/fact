import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import type { Schemas } from "@/api/client";
import { projectActivityQuery, projectsQuery } from "@/api/queries";
import type { ProjectsSearch } from "@/lib/projects-search";
import { needsYouRows, useOpenNotifications } from "@/components/home/home-data";

// One project's summary (docs/spec/ui-home.md, Home): what the user home's cards,
// the project switcher's rows and the Projects page show of it. What needs you is counted from the open notifications,
// one per task as the inbox groups them; the rest is the project's activity, read for every project at once.

export type ProjectActivity = Schemas["ProjectActivity"];

export interface ProjectSummary {
  project: Schemas["ProjectOut"];
  needsYou: number;
  activity: ProjectActivity | undefined;
}

/** How many tasks need you in each project, by project id. */
export function needsYouByProject(items: Parameters<typeof needsYouRows>[0]): Map<number, number> {
  const counts = new Map<number, number>();
  for (const row of needsYouRows(items)) {
    const id = row.items[0]?.project_id;
    if (id != null) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  return counts;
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
    if (sort === "merged") return mergedCount(activity);
    return sort === "failed" ? activity.failed_runs : Number(activity.cost_usd);
  };
  return [...rows].sort((a, b) => value(b) - value(a));
}

/** Every project's summary, sorted with those needing you first; the projects' own query decides loading and errors. */
export function useProjectSummaries() {
  const projects = useQuery(projectsQuery);
  const open = useOpenNotifications(undefined);
  const activity = useQuery(projectActivityQuery);
  const summaries = useMemo(() => {
    const needs = needsYouByProject(open.data ?? []);
    const byName = new Map((activity.data ?? []).map((found) => [found.project, found]));
    return (projects.data ?? [])
      .map((project): ProjectSummary => ({
        project,
        needsYou: needs.get(project.id) ?? 0,
        activity: byName.get(project.name),
      }))
      .sort(byNeedsYou);
  }, [projects.data, open.data, activity.data]);
  return { projects, summaries };
}

/** The PRs merged over the activity's 7 days. */
export function mergedCount(activity: ProjectActivity): number {
  return activity.merged_days.reduce((sum, day) => sum + day.prs, 0);
}

export type ProjectState = "Active" | "Onboarding" | "Paused";

/** Where the project stands: onboarding until it is active, then active or paused. */
export function projectState(project: ProjectSummary["project"]): ProjectState {
  if (project.status === "onboarding") return "Onboarding";
  return project.paused ? "Paused" : "Active";
}
