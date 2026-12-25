import { fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";

import { taskQuery, useTask } from "@/api/task-queries";
import { useSetTaskLabels } from "@/api/task-label-queries";
import { HELD } from "@/components/tasks/task-detail.fixtures";
import { taskPage } from "@/test/fixtures";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

function Priority() {
  const { data } = useTask("acme", HELD.key);
  const set = useSetTaskLabels("acme", HELD.key);
  return (
    <button
      onClick={() => {
        set.mutate({ priority: "high" });
      }}
    >
      {data?.priority}
    </button>
  );
}

/** A promise the test ends itself, for an answer that waits. */
function held() {
  let end: () => void = () => undefined;
  const ended = new Promise<void>((resolve) => {
    end = resolve;
  });
  return {
    ended,
    end: () => {
      end();
    },
  };
}

test("a read started before a save never replaces what the save returned", async () => {
  const save = held();
  const after = held();
  let saved = false;
  let readsAfter = 0;
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([])),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", async ({ response }) => {
      if (saved) {
        readsAfter += 1;
        await after.ended; // the read after the save is slow: the page shows what it has
      }
      return response(200).json({ ...HELD, priority: saved ? "high" : "medium" });
    }),
    http.patch("/api/v1/projects/{project}/tasks/{key}/labels", async ({ response }) => {
      await save.ended;
      saved = true;
      return response(200).json({ ...HELD, priority: "high" });
    }),
  );
  const { client } = renderWithQuery(<Priority />);

  fireEvent.click(await screen.findByRole("button", { name: "medium" }));
  expect(await screen.findByRole("button", { name: "high" })).toBeInTheDocument();
  // a change hint reads the task while it is being saved: the answer is from before the save
  await client.invalidateQueries({ queryKey: taskQuery("acme", HELD.key).queryKey });
  expect(await screen.findByRole("button", { name: "medium" })).toBeInTheDocument();
  save.end();

  await waitFor(() => {
    expect(readsAfter).toBe(1);
  });
  expect(screen.getByRole("button")).toHaveTextContent("high");
  after.end();
});
