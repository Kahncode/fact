import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { PlanningChat } from "@/routes/plan";
import {
  COMPLETE,
  KEY,
  QUESTIONS,
  RUN,
  SESSION,
  STARTED,
  TASK,
  serve,
  tooltipOf,
} from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// What the agent asks shows on the composer, one question at a time, and its answers go back as one message
// (docs/spec/ui-chats.md, Questions).

const asking = (questions = QUESTIONS): Schemas["SessionStatus"] => ({ ...SESSION, questions });
const cardOf = () => screen.findByRole("group", { name: "The agent asks" });
const field = () => screen.getByRole("textbox", { name: "Message" });
const TWO = QUESTIONS.slice(0, 2);
const DRAFT = runDetail({
  ...RUN,
  status: "finished",
  outcome: "stopped",
  started_at: RUN.created_at,
});
const SAID = {
  run_id: "r1",
  stage_id: "plan",
  source: "session" as const,
  questions: [],
  answers: [],
  key: "m1",
  files: [],
  files_deleted: false,
  at: "2026-11-29T08:01:00Z",
};
const ASKED: Schemas["MessageOut"] = {
  ...SAID,
  id: 2,
  author_type: "agent",
  author: "Plan",
  body: "One more.",
  questions: TWO,
};

test("a click or a number answers a question and shows the next, and the last answer sends them all", async () => {
  const { answered } = serve({ ...COMPLETE, can_commit: false, questions: QUESTIONS });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const card = within(await cardOf());
  expect(card.getByText("1 of 3")).toBeInTheDocument();
  expect(card.getByRole("button", { name: /^No ?recommended/ })).toBeInTheDocument();
  expect(field()).toHaveAttribute("placeholder", "Or answer in your own words…");
  const commit = screen.getByRole("button", { name: /^Commit / });
  expect(commit).toBeDisabled();
  expect(await tooltipOf(commit)).toMatch(/answer it first/);

  fireEvent.keyDown(field(), { key: "2" }); // typing in the field picks nothing
  expect(card.getByText("1 of 3")).toBeInTheDocument();
  fireEvent.keyDown(document.body, { key: "2" });
  expect(card.getByText("Which columns?")).toBeInTheDocument();
  fireEvent.click(card.getByRole("button", { name: "Previous question" }));
  expect(card.getByRole("button", { name: /^Yes/ })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(card.getByRole("button", { name: /^No/ }));

  expect(card.getByRole("button", { name: "Next" })).toBeDisabled();
  fireEvent.click(card.getByRole("checkbox", { name: /^Size/ }));
  fireEvent.keyDown(card.getByRole("checkbox", { name: /^Size/ }), { key: "1" });
  fireEvent.click(card.getByRole("button", { name: "Next" }));

  expect(card.getByText("Who reads the file?")).toBeInTheDocument();
  expect(answered).toEqual([]);
  fireEvent.change(field(), { target: { value: "Support" } });
  fireEvent.keyDown(field(), { key: "Enter" });
  await waitFor(() => {
    expect(answered).toEqual([
      [
        { question: "Export archived items too?", chosen: ["No"], words: "" },
        { question: "Which columns?", chosen: ["Name", "Size"], words: "" },
        { question: "Who reads the file?", chosen: [], words: "Support" },
      ],
    ]);
  });
  expect(field()).toHaveValue("");
});

test("own words answer a question with options, and a skipped one goes as not answered", async () => {
  const { answered } = serve(asking(TWO));
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const card = within(await cardOf());
  fireEvent.change(field(), { target: { value: "Only last year's" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  fireEvent.click(card.getByRole("button", { name: "Skip" }));
  await waitFor(() => {
    expect(answered).toEqual([
      [
        { question: "Export archived items too?", chosen: [], words: "Only last year's" },
        { question: "Which columns?", chosen: [], words: "" },
      ],
    ]);
  });
});

test("the arrows look at each question, and looking answers nothing and changes no answer", async () => {
  const { answered, sent } = serve(asking(TWO));
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const card = within(await cardOf());
  const previous = () => card.getByRole("button", { name: "Previous question" });
  const forward = () => card.getByRole("button", { name: "Next question" });
  expect(previous()).toBeDisabled();
  fireEvent.click(forward());
  expect(card.getByText("Which columns?")).toBeInTheDocument();
  expect(forward()).toBeDisabled();
  fireEvent.click(previous());
  fireEvent.click(card.getByRole("button", { name: /^Yes/ }));
  expect(card.getByText("Which columns?")).toBeInTheDocument();
  fireEvent.click(previous());
  expect(card.getByRole("button", { name: /^Yes/ })).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(forward());
  fireEvent.click(previous());
  expect(card.getByRole("button", { name: /^Yes/ })).toHaveAttribute("aria-pressed", "true");
  expect([answered, sent]).toEqual([[], []]);
});

test("the card folds to the question and how many are answered, and unfolds from it", async () => {
  serve(asking(TWO));
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const card = within(await cardOf());
  fireEvent.click(card.getByRole("button", { name: /^No ?recommended/ }));
  fireEvent.click(card.getByRole("button", { name: "Fold the question" }));
  const folded = within(await cardOf());
  expect(folded.getByText("Which columns?")).toBeInTheDocument();
  expect(folded.getByText("1 of 2 answered")).toBeInTheDocument();
  expect(folded.queryByRole("checkbox")).toBeNull();
  fireEvent.click(folded.getByText("Which columns?")); // a press anywhere on the line
  expect(within(await cardOf()).getByRole("checkbox", { name: /^Size/ })).toBeInTheDocument();
});

test("Send with an empty field shows the one open question, unfolded, and never a skipped one", async () => {
  const { answered, sent } = serve(asking());
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const card = within(await cardOf());
  const send = () => {
    fireEvent.keyDown(field(), { key: "Enter" });
  };
  fireEvent.click(card.getByRole("button", { name: "Skip" })); // the first is skipped
  fireEvent.click(card.getByRole("button", { name: "Next question" }));
  fireEvent.change(field(), { target: { value: "Support" } });
  send(); // the third is answered, so the second is left
  expect(card.getByText("Which columns?")).toBeInTheDocument();
  fireEvent.click(card.getByRole("button", { name: "Previous question" }));
  fireEvent.click(card.getByRole("button", { name: "Fold the question" }));
  send();
  const unfolded = within(await cardOf());
  expect(unfolded.getByText("Which columns?")).toBeInTheDocument();
  expect(unfolded.getByRole("checkbox", { name: /^Size/ })).toBeInTheDocument();
  send(); // the only open one is shown already: nothing moves, nothing goes
  expect(unfolded.getByText("Which columns?")).toBeInTheDocument();
  expect([answered, sent]).toEqual([[], []]);

  fireEvent.change(field(), { target: { value: "Name alone" } });
  send();
  await waitFor(() => {
    expect(answered).toEqual([
      [
        { question: "Export archived items too?", chosen: [], words: "" },
        { question: "Which columns?", chosen: [], words: "Name alone" },
        { question: "Who reads the file?", chosen: [], words: "Support" },
      ],
    ]);
  });
});

test("Take every recommendation answers all at once, and is absent when a question has none", async () => {
  const { answered } = serve(asking(TWO));
  const { unmount } = renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  fireEvent.click(await screen.findByRole("button", { name: "Take every recommendation" }));
  await waitFor(() => {
    expect(answered).toEqual([
      [
        { question: "Export archived items too?", chosen: ["No"], words: "" },
        { question: "Which columns?", chosen: ["Name", "Owner"], words: "" },
      ],
    ]);
  });
  unmount();

  serve(asking());
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  await cardOf();
  expect(screen.queryByRole("button", { name: "Take every recommendation" })).toBeNull();
});

test.each(["live", "draft"])(
  "refused answers of a %s chat come back on the card, with the words of the question shown",
  async (chat) => {
    const refusal = () => HttpResponse.json({ detail: "no runner is free" }, { status: 409 });
    if (chat === "live") serve(asking(TWO));
    else serve(SESSION, DRAFT);
    server.use(
      http.get("/api/v1/runs/{run_id}/conversation", ({ response }) =>
        response(200).json(chat === "live" ? [] : [ASKED]),
      ),
      http.untyped.post("/api/v1/runs/:runId/session/messages", refusal),
      http.untyped.post("/api/v1/projects/:project/tasks/:key/plan", refusal),
    );
    renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

    await cardOf();
    fireEvent.change(field(), { target: { value: "But not the drafts" } });
    fireEvent.click(screen.getByRole("button", { name: "Take every recommendation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no runner is free");
    expect(await screen.findByText("1 of 2")).toBeInTheDocument();
    expect(field()).toHaveValue("But not the drafts");

    fireEvent.click(screen.getByRole("button", { name: "Next question" }));
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
    fireEvent.change(field(), { target: { value: "Name, and the owner's team" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(field()).toHaveValue("");
    await waitFor(() => {
      expect(field()).toHaveValue("Name, and the owner's team");
    });
    expect(screen.getByText("2 of 2")).toBeInTheDocument();
  },
);

test("a draft shows what its agent asked, its answers resume it, and answers show under their questions", async () => {
  serve(SESSION, DRAFT);
  const messages = [
    {
      ...SAID,
      id: 1,
      author_type: "person",
      author: "Ada",
      body: "Question: Which format?\nAnswer: CSV",
      answers: [{ question: "Which format?", chosen: ["CSV"], words: "" }],
    },
    ASKED,
    { ...SAID, id: 3, author_type: "fact", author: "fact", body: "The draft is saved." },
  ] satisfies Schemas["MessageOut"][];
  const resumed: unknown[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(messages)),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ request, response }) => {
      resumed.push((await request.json())?.answers?.map((each) => each.chosen));
      return response(201).json({ key: KEY, run: STARTED });
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Take every recommendation" }));
  await waitFor(() => {
    expect(resumed).toEqual([[["No"], ["Name", "Owner"]]]);
  });
  // the resumed run's conversation is read afresh, so it may not show yet
  expect(await screen.findByRole("term")).toHaveTextContent("Which format?");
  expect(screen.getByRole("definition")).toHaveTextContent("CSV");
  expect(screen.queryByText(/Answer: CSV/)).toBeNull(); // the agent's text, never shown
});

test("a message to a chat just paused waits for what its agent asked, and answers it", async () => {
  serve(SESSION, DRAFT);
  let read: () => void = () => undefined;
  const reading = new Promise<void>((resolve) => {
    read = resolve;
  });
  server.use(
    // the task's copy of the run is older than the run: still going
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, runs: [RUN] }),
    ),
    http.get("/api/v1/runs/{run_id}/conversation", async ({ response }) => {
      await reading;
      return response(200).json([ASKED]);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  await screen.findByText("Draft");
  fireEvent.change(field(), { target: { value: "Only last year's" } });
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  read();
  await cardOf();
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(screen.getByText("2 of 2")).toBeInTheDocument();
});
