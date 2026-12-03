import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { heldNeed } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A held task's card offers Plan beside Done: a person who would rather discuss the task than do what it asks plans it,
// and lands in its planning view (docs/spec/11-ui-and-notifications.md, Needs you card).

const KEY = "gh:Kahncode/fact#512";

test("Plan on a held task's card starts its planning and opens the planning view", async () => {
  const planned: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ params, response }) => {
      planned.push(params.key);
      return response(200).json({
        key: params.key,
        run: {
          run_id: "p1",
          project: "fact",
          temporal_url: "",
          workflow_id: "wf",
          workflow_type: "plan",
        },
      });
    }),
  );
  const { router } = renderWithRouter(<NeedsYou need={heldNeed(KEY)} project="fact" />);
  const card = await screen.findByRole("region", { name: "Needs you" });

  expect(within(card).getByRole("button", { name: "Done" })).toBeEnabled();
  fireEvent.click(within(card).getByRole("button", { name: "Plan" }));

  await expect.poll(() => planned).toEqual([KEY]);
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/fact/tasks/${encodeURIComponent(KEY)}/plan`);
});
