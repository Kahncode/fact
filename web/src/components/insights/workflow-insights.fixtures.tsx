import type { Schemas } from "@/api/client";
import { InsightsPage } from "@/routes/insights";
import type { InsightsSearch } from "@/lib/insights";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";
import { WORKFLOW, WORKFLOWS } from "@/test/workflow-insights";

/** Serves the dashboard and records the version each request asked for; the Runs list has no run. */
export function serve(insights: Schemas["WorkflowInsights"] = WORKFLOW): (string | null)[] {
  const asked: (string | null)[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) =>
      response(200).json([], { headers: { "X-Total-Count": "0" } }),
    ),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get(
      "/api/v1/projects/{project}/workflows/{workflow_type}/insights",
      ({ request, response }) => {
        asked.push(new URL(request.url).searchParams.get("version"));
        return response(200).json(insights);
      },
    ),
  );
  return asked;
}

export function open(search: InsightsSearch = { workflow: "standard" }) {
  const changes: InsightsSearch[] = [];
  renderWithRouter(
    <InsightsPage
      project="acme"
      search={search}
      onSearchChange={(next) => {
        changes.push(next);
      }}
    />,
  );
  return changes;
}
