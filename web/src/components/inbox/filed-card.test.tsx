import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { FiledCard } from "@/components/inbox/filed-card";
import { notification } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";

// The body is the task's first lines with no blank line between them: a rule under a line made it a heading.
test.each([
  "Scrub off the event loop.\n---\nLeft by fact run [abc](http://x) on gh:o/r#7. PR: http://pr.",
  "Scrub off the event loop.\n---",
])("a filed idea's text is never a heading and leaves out its run: %j", async (body) => {
  const item = notification({
    notification_type: "task_filed",
    informs: true,
    gate_id: null,
    task_key: null,
    body,
  });
  renderWithRouter(<FiledCard item={item} project="demo" />);

  expect((await screen.findByText("Scrub off the event loop.")).tagName).toBe("P");
  expect(screen.queryByText(/Left by fact run/)).not.toBeInTheDocument();
});
