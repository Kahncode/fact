import { keepPreviousData, queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import { RANGE_DAYS, type Range } from "@/lib/insights";

// The Insights tab's and Home's reads. Every key starts with `insights`, so a run change hint refetches them, at most
// once every 5 minutes (`@/lib/refresh-times`). Opening the page or changing the period loads them at once. A period is
// that many full UTC days ending yesterday (docs/spec/ui-insights.md, Computed once, up to yesterday); the previous
// range's numbers stay on screen while the next one loads.

export function projectInsightsQuery(project: string, range: Range) {
  return queryOptions({
    queryKey: ["insights", project, "project", range],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/insights", {
          params: {
            path: { project },
            query: { days: RANGE_DAYS[range] },
          },
        }),
        `could not load the insights of ${project}`,
      ),
    placeholderData: keepPreviousData,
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
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/workflows/{workflow_type}/insights", {
          params: {
            path: { project, workflow_type: workflow },
            query: {
              days: RANGE_DAYS[range],
              ...(version !== undefined && { version }),
            },
          },
        }),
        `could not load the insights of ${workflow}`,
      ),
    placeholderData: keepPreviousData,
  });
}
