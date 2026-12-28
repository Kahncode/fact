import type { Schemas } from "@/api/client";
import { spread } from "@/components/improve/improve.fixtures";
import { http, server } from "@/test/server";

// What a scorer's page reads beside the rest of the tab (`improve.fixtures.ts`).

/** A scorer's weeks and two scored runs, whatever the score; returns each score and order its runs were asked in. */
export function serveScorer({
  note = "One helper repeated in two files.",
}: { note?: string | null } = {}) {
  const asked: string[] = [];
  const run = (id: string, title: string, number: number): Schemas["ScoredRun"] => ({
    run_id: id,
    task_key: `gh:example/demo#${String(number)}`,
    task_title: title,
    value: 0.84,
    note: null,
    recorded_at: "2026-12-20T10:00:00Z",
  });
  server.use(
    http.get("/api/v1/projects/{project}/scorers/{name}/weeks", ({ response }) =>
      response(200).json([
        { week: "2026-12-07", spread: spread(0.7, 0.6, 0.9) },
        { week: "2026-12-14", spread: null },
        { week: "2026-12-21", spread: spread(0.81, 0.7, 0.95) },
      ]),
    ),
    http.get("/api/v1/projects/{project}/scorers/{name}/runs", ({ query, response }) => {
      asked.push(`${query.get("score")} ${query.get("order") ?? ""}`);
      const runs = [
        { ...run("run-a", "Retry flaky checks once", 214), note },
        run("run-b", "Tidy the header", 210),
      ];
      return response(200).json({ runs, total: runs.length });
    }),
  );
  return asked;
}
