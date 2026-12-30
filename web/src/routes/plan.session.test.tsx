import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { PlanningChat } from "@/routes/plan";
import { NewPlanningChat } from "@/routes/plan-new";
import {
  COMPLETE,
  KEY,
  PROPOSAL,
  QUESTIONS,
  RUN,
  SESSION,
  STARTED,
  TASK,
  card,
  output,
  serve,
} from "@/routes/plan.fixtures";
import { openMore } from "@/test/more-actions";
import { asReader, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

test("Discard asks first, naming what it deletes; Pause pauses and goes back to the Tasks tab", async () => {
  const { calls } = serve();
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click((await openMore()).getByRole("button", { name: "Discard" }));
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  expect(confirm).toHaveTextContent("work branch");
  expect(calls).toEqual([]);
  fireEvent.click(within(confirm).getByRole("button", { name: "Discard draft" }));
  await waitFor(() => {
    expect(calls).toEqual(["discard"]);
  });

  fireEvent.click(screen.getByRole("button", { name: "Spec 1" }));
  fireEvent.click((await openMore()).getByRole("button", { name: "Pause" }));
  await waitFor(() => {
    expect(calls).toEqual(["discard", "pause"]);
  });
  expect(await screen.findByRole("button", { name: "Tasks 2" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("a stopped session's draft keeps its composer: Send resumes it with the message, Discard draft beside it", async () => {
  const stopped = {
    ...RUN,
    status: "finished" as const,
    outcome: "stopped" as const,
    started_at: "2026-11-29T08:00:01Z",
    outputs: [output("proposal", PROPOSAL)],
  };
  const { calls } = serve(SESSION, stopped);
  const plans: { key: string; message: string | undefined }[] = [];
  server.use(
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/plan",
      async ({ params, request, response }) => {
        plans.push({ key: params.key, message: (await request.json())?.message });
        return response(201).json({ key: KEY, run: STARTED });
      },
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Draft", { selector: "span" })).toBeInTheDocument();
  expect(
    await screen.findByRole("listitem", { name: "feat(api): the CSV route" }),
  ).toBeInTheDocument();
  fireEvent.click((await openMore()).getByRole("button", { name: "Discard draft" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Discard this draft?" })).getByRole("button", {
      name: "Cancel",
    }),
  );
  expect(calls).toEqual([]);
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Leave archived items out" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(plans).toEqual([{ key: KEY, message: "Leave archived items out" }]);
  });
});

test("a message to a draft shows the run it started before the task is read again", async () => {
  const stopped = { ...RUN, status: "finished" as const, outcome: "stopped" as const };
  serve(SESSION, stopped);
  let resumed = false;
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", async ({ response }) => {
      if (resumed) await new Promise(() => undefined); // the read after Send never answers
      return response(200).json({ ...TASK, runs: [stopped] });
    }),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(params.run_id === STARTED.run_id ? { ...RUN, id: "r2" } : stopped),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ response }) => {
      resumed = true;
      return response(201).json({ key: KEY, run: STARTED });
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Draft", { selector: "span" })).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Skip empty rows" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  // nobody spoke in the new run yet
  expect(await screen.findByText("Answering…", { selector: "span" })).toBeInTheDocument();
});

test("a discarded session task keeps its composer, where a message continues it, with no Discard draft", async () => {
  const discarded = {
    ...RUN,
    status: "finished" as const,
    outcome: "stopped" as const,
    started_at: "2026-11-29T08:00:01Z",
    outputs: [{ ...output("proposal", PROPOSAL), state: "discarded" }],
  };
  serve(SESSION, discarded);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(await screen.findByText("Discarded", { selector: "span" })).toBeInTheDocument(); // the header's state
  expect(await screen.findByRole("textbox", { name: "Message" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Plan" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Discard draft" })).not.toBeInTheDocument();
});

test("a committed session links the tasks it created, and a follow-up opens the new session", async () => {
  const committed = {
    ...RUN,
    status: "finished" as const,
    outcome: "succeeded" as const,
    outputs: [
      output("proposal", PROPOSAL),
      output("tasks", {
        created: { parent: "gh:acme/app#10", route: "gh:acme/app#11" },
        edited: [],
      }),
    ],
  };
  serve(SESSION, committed);
  const asked: string[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ request, response }) => {
      const body = await request.json();
      asked.push(body?.message ?? "");
      return response(201).json({ key: "fact:acme/plan-2", run: STARTED });
    }),
  );
  const { router } = renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  expect(
    await within(
      await screen.findByRole("listitem", { name: "feat(api): the CSV route" }),
    ).findByRole("link", {
      name: "gh:acme/app#11",
    }),
  ).toHaveAttribute("href", "/projects/acme/tasks/gh%3Aacme%2Fapp%2311");
  expect(
    within(card("feat(api): the CSV route")).getByRole("button", { name: "Ready" }),
  ).toBeDisabled();
  expect(screen.getByRole("button", { name: "New chat" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Continue" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "And JSON too" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/chats/fact%3Aacme%2Fplan-2");
  });
  expect(asked).toEqual(["And JSON too"]);
});

test("a public view shows the planning's actions, each off with why", async () => {
  serve({ ...COMPLETE, questions: QUESTIONS.slice(0, 2) });
  renderWithRouter(asReader(<PlanningChat project="acme" taskKey={KEY} />));

  await screen.findByText(/Archived items too/);
  const route = card("feat(api): the CSV route");
  fireEvent.click(within(route).getByRole("button", { name: "Details" }));
  const cardMore = await openMore(route);
  await expectReadOnly(cardMore.getByRole("button", { name: "Remove" }));
  const more = await openMore(screen.getByRole("form", { name: "Message the planner" }));
  for (const button of [
    more.getByRole("button", { name: "Discard" }),
    more.getByRole("button", { name: "Pause" }),
    screen.getByRole("button", { name: "Send" }),
    screen.getByRole("button", { name: /Commit plan/ }),
    screen.getByRole("button", { name: "Take every recommendation" }),
    within(route).getByRole("button", { name: "Edit" }),
    within(route).getByRole("button", { name: "Ready" }),
  ]) {
    await expectReadOnly(button);
  }
  await expectReadOnly(screen.getByRole("textbox", { name: "Message" }));
});

test("a new chat creates nothing until its first Send, which opens its chat", async () => {
  const started: string[] = [];
  const prepared: (string | null | undefined)[] = [];
  server.use(
    http.post("/api/v1/projects/{project}/chat/prepare", async ({ request, response }) => {
      prepared.push((await request.json())?.task_key);
      return response(200).json({ prepared: true });
    }),
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      started.push((await request.json()).message);
      return response(201).json({ key: KEY, run: STARTED });
    }),
  );
  const { router } = renderWithRouter(<NewPlanningChat project="acme" />);

  expect(await screen.findByRole("button", { name: /Commit plan/ })).toBeDisabled();
  expect((await openMore()).getByRole("button", { name: "Discard" })).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Export" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Export items as CSV" },
  });
  expect(started).toEqual([]);
  await waitFor(() => {
    expect(prepared).toEqual([null]); // the first keystroke prepares its session, once
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  await waitFor(() => {
    expect(router.state.location.pathname).toBe("/projects/acme/chats/fact%3Aacme%2Fplan-1");
  });
  expect(started).toEqual(["Export items as CSV"]);
});

test.each([
  ["a new chat's first message", <NewPlanningChat key="new" project="acme" />],
  ["a committed plan's follow-up", <PlanningChat key="ended" project="acme" taskKey={KEY} />],
])("%s opens nothing once the person left the page", async (_case, page) => {
  serve(SESSION, { ...RUN, status: "finished" as const, outcome: "succeeded" as const });
  let answer: () => void = () => undefined;
  const left = new Promise<void>((resolve) => {
    answer = resolve;
  });
  const started = { key: "fact:acme/plan-2", run: STARTED };
  server.use(
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ response }) => {
      await left;
      return response(201).json(started);
    }),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", async ({ response }) => {
      await left;
      return response(201).json(started);
    }),
  );
  const { router, client, unmount } = renderWithRouter(page);
  fireEvent.change(await screen.findByRole("textbox", { name: "Message" }), {
    target: { value: "And JSON too" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(client.isMutating()).toBeGreaterThan(0);
  });

  unmount();
  answer();

  await waitFor(() => {
    expect(client.isMutating()).toBe(0); // answered, and what follows the answer done
  });
  expect(router.history.location.pathname).toBe("/");
});
