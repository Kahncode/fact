import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { notification, runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A planning session left idle (`draft_saved`): its card resumes the draft, or discards it after a confirmation
// (docs/spec/11-ui-and-notifications.md, What notifies).

const KEY = "fact:acme/plan-3";

const saved = notification({
  notification_type: "draft_saved",
  severity: "info",
  run_id: "r1",
  task_key: KEY,
  title: `Draft plan saved: ${KEY}`,
  dedupe_key: "r1:draft_saved",
});

function serve() {
  const posted: string[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({}))),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      posted.push(`plan ${params.key}`);
      return response(201).json({
        key: params.key,
        run: {
          project: "acme",
          run_id: "r2",
          temporal_url: "",
          workflow_id: "w",
          workflow_type: "plan",
        },
      });
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/draft/discard", ({ params, response }) => {
      posted.push(`discard ${params.key}`);
      return response(200).json({ run_id: "r1", cancelled: false, deleted_branches: ["acme/app"] });
    }),
  );
  return posted;
}

test("Discard draft asks first, then discards; Resume planning starts the next run", async () => {
  const posted = serve();
  renderWithRouter(<NeedsYou need={needOf(saved)} project="acme" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  fireEvent.click(within(card).getByRole("button", { name: "Discard draft" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  expect(posted).toEqual([]);
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));
  await waitFor(() => {
    expect(posted).toEqual([`discard ${KEY}`]);
  });

  fireEvent.click(within(card).getByRole("button", { name: "Resume planning" }));
  await waitFor(() => {
    expect(posted).toEqual([`discard ${KEY}`, `plan ${KEY}`]);
  });
});
