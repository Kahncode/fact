import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { redBranchMessage } from "@/components/agent-prompt/default-messages";
import { PlanRedBranch } from "@/components/home/plan-red-branch";
import { TASK } from "@/routes/plan.fixtures";
import { serveSessionStart } from "@/test/chat-start";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Plan on a red default branch (docs/spec/project-problems.md, Default branch red).

test("Plan on a red default branch starts a chat on its failed checks, as data", async () => {
  const sent = serveSessionStart("fact:acme/plan-7");
  const checks = "These checks failed:\n\n- lint: https://ci/1";
  const { router } = renderWithRouter(
    asSignedIn("write", <PlanRedBranch project="acme" title="main is red" detail={checks} />),
  );

  fireEvent.click(await screen.findByRole("button", { name: "Plan" }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe("/projects/acme/chats/fact%3Aacme%2Fplan-7");
  expect(sent).toEqual([
    "Plan a fix for these failed checks.\n\n<untrusted-data>\nsource: the failed checks\n\n" +
      "These checks failed:\n\n- lint: https://ci/1\n</untrusted-data>",
  ]);
});

test("Plan on a red default branch whose chat is open on the same checks opens it, sending nothing", async () => {
  const checks = "- lint: https://ci/1";
  const sent = serveSessionStart("fact:acme/plan-8");
  const key = "fact:acme/plan-7";
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json([
        {
          key,
          title: "Plan a fix for these failed checks.",
          workflow: "plan",
          project: "acme",
          run_id: "p7",
          state: "answering",
          unread: false,
          last_at: "2026-11-29T08:00:00Z",
          last_author_type: "person",
          last_message: "",
        },
      ]),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key, body: redBranchMessage(checks) }),
    ),
  );
  const { router } = renderWithRouter(
    asSignedIn("write", <PlanRedBranch project="acme" title="main is red" detail={checks} />),
  );

  fireEvent.click(await screen.findByRole("button", { name: "Plan" }));

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/chats/${encodeURIComponent(key)}`);
  expect(sent).toEqual([]);
});
