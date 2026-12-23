import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { notification } from "@/test/fixtures";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Inbox cards of project problems (docs/spec/project-problems.md, Project problems): a project's runner's
// problem, fixed on its machine, a paused pool an admin resumes, and a red default branch, which a chat plans the fix of.

test("a project runner's problem says the fix is on its machine, with Open Runners for an admin only", async () => {
  const item = notification({
    notification_type: "runner_problem",
    run_id: null,
    task_key: null,
    title: "Runner `studio-mac` (pool `acme/docker`): Docker is not available",
    dedupe_key: "machine_refused:acme:studio-mac:docker",
    refusal: { class: "machine", worker: "runner", machine_id: "studio-mac", pool: "acme/docker" },
  });
  const { unmount } = renderWithRouter(
    asSignedIn("admin", <NeedsYou need={needOf(item)} project="acme" />),
  );
  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent(
    "Needs you. Start Docker on studio-mac. The fix is on that machine.",
  );
  expect(within(card).getByText("studio-mac").tagName).toBe("CODE");
  expect(within(card).getByRole("link", { name: "Open Runners" })).toBeInTheDocument();
  unmount();

  renderWithRouter(asSignedIn("write", <NeedsYou need={needOf(item)} project="acme" />));
  const member = await screen.findByRole("region", { name: "Needs you" });
  expect(within(member).queryByRole("link")).not.toBeInTheDocument();
});

test.each([
  ["pool_paused", "No new task starts until it is resumed."],
  ["pool_misconfigured", "Fix the machine as the error says, then resume the pool."],
])("a pool's card of case %s says what to do and resumes that pool", async (paused, said) => {
  const cleared: string[] = [];
  server.use(
    http.delete("/api/v1/pools/{project}/{pool}/pause", ({ params, response }) => {
      cleared.push(`${params.project}/${params.pool}`);
      return response(204).empty();
    }),
  );
  const item = notification({
    notification_type: "pool_paused",
    run_id: null,
    task_key: null,
    title: 'Runner pool `docker` paused by sam: "Holding nightly runs"',
    dedupe_key: `pool_paused:acme:acme/docker:${paused}`,
  });
  renderWithRouter(asSignedIn("admin", <NeedsYou need={needOf(item)} project="acme" />));

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent(said);
  fireEvent.click(within(card).getByRole("button", { name: "Resume" }));
  await waitFor(() => {
    expect(cleared).toEqual(["acme/docker"]);
  });
});

test("Plan on a red default branch's card opens a new chat with its failed checks prefilled, starting nothing", async () => {
  const started: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      started.push((await request.json()).message);
      return response(201).json({
        key: "fact:acme/plan-7",
        run: { run_id: "p7", project: "acme", workflow_id: "wf", workflow_type: "plan" },
      });
    }),
  );
  const item = notification({
    notification_type: "default_branch_red",
    run_id: null,
    task_key: null,
    title: "acme/app: main is red",
    body: "These checks failed:\n\n- lint: https://ci/1\n\nThis item leaves the inbox once the branch is green again.",
    dedupe_key: "default_branch_red:acme:acme/app",
  });
  const { router } = renderWithRouter(
    asSignedIn("write", <NeedsYou need={needOf(item)} project="acme" />),
  );

  const card = await screen.findByRole("region", { name: "Needs you" });
  expect(card).toHaveTextContent(/The default branch is red.*lint: https:\/\/ci\/1/);
  expect(within(card).getByRole("link", { name: "https://ci/1" })).toHaveAttribute(
    "href",
    "https://ci/1",
  );
  fireEvent.click(within(card).getByRole("button", { name: "Plan" }));

  await expect.poll(() => router.state.location.pathname).toBe("/projects/acme/chats/new");
  const message = router.state.location.state.message ?? "";
  expect(message).toMatch(/^acme\/app: main is red\..*- lint: https:\/\/ci\/1$/s);
  expect(started).toEqual([]);
});
