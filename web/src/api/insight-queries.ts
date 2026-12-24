import { keepPreviousData, queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { rangeStart, type Range } from "@/lib/insights";
import { now } from "@/lib/clock";

// The Insights tab's and Home's reads. Every key starts with `insights`, so a run change hint refetches them, at most
// once every 5 minutes (`@/lib/live-updates`), and the tab getting the focus back does not: each load reads every run of
// the period (docs/spec/ui-insights.md, Fresh enough). Opening the page or changing the period loads them at once. The window starts at the range's first UTC midnight, computed when the query runs, and ends
// now (the API's default `to`); the previous range's numbers stay on screen while the next one loads.

export function projectInsightsQuery(project: string, range: Range) {
  return queryOptions({
    queryKey: ["insights", project, "project", range],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/insights", {
        params: { path: { project }, query: { from: rangeStart(range, now()).toISOString() } },
      });
      if (error) {
        throw new Error(`could not load the insights of ${project}`, { cause: error });
      }
      return data;
    },
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
  });
}

export function workflowInsightsQuery(
  project: string,
  workflow: string,
  range: Range,
  version?: number,
) {
  return queryOptions({
    queryKey: ["insights", project, "workflow", workflow, range, version ?? null],
    queryFn: async () => {
      const { data, error } = await api.GET(
        "/api/v1/projects/{project}/workflows/{workflow_type}/insights",
        {
          params: {
            path: { project, workflow_type: workflow },
            query: {
              from: rangeStart(range, now()).toISOString(),
              ...(version !== undefined && { version }),
            },
          },
        },
      );
      if (error) {
        throw new Error(`could not load the insights of ${workflow}`, { cause: error });
      }
      return data;
    },
    placeholderData: keepPreviousData,
    refetchOnWindowFocus: false,
  });
}
