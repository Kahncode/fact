import { screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { OpenChat } from "@/components/chats/open-chat";
import { RUN, serve, SESSION, TASK } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const OLD_EDIT = "fact:acme/edit-1";

test("an old AI edit's key still opens its conversation", async () => {
  const run = { ...RUN, task_key: OLD_EDIT, workflow_type: "edit", status: "finished" as const };
  serve(SESSION, run);
  const read: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ params, response }) => {
      read.push(decodeURIComponent(params.key));
      return response(200).json({
        ...TASK,
        key: OLD_EDIT,
        title: "Edit .fact/ of acme",
        runs: [run],
      });
    }),
  );
  renderWithRouter(<OpenChat project="acme" chatKey={OLD_EDIT} showProject={false} />);

  expect(await screen.findByRole("heading", { level: 1 })).toHaveTextContent("Edit .fact/ of acme");
  expect(await screen.findByText("Archived items too: the spec does not say.")).toBeInTheDocument();
  expect(read).toContain(OLD_EDIT);
});
