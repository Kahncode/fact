import { expect, test } from "vitest";

import { TaskPage } from "@/routes/tasks";
import { renderWithRouter } from "@/test/render";

test.each(["fact:acme/plan-1", "fact:acme/edit-1"])(
  "the task page of the session task %s goes to its chat",
  async (key) => {
    const { router } = renderWithRouter(<TaskPage project="acme" taskKey={key} />);

    await expect
      .poll(() => router.state.location.pathname)
      .toBe(`/projects/acme/chats/${encodeURIComponent(key)}`);
  },
);
