import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { NARROW_QUERY } from "@/lib/narrow";
import { PlanningChat } from "@/routes/plan";
import { KEY, SENT, serve } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The composer's model picker (docs/spec/ui-chats.md, The model picker): the chat's model beside Pause, a menu of the
// step's choices grouped by harness, one off with its reason, and a pick that goes with the next message.

const STARTED: Schemas["ChatChoices"] = {
  step: "plan",
  pick: "Opus",
  started: true,
  choices: [
    { name: "Opus", label: "Claude Code", icon: "claude", default: true, off: null },
    { name: "Sonnet", label: "Claude Code", icon: "claude", default: false, off: null },
    {
      name: "GPT",
      label: "Codex",
      icon: "openai",
      default: false,
      off: "New chat only: this one runs on Claude Code",
    },
  ],
};

function serveChoices(choices: Schemas["ChatChoices"]) {
  const sent: unknown[] = [];
  const read: string[] = [];
  serve();
  server.use(
    http.get("/api/v1/runs/{run_id}/chat/choices", ({ params, response }) => {
      read.push(params.run_id);
      return response(200).json(choices);
    }),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push(await request.json());
      return response(200).json(SENT);
    }),
  );
  return { sent, read };
}

test("the picker groups the choices by harness, says why one is off, and its pick goes with the next message", async () => {
  const { sent } = serveChoices(STARTED);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  fireEvent.click(await screen.findByRole("button", { name: "Opus" }));
  const menu = screen.getByRole("menu", { name: "Model" });
  const claude = within(menu).getByRole("group", { name: "Claude Code" });
  expect(within(claude).getByRole("menuitemradio", { name: /Opus/ })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  const gpt = within(within(menu).getByRole("group", { name: "Codex" })).getByRole(
    "menuitemradio",
    { name: /GPT/ },
  );
  expect(gpt).toBeDisabled();
  expect(gpt).toHaveTextContent("New chat only: this one runs on Claude Code");

  fireEvent.click(within(claude).getByRole("menuitemradio", { name: /Sonnet/ }));
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Go on" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(screen.getByRole("button", { name: "Sonnet" })).toHaveAttribute("aria-haspopup", "menu");
  await waitFor(() => {
    expect(sent).toEqual([{ text: "Go on", answers: [], choice: "Sonnet", files: [] }]);
  });
});

test("a chat whose step offers no choice shows no picker", async () => {
  const { read } = serveChoices({ step: null, pick: null, started: false, choices: [] });
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  await screen.findByRole("textbox", { name: "Message" });
  await waitFor(() => {
    expect(read).not.toHaveLength(0); // the choices were read: none to pick from
  });
  expect(screen.queryByRole("button", { name: "Opus" })).not.toBeInTheDocument();
  expect(document.querySelector('[aria-haspopup="menu"]')).toBeNull();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("on a narrow window the bar holds no model name and it is changed from the `⋯` sheet, reasons included", async () => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query === NARROW_QUERY,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }));
  const { sent } = serveChoices(STARTED);
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const composer = await screen.findByRole("form", { name: "Message the planner" });
  fireEvent.click(await within(composer).findByRole("button", { name: "More actions" }));
  const change = await screen.findByRole("button", { name: /Change model.*Opus/ });
  // the model is named in `⋯` alone, never in the bar
  expect(screen.getAllByText("Opus").every((name) => change.contains(name))).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: /Change model/ }));
  const models = screen.getByRole("dialog", { name: "Model" });
  expect(screen.queryByRole("dialog", { name: "More actions" })).not.toBeInTheDocument();
  expect(within(models).getByRole("menuitemradio", { name: /GPT.*New chat only/ })).toBeDisabled();
  fireEvent.click(within(models).getByRole("menuitemradio", { name: "Sonnet" }));

  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: "Go" } });
  fireEvent.click(within(composer).getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(sent).toEqual([{ text: "Go", answers: [], choice: "Sonnet", files: [] }]);
  });
});
