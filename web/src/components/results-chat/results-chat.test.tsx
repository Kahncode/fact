import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import {
  KEY,
  openChat,
  RUN_MORE,
  said,
  serve,
  TRY_LIVE,
} from "@/components/results-chat/results-chat.fixtures";
import { VIEWER_HINT } from "@/lib/access";
import { STARTED } from "@/routes/plan.fixtures";
import { expectReadOnly } from "@/test/read-only";
import { http, server } from "@/test/server";

// A chat on results (docs/spec/experiments.md, A chat on the results): only the person's click takes an ending.

const button = (name: RegExp) => screen.findByRole("button", { name });

/** The button once the session is read and it may be clicked: off before, in a tooltip's wrapper. */
async function ready(name: RegExp) {
  await waitFor(() => {
    expect(screen.getByRole("button", { name })).toBeEnabled();
  });
  return screen.getByRole("button", { name });
}

/** The header says how the chat ended: empty until its run is read, which may come after its messages. */
async function settled(word: string) {
  await waitFor(() => {
    expect(screen.getByRole("status")).toHaveTextContent(word);
  });
}

test("with no ending proposed it is a discussion: no panel and no ending", async () => {
  serve({});
  openChat();

  expect(
    await screen.findByRole("heading", { name: "sonnet and haiku against default" }),
  ).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "Answer" })).toBeNull();
  const composer = within(screen.getByRole("form", { name: "Message the agent" }));
  expect(composer.queryByRole("button", { name: "Send" })).toBeInTheDocument();
  expect(composer.getAllByRole("button")).toHaveLength(3); // and `⋯`, Attach files
});

test("Run more says how many runs, and starts exactly those on the click", async () => {
  const calls = serve({ offer: RUN_MORE });
  openChat("write");

  const panel = await screen.findByRole("region", { name: "Answer" });
  expect(panel).toHaveTextContent("Go from 1 to 3 runs each.");
  const more = await ready(/^Run more: 12 runs$/);
  expect(calls).toEqual([]);
  fireEvent.click(more);
  await waitFor(() => {
    expect(calls).toEqual([{ start: { name: "run_more", runs: 12 } }]);
  });
});

test("a number of runs that changed since is refused, saying so, and read again", async () => {
  serve({ offer: RUN_MORE });
  server.use(
    http.untyped.post("/api/v1/runs/:run/ending/start", () => {
      serve({ offer: { ...RUN_MORE, label: "Run more: 8 runs", runs: 8 } });
      return Response.json({ detail: "This would start 8 runs now, not 12" }, { status: 409 });
    }),
  );
  openChat();

  const more = await ready(/^Run more: 12 runs$/);
  fireEvent.click(more);
  expect(await screen.findByRole("alert")).toHaveTextContent("This would start 8 runs now, not 12");
  expect(await button(/^Run more: 8 runs$/)).toBeInTheDocument();
});

test("a viewer takes no ending", async () => {
  serve({ offer: TRY_LIVE });
  openChat("read");

  await expectReadOnly(await button(/^Try on live runs$/), VIEWER_HINT);
});

test("a member's Try on live runs goes on in the same chat", async () => {
  const calls = serve({ offer: TRY_LIVE });
  openChat("write");

  const live = await ready(/^Try on live runs$/);
  fireEvent.click(live);
  await waitFor(() => {
    expect(calls).toEqual([{ change: { name: "try_live" } }]);
  });
});

test("once it changes .fact/, the chat shows the diff and ends with Open PR", async () => {
  serve(
    { taken: { name: "try_live", variants: ["sonnet"], by: "Ada" } },
    { check_passed: true, can_commit: true },
    [said({ source: "ending", body: "Try on live runs" })],
    { changed: true },
  );
  openChat("write");

  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Open PR" })).toBeEnabled();
  });
  expect(screen.getByRole("region", { name: "Changes" })).toHaveTextContent(".fact/project.yaml");
  const row = screen.getByRole("listitem", { name: "Try on live runs" });
  expect(row).toHaveTextContent("Told the agent to go on");
});

test("Run more ends the chat with a row that links its comparison", async () => {
  const taken = { name: "run_more" as const, variants: ["sonnet"], by: "Ada" };
  serve({ state: "ended", taken: { ...taken, runs: 12, comparison: 13 } }, {}, [
    said({ source: "ending", body: "Queued 12 runs" }),
  ]);
  openChat();

  const row = await screen.findByRole("listitem", { name: "Run more" });
  expect(row).toHaveTextContent("Queued 12 runs: open the comparison");
  expect(within(row).getByRole("link")).toHaveAttribute(
    "href",
    "/projects/acme/improve/comparisons/13",
  );
  await settled("Answered");
  expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
});

test("a follow-up once its PR merged opens the subject's next chat", async () => {
  const pr = { repo: "acme/home", number: 7, url: "https://github.com/acme/home/pull/7" };
  serve({ state: "ended", pr: { ...pr, state: "merged" } });
  const next = KEY.replace(/1$/, "2");
  const sent: unknown[] = [];
  server.use(
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/plan",
      async ({ params, request, response }) => {
        sent.push({ to: decodeURIComponent(params.key), message: (await request.json())?.message });
        return response(201).json({ key: next, run: { ...STARTED, run_id: "r2" } });
      },
    ),
  );
  const { router } = openChat();

  fireEvent.change(await screen.findByPlaceholderText("Ask for a follow-up…"), {
    target: { value: "And for opus?" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(decodeURIComponent(router.state.location.pathname)).toBe(`/projects/acme/chats/${next}`);
  });
  expect(sent).toEqual([{ to: KEY, message: "And for opus?" }]);
});

test("a .fact/ change is committed before the ending proposed with it is taken", async () => {
  serve({ offer: RUN_MORE }, { check_passed: true, can_commit: true }, [], { changed: true });
  openChat("write");

  await ready(/^Open PR$/);
  expect(screen.queryByRole("button", { name: /^Run more/ })).toBeNull();
});

test("a chat that ended by committing a plan alone is committed, and takes a follow-up", async () => {
  serve({ state: "ended" }, {}, [], { outcome: "succeeded" });
  openChat("write");

  expect(await screen.findByPlaceholderText("Ask for a follow-up…")).toBeInTheDocument();
  await settled("Committed");
});

test("an ended chat of fact's former results workflow still opens", async () => {
  const old = { workflow_type: "results", outcome: "succeeded" } as const;
  const taken = { name: "run_more" as const, variants: ["sonnet"], by: "Ada" };
  serve(
    { state: "ended", taken },
    {},
    [said({ author_type: "agent", body: "Three runs each." })],
    old,
  );
  openChat();

  expect(await screen.findByText("Three runs each.")).toBeVisible();
  await settled("Answered");
});
