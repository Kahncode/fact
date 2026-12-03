import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { VIEWER_HINT } from "@/lib/access";
import { notification, runDetail, task } from "@/test/fixtures";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A task a run nobody watched filed (`task_filed`): its card triages it, Plan or Mark ready, and links the task and the
// report (docs/spec/11-ui-and-notifications.md, Needs you card).

const KEY = "gh:Kahncode/fact#512";

const filed = notification({
  notification_type: "task_filed",
  severity: "info",
  run_id: "r1",
  task_key: KEY,
  title: "fix(api): check the origin",
  body: "Check it.",
  dedupe_key: `r1:task_filed:${KEY}`,
});

function serveRun(state: Schemas["TaskState"] = "planned") {
  const labels = state === "idea" ? ["fact:idea"] : ["fact:planned"];
  const detail = {
    ...task({ key: KEY, state, labels }),
    body: "",
    acceptance_criteria: [],
    runs: [],
    needs: null,
  };
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(runDetail({}))),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json(detail),
    ),
  );
}

test("Mark ready marks the filed task ready, and the card links the task and the report", async () => {
  serveRun();
  const marked: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/ready", ({ params, response }) => {
      marked.push(params.key);
      return response(200).json(task({ key: params.key, state: "ready", labels: ["fact:ready"] }));
    }),
  );
  renderWithRouter(<NeedsYou need={needOf(filed)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByRole("button", { name: "Plan" })).toBeEnabled();
  expect(within(card).getByRole("link", { name: "Open the task" })).toHaveAttribute(
    "href",
    `/projects/fact/tasks/${encodeURIComponent(KEY)}`,
  );
  expect(within(card).getByRole("link", { name: "Open the report" })).toHaveAttribute(
    "href",
    "/projects/fact/runs/r1",
  );
  fireEvent.click(await within(card).findByRole("button", { name: "Mark ready" }));
  await waitFor(() => {
    expect(marked).toEqual([KEY]);
  });
});

test("a viewer sees Plan and Mark ready, both off", async () => {
  serveRun();
  renderWithRouter(asSignedIn("read", <NeedsYou need={needOf(filed)} project="fact" />));
  const card = await screen.findByRole("region", { name: "Needs you" });

  await expectReadOnly(within(card).getByRole("button", { name: "Plan" }), VIEWER_HINT);
  await expectReadOnly(
    await within(card).findByRole("button", { name: "Mark ready" }),
    VIEWER_HINT,
  );
});

test("an idea's card has Plan and no Mark ready: the API refuses an idea", async () => {
  serveRun("idea");
  renderWithRouter(<NeedsYou need={needOf(filed)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(await within(card).findByText(/filed this idea/)).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Plan" })).toBeEnabled();
  expect(within(card).queryByRole("button", { name: "Mark ready" })).not.toBeInTheDocument();
});

test("on its own task's page and its report's page, the card leaves out the link to where it is", async () => {
  serveRun();
  renderWithRouter(<NeedsYou need={needOf(filed)} project="fact" taskHere={KEY} here="r1" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).queryByRole("link")).not.toBeInTheDocument();
});
