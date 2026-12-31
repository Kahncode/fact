import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { NARROW_QUERY } from "@/lib/narrow";
import { PlanningChat } from "@/routes/plan";
import { COMPLETE, KEY, serve } from "@/routes/plan.fixtures";
import { stubMedia } from "@/test/media";
import { renderWithRouter } from "@/test/render";

// The planning chat on a narrow window (docs/spec/ui-chats.md, On a narrow window): what Plan counts.

test.each([
  ["its tasks", COMPLETE, "Plan 2", "Commit 2 tasks"],
  [
    "nothing for spec changes alone",
    { ...COMPLETE, output: { create: [], edit: [], close: [] } },
    "Plan",
    "Commit spec",
  ],
])("Plan carries the number of tasks: %s", async (_, session, plan, commit) => {
  stubMedia(NARROW_QUERY);
  serve(session);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  // the spec file the run changed is there in both, and is not counted
  expect(await screen.findByRole("button", { name: commit })).toBeInTheDocument();
  const show = within(screen.getByRole("group", { name: "Show" }));
  expect(show.getByRole("button", { name: plan })).toBeInTheDocument();
});
