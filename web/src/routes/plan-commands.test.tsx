import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { Conversation } from "@/components/plan/conversation";
import { PlanningChat } from "@/routes/plan";
import { KEY, serve } from "@/routes/plan.fixtures";
import { stubMedia } from "@/test/media";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The composer's menu of commands (docs/spec/ui-chats.md, The composer: Commands): `/` at the start of the message
// opens it with the repository's skills then `/compact`, typing filters it, the arrows move, Enter or Tab puts the
// command in the field, and Escape closes it, after which Enter sends.

const COMMANDS = [
  {
    name: "fact-diagnose",
    description: "Diagnose a fact task or run from its link",
    argument_hint: "<run or task link>",
    origin: "skill",
  },
  {
    name: "next-in-backlog",
    description: "Choose what to plan next",
    argument_hint: "[theme]",
    origin: "skill",
  },
  {
    name: "compact",
    description: "Free up context",
    argument_hint: "[what to keep]",
    origin: "session",
  },
] as const;

function options() {
  return within(screen.getByRole("listbox", { name: "Commands" })).getAllByRole("option");
}

test("/ opens the menu of the repository's commands, filtered as typed, driven from the keyboard", async () => {
  const { sent } = serve();
  server.use(
    http.get("/api/v1/projects/{project}/commands", ({ response }) =>
      response(200).json({ harness: "claude-code", commands: [...COMMANDS] }),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  const field = await screen.findByRole("textbox", { name: "Message" });

  fireEvent.change(field, { target: { value: "/" } });
  const menu = await screen.findByRole("listbox", { name: "Commands" });
  expect(menu).toHaveTextContent(/^Skills of the repository.*Session.*$/);
  expect(options().map((o) => o.textContent)).toEqual([
    "/fact-diagnose<run or task link>Diagnose a fact task or run from its link",
    "/next-in-backlog[theme]Choose what to plan next",
    "/compact[what to keep]Free up context",
  ]);
  fireEvent.keyDown(field, { key: "ArrowUp" }); // from the first, around to the last
  expect(options()[2]).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(field, { key: "ArrowDown" });
  expect(options()[0]).toHaveAttribute("aria-selected", "true");

  fireEvent.change(field, { target: { value: "/ne" } });
  expect(options().map((o) => o.textContent.split("[")[0])).toEqual(["/next-in-backlog"]);
  fireEvent.keyDown(field, { key: "Enter" });
  expect(field).toHaveValue("/next-in-backlog ");
  expect(screen.queryByRole("listbox", { name: "Commands" })).not.toBeInTheDocument();

  fireEvent.change(field, { target: { value: "/co" } });
  fireEvent.keyDown(field, { key: "Tab" });
  expect(field).toHaveValue("/compact ");

  fireEvent.change(field, { target: { value: "/f" } });
  fireEvent.keyDown(field, { key: "Escape" });
  expect(screen.queryByRole("listbox", { name: "Commands" })).not.toBeInTheDocument();
  expect(sent).toEqual([]); // nothing sent while the menu took Enter
  fireEvent.keyDown(field, { key: "Enter" });
  await waitFor(() => {
    expect(sent).toEqual(["/f"]);
  });
});

test("on a touch screen Enter in the open menu still puts the command in the field", async () => {
  stubMedia("(pointer: coarse)");
  serve();
  server.use(
    http.get("/api/v1/projects/{project}/commands", ({ response }) =>
      response(200).json({ harness: "claude-code", commands: [...COMMANDS] }),
    ),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
  const field = await screen.findByRole("textbox", { name: "Message" });

  fireEvent.change(field, { target: { value: "/ne" } });
  await screen.findByRole("listbox", { name: "Commands" });
  fireEvent.keyDown(field, { key: "Enter" });
  expect(field).toHaveValue("/next-in-backlog ");
});

test("a command the agent ran by itself is a notice in the conversation, never a failed turn", async () => {
  renderWithRouter(
    <Conversation
      project="acme"
      run={undefined}
      session={undefined}
      messages={[
        {
          id: 7,
          run_id: "r1",
          stage_id: "plan",
          author_type: "fact",
          author: "fact",
          source: "command",
          questions: [],
          answers: [],
          key: "m1",
          files: [],
          files_deleted: false,
          body: "Context compacted · 182K → 2.7K tokens",
          at: "2026-11-29T08:03:00Z",
        },
      ]}
    />,
  );
  const notice = await screen.findByText("Context compacted · 182K → 2.7K tokens");
  expect(notice.closest("[data-notice-type]")).toHaveAttribute("data-severity", "info");
  expect(screen.queryByRole("link", { name: "Open the step" })).not.toBeInTheDocument();
});
